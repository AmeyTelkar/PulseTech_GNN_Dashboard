"""
PulseTech Agentic RAG Chatbot Router (/api/chatbot/*).
Protected via Depends(require_auth) — exposes status, grounded chat, live PDF, and multimodal image+PDF Q&A.
"""
from __future__ import annotations

import asyncio
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_sync_db
from app.rag.agent import get_copilot_agent
from app.rag.db_tools import get_system_inventory, lookup_patient_lineage
from app.rag.knowledge_base import extract_pdf_chunks, get_knowledge_base
from app.rag.llm_providers import get_provider_status
from app.rag.vision_ocr import prepare_multimodal_images

router = APIRouter()

MAX_PDF_BYTES = 18 * 1024 * 1024
MAX_IMG_BYTES = 12 * 1024 * 1024
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


class ChatMessageItem(BaseModel):
    role: str
    content: str


class ChatAskRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    current_route: str = "/upload"
    selected_year: str = "ALL"
    selected_quarter: str = "ALL"
    pdf_context_id: Optional[str] = None
    history: list[ChatMessageItem] = Field(default_factory=list)


@router.get("/status")
def chatbot_status(db: Session = Depends(get_sync_db)):
    """Return RAG index size, loaded quarters catalog, and Groq/Gemini free-tier readiness (no secrets)."""
    kb = get_knowledge_base()
    inv = get_system_inventory(db)
    prov = get_provider_status()
    return {
        "status": "ready",
        "kb_chunks": len(kb.chunks),
        "providers": prov,
        "inventory": {
            "quarters_loaded_count": inv["quarters_loaded_count"],
            "quarter_range": inv["quarter_range"],
            "total_active_patients": inv["total_active_patients"],
            "pooled_flagged_signals": inv["pooled_flagged_signals"],
            "quarters": [q["quarter"] for q in inv["quarters"]],
        },
    }


@router.post("/ask")
async def chatbot_ask(
    payload: ChatAskRequest,
    db: Session = Depends(get_sync_db),
):
    """Execute Hybrid RAG (PostgreSQL tools + BM25 docs + live PDF + Groq/Gemini + UI actions)."""
    agent = get_copilot_agent()
    hist = [{"role": h.role, "content": h.content} for h in payload.history[-6:]]
    return await agent.answer(
        db=db,
        message=payload.message.strip(),
        current_route=payload.current_route,
        selected_year=payload.selected_year,
        selected_quarter=payload.selected_quarter,
        pdf_context_id=payload.pdf_context_id,
        history=hist,
    )


@router.post("/inspect-pdf")
async def chatbot_inspect_pdf(
    file: UploadFile = File(...),
    question: str = Form("Summarize this PDF report and explain any key patient records or metrics."),
    current_route: str = Form("/cleaned-datasets"),
    selected_year: str = Form("ALL"),
    selected_quarter: str = Form("ALL"),
    db: Session = Depends(get_sync_db),
):
    """Parse an uploaded/live PulseTech PDF via PyMuPDF, bind it to chat session, and answer immediately."""
    fname = file.filename or "report.pdf"
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files are supported for live PDF inspection.")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(status_code=400, detail="PDF exceeds 18 MB interactive limit. Try a single-quarter view or ask directly by primaryid/caseid.")

    parsed = extract_pdf_chunks(raw, fname)
    kb = get_knowledge_base()
    kb.register_session_pdf(parsed)

    # Optionally resolve the first sample patient ID present inside the PDF from PostgreSQL
    first_patient = None
    for cid_cand in (parsed.get("detected_ids") or [])[:25]:
        first_patient = lookup_patient_lineage(db, int(cid_cand))
        if first_patient:
            break

    agent = get_copilot_agent()
    reply = await agent.answer(
        db=db,
        message=f"Regarding attached PDF '{fname}': {question}",
        current_route=current_route,
        selected_year=selected_year,
        selected_quarter=selected_quarter,
        pdf_context_id=parsed["doc_id"],
        history=[],
    )
    if first_patient and not reply.get("patient_audit"):
        reply["patient_audit"] = first_patient

    reply["pdf_meta"] = {
        "doc_id": parsed["doc_id"],
        "filename": fname,
        "total_pages": parsed["total_pages"],
        "indexed_pages": parsed["indexed_pages"],
        "detected_quarters": parsed["detected_quarters"],
        "detected_cohorts": parsed["detected_cohorts"],
        "sample_ids": parsed["detected_ids"][:8],
    }
    return reply


