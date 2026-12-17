"""
Raw Uncleaned FAERS Files Explorer & Structured A3 PDF Router (/api/raw-files/*).
Provides dynamic discovery across 2021Q1-2025Q4 and any uploaded 2026+ quarters,
O(1)-seek paginated raw $-delimited record access, raw-vs-cleaned PostgreSQL comparison,
live inline A3 PDF preview, and zero-loss A3 Landscape PDF exports across all 7 tables.
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.core.raw_files_exporter import (
    _resolve_quarter_scope,
    _sanitize_source,
    _sanitize_table,
    build_raw_quick_pdf_bytes,
    compare_raw_vs_cleaned_record,
    fetch_paginated_clean_records,
    fetch_paginated_raw_records,
    get_raw_export_job_file,
    get_raw_export_job_status,
    get_raw_quarter_summary,
    invalidate_raw_catalog_cache,
    list_raw_catalog,
    start_raw_export_job,
)

router = APIRouter()


class RawExportJobRequest(BaseModel):
    quarter: str = "2021Q1"
    table: str = "DEMO"
    paper: str = "A3"
    search: Optional[str] = None
    start_row: int = 0
    max_rows: int = 25000
    source: str = "raw"


@router.get("/quarters")
def raw_files_quarters():
    """Dynamically list all available uncleaned raw FAERS quarters & years (2021-2025 & uploaded 2026+)."""
    return list_raw_catalog()


@router.post("/refresh")
def raw_files_refresh():
    """Rescan data directory for newly uploaded 2026+ raw FAERS files."""
    invalidate_raw_catalog_cache()
    return list_raw_catalog()


@router.get("/summary")
def raw_files_summary(quarter: str = Query("2021Q1")):
    """Return uncleaned row counts, original column counts, and PostgreSQL comparison stats for all 7 raw files."""
    try:
        return get_raw_quarter_summary(quarter)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/records")
def raw_files_records(
    quarter: str = Query("2021Q1"),
    table: str = Query("DEMO"),
    source: str = Query("raw"),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=250),
):
    """Fast paginated view of either original raw $-delimited rows or individual cleaned PostgreSQL tables."""
    try:
        src = _sanitize_source(source)
        if src == "clean":
            return fetch_paginated_clean_records(
                quarter=quarter,
                table=table,
                search=search,
                page=page,
                page_size=page_size,
            )
        return fetch_paginated_raw_records(
            quarter=quarter,
            table=table,
            search=search,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/compare")
def raw_files_compare(
    quarter: str = Query("2021Q1"),
    primaryid: str = Query(...),
):
    """Check whether a raw patient primaryid is active, superseded, or filtered out in PostgreSQL Cleaned Datasets."""
    try:
        return compare_raw_vs_cleaned_record(quarter=quarter, primaryid=primaryid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-pdf-view")
def export_raw_pdf_view(
    quarter: str = Query("2021Q1"),
    table: str = Query("DEMO"),
    source: str = Query("raw"),
    paper: str = Query("A3"),
    search: Optional[str] = Query(None),
    limit: int = Query(250, ge=1, le=1500),
    offset: int = Query(0, ge=0),
    inline: bool = Query(False),
):
    """Render an instant structured A3/A4 Landscape PDF (raw OR individual cleaned PG table) preserving all columns."""
    try:
        q, _ = _resolve_quarter_scope(quarter)
        tbl = _sanitize_table(table)
        src = _sanitize_source(source)
        paper_up = "A4" if paper.upper() == "A4" else "A3"
        pdf_bytes, count, _meta = build_raw_quick_pdf_bytes(
            quarter=q,
            table=tbl,
            paper=paper_up,
            search=search,
            limit=limit,
            offset=offset,
            source=src,
        )
        prefix = "Clean" if src == "clean" else "Raw"
        fname = f"FAERS_{prefix}_{q}_{tbl}_{paper_up}_Rows_{offset + 1}_to_{offset + count}.pdf"
        disp = "inline" if inline else "attachment"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disp}; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/export-jobs")
def create_raw_export_job(payload: RawExportJobRequest):
    """Start a background A3 Landscape PDF export across larger slices for raw OR individual cleaned tables."""
    try:
        return start_raw_export_job(
            quarter=payload.quarter,
            table=payload.table,
            paper=payload.paper,
            search=payload.search,
            start_row=payload.start_row,
            max_rows=payload.max_rows,
            source=payload.source,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-jobs/{job_id}")
def poll_raw_export_job(job_id: str):
    status = get_raw_export_job_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail="Raw export job not found")
    return status


@router.get("/export-jobs/{job_id}/download")
def download_raw_export_job(job_id: str):
    result = get_raw_export_job_file(job_id)
    if not result:
        raise HTTPException(status_code=404, detail="Completed raw export file not available")
    fp, dl_name = result
    ext = os.path.splitext(fp)[1].lower()
    mtype = "application/zip" if ext == ".zip" else "application/pdf"
    return FileResponse(path=fp, filename=dl_name, media_type=mtype)
