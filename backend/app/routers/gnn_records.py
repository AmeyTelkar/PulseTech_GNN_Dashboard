"""
GNN Cleaned Records Router — Explore & Export GNN Graph Edges, Emerging Drugs,
and Live HANConv Predictions per Quarter (2021Q1–2025Q4+ & Pooled).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.gnn_records_exporter import (
    _sanitize_quarter_input,
    build_gnn_csv_bytes,
    build_gnn_pdf_bytes,
    build_gnn_xlsx_bytes,
    fetch_paginated_gnn_edges,
    fetch_paginated_gnn_emerging,
    get_gnn_records_summary,
    get_in_session_hanconv_predictions,
)
from app.database import get_sync_db

router = APIRouter()


@router.get("/quarters")
def list_gnn_quarters(db: Session = Depends(get_sync_db)):
    """Dynamically list loaded quarters & years with GNN signal counts from PostgreSQL."""
    rows = db.execute(
        text("""
            SELECT quarter, quarter_label, year, pediatric_rows, signal_count, gnn_trained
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
            "signal_count": int(r["signal_count"] or 0),
            "gnn_trained": bool(r["gnn_trained"]),
        })
        if yr not in years_map:
            years_map[yr] = {"year": yr, "quarter_count": 0, "signals": 0}
        years_map[yr]["quarter_count"] += 1
        years_map[yr]["signals"] += int(r["signal_count"] or 0)

    years = [years_map[y] for y in sorted(years_map.keys())]
    return {"years": years, "quarters": quarters}


@router.get("/summary")
def gnn_records_summary(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    db: Session = Depends(get_sync_db),
):
    try:
        return get_gnn_records_summary(db, quarter=quarter, age_group=age_group)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/edges")
def list_gnn_graph_edges(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    graph_mode: str = Query("visual500", description="visual500 | all"),
    signal_only: bool = Query(False),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=250),
    db: Session = Depends(get_sync_db),
):
    try:
        return fetch_paginated_gnn_edges(
            db=db,
            quarter=quarter,
            age_group=age_group,
            graph_mode=graph_mode,
            signal_only=signal_only,
            search=search,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/emerging-drugs")
def list_gnn_emerging_drugs(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=10, le=250),
    db: Session = Depends(get_sync_db),
):
    try:
        return fetch_paginated_gnn_emerging(
            db=db,
            quarter=quarter,
            age_group=age_group,
            search=search,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/predictions")
def list_gnn_han_predictions(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    top_k: int = Query(50, ge=5, le=200),
):
    try:
        return get_in_session_hanconv_predictions(quarter=quarter, age_group=age_group, top_k=top_k)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-pdf")
def export_gnn_cleaned_pdf(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    paper: str = Query("A3", description="A3 or A4"),
    graph_mode: str = Query("visual500", description="visual500 | all"),
    signal_only: bool = Query(False),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_sync_db),
):
    try:
        q_clean = _sanitize_quarter_input(quarter)
        pdf_bytes = build_gnn_pdf_bytes(
            db=db,
            quarter=q_clean,
            age_group=age_group,
            paper=paper,
            graph_mode=graph_mode,
            signal_only=signal_only,
            search=search,
        )
        fname = f"FAERS_GNN_Cleaned_Records_{q_clean}_{age_group}_{paper.upper()}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-xlsx")
def export_gnn_cleaned_xlsx(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    graph_mode: str = Query("visual500"),
    signal_only: bool = Query(False),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_sync_db),
):
    try:
        q_clean = _sanitize_quarter_input(quarter)
        xlsx_bytes = build_gnn_xlsx_bytes(
            db=db,
            quarter=q_clean,
            age_group=age_group,
            graph_mode=graph_mode,
            signal_only=signal_only,
            search=search,
        )
        fname = f"FAERS_GNN_Cleaned_Records_{q_clean}_{age_group}.xlsx"
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-csv")
def export_gnn_cleaned_csv(
    quarter: str = Query("2021Q1"),
    age_group: str = Query("ALL"),
    graph_mode: str = Query("visual500"),
    signal_only: bool = Query(False),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_sync_db),
):
    try:
        q_clean = _sanitize_quarter_input(quarter)
        csv_bytes = build_gnn_csv_bytes(
            db=db,
            quarter=q_clean,
            age_group=age_group,
            graph_mode=graph_mode,
            signal_only=signal_only,
            search=search,
        )
        fname = f"FAERS_GNN_Cleaned_Records_{q_clean}_{age_group}.csv"
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
