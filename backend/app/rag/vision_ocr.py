"""
Zero-Cost Image Preprocessing & Batch Windows Neural OCR Extractor for Multimodal Chatbot.
Normalizes 1..N uploaded screenshots/images (max 1600px JPEG base64 for Vision LLMs) and extracts
readable text + FAERS identifiers via Windows.Media.Ocr in a single sub-second batch call.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

logger = logging.getLogger("pulsetech.rag.vision_ocr")

_PS_BATCH_OCR = r"""
param([string]$ManifestPath)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$paths = Get-Content -Path $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$out = @()
foreach ($p in $paths) {
    try {
        if ($engine -eq $null) { $out += ""; continue }
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $stream.Dispose()
        $out += ($res.Text)
    } catch {
        $out += ""
    }
}
$out | ConvertTo-Json -Compress
"""


def _run_win_batch_ocr(file_paths: list[str]) -> list[str]:
    if not file_paths or os.name != "nt":
        return [""] * len(file_paths)
    try:
        with tempfile.TemporaryDirectory(prefix="pt_ocr_") as td:
            manifest = Path(td) / "paths.json"
            ps_file = Path(td) / "ocr.ps1"
            manifest.write_text(json.dumps(file_paths), encoding="utf-8")
            ps_file.write_text(_PS_BATCH_OCR, encoding="utf-8")
            proc = subprocess.run(
                [
                    "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(ps_file), "-ManifestPath", str(manifest),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=18,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout.strip())
                if isinstance(parsed, str):
                    return [parsed]
                if isinstance(parsed, list):
                    return [str(x or "") for x in parsed]
    except Exception as exc:
        logger.warning(f"[VISION-OCR] Batch OCR skipped: {exc}")
    return [""] * len(file_paths)


def prepare_multimodal_images(image_uploads: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
    """
    Validate, orient, downscale (max 1600px), base64-encode, and batch-OCR multiple images.
    Returns list of dicts ready for Vision LLMs & text RAG grounding.
    """
    if not image_uploads:
        return []

    prepared: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="pt_img_") as tmp_dir:
        tmp_paths: list[str] = []
        for idx, (fname, raw_bytes) in enumerate(image_uploads):
            try:
                img = Image.open(io.BytesIO(raw_bytes))
                img = ImageOps.exif_transpose(img)
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                elif img.mode == "L":
                    img = img.convert("RGB")
                w, h = img.size
                max_side = max(w, h)
                if max_side > 1600:
                    scale = 1600.0 / max_side
                    img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
                out_buf = io.BytesIO()
                img.save(out_buf, format="JPEG", quality=86, optimize=True)
                jpeg_bytes = out_buf.getvalue()

                tmp_img_p = Path(tmp_dir) / f"img_{idx}.jpg"
                tmp_img_p.write_bytes(jpeg_bytes)
                tmp_paths.append(str(tmp_img_p))

                prepared.append({
                    "filename": fname,
                    "width": img.size[0],
                    "height": img.size[1],
                    "orig_width": w,
                    "orig_height": h,
                    "mime_type": "image/jpeg",
                    "b64": base64.b64encode(jpeg_bytes).decode("ascii"),
                    "ocr_text": "",
                    "detected_ids": [],
                    "detected_quarters": [],
                })
            except Exception as exc:
                raise ValueError(f"Invalid image '{fname}': {exc}") from exc

        ocr_texts = _run_win_batch_ocr(tmp_paths)
        for item, ocr in zip(prepared, ocr_texts):
            clean_ocr = " ".join((ocr or "").split())
            item["ocr_text"] = clean_ocr[:2500]
            item["detected_ids"] = sorted(
                {int(m) for m in re.findall(r"\b[1-9]\d{6,10}\b", clean_ocr) if not (2000 <= int(m) <= 2039)}
            )[:12]
            item["detected_quarters"] = sorted(set(re.findall(r"\b20[2-3]\dQ[1-4]\b", clean_ocr.upper())))

    return prepared
