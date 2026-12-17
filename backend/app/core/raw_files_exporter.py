"""
Uncleaned Raw FDA FAERS ASCII (.txt) Explorer, Byte-Offset Indexer & Zero-Loss A3 PDF Exporter.

Preserves 100% of original FDA columns (all 25 DEMO, 20 DRUG, 4 REAC, 3 OUTC, 4 INDI, 7 THER, 3 RPSR)
and raw cell values without filtering, deduplicating, or dropping sparse columns so users can inspect
and download structured A3 PDFs side-by-side against Cleaned Datasets (2021Q1-2025Q4 & 2026+ uploads).
"""
from __future__ import annotations

import array
import io
import json
import logging
import os
import re
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape

import fitz  # PyMuPDF
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import text

from app.database import get_sync_session
from app.pipeline.orchestrator import DEMO_DROP_COLS, DRUG_DROP_COLS, REAC_DROP_COLS

logger = logging.getLogger("pulsetech.raw_files")

BASE_BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT_DIR = BASE_BACKEND_DIR.parent
DATA_DIR = PROJECT_ROOT_DIR / "data"
RAW_UPLOAD_ARCHIVE_DIR = DATA_DIR / "uploaded_raw"
RAW_INDEX_DIR = BASE_BACKEND_DIR / "report_cache_data" / "raw_files_index"
RAW_EXPORT_DIR = BASE_BACKEND_DIR / "report_cache_data" / "raw_files_exports"

RAW_INDEX_DIR.mkdir(parents=True, exist_ok=True)
RAW_EXPORT_DIR.mkdir(parents=True, exist_ok=True)

TABLE_ORDER = ("DEMO", "DRUG", "REAC", "OUTC", "INDI", "THER", "RPSR")
_PG_TABLE_MAP: dict[str, str] = {
    "DEMO": "demographics",
    "DRUG": "drugs",
    "REAC": "reactions",
    "OUTC": "outcomes",
    "INDI": "indications",
    "THER": "therapy",
    "RPSR": "report_sources",
}
_PG_NAME_TO_CODE: dict[str, str] = {v: k for k, v in _PG_TABLE_MAP.items()}
_PG_COUNTS_FILE = RAW_INDEX_DIR / "pg_clean_counts.json"
_PG_COUNTS_LOCK = threading.Lock()
_PG_COUNTS_CACHE: dict[str, Any] = {"sig": "", "by_quarter": {}, "col_counts": {}, "col_lists": {}}
_STEP1_DROP_BY_TABLE: dict[str, set[str]] = {
    "DEMO": {c.lower() for c in DEMO_DROP_COLS},
    "DRUG": {c.lower() for c in DRUG_DROP_COLS},
    "REAC": {c.lower() for c in REAC_DROP_COLS},
}
TABLE_DESCRIPTIONS: dict[str, str] = {
    "DEMO": "Patient Demographics & Administrative Info (25 raw cols)",
    "DRUG": "Reported Medications, Doses & Roles (20 raw cols)",
    "REAC": "MedDRA Adverse Reaction Preferred Terms (4 raw cols)",
    "OUTC": "Patient Clinical Outcomes (3 raw cols)",
    "INDI": "Indications for Use / Diagnoses (4 raw cols)",
    "THER": "Drug Therapy Start/End Dates & Duration (7 raw cols)",
    "RPSR": "Report Sources e.g. HP, MD, CN, CSM (3 raw cols)",
}

INDEX_STRIDE = 50
PDF_CHUNK_ROWS = 1500
ZIP_VOLUME_ROWS = 20000
SINGLE_PDF_MAX_ROWS = 40000
FULL_JOB_MAX_ROWS = 200000

_FILE_RE = re.compile(r"^(DEMO|DRUG|REAC|OUTC|INDI|THER|RPSR)(\d{2})Q([1-4]).*\.txt$", re.IGNORECASE)
_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: dict[str, Any] = {"ts": 0.0, "quarters": {}}
_INDEX_LOCK = threading.Lock()
_JOBS_LOCK = threading.Lock()
_RAW_EXPORT_JOBS: dict[str, dict[str, Any]] = {}


def _sanitize_quarter(quarter: str) -> str:
    q = (quarter or "").strip().upper()
    if not re.fullmatch(r"20[2-3]\dQ[1-4]", q):
        raise ValueError(f"Invalid quarter selector for Raw Files: {quarter}")
    return q


def _resolve_quarter_scope(
    quarter: str,
    qmap: Optional[dict[str, dict[str, Path]]] = None,
) -> tuple[str, list[str]]:
    """
    Resolve quarter selector into (normalized_scope_label, ordered_quarter_keys).
    Supports 'ALL' (all years & quarters), '2021_ALL' / '2021' (all quarters in a year),
    and single quarters like '2021Q1'.
    """
    raw_qmap = qmap if qmap is not None else _discover_raw_files()
    all_q = sorted(raw_qmap.keys())
    q = (quarter or "ALL").strip().upper()
    if q in ("ALL", "ALL_POOLED", "5YR_POOLED", "ALL_YEARS", ""):
        if not all_q:
            raise ValueError("No raw FAERS .txt files discovered in data directory.")
        return "ALL", all_q
    if re.fullmatch(r"20[2-3]\d_ALL", q):
        yr = q[:4]
        matched = [k for k in all_q if k.startswith(yr)]
        if not matched:
            raise ValueError(f"No raw FAERS .txt files found for year {yr}.")
        return q, matched
    if re.fullmatch(r"20[2-3]\d", q):
        matched = [k for k in all_q if k.startswith(q)]
        if not matched:
            raise ValueError(f"No raw FAERS .txt files found for year {q}.")
        return f"{q}_ALL", matched
    exact = _sanitize_quarter(q)
    if exact not in raw_qmap:
        raise ValueError(f"No raw FAERS .txt files found for quarter {exact}.")
    return exact, [exact]


def _sanitize_table(table: str) -> str:
    t = (table or "DEMO").strip().upper()
    if t not in TABLE_ORDER:
        raise ValueError(f"Invalid FAERS file type: {table}. Choose one of {TABLE_ORDER}.")
    return t


def save_uploaded_raw_quarter_files(quarter: str, file_data: dict[str, bytes]) -> None:
    """Persist newly uploaded 2026+ raw FAERS .txt files under data/uploaded_raw/{quarter}/ without blocking ETL."""
    try:
        q = _sanitize_quarter(quarter)
    except ValueError:
        return
    dest_dir = RAW_UPLOAD_ARCHIVE_DIR / q
    dest_dir.mkdir(parents=True, exist_ok=True)
    for fname, raw_bytes in file_data.items():
        if not fname or not fname.lower().endswith(".txt") or not raw_bytes:
            continue
        safe_name = os.path.basename(fname)
        target = dest_dir / safe_name
        try:
            target.write_bytes(raw_bytes)
        except Exception as exc:
            logger.warning(f"[RAW-FILES] Could not archive uploaded raw file {safe_name}: {exc}")
    invalidate_raw_catalog_cache()


def invalidate_raw_catalog_cache() -> None:
    with _CATALOG_LOCK:
        _CATALOG_CACHE["ts"] = 0.0


def _discover_raw_files(force: bool = False) -> dict[str, dict[str, Path]]:
    """Discover all quarterly raw .txt files dynamically (2021Q1-2025Q4 and any uploaded 2026+)."""
    now = time.time()
    with _CATALOG_LOCK:
        if not force and _CATALOG_CACHE["quarters"] and (now - _CATALOG_CACHE["ts"]) < 60.0:
            return _CATALOG_CACHE["quarters"]

    quarters_map: dict[str, dict[str, Path]] = {}
    if DATA_DIR.exists():
        for root, dirs, files in os.walk(DATA_DIR):
            # Skip Deleted folders quickly
            dirs[:] = [d for d in dirs if "deleted" not in d.lower()]
            for fn in files:
                m = _FILE_RE.match(fn)
                if not m:
                    continue
                tbl, yy, qn = m.group(1).upper(), m.group(2), m.group(3)
                q_key = f"20{yy}Q{qn}"
                p = Path(root) / fn
                bucket = quarters_map.setdefault(q_key, {})
                # Prefer uploaded_raw if user re-uploaded a quarter, otherwise keep first discovered valid file
                if tbl not in bucket or "uploaded_raw" in str(p).lower():
                    bucket[tbl] = p

    with _CATALOG_LOCK:
        _CATALOG_CACHE["quarters"] = quarters_map
        _CATALOG_CACHE["ts"] = now
    return quarters_map


