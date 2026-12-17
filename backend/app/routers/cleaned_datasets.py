"""
Cleaned Datasets Explorer & Zero-Loss Export Router.
Provides paginated access to cleaned 7-table PostgreSQL patient records and
full A3 Landscape / A4 Landscape PDF, UTF-8 CSV, and Excel (.xlsx) exports.
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cleaned_dataset_exporter import (
    _sanitize_quarter,
    build_quick_pdf_bytes,
    fetch_paginated_cleaned_records,
    get_export_job_file,
    get_export_job_status,
    get_quarter_dataset_summary,
    start_full_export_job,
    stream_csv_export,
)
from app.database import get_sync_db

router = APIRouter()


class FullExportJobRequest(BaseModel):
    quarter: str = "2021Q1"
    scope: str = "resolved"
    paper: str = "A3"
    fmt: str = "pdf"
    search: Optional[str] = None
    sort_by: str = "primaryid"
    sort_dir: str = "asc"


@router.get("/quarters")
def list_cleaned_quarters(db: Session = Depends(get_sync_db)):
    """Dynamically list all loaded quarters and years from PostgreSQL."""
    rows = db.execute(
        text("""
            SELECT quarter, quarter_label, year, pediatric_rows, superseded_rows,
                   drug_rows, reaction_rows, signal_count
            FROM loaded_quarters
            ORDER BY quarter ASC
        """)
    ).mappings().all()

    years_map: dict[int, dict] = {}
    quarters = []
    for r in rows:
        yr = int(r["year"])
        quarters.append({
            "value": r["quarter"],
            "label": r["quarter_label"] or r["quarter"],
            "year": yr,
            "pediatric_rows": int(r["pediatric_rows"] or 0),
            "superseded_rows": int(r["superseded_rows"] or 0),
            "drug_rows": int(r["drug_rows"] or 0),
            "reaction_rows": int(r["reaction_rows"] or 0),
            "signal_count": int(r["signal_count"] or 0),
        })
        if yr not in years_map:
            years_map[yr] = {"year": yr, "quarter_count": 0, "patients": 0}
        years_map[yr]["quarter_count"] += 1
        years_map[yr]["patients"] += int(r["pediatric_rows"] or 0)

    years = [years_map[y] for y in sorted(years_map.keys())]
    return {"years": years, "quarters": quarters}


@router.get("/summary")
def cleaned_quarter_summary(
    quarter: str = Query("2021Q1", description="Quarter (e.g. 2021Q1), Year (2021_ALL), or ALL"),
    db: Session = Depends(get_sync_db),
):
    """Live PostgreSQL audit summary counts for the selected quarter or year."""
    try:
        return get_quarter_dataset_summary(db, quarter)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/records")
def list_cleaned_records(
    quarter: str = Query("2021Q1"),
    scope: str = Query("resolved", description="resolved | all_active | NEONATE | INFANT | CHILD | ADOLESCENT | UNK"),
    search: Optional[str] = Query(None),
    sort_by: str = Query("primaryid"),
    sort_dir: str = Query("asc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=250),
    db: Session = Depends(get_sync_db),
):
    """Fast paginated view of all 27 cleaned PostgreSQL columns across all 7 tables."""
    try:
        return fetch_paginated_cleaned_records(
            db=db,
            quarter=quarter,
            scope=scope,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-pdf-view")
def export_current_view_pdf(
    quarter: str = Query("2021Q1"),
    scope: str = Query("resolved"),
    paper: str = Query("A3", description="A3 or A4"),
    search: Optional[str] = Query(None),
    sort_by: str = Query("primaryid"),
    sort_dir: str = Query("asc"),
    limit: int = Query(500, ge=1, le=2500),
    offset: int = Query(0, ge=0),
):
    """Instant Landscape A3 or A4 PDF for the current page / filtered slice (up to 2,500 rows)."""
    try:
        q = _sanitize_quarter(quarter)
        pdf_bytes, count, _pages = build_quick_pdf_bytes(
            quarter=q,
            scope=scope,
            paper=paper,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
        fname = f"FAERS_Cleaned_{q}_{scope}_{paper.upper()}_View_{count}_rows.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-csv")
def export_full_csv(
    quarter: str = Query("2021Q1"),
    scope: str = Query("resolved"),
    search: Optional[str] = Query(None),
    sort_by: str = Query("primaryid"),
    sort_dir: str = Query("asc"),
):
    """Stream 100% uncut UTF-8 BOM CSV across all matching records (zero truncation)."""
    try:
        q = _sanitize_quarter(quarter)
        fname = f"FAERS_Cleaned_{q}_{scope}_FULL.csv"
        return StreamingResponse(
            stream_csv_export(q, scope, search, sort_by, sort_dir),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/export-jobs")
def create_full_export_job(payload: FullExportJobRequest):
    """Start a background zero-loss full-quarter export job (A3 PDF, A4 PDF, XLSX, or CSV)."""
    try:
        return start_full_export_job(
            quarter=payload.quarter,
            scope=payload.scope,
            paper=payload.paper,
            fmt=payload.fmt,
            search=payload.search,
            sort_by=payload.sort_by,
            sort_dir=payload.sort_dir,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-jobs/{job_id}")
def poll_full_export_job(job_id: str):
    """Poll progress and status of a background full-dataset export job."""
    status = get_export_job_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail="Export job not found")
    return status


@router.get("/export-jobs/{job_id}/download")
def download_full_export_job(job_id: str):
    """Download completed full-dataset PDF, PDF ZIP, XLSX, or CSV artifact."""
    result = get_export_job_file(job_id)
    if not result:
        raise HTTPException(status_code=404, detail="Completed export file not available")
    filepath, download_name = result
    ext = os.path.splitext(filepath)[1].lower()
    media_map = {
        ".pdf": "application/pdf",
        ".zip": "application/zip",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".csv": "text/csv; charset=utf-8",
    }
    return FileResponse(
        path=filepath,
        filename=download_name,
        media_type=media_map.get(ext, "application/octet-stream"),
    )