@router.post("/ask-multimodal")
async def chatbot_ask_multimodal(
    message: str = Form(""),
    files: List[UploadFile] = File(default=[]),
    current_route: str = Form("/upload"),
    selected_year: str = Form("ALL"),
    selected_quarter: str = Form("ALL"),
    pdf_context_id: Optional[str] = Form(None),
    history_json: str = Form("[]"),
    db: Session = Depends(get_sync_db),
):
    """Unified ChatGPT-style multimodal endpoint supporting custom message + PDF + multiple images."""
    kb = get_knowledge_base()
    active_pdf_id = pdf_context_id
    pdf_meta_out = None
    image_uploads: list[tuple[str, bytes]] = []
    candidate_ids: list[int] = []

    if len(files) > 8:
        raise HTTPException(status_code=400, detail="Attach at most 8 files (PDF + images) per message.")

    for f in files:
        fname = f.filename or "attachment"
        ext = ("." + fname.rsplit(".", 1)[-1].lower()) if "." in fname else ""
        ctype = (f.content_type or "").lower()
        raw = await f.read()
        if not raw:
            continue

        if ext == ".pdf" or "pdf" in ctype:
            if len(raw) > MAX_PDF_BYTES:
                raise HTTPException(status_code=400, detail=f"PDF '{fname}' exceeds 18 MB interactive limit.")
            parsed = extract_pdf_chunks(raw, fname)
            kb.register_session_pdf(parsed)
            active_pdf_id = parsed["doc_id"]
            candidate_ids.extend(int(cid) for cid in (parsed.get("detected_ids") or [])[:15])
            pdf_meta_out = {
                "doc_id": parsed["doc_id"],
                "filename": fname,
                "total_pages": parsed["total_pages"],
                "indexed_pages": parsed["indexed_pages"],
                "detected_quarters": parsed["detected_quarters"],
                "detected_cohorts": parsed["detected_cohorts"],
                "sample_ids": parsed["detected_ids"][:8],
            }
        elif ext in IMAGE_EXTS or ctype.startswith("image/"):
            if len(raw) > MAX_IMG_BYTES:
                raise HTTPException(status_code=400, detail=f"Image '{fname}' exceeds 12 MB limit.")
            image_uploads.append((fname, raw))
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported file '{fname}'. Attach PDF or PNG/JPG/WEBP images.")

    try:
        prepared_images = await asyncio.to_thread(prepare_multimodal_images, image_uploads) if image_uploads else []
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    for im in prepared_images:
        candidate_ids.extend(im.get("detected_ids") or [])

    try:
        raw_hist = json.loads(history_json or "[]")
        hist = [{"role": str(h.get("role", "")), "content": str(h.get("content", ""))} for h in raw_hist[-6:] if isinstance(h, dict)]
    except Exception:
        hist = []

    clean_msg = (message or "").strip()
    if not clean_msg:
        if pdf_meta_out and prepared_images:
            clean_msg = f"Analyze the attached PDF ({pdf_meta_out['filename']}) and {len(prepared_images)} attached image(s), summarize key metrics, IDs, or differences, and answer in PulseTech context."
        elif pdf_meta_out:
            clean_msg = f"Regarding attached PDF '{pdf_meta_out['filename']}': Summarize its metrics/columns and inspect sample patient records."
        elif prepared_images:
            clean_msg = f"Analyze the {len(prepared_images)} attached image(s), read any visible PulseTech tables, charts, or patient IDs, and explain clearly."
        else:
            raise HTTPException(status_code=400, detail="Please enter a message or attach a PDF / image.")

    agent = get_copilot_agent()
    reply = await agent.answer(
        db=db,
        message=clean_msg,
        current_route=current_route,
        selected_year=selected_year,
        selected_quarter=selected_quarter,
        pdf_context_id=active_pdf_id,
        history=hist,
        images=prepared_images or None,
    )

    if not reply.get("patient_audit") and candidate_ids:
        for cid_cand in candidate_ids[:10]:
            pa = lookup_patient_lineage(db, cid_cand)
            if pa:
                reply["patient_audit"] = pa
                break

    if pdf_meta_out:
        reply["pdf_meta"] = pdf_meta_out
    if prepared_images:
        reply["image_meta"] = [
            {
                "filename": im["filename"],
                "width": im["width"],
                "height": im["height"],
                "ocr_chars": len(im.get("ocr_text") or ""),
            }
            for im in prepared_images
        ]
    return reply