def _index_paths(quarter: str, table: str) -> tuple[Path, Path]:
    return (
        RAW_INDEX_DIR / f"{quarter}_{table}.meta.json",
        RAW_INDEX_DIR / f"{quarter}_{table}.off",
    )


def _ensure_table_index(quarter: str, table: str, file_path: Path) -> dict[str, Any]:
    """
    Build or reuse an O(1)-seek stride byte-offset index on E: for any raw $-delimited .txt file.
    Stores exact file metadata, uncleaned headers, total row count, and every 50th line offset.
    """
    stat = file_path.stat()
    meta_p, off_p = _index_paths(quarter, table)

    if meta_p.exists() and off_p.exists():
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            if (
                meta.get("size") == stat.st_size
                and meta.get("mtime_ns") == stat.st_mtime_ns
                and meta.get("stride") == INDEX_STRIDE
            ):
                return meta
        except Exception:
            pass

    t0 = time.perf_counter()
    offsets = array.array("Q")
    headers: list[str] = []
    data_rows = 0

    with open(file_path, "rb", buffering=1024 * 1024) as f:
        header_raw = f.readline()
        if not header_raw:
            raise ValueError(f"Raw file is empty: {file_path.name}")
        header_str = header_raw.decode("utf-8", errors="replace").rstrip("\r\n").lstrip("\ufeff")
        headers = header_str.split("$")

        cur_offset = f.tell()
        for raw_line in f:
            line_len = len(raw_line)
            if raw_line.strip(b"\r\n "):
                if data_rows % INDEX_STRIDE == 0:
                    offsets.append(cur_offset)
                data_rows += 1
            cur_offset += line_len

    tid = threading.get_ident()
    tmp_off = off_p.with_name(f"{off_p.name}.{tid}.tmp")
    with open(tmp_off, "wb") as bf:
        offsets.tofile(bf)
    tmp_off.replace(off_p)

    meta = {
        "quarter": quarter,
        "table": table,
        "filename": file_path.name,
        "rel_path": str(file_path.relative_to(PROJECT_ROOT_DIR)),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "stride": INDEX_STRIDE,
        "col_count": len(headers),
        "headers": headers,
        "row_count": data_rows,
        "index_elapsed_s": round(time.perf_counter() - t0, 3),
    }
    tmp_meta = meta_p.with_name(f"{meta_p.name}.{tid}.tmp")
    tmp_meta.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    tmp_meta.replace(meta_p)
    return meta


def list_raw_catalog() -> dict[str, Any]:
    """List all discovered quarters and years with available raw 7-file sets."""
    qmap = _discover_raw_files()
    years_map: dict[int, dict[str, Any]] = {}
    quarters = []

    q_labels = {1: "Jan-Mar", 2: "Apr-Jun", 3: "Jul-Sep", 4: "Oct-Dec"}
    for q in sorted(qmap.keys()):
        yr = int(q[:4])
        qn = int(q[5])
        files_dict = qmap[q]
        total_bytes = sum(p.stat().st_size for p in files_dict.values())
        quarters.append({
            "value": q,
            "label": f"Q{qn} {yr} ({q_labels.get(qn, '')})",
            "year": yr,
            "file_count": len(files_dict),
            "tables_available": [t for t in TABLE_ORDER if t in files_dict],
            "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        })
        ym = years_map.setdefault(yr, {"year": yr, "quarter_count": 0, "total_size_mb": 0.0})
        ym["quarter_count"] += 1
        ym["total_size_mb"] = round(ym["total_size_mb"] + total_bytes / (1024 * 1024), 2)

    years = [years_map[y] for y in sorted(years_map.keys())]
    q_range = f"{quarters[0]['value']}–{quarters[-1]['value']}" if quarters else ""
    total_mb = round(sum(float(y["total_size_mb"]) for y in years), 2)
    return {
        "years": years,
        "quarters": quarters,
        "total_quarters": len(quarters),
        "total_size_mb": total_mb,
        "quarter_range": q_range,
    }


def _collect_table_scope_metas(
    quarter: str,
    table: str,
    qmap: Optional[dict[str, dict[str, Path]]] = None,
) -> tuple[str, list[str], list[tuple[str, Path, dict[str, Any]]], dict[str, Any]]:
    """Index & summarize one raw table across 1 quarter, a full year (YYYY_ALL), or ALL quarters."""
    raw_qmap = qmap if qmap is not None else _discover_raw_files()
    scope, target_qs = _resolve_quarter_scope(quarter, raw_qmap)
    tbl = _sanitize_table(table)
    pairs = [(qi, raw_qmap[qi][tbl]) for qi in target_qs if tbl in raw_qmap[qi]]
    if not pairs:
        raise ValueError(f"Raw file {tbl} not found for selector {scope}.")

    indexed_map: dict[str, dict[str, Any]] = {}
    if len(pairs) == 1:
        qi, fp = pairs[0]
        indexed_map[qi] = _ensure_table_index(qi, tbl, fp)
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = {pool.submit(_ensure_table_index, qi, tbl, fp): qi for qi, fp in pairs}
            for fut in as_completed(futs):
                qi = futs[fut]
                indexed_map[qi] = fut.result()

    entries: list[tuple[str, Path, dict[str, Any]]] = []
    unified_headers: list[str] = []
    seen_hdrs: set[str] = set()
    total_rows = 0
    total_size = 0
    for qi, fp in pairs:
        m = indexed_map[qi]
        entries.append((qi, fp, m))
        total_rows += int(m["row_count"])
        total_size += int(m["size"])
        for h in m["headers"]:
            if h not in seen_hdrs:
                seen_hdrs.add(h)
                unified_headers.append(h)

    if len(entries) == 1:
        fname = str(entries[0][2]["filename"])
    else:
        fname = f"{tbl} ({len(entries)} files · {pairs[0][0]}–{pairs[-1][0]})"

    agg_meta: dict[str, Any] = {
        "quarter": scope,
        "table": tbl,
        "filename": fname,
        "size": total_size,
        "col_count": len(unified_headers),
        "headers": unified_headers,
        "row_count": total_rows,
        "file_count": len(entries),
        "is_multi_quarter": len(entries) > 1,
    }
    return scope, target_qs, entries, agg_meta


def get_raw_quarter_summary(quarter: str) -> dict[str, Any]:
    """Return exact raw counts, preserved columns, and file sizes across all 7 raw tables + PG cleaned comparison."""
    qmap = _discover_raw_files()
    scope, target_qs = _resolve_quarter_scope(quarter, qmap)

    items_to_index: list[tuple[str, str, Path]] = []
    for qi in target_qs:
        files_dict = qmap[qi]
        for tbl in TABLE_ORDER:
            if tbl in files_dict:
                items_to_index.append((qi, tbl, files_dict[tbl]))

    metas: dict[tuple[str, str], dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(_ensure_table_index, qi, tbl, fp): (qi, tbl) for qi, tbl, fp in items_to_index}
        for fut in as_completed(futs):
            metas[futs[fut]] = fut.result()

    tables_summary: list[dict[str, Any]] = []
    total_raw_rows = 0
    total_raw_cols = 0
    total_bytes = 0
    for tbl in TABLE_ORDER:
        t_rows = 0
        t_bytes = 0
        t_files = 0
        t_headers: list[str] = []
        seen_h: set[str] = set()
        first_fn = ""
        first_q = ""
        last_q = ""
        for qi in target_qs:
            m = metas.get((qi, tbl))
            if not m:
                continue
            if not first_q:
                first_q = qi
                first_fn = str(m["filename"])
            last_q = qi
            t_files += 1
            t_rows += int(m["row_count"])
            t_bytes += int(m["size"])
            for h in m["headers"]:
                if h not in seen_h:
                    seen_h.add(h)
                    t_headers.append(h)
        if t_files == 0:
            continue
        col_c = len(t_headers)
        total_raw_rows += t_rows
        total_raw_cols += col_c
        total_bytes += t_bytes
        fn_label = first_fn if t_files == 1 else f"{tbl} ({t_files} files · {first_q}–{last_q})"
        tables_summary.append({
            "table": tbl,
            "description": TABLE_DESCRIPTIONS.get(tbl, tbl),
            "filename": fn_label,
            "file_count": t_files,
            "file_size_bytes": t_bytes,
            "raw_rows": t_rows,
            "col_count": col_c,
            "headers": t_headers,
        })

    # Aggregate live 7-table PostgreSQL cleaned active + superseded counts & live schema diff dynamically
    by_quarter_pg, pg_col_counts, _pg_col_lists = _get_pg_7table_stats()
    pg_by_table: dict[str, dict[str, Any]] = {}
    matched_pg_quarters = 0
    for qi in target_qs:
        if qi in by_quarter_pg:
            matched_pg_quarters += 1

    total_clean_active = 0
    total_clean_superseded = 0
    total_clean_cols = 0
    for tbl_item in tables_summary:
        tbl_code = str(tbl_item["table"])
        pg_tname = _PG_TABLE_MAP.get(tbl_code, tbl_code.lower())
        pg_cols = pg_col_counts.get(tbl_code, 0)
        total_clean_cols += pg_cols
        clean_act = 0
        clean_sup = 0
        for qi in target_qs:
            q_stats = by_quarter_pg.get(qi, {}).get(tbl_code)
            if q_stats:
                clean_act += q_stats.get("active", 0)
                clean_sup += q_stats.get("superseded", 0)
        total_clean_active += clean_act
        total_clean_superseded += clean_sup
        raw_r = int(tbl_item["raw_rows"])
        raw_c = int(tbl_item["col_count"])
        raw_hdrs: list[str] = list(tbl_item.get("headers") or [])
        drop_set = _STEP1_DROP_BY_TABLE.get(tbl_code, set())
        step1_dropped_cols = [h for h in raw_hdrs if h.lower() in drop_set]
        ingested_flag = matched_pg_quarters > 0
        pct = round((clean_act * 100.0) / raw_r, 1) if (ingested_flag and raw_r > 0) else None
        filtered_out = max(0, raw_r - clean_act) if ingested_flag else None
        tbl_pg = {
            "pg_table": pg_tname,
            "pg_col_count": pg_cols,
            "raw_col_count": raw_c,
            "col_delta": pg_cols - raw_c,
            "step1_dropped_count": len(step1_dropped_cols),
            "step1_dropped_cols": step1_dropped_cols,
            "clean_active_rows": clean_act,
            "superseded_rows": clean_sup,
            "total_in_pg": clean_act + clean_sup,
            "filtered_removed": filtered_out,
            "retained_pct": pct,
            "ingested": ingested_flag,
        }
        tbl_item["pg_clean"] = tbl_pg
        pg_by_table[tbl_code] = tbl_pg

    # Optional summary metrics from PostgreSQL loaded_quarters (read-only)
    pg_compare = None
    try:
        with get_sync_session() as db:
            row = db.execute(
                text("""
                    SELECT
                        COALESCE(SUM(pediatric_rows), 0) AS pediatric_rows,
                        COALESCE(SUM(drug_rows), 0) AS drug_rows,
                        COALESCE(SUM(reaction_rows), 0) AS reaction_rows,
                        COALESCE(SUM(superseded_rows), 0) AS superseded_rows,
                        COUNT(*) AS matched_qtrs
                    FROM loaded_quarters WHERE quarter = ANY(:qs)
                """),
                {"qs": target_qs},
            ).mappings().first()
            if row and int(row["matched_qtrs"] or 0) > 0:
                pg_compare = {
                    "cleaned_active_patients": int(row["pediatric_rows"] or 0),
                    "cleaned_drug_rows": int(row["drug_rows"] or 0),
                    "cleaned_reaction_rows": int(row["reaction_rows"] or 0),
                    "superseded_removed": int(row["superseded_rows"] or 0),
                    "matched_quarters": int(row["matched_qtrs"] or 0),
                }
    except Exception:
        pass

    if pg_compare is None and matched_pg_quarters > 0:
        pg_compare = {
            "cleaned_active_patients": pg_by_table.get("DEMO", {}).get("clean_active_rows", 0),
            "cleaned_drug_rows": pg_by_table.get("DRUG", {}).get("total_in_pg", 0),
            "cleaned_reaction_rows": pg_by_table.get("REAC", {}).get("total_in_pg", 0),
            "superseded_removed": pg_by_table.get("DEMO", {}).get("superseded_rows", 0),
            "matched_quarters": matched_pg_quarters,
        }

    return {
        "quarter": scope,
        "quarters_included": target_qs,
        "quarter_count": len(target_qs),
        "file_count": len(tables_summary),
        "total_raw_rows": total_raw_rows,
        "total_raw_columns": total_raw_cols,
        "total_clean_active_rows": total_clean_active,
        "total_clean_superseded_rows": total_clean_superseded,
        "total_clean_columns": total_clean_cols,
        "total_size_bytes": total_bytes,
        "tables": tables_summary,
        "pg_cleaned_comparison": pg_compare,
    }


def _get_pg_7table_stats() -> tuple[dict[str, dict[str, dict[str, int]]], dict[str, int], dict[str, list[str]]]:
    """
    Fetch real per-quarter active & superseded row counts for ALL 7 FAERS PostgreSQL tables
    plus live ordered columns & counts from information_schema.columns. Cached on disk against
    loaded_quarters signature so switching quarters/years/ALL is instant and auto-refreshes.
    """
    sig = ""
    try:
        with get_sync_session() as db:
            sig_rows = db.execute(
                text("""
                    SELECT quarter,
                           COALESCE(pediatric_rows, 0) AS pr,
                           COALESCE(drug_rows, 0) AS dr,
                           COALESCE(reaction_rows, 0) AS rr,
                           COALESCE(superseded_rows, 0) AS sr
                    FROM loaded_quarters
                    ORDER BY quarter
                """)
            ).fetchall()
            sig = "|".join(f"{r[0]}:{r[1]}:{r[2]}:{r[3]}:{r[4]}" for r in sig_rows)
    except Exception:
        return {}, {}, {}

    with _PG_COUNTS_LOCK:
        if _PG_COUNTS_CACHE["sig"] == sig and _PG_COUNTS_CACHE["by_quarter"] and _PG_COUNTS_CACHE["col_lists"]:
            return _PG_COUNTS_CACHE["by_quarter"], _PG_COUNTS_CACHE["col_counts"], _PG_COUNTS_CACHE["col_lists"]

    if _PG_COUNTS_FILE.exists():
        try:
            disk = json.loads(_PG_COUNTS_FILE.read_text(encoding="utf-8"))
            if (
                disk.get("sig") == sig
                and isinstance(disk.get("by_quarter"), dict)
                and isinstance(disk.get("col_lists"), dict)
                and disk.get("col_lists")
            ):
                by_q: dict[str, dict[str, dict[str, int]]] = disk["by_quarter"]
                col_c: dict[str, int] = {str(k): int(v) for k, v in (disk.get("col_counts") or {}).items()}
                col_l: dict[str, list[str]] = {str(k): [str(x) for x in v] for k, v in (disk.get("col_lists") or {}).items()}
                with _PG_COUNTS_LOCK:
                    _PG_COUNTS_CACHE["sig"] = sig
                    _PG_COUNTS_CACHE["by_quarter"] = by_q
                    _PG_COUNTS_CACHE["col_counts"] = col_c
                    _PG_COUNTS_CACHE["col_lists"] = col_l
                return by_q, col_c, col_l
        except Exception:
            pass

    by_q_fresh: dict[str, dict[str, dict[str, int]]] = {}
    col_c_fresh: dict[str, int] = {}
    col_l_fresh: dict[str, list[str]] = {}
    try:
        with get_sync_session() as db:
            col_rows = db.execute(
                text("""
                    SELECT table_name, column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = ANY(:tbls)
                    ORDER BY table_name, ordinal_position
                """),
                {"tbls": list(_PG_TABLE_MAP.values())},
            ).fetchall()
            for tname, cname in col_rows:
                code = _PG_NAME_TO_CODE.get(str(tname))
                if code:
                    col_l_fresh.setdefault(code, []).append(str(cname))
            for code, cols in col_l_fresh.items():
                col_c_fresh[code] = len(cols)

            cnt_rows = db.execute(
                text("""
                    SELECT source_quarter, 'DEMO' AS tbl,
                           COUNT(*) FILTER (WHERE NOT is_superseded) AS active_cnt,
                           COUNT(*) FILTER (WHERE is_superseded) AS sup_cnt
                    FROM demographics GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'DRUG',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM drugs GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'REAC',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM reactions GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'OUTC',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM outcomes GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'INDI',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM indications GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'THER',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM therapy GROUP BY source_quarter
                    UNION ALL
                    SELECT source_quarter, 'RPSR',
                           COUNT(*) FILTER (WHERE NOT is_superseded),
                           COUNT(*) FILTER (WHERE is_superseded)
                    FROM report_sources GROUP BY source_quarter
                """)
            ).fetchall()
            for sq_val, tbl_val, act_c, sup_c in cnt_rows:
                q_str = str(sq_val or "").strip().upper()
                t_str = str(tbl_val or "").strip().upper()
                if not q_str:
                    continue
                q_bucket = by_q_fresh.setdefault(q_str, {})
                q_bucket[t_str] = {
                    "active": int(act_c or 0),
                    "superseded": int(sup_c or 0),
                }
    except Exception as exc:
        logger.warning(f"[RAW-PG-COUNTS] Could not aggregate 7-table PG stats: {exc}")
        return {}, {}, {}

    try:
        tid = threading.get_ident()
        tmp_pg = _PG_COUNTS_FILE.with_name(f"{_PG_COUNTS_FILE.name}.{tid}.tmp")
        tmp_pg.write_text(
            json.dumps({
                "sig": sig,
                "by_quarter": by_q_fresh,
                "col_counts": col_c_fresh,
                "col_lists": col_l_fresh,
            }),
            encoding="utf-8",
        )
        tmp_pg.replace(_PG_COUNTS_FILE)
    except Exception:
        pass

    with _PG_COUNTS_LOCK:
        _PG_COUNTS_CACHE["sig"] = sig
        _PG_COUNTS_CACHE["by_quarter"] = by_q_fresh
        _PG_COUNTS_CACHE["col_counts"] = col_c_fresh
        _PG_COUNTS_CACHE["col_lists"] = col_l_fresh
    return by_q_fresh, col_c_fresh, col_l_fresh


def _parse_raw_line(raw_bytes: bytes, col_count: int) -> list[str]:
    text_line = raw_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
    parts = text_line.split("$")
    if len(parts) < col_count:
        parts.extend([""] * (col_count - len(parts)))
    elif len(parts) > col_count:
        # Preserve any trailing overflow cleanly in last column so zero data is lost
        parts = parts[: col_count - 1] + ["$".join(parts[col_count - 1 :])]
    return parts


def _build_raw_row_dict(
    row_num: int,
    headers: list[str],
    vals: list[str],
    source_quarter: Optional[str] = None,
) -> dict[str, Any]:
    row_dict: dict[str, Any] = {"_raw_row_num": row_num}
    if source_quarter is not None:
        row_dict["_source_quarter"] = source_quarter
    for h, v in zip(headers, vals):
        row_dict[h] = v
    return row_dict


def fetch_paginated_raw_records(
    quarter: str,
    table: str,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Read an exact structured page of uncleaned $-delimited rows in O(1) across 1 or ALL quarters."""
    scope, _target_qs, entries, agg_meta = _collect_table_scope_metas(quarter, table)
    tbl = agg_meta["table"]
    headers: list[str] = agg_meta["headers"]
    col_count: int = agg_meta["col_count"]
    total_rows: int = agg_meta["row_count"]
    is_multi = len(entries) > 1

    sq = (search or "").strip()
    start_row = max(0, (page - 1) * page_size)
    rows_out: list[dict[str, Any]] = []

    if not sq:
        if start_row >= total_rows:
            return {
                "quarter": scope,
                "table": tbl,
                "filename": agg_meta["filename"],
                "headers": headers,
                "col_count": col_count,
                "is_multi_quarter": is_multi,
                "total": total_rows,
                "page": page,
                "page_size": page_size,
                "total_pages": max(1, (total_rows + page_size - 1) // page_size),
                "rows": [],
            }

        cum_offset = 0
        for qi, file_path, q_meta in entries:
            q_rows = int(q_meta["row_count"])
            if start_row >= cum_offset + q_rows:
                cum_offset += q_rows
                continue
            local_start = max(0, start_row - cum_offset)
            _, off_p = _index_paths(qi, tbl)
            q_headers: list[str] = q_meta["headers"]
            q_col_c = int(q_meta["col_count"])

            block_idx = local_start // INDEX_STRIDE
            skip_in_block = local_start % INDEX_STRIDE
            with open(off_p, "rb") as bf:
                bf.seek(block_idx * 8)
                seek_pos = array.array("Q")
                seek_pos.fromfile(bf, 1)
                byte_off = seek_pos[0]

            with open(file_path, "rb") as f:
                f.seek(byte_off)
                skipped = 0
                while skipped < skip_in_block:
                    ln = f.readline()
                    if not ln:
                        break
                    if ln.strip(b"\r\n "):
                        skipped += 1

                local_idx = local_start + 1
                while len(rows_out) < page_size:
                    ln = f.readline()
                    if not ln:
                        break
                    if not ln.strip(b"\r\n "):
                        continue
                    vals = _parse_raw_line(ln, q_col_c)
                    rows_out.append(
                        _build_raw_row_dict(
                            local_idx,
                            q_headers,
                            vals,
                            source_quarter=qi if is_multi else None,
                        )
                    )
                    local_idx += 1

            cum_offset += q_rows
            if len(rows_out) >= page_size:
                break

        total_pages = max(1, (total_rows + page_size - 1) // page_size)
        return {
            "quarter": scope,
            "table": tbl,
            "filename": agg_meta["filename"],
            "headers": headers,
            "col_count": col_count,
            "is_multi_quarter": is_multi,
            "total": total_rows,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "rows": rows_out,
        }

    # Streaming fast binary search across all included quarter files
    sq_bytes = sq.lower().encode("utf-8", errors="replace")
    matched_total = 0
    for qi, file_path, q_meta in entries:
        q_headers = q_meta["headers"]
        q_col_c = int(q_meta["col_count"])
        row_line_no = 0
        with open(file_path, "rb", buffering=1024 * 1024) as f:
            _ = f.readline()
            for ln in f:
                if not ln.strip(b"\r\n "):
                    continue
                row_line_no += 1
                if sq_bytes in ln.lower():
                    if matched_total >= start_row and len(rows_out) < page_size:
                        vals = _parse_raw_line(ln, q_col_c)
                        rows_out.append(
                            _build_raw_row_dict(
                                row_line_no,
                                q_headers,
                                vals,
                                source_quarter=qi if is_multi else None,
                            )
                        )
                    matched_total += 1

    total_pages = max(1, (matched_total + page_size - 1) // page_size)
    return {
        "quarter": scope,
        "table": tbl,
        "filename": agg_meta["filename"],
        "headers": headers,
        "col_count": col_count,
        "is_multi_quarter": is_multi,
        "total": matched_total,
        "unfiltered_total": total_rows,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "rows": rows_out,
    }


def fetch_raw_slice_rows(
    quarter: str,
    table: str,
    offset: int,
    limit: int,
    search: Optional[str] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    """Fetch an exact slice [offset, offset + limit) for instant PDF rendering."""
    page_num = (offset // max(1, limit)) + 1
    res = fetch_paginated_raw_records(
        quarter=quarter,
        table=table,
        search=search,
        page=page_num,
        page_size=limit,
    )
    _, _, _, meta = _collect_table_scope_metas(quarter, table)
    return meta, res["rows"], res["total"]


def compare_raw_vs_cleaned_record(quarter: str, primaryid: str) -> dict[str, Any]:
    """Compare a raw patient primaryid against PostgreSQL demographics to show exact cleaning fate."""
    q, _ = _resolve_quarter_scope(quarter)
    pid_clean = (primaryid or "").strip()
    if not pid_clean.isdigit():
        return {"primaryid": primaryid, "status": "invalid_id", "cleaned_record": None}
    pid_int = int(pid_clean)

    with get_sync_session() as db:
        row = db.execute(
            text("""
                SELECT d.primaryid, d.caseid, d.caseversion, d.i_f_code, d.source_quarter,
                       d.age_raw, d.age_cod, d.age_years, d.age_group, d.is_age_imputed,
                       d.sex, d.weight_kg, d.event_dt, d.fda_dt, d.occp_cod,
                       d.reporter_country, d.occr_country, d.is_superseded
                FROM demographics d
                WHERE d.primaryid = :pid
                LIMIT 1
            """),
            {"pid": pid_int},
        ).mappings().first()

        if not row:
            return {
                "primaryid": pid_int,
                "quarter": q,
                "status": "excluded_by_cleaning",
                "reason": "Filtered out during Steps 1-13 (likely Adult >= 18 yrs, invalid/superseded during intra-quarter caseversion dedup, or dropped orphan).",
                "cleaned_record": None,
            }

        status = "superseded_in_pg" if row["is_superseded"] else "active_in_pg"
        reason = (
            "Retained in PostgreSQL with is_superseded=TRUE (a newer caseversion exists for this caseid)."
            if row["is_superseded"]
            else f"Active Clean Record in PostgreSQL ({row['age_group'] or 'UNK'} cohort, Steps 1-13 verified)."
        )
        return {
            "primaryid": pid_int,
            "quarter": q,
            "status": status,
            "reason": reason,
            "cleaned_record": dict(row),
        }


# ═════════════════════════════════════════════════════════════════════════════
# Structured A3 / A4 Landscape PDF Rendering (Zero Column Drops, Zero Data Loss)
# ═════════════════════════════════════════════════════════════════════════════

# Custom calibrated widths (mm) per table for A3 Landscape (404 mm usable) so ALL columns fit cleanly
_A3_WIDTH_HINTS: dict[str, dict[str, float]] = {
    "DEMO": {
        "primaryid": 16.5, "caseid": 14.0, "caseversion": 12.2, "i_f_code": 9.5,
        "event_dt": 13.5, "mfr_dt": 13.0, "init_fda_dt": 13.0, "fda_dt": 13.5,
        "rept_cod": 9.5, "auth_num": 18.0, "mfr_num": 29.8, "mfr_sndr": 30.0,
        "lit_ref": 30.0, "age": 9.5, "age_raw": 11.0, "age_cod": 9.5, "age_grp": 9.0,
        "age_years": 12.0, "age_group": 16.0, "is_age_imputed": 14.0,
        "sex": 6.5, "e_sub": 7.5, "wt": 10.5, "weight_kg": 12.0, "wt_cod": 9.0,
        "rept_dt": 13.0, "to_mfr": 8.5, "occp_cod": 10.5,
        "reporter_country": 16.5, "occr_country": 14.5,
        "event_dt_partial": 15.0, "source_quarter": 15.0, "session_id": 24.0, "is_superseded": 14.0,
    },
    "DRUG": {
        "id": 13.0, "primaryid": 18.0, "caseid": 16.0, "drug_seq": 11.5, "role_cod": 10.5,
        "drugname": 42.0, "prod_ai": 41.0, "drugname_original": 42.0, "drugname_normalized": 42.0,
        "rxcui": 14.0, "val_vbm": 10.0, "route": 20.0,
        "dose_vbm": 39.0, "cum_dose_chr": 16.0, "cum_dose_unit": 17.0,
        "dechal": 9.5, "rechal": 9.5, "lot_num": 19.5, "exp_dt": 14.0,
        "nda_num": 16.0, "dose_amt": 15.0, "dose_unit": 14.0,
        "dose_form": 34.0, "dose_freq": 19.0, "source_quarter": 16.0, "is_superseded": 15.0,
    },
    "THER": {
        "id": 22.0, "primaryid": 36.0, "caseid": 34.0, "dsg_drug_seq": 26.0,
        "start_dt": 32.0, "end_dt": 32.0, "duration_days": 30.0,
        "start_dt_partial": 30.0, "end_dt_partial": 30.0,
        "dur": 64.0, "dur_cod": 60.0, "source_quarter": 32.0, "is_superseded": 30.0,
    },
    "REAC": {
        "id": 26.0, "primaryid": 44.0, "caseid": 40.0, "pt": 168.0, "pt_term": 110.0,
        "drug_rec_act": 110.0, "source_quarter": 34.0, "is_superseded": 32.0,
    },
    "INDI": {
        "id": 26.0, "primaryid": 44.0, "caseid": 40.0, "indi_drug_seq": 46.0, "drug_seq": 28.0,
        "indi_pt": 180.0, "source_quarter": 34.0, "is_superseded": 32.0,
    },
    "OUTC": {
        "id": 30.0, "primaryid": 64.0, "caseid": 64.0, "outc_cod": 68.0,
        "severity_score": 48.0, "source_quarter": 46.0, "is_superseded": 44.0,
    },
    "RPSR": {
        "id": 36.0, "primaryid": 78.0, "caseid": 78.0, "rpsr_cod": 84.0,
        "source_quarter": 54.0, "is_superseded": 50.0,
    },
}

_CLEAN_PG_SPECS: dict[str, dict[str, Any]] = {
    "DEMO": {
        "pg_table": "demographics",
        "pk": "primaryid",
        "columns": [
            "primaryid", "caseid", "caseversion", "i_f_code", "event_dt", "fda_dt",
            "rept_cod", "age_raw", "age_cod", "age_years", "age_group", "is_age_imputed",
            "sex", "weight_kg", "occp_cod", "reporter_country", "occr_country",
            "event_dt_partial", "source_quarter", "session_id", "is_superseded",
        ],
        "search_cols": ["age_group", "reporter_country", "occr_country", "occp_cod", "sex"],
    },
    "DRUG": {
        "pg_table": "drugs",
        "pk": "id",
        "columns": [
            "id", "primaryid", "caseid", "drug_seq", "role_cod", "drugname_original",
            "drugname_normalized", "rxcui", "route", "dose_amt", "dose_unit",
            "dose_form", "dose_freq", "dechal", "rechal", "source_quarter", "is_superseded",
        ],
        "search_cols": ["drugname_normalized", "drugname_original", "rxcui", "role_cod", "route"],
    },
    "REAC": {
        "pg_table": "reactions",
        "pk": "id",
        "columns": ["id", "primaryid", "caseid", "pt_term", "drug_rec_act", "source_quarter", "is_superseded"],
        "search_cols": ["pt_term", "drug_rec_act"],
    },
    "OUTC": {
        "pg_table": "outcomes",
        "pk": "id",
        "columns": ["id", "primaryid", "caseid", "outc_cod", "severity_score", "source_quarter", "is_superseded"],
        "search_cols": ["outc_cod"],
    },
    "INDI": {
        "pg_table": "indications",
        "pk": "id",
        "columns": ["id", "primaryid", "caseid", "drug_seq", "indi_pt", "source_quarter", "is_superseded"],
        "search_cols": ["indi_pt"],
    },
    "THER": {
        "pg_table": "therapy",
        "pk": "id",
        "columns": [
            "id", "primaryid", "caseid", "dsg_drug_seq", "start_dt", "end_dt",
            "duration_days", "start_dt_partial", "end_dt_partial", "source_quarter", "is_superseded",
        ],
        "search_cols": ["source_quarter"],
    },
    "RPSR": {
        "pg_table": "report_sources",
        "pk": "id",
        "columns": ["id", "primaryid", "caseid", "rpsr_cod", "source_quarter", "is_superseded"],
        "search_cols": ["rpsr_cod"],
    },
}


def _sanitize_source(source: Optional[str]) -> str:
    return "clean" if (source or "").strip().lower() in ("clean", "cleaned", "pg") else "raw"


def _fmt_pg_val(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (bool, int, float)):
        return v
    return str(v)


def _build_clean_where(
    scope: str,
    target_qs: list[str],
    tbl: str,
    search: Optional[str],
) -> tuple[str, dict[str, Any]]:
    spec = _CLEAN_PG_SPECS[tbl]
    clauses = ["is_superseded = FALSE"]
    params: dict[str, Any] = {}
    if len(target_qs) == 1:
        clauses.append("source_quarter = :q")
        params["q"] = target_qs[0]
    elif scope != "ALL":
        clauses.append("source_quarter = ANY(:qs)")
        params["qs"] = target_qs

    sq = (search or "").strip()
    if sq:
        if sq.isdigit():
            clauses.append("(primaryid = :sq_int OR caseid = :sq_int)")
            params["sq_int"] = int(sq)
        else:
            params["sq_pat"] = f"%{sq}%"
            ors = [f"COALESCE({c}, '') ILIKE :sq_pat" for c in spec["search_cols"]]
            clauses.append("(" + " OR ".join(ors) + ")")

    return " AND ".join(clauses), params


def _clean_meta_for_scope(scope: str, target_qs: list[str], tbl: str) -> dict[str, Any]:
    spec = _CLEAN_PG_SPECS[tbl]
    pg_table = str(spec["pg_table"])
    by_quarter_pg, _col_c, col_lists = _get_pg_7table_stats()
    cols: list[str] = list(col_lists.get(tbl) or spec["columns"])
    clean_total = sum(
        by_quarter_pg.get(qi, {}).get(tbl, {}).get("active", 0)
        for qi in target_qs
    )
    return {
        "quarter": scope,
        "table": tbl,
        "filename": f"PG:{pg_table}",
        "pg_table": pg_table,
        "col_count": len(cols),
        "headers": cols,
        "row_count": clean_total,
        "is_multi_quarter": len(target_qs) > 1,
        "data_source": "clean",
    }


def fetch_paginated_clean_records(
    quarter: str,
    table: str,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Read a fast paginated page directly from one of the 7 cleaned PostgreSQL tables."""
    scope, target_qs = _resolve_quarter_scope(quarter)
    tbl = _sanitize_table(table)
    spec = _CLEAN_PG_SPECS[tbl]
    meta = _clean_meta_for_scope(scope, target_qs, tbl)
    cols: list[str] = meta["headers"]
    pg_table = meta["pg_table"]
    pk = str(spec["pk"])

    where_sql, params = _build_clean_where(scope, target_qs, tbl, search)
    sq = (search or "").strip()
    offset = max(0, (page - 1) * page_size)
    order_clause = f"ORDER BY source_quarter, {pk}" if (len(target_qs) == 1 or scope != "ALL") else f"ORDER BY {pk}"
    col_list = ", ".join(cols)

    rows_out: list[dict[str, Any]] = []
    with get_sync_session() as db:
        if sq:
            total_rows = int(db.execute(text(f"SELECT COUNT(*) FROM {pg_table} WHERE {where_sql}"), params).scalar() or 0)
        else:
            total_rows = int(meta["row_count"])

        if offset < total_rows or sq:
            q_params = dict(params)
            q_params["lim"] = page_size
            q_params["off"] = offset
            fetched = db.execute(
                text(f"SELECT {col_list} FROM {pg_table} WHERE {where_sql} {order_clause} LIMIT :lim OFFSET :off"),
                q_params,
            ).mappings().all()
            for idx_r, r in enumerate(fetched, offset + 1):
                rd: dict[str, Any] = {"_raw_row_num": idx_r}
                if meta["is_multi_quarter"]:
                    rd["_source_quarter"] = str(r.get("source_quarter") or "")
                for c in cols:
                    rd[c] = _fmt_pg_val(r.get(c))
                rows_out.append(rd)

    total_pages = max(1, (total_rows + page_size - 1) // page_size)
    return {
        "quarter": scope,
        "table": tbl,
        "data_source": "clean",
        "filename": meta["filename"],
        "pg_table": pg_table,
        "headers": cols,
        "col_count": len(cols),
        "is_multi_quarter": meta["is_multi_quarter"],
        "total": total_rows,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "rows": rows_out,
    }


def _iter_clean_rows_range(
    quarter: str,
    table: str,
    start_row: int,
    max_rows: int,
    search: Optional[str] = None,
    batch_size: int = PDF_CHUNK_ROWS,
):
    scope, target_qs = _resolve_quarter_scope(quarter)
    tbl = _sanitize_table(table)
    spec = _CLEAN_PG_SPECS[tbl]
    meta = _clean_meta_for_scope(scope, target_qs, tbl)
    cols: list[str] = meta["headers"]
    pg_table = meta["pg_table"]
    pk = str(spec["pk"])
    where_sql, params = _build_clean_where(scope, target_qs, tbl, search)
    order_clause = f"ORDER BY source_quarter, {pk}" if (len(target_qs) == 1 or scope != "ALL") else f"ORDER BY {pk}"
    col_list = ", ".join(cols)

    fetched_total = 0
    cur_off = max(0, start_row)
    with get_sync_session() as db:
        while fetched_total < max_rows:
            step = min(batch_size, max_rows - fetched_total)
            q_params = dict(params)
            q_params["lim"] = step
            q_params["off"] = cur_off
            rows = db.execute(
                text(f"SELECT {col_list} FROM {pg_table} WHERE {where_sql} {order_clause} LIMIT :lim OFFSET :off"),
                q_params,
            ).mappings().all()
            if not rows:
                break
            batch: list[dict[str, Any]] = []
            for idx_r, r in enumerate(rows, cur_off + 1):
                rd: dict[str, Any] = {"_raw_row_num": idx_r}
                if meta["is_multi_quarter"]:
                    rd["_source_quarter"] = str(r.get("source_quarter") or "")
                for c in cols:
                    rd[c] = _fmt_pg_val(r.get(c))
                batch.append(rd)
            yield batch
            fetched_total += len(batch)
            cur_off += len(batch)
            if len(batch) < step:
                break


def _compute_col_widths_mm(table: str, headers: list[str], total_usable_mm: float) -> list[float]:
    hints = _A3_WIDTH_HINTS.get(table, {})
    raw_w = [hints.get(h.lower(), 18.0) for h in headers]
    s = sum(raw_w) or 1.0
    scale = total_usable_mm / s
    return [round(w * scale, 2) for w in raw_w]


def _fmt_raw_cell(v: Any) -> str:
    if v is None or v == "":
        return "—"
    return str(v)


def render_raw_pdf_chunk_bytes(
    meta: dict[str, Any],
    rows: list[dict[str, Any]],
    paper: str = "A3",
    include_cover: bool = True,
    row_offset: int = 0,
    total_matching: int = 0,
    search: Optional[str] = None,
) -> bytes:
    """Render raw uncleaned $-delimited records with 100% column preservation in A3 or A4 Landscape PDF."""
    paper_up = "A4" if (paper or "A3").upper() == "A4" else "A3"
    pagesize = landscape(A3) if paper_up == "A3" else landscape(A4)
    usable_mm = 404.0 if paper_up == "A3" else 281.0

    quarter = meta["quarter"]
    tbl = meta["table"]
    headers: list[str] = meta["headers"]
    col_count = len(headers)
    is_clean = meta.get("data_source") == "clean"
    title_prefix = "Cleaned Individual PostgreSQL Table" if is_clean else "Uncleaned Original Raw ASCII File"
    status_line = (
        f"13-Step Cleaned Active Pediatric Table ({escape(str(meta.get('pg_table', tbl)))}, is_superseded = FALSE, 0 DB columns removed)"
        if is_clean
        else "Original Raw $-Delimited Text (0 columns removed, uncleaned)"
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=13 * mm,
        bottomMargin=11 * mm,
        title=f"PulseTech {'Cleaned' if is_clean else 'Raw'} FAERS {tbl} — {quarter} ({paper_up})",
    )
    story: list[Any] = []

    if include_cover:
        t_style = ParagraphStyle("rt", fontName="Helvetica-Bold", fontSize=12.5 if paper_up == "A3" else 10.5, leading=15, textColor=colors.HexColor("#0F172A"))
        s_style = ParagraphStyle("rs", fontName="Helvetica", fontSize=8.0 if paper_up == "A3" else 7.2, leading=11, textColor=colors.HexColor("#334155"))
        story.append(Paragraph(
            f"PulseTech FAERS — {title_prefix} ({escape(quarter)} · {escape(tbl)} · {escape(meta['filename'])})",
            t_style,
        ))
        search_note = f'  |  Filter: "{escape(search)}"' if search else ""
        shown_end = row_offset + len(rows)
        story.append(Paragraph(
            f"<b>Status:</b> {status_line}{search_note}  |  "
            f"<b>Columns:</b> {col_count} / {col_count} preserved  |  "
            f"<b>Total Rows:</b> {meta['row_count']:,}  |  "
            f"<b>Slice Shown:</b> Rows {(row_offset + 1):,}–{shown_end:,} (of {total_matching:,} matching)",
            s_style,
        ))
        story.append(Spacer(1, 2.5 * mm))

    if not rows:
        empty_st = ParagraphStyle("re", fontName="Helvetica", fontSize=10, textColor=colors.HexColor("#475569"))
        story.append(Paragraph("No rows found matching this filter.", empty_st))
        doc.build(story)
        return buf.getvalue()

    # Include row# (and qtr when multi-quarter) + all columns
    has_src_q = bool(rows and "_source_quarter" in rows[0])
    row_num_mm = 11.5 if paper_up == "A3" else 9.0
    qtr_mm = (12.0 if paper_up == "A3" else 9.5) if has_src_q else 0.0
    all_headers = (["row#", "qtr"] if has_src_q else ["row#"]) + headers
    prefix_mm = [row_num_mm, qtr_mm] if has_src_q else [row_num_mm]
    col_widths_mm = prefix_mm + _compute_col_widths_mm(tbl, headers, usable_mm - sum(prefix_mm))
    col_widths = [w * mm for w in col_widths_mm]

    base_fs = 5.3 if col_count >= 20 else (6.3 if col_count >= 12 else (7.2 if col_count >= 7 else 8.2))
    if paper_up == "A4" and col_count >= 17:
        base_fs = 4.1

    hdr_bg = colors.HexColor("#064E3B") if is_clean else colors.HexColor("#1E293B")
    hdr_st = ParagraphStyle("rh", fontName="Helvetica-Bold", fontSize=base_fs + 0.2, leading=base_fs + 1.4, textColor=colors.white, splitLongWords=1)
    cell_st = ParagraphStyle("rc", fontName="Helvetica", fontSize=base_fs, leading=base_fs + 1.2, textColor=colors.HexColor("#0F172A"), splitLongWords=1)
    idx_st = ParagraphStyle("ri", fontName="Helvetica-Bold", fontSize=base_fs, leading=base_fs + 1.2, textColor=colors.HexColor("#1E3A8A"))

    table_data: list[list[Any]] = [[Paragraph(escape(h), hdr_st) for h in all_headers]]
    row_styles: list[tuple] = [
        ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.0),
        ("LEFTPADDING", (0, 0), (-1, -1), 1.4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1.4),
    ]

    for idx_r, row in enumerate(rows, 1):
        bg = colors.white if (idx_r % 2 == 1) else (colors.HexColor("#F0FDF4") if is_clean else colors.HexColor("#F8FAFC"))
        line_cells = [Paragraph(escape(str(row.get("_raw_row_num", row_offset + idx_r))), idx_st)]
        if has_src_q:
            line_cells.append(Paragraph(escape(str(row.get("_source_quarter", ""))), idx_st))
        for h in headers:
            line_cells.append(Paragraph(escape(_fmt_raw_cell(row.get(h))), cell_st))
        table_data.append(line_cells)
        row_styles.append(("BACKGROUND", (0, idx_r), (-1, idx_r), bg))

    tbl_flow = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl_flow.setStyle(TableStyle(row_styles))
    story.append(tbl_flow)

    footer_label = "Cleaned Individual PG Archive" if is_clean else "Raw Uncleaned Archive"

    def _draw_footer(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 6.5)
        canvas_obj.setFillColor(colors.HexColor("#64748B"))
        canvas_obj.drawString(
            8 * mm,
            5.5 * mm,
            f"PulseTech FAERS {footer_label} ({quarter} · {tbl} · {meta['col_count']} Cols)  |  Reg. SW-2026024546",
        )
        canvas_obj.drawRightString(
            pagesize[0] - 8 * mm,
            5.5 * mm,
            f"Page {doc_obj.page}",
        )
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()


def build_raw_quick_pdf_bytes(
    quarter: str,
    table: str,
    paper: str = "A3",
    search: Optional[str] = None,
    limit: int = 250,
    offset: int = 0,
    source: str = "raw",
) -> tuple[bytes, int, dict[str, Any]]:
    src = _sanitize_source(source)
    lim = max(1, min(limit, 1500))
    if src == "clean":
        page_num = (offset // max(1, lim)) + 1
        res = fetch_paginated_clean_records(
            quarter=quarter,
            table=table,
            search=search,
            page=page_num,
            page_size=lim,
        )
        scope, target_qs = _resolve_quarter_scope(quarter)
        meta = _clean_meta_for_scope(scope, target_qs, _sanitize_table(table))
        rows = res["rows"]
        total_matching = int(res["total"])
    else:
        meta, rows, total_matching = fetch_raw_slice_rows(
            quarter=quarter,
            table=table,
            offset=offset,
            limit=lim,
            search=search,
        )
    pdf_bytes = render_raw_pdf_chunk_bytes(
        meta=meta,
        rows=rows,
        paper=paper,
        include_cover=True,
        row_offset=offset,
        total_matching=total_matching,
        search=search,
    )
    return pdf_bytes, len(rows), meta


# ═════════════════════════════════════════════════════════════════════════════
# Async Background Full-Slice Raw A3 PDF Export Jobs
# ═════════════════════════════════════════════════════════════════════════════

def _iter_raw_rows_range(
    quarter: str,
    table: str,
    start_row: int,
    max_rows: int,
    search: Optional[str] = None,
    batch_size: int = PDF_CHUNK_ROWS,
):
    _scope, _target_qs, entries, agg_meta = _collect_table_scope_metas(quarter, table)
    tbl = str(agg_meta["table"])
    is_multi = len(entries) > 1
    sq_bytes = (search or "").strip().lower().encode("utf-8", errors="replace") if search and search.strip() else None
    yielded = 0

    if not sq_bytes:
        cum_offset = 0
        batch: list[dict[str, Any]] = []
        for qi, fp, q_meta in entries:
            q_rows = int(q_meta["row_count"])
            if start_row >= cum_offset + q_rows:
                cum_offset += q_rows
                continue
            local_start = max(0, start_row - cum_offset)
            headers: list[str] = q_meta["headers"]
            col_count = int(q_meta["col_count"])
            _, off_p = _index_paths(qi, tbl)

            block_idx = local_start // INDEX_STRIDE
            skip_in_block = local_start % INDEX_STRIDE
            with open(off_p, "rb") as bf:
                bf.seek(block_idx * 8)
                sp = array.array("Q")
                sp.fromfile(bf, 1)
                byte_off = sp[0]
            with open(fp, "rb") as f:
                f.seek(byte_off)
                sk = 0
                while sk < skip_in_block:
                    ln = f.readline()
                    if not ln:
                        break
                    if ln.strip(b"\r\n "):
                        sk += 1
                line_num = local_start + 1
                while yielded < max_rows:
                    ln = f.readline()
                    if not ln:
                        break
                    if not ln.strip(b"\r\n "):
                        continue
                    vals = _parse_raw_line(ln, col_count)
                    batch.append(
                        _build_raw_row_dict(
                            line_num,
                            headers,
                            vals,
                            source_quarter=qi if is_multi else None,
                        )
                    )
                    yielded += 1
                    line_num += 1
                    if len(batch) >= batch_size:
                        yield batch
                        batch = []
            cum_offset += q_rows
            if yielded >= max_rows:
                break
        if batch:
            yield batch
    else:
        matched = 0
        batch = []
        for qi, fp, q_meta in entries:
            if yielded >= max_rows:
                break
            headers = q_meta["headers"]
            col_count = int(q_meta["col_count"])
            line_num = 0
            with open(fp, "rb", buffering=1024 * 1024) as f:
                _ = f.readline()
                for ln in f:
                    if yielded >= max_rows:
                        break
                    if not ln.strip(b"\r\n "):
                        continue
                    line_num += 1
                    if sq_bytes in ln.lower():
                        if matched >= start_row:
                            vals = _parse_raw_line(ln, col_count)
                            batch.append(
                                _build_raw_row_dict(
                                    line_num,
                                    headers,
                                    vals,
                                    source_quarter=qi if is_multi else None,
                                )
                            )
                            yielded += 1
                            if len(batch) >= batch_size:
                                yield batch
                                batch = []
                            if yielded >= max_rows:
                                break
                        matched += 1
        if batch:
            yield batch


def start_raw_export_job(
    quarter: str,
    table: str,
    paper: str = "A3",
    search: Optional[str] = None,
    start_row: int = 0,
    max_rows: int = 25000,
    source: str = "raw",
) -> dict[str, Any]:
    paper_up = "A4" if (paper or "A3").upper() == "A4" else "A3"
    src = _sanitize_source(source)
    tbl = _sanitize_table(table)
    if src == "clean":
        q, tqs = _resolve_quarter_scope(quarter)
        meta = _clean_meta_for_scope(q, tqs, tbl)
    else:
        q, _tqs, _entries, meta = _collect_table_scope_metas(quarter, tbl)
    cap = min(max(1, max_rows), FULL_JOB_MAX_ROWS)
    total_target = min(int(meta["row_count"]) - max(0, start_row), cap)

    src_label = "Clean" if src == "clean" else "Raw"
    job_id = str(uuid.uuid4())
    with _JOBS_LOCK:
        _RAW_EXPORT_JOBS[job_id] = {
            "job_id": job_id,
            "status": "running",
            "quarter": q,
            "table": tbl,
            "source": src,
            "paper": paper_up,
            "total_rows": max(0, total_target),
            "processed_rows": 0,
            "progress_pct": 0.0,
            "message": f"Starting {src_label} {tbl} {paper_up} PDF export ({q})...",
            "file_path": None,
            "download_name": None,
            "error": None,
        }

    t = threading.Thread(
        target=_execute_raw_pdf_job,
        args=(job_id, meta, paper_up, search, max(0, start_row), cap, src),
        daemon=True,
    )
    t.start()
    return _RAW_EXPORT_JOBS[job_id].copy()


def _execute_raw_pdf_job(
    job_id: str,
    meta: dict[str, Any],
    paper_up: str,
    search: Optional[str],
    start_row: int,
    max_rows: int,
    src: str = "raw",
) -> None:
    try:
        q = meta["quarter"]
        tbl = meta["table"]
        total_est = max(1, min(meta["row_count"] - start_row, max_rows))
        as_zip = total_est > SINGLE_PDF_MAX_ROWS
        prefix = "Clean" if src == "clean" else "Raw"
        row_iter = (
            _iter_clean_rows_range(q, tbl, start_row, max_rows, search=search, batch_size=PDF_CHUNK_ROWS)
            if src == "clean"
            else _iter_raw_rows_range(q, tbl, start_row, max_rows, search=search, batch_size=PDF_CHUNK_ROWS)
        )

        out_base = f"FAERS_{prefix}_{q}_{tbl}_{paper_up}_{start_row + 1}_to_{start_row + total_est}"
        out_name = f"{out_base}_Parts.zip" if as_zip else f"{out_base}.pdf"
        out_path = str(RAW_EXPORT_DIR / f"{job_id[:8]}_{out_name}")

        if not as_zip:
            merged = fitz.open()
            processed = 0
            chunk_idx = 0
            for batch in row_iter:
                pdf_b = render_raw_pdf_chunk_bytes(
                    meta=meta,
                    rows=batch,
                    paper=paper_up,
                    include_cover=(chunk_idx == 0),
                    row_offset=start_row,
                    total_matching=total_est,
                    search=search,
                )
                part_doc = fitz.open(stream=pdf_b, filetype="pdf")
                merged.insert_pdf(part_doc)
                part_doc.close()
                processed += len(batch)
                chunk_idx += 1
                with _JOBS_LOCK:
                    _RAW_EXPORT_JOBS[job_id]["processed_rows"] = processed
                    _RAW_EXPORT_JOBS[job_id]["progress_pct"] = min(99.0, round(processed * 100.0 / total_est, 1))
                    _RAW_EXPORT_JOBS[job_id]["message"] = f"Rendered {processed:,} {prefix.lower()} {tbl} rows into {paper_up} PDF..."

            if processed == 0:
                pdf_b = render_raw_pdf_chunk_bytes(
                    meta=meta,
                    rows=[],
                    paper=paper_up,
                    include_cover=True,
                    row_offset=start_row,
                    total_matching=0,
                    search=search,
                )
                part_doc = fitz.open(stream=pdf_b, filetype="pdf")
                merged.insert_pdf(part_doc)
                part_doc.close()

            merged.save(out_path, deflate=True)
            merged.close()
        else:
            vol_doc = fitz.open()
            vol_num = 1
            vol_rows = 0
            processed = 0
            chunk_idx = 0
            with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for batch in row_iter:
                    pdf_b = render_raw_pdf_chunk_bytes(
                        meta=meta,
                        rows=batch,
                        paper=paper_up,
                        include_cover=(chunk_idx == 0),
                        row_offset=start_row,
                        total_matching=total_est,
                        search=search,
                    )
                    part_doc = fitz.open(stream=pdf_b, filetype="pdf")
                    vol_doc.insert_pdf(part_doc)
                    part_doc.close()
                    processed += len(batch)
                    vol_rows += len(batch)
                    chunk_idx += 1
                    if vol_rows >= ZIP_VOLUME_ROWS:
                        zf.writestr(f"{out_base}_Vol{vol_num}.pdf", vol_doc.tobytes(deflate=True))
                        vol_doc.close()
                        vol_doc = fitz.open()
                        vol_num += 1
                        vol_rows = 0
                    with _JOBS_LOCK:
                        _RAW_EXPORT_JOBS[job_id]["processed_rows"] = processed
                        _RAW_EXPORT_JOBS[job_id]["progress_pct"] = min(99.0, round(processed * 100.0 / total_est, 1))
                        _RAW_EXPORT_JOBS[job_id]["message"] = f"Bundled {processed:,} {prefix.lower()} {tbl} rows (Vol {vol_num})..."

                if processed == 0:
                    pdf_b = render_raw_pdf_chunk_bytes(
                        meta=meta,
                        rows=[],
                        paper=paper_up,
                        include_cover=True,
                        row_offset=start_row,
                        total_matching=0,
                        search=search,
                    )
                    part_doc = fitz.open(stream=pdf_b, filetype="pdf")
                    vol_doc.insert_pdf(part_doc)
                    part_doc.close()

                if vol_doc.page_count > 0:
                    zf.writestr(f"{out_base}_Vol{vol_num}.pdf", vol_doc.tobytes(deflate=True))
                vol_doc.close()

        with _JOBS_LOCK:
            _RAW_EXPORT_JOBS[job_id]["status"] = "completed"
            _RAW_EXPORT_JOBS[job_id]["processed_rows"] = processed
            _RAW_EXPORT_JOBS[job_id]["progress_pct"] = 100.0
            _RAW_EXPORT_JOBS[job_id]["file_path"] = out_path
            _RAW_EXPORT_JOBS[job_id]["download_name"] = out_name
            _RAW_EXPORT_JOBS[job_id]["message"] = f"Completed: {processed:,} {prefix.lower()} {tbl} rows ({paper_up})"
    except Exception as exc:
        logger.exception(f"[RAW-EXPORT] Job {job_id} failed")
        with _JOBS_LOCK:
            _RAW_EXPORT_JOBS[job_id]["status"] = "failed"
            _RAW_EXPORT_JOBS[job_id]["error"] = str(exc)


def get_raw_export_job_status(job_id: str) -> Optional[dict[str, Any]]:
    with _JOBS_LOCK:
        job = _RAW_EXPORT_JOBS.get(job_id)
        return dict(job) if job else None


def get_raw_export_job_file(job_id: str) -> Optional[tuple[str, str]]:
    with _JOBS_LOCK:
        job = _RAW_EXPORT_JOBS.get(job_id)
        if not job or job.get("status") != "completed":
            return None
        fp = job.get("file_path")
        dn = job.get("download_name")
        if fp and os.path.exists(fp):
            return fp, dn or os.path.basename(fp)
    return None
