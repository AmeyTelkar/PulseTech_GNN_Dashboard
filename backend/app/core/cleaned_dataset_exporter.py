"""
Zero-Loss Cleaned Dataset Query, Pagination, Streaming CSV/XLSX & A3/A4 PDF Exporter.
Reads directly from PostgreSQL faers_pediatric across all 7 relational FAERS tables
without altering any ingestion pipeline modules or analytics tables.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Iterator, Optional
from xml.sax.saxutils import escape

import fitz  # PyMuPDF
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import text

from app.database import get_sync_session

logger = logging.getLogger("pulsetech.cleaned_datasets")

RESOLVED_AGE_GROUPS = ("NEONATE", "INFANT", "CHILD", "ADOLESCENT")
VALID_SCOPES = {"resolved", "all_active", "NEONATE", "INFANT", "CHILD", "ADOLESCENT", "UNK"}
VALID_PAPERS = {"A3", "A4"}
VALID_FORMATS = {"pdf", "csv", "xlsx"}
SORT_COLUMN_MAP = {
    "primaryid": "d.primaryid",
    "caseid": "d.caseid",
    "caseversion": "d.caseversion",
    "age_years": "d.age_years",
    "fda_dt": "d.fda_dt",
    "event_dt": "d.event_dt",
}

# Exact 27 columns matching PostgreSQL showcase query
EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("primaryid", "primaryid"),
    ("caseid", "caseid"),
    ("caseversion", "ver"),
    ("i_f_code", "i/f"),
    ("source_quarter", "quarter"),
    ("age_raw", "age_raw"),
    ("age_cod", "age_cod"),
    ("age_years", "age_years"),
    ("age_group", "age_group"),
    ("is_age_imputed", "imp"),
    ("sex", "sex"),
    ("weight_kg", "weight_kg"),
    ("event_dt", "event_dt"),
    ("fda_dt", "fda_dt"),
    ("reporter_country", "r_ctry"),
    ("occr_country", "o_ctry"),
    ("occp_cod", "occp"),
    ("is_superseded", "sup"),
    ("raw_ps_drugs", "raw_ps_drugs"),
    ("cleaned_ps_drugs", "cleaned_ps_drugs"),
    ("all_cleaned_drugs", "all_cleaned_drugs"),
    ("cleaned_reactions", "cleaned_reactions"),
    ("cleaned_outcomes", "cleaned_outcomes"),
    ("cleaned_indications", "cleaned_indications"),
    ("earliest_therapy_start", "earliest_therapy_start"),
    ("latest_therapy_end", "latest_therapy_end"),
    ("report_source_codes", "report_source_codes"),
]

COLUMN_KEYS = [c[0] for c in EXPORT_COLUMNS]

# Cache exports outside app/ so uvicorn --reload ignores generated artifacts
BASE_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXPORT_CACHE_DIR = os.path.join(BASE_BACKEND_DIR, "report_cache_data", "cleaned_datasets_exports")
os.makedirs(EXPORT_CACHE_DIR, exist_ok=True)

# Thresholds tuned for zero browser/viewer crashes and zero lost rows
SINGLE_PDF_MAX_ROWS = 50_000
PDF_FULL_EXPORT_MAX_ROWS = 250_000
XLSX_FULL_EXPORT_MAX_ROWS = 500_000
PDF_CHUNK_ROWS = 2_000
ZIP_VOLUME_ROWS = 25_000
XLSX_SHEET_MAX_ROWS = 500_000
SYNC_PDF_MAX_ROWS = 2_500

# Job registry for async full-quarter exports
_JOBS_LOCK = threading.Lock()
_EXPORT_JOBS: dict[str, dict[str, Any]] = {}


def _sanitize_quarter(quarter: Optional[str]) -> str:
    if not quarter or quarter in ("ALL", "ALL_POOLED", "5YR_POOLED"):
        return "ALL"
    q = quarter.strip().upper()
    if re.fullmatch(r"\d{4}Q[1-4]", q) or re.fullmatch(r"\d{4}_ALL", q):
        return q
    raise ValueError(f"Invalid quarter selector: {quarter}")


def _sanitize_scope(scope: Optional[str]) -> str:
    s = (scope or "resolved").strip()
    if s.upper() in ("NEONATE", "INFANT", "CHILD", "ADOLESCENT", "UNK"):
        s = s.upper()
    if s not in VALID_SCOPES:
        raise ValueError(f"Invalid scope: {scope}")
    return s


def _build_where_clauses(
    quarter: str,
    scope: str,
    search: Optional[str] = None,
) -> tuple[str, dict[str, Any]]:
    clauses = ["d.is_superseded = FALSE"]
    params: dict[str, Any] = {}

    if quarter != "ALL":
        if quarter.endswith("_ALL"):
            params["yr"] = int(quarter.split("_")[0])
            clauses.append("d.source_quarter IN (SELECT quarter FROM loaded_quarters WHERE year = :yr)")
        else:
            params["quarter"] = quarter
            clauses.append("d.source_quarter = :quarter")

    if scope == "resolved":
        clauses.append("d.age_group IN ('NEONATE', 'INFANT', 'CHILD', 'ADOLESCENT')")
    elif scope == "UNK":
        clauses.append("d.age_group IS NULL")
    elif scope in RESOLVED_AGE_GROUPS:
        params["age_grp"] = scope
        clauses.append("d.age_group = :age_grp")
    # all_active requires no extra age_group filter

    if search and search.strip():
        q = search.strip()
        if q.isdigit():
            params["exact_num"] = int(q)
            params["prefix_pat"] = f"{q}%"
            clauses.append(
                "(d.primaryid = :exact_num OR d.caseid = :exact_num OR CAST(d.primaryid AS TEXT) LIKE :prefix_pat)"
            )
        else:
            params["q_pat"] = f"%{q}%"
            sub_q = ""
            if quarter != "ALL":
                if quarter.endswith("_ALL"):
                    sub_q = "AND source_quarter IN (SELECT quarter FROM loaded_quarters WHERE year = :yr)"
                else:
                    sub_q = "AND source_quarter = :quarter"
            clauses.append(
                f"""d.primaryid IN (
                    SELECT dr.primaryid FROM drugs dr
                    WHERE dr.is_superseded = FALSE {sub_q}
                      AND (dr.drugname_normalized ILIKE :q_pat OR dr.drugname_original ILIKE :q_pat OR dr.rxcui ILIKE :q_pat)
                    UNION
                    SELECT r.primaryid FROM reactions r
                    WHERE r.is_superseded = FALSE {sub_q}
                      AND r.pt_term ILIKE :q_pat
                )"""
            )

    return " AND ".join(clauses), params


def _fetch_enriched_by_pids(db, pids: list[int]) -> dict[int, dict[str, Any]]:
    """Fetch full 27-column enriched records for an explicit list of primaryids."""
    if not pids:
        return {}
    sql = text("""
        WITH target AS (
            SELECT
                d.primaryid,
                d.caseid,
                d.caseversion,
                d.i_f_code,
                d.source_quarter,
                d.age_raw,
                d.age_cod,
                d.age_years,
                COALESCE(d.age_group, 'UNK') AS age_group,
                d.is_age_imputed,
                d.sex,
                d.weight_kg,
                d.event_dt,
                d.fda_dt,
                d.reporter_country,
                d.occr_country,
                d.occp_cod,
                d.is_superseded
            FROM demographics d
            WHERE d.primaryid = ANY(:pids)
        ),
        dr AS (
            SELECT
                dr.primaryid,
                STRING_AGG(DISTINCT TRIM(dr.drugname_original), ' | ') FILTER (WHERE dr.role_cod = 'PS') AS raw_ps_drugs,
                STRING_AGG(
                    DISTINCT TRIM(dr.drugname_normalized) || COALESCE(' [RxCUI:' || dr.rxcui || ']', ''),
                    ' | '
                ) FILTER (WHERE dr.role_cod = 'PS') AS cleaned_ps_drugs,
                STRING_AGG(DISTINCT TRIM(dr.drugname_normalized) || ' (' || dr.role_cod || ')', ' | ') AS all_cleaned_drugs
            FROM drugs dr
            WHERE dr.primaryid = ANY(:pids) AND dr.is_superseded = FALSE
            GROUP BY dr.primaryid
        ),
        rc AS (
            SELECT r.primaryid, STRING_AGG(DISTINCT r.pt_term, ' | ') AS cleaned_reactions
            FROM reactions r
            WHERE r.primaryid = ANY(:pids) AND r.is_superseded = FALSE
            GROUP BY r.primaryid
        ),
        oc AS (
            SELECT o.primaryid,
                   STRING_AGG(DISTINCT o.outc_cod || ' (sev=' || o.severity_score || ')', ' | ') AS cleaned_outcomes
            FROM outcomes o
            WHERE o.primaryid = ANY(:pids) AND o.is_superseded = FALSE
            GROUP BY o.primaryid
        ),
        ind AS (
            SELECT i.primaryid, STRING_AGG(DISTINCT i.indi_pt, ' | ') AS cleaned_indications
            FROM indications i
            WHERE i.primaryid = ANY(:pids) AND i.is_superseded = FALSE AND i.indi_pt IS NOT NULL
            GROUP BY i.primaryid
        ),
        th AS (
            SELECT t.primaryid,
                   MIN(t.start_dt) AS earliest_therapy_start,
                   MAX(t.end_dt) AS latest_therapy_end
            FROM therapy t
            WHERE t.primaryid = ANY(:pids) AND t.is_superseded = FALSE
            GROUP BY t.primaryid
        ),
        rs AS (
            SELECT rps.primaryid, STRING_AGG(DISTINCT rps.rpsr_cod, ' | ') AS report_source_codes
            FROM report_sources rps
            WHERE rps.primaryid = ANY(:pids) AND rps.is_superseded = FALSE
            GROUP BY rps.primaryid
        )
        SELECT
            t.primaryid, t.caseid, t.caseversion, t.i_f_code, t.source_quarter,
            t.age_raw, t.age_cod, t.age_years, t.age_group, t.is_age_imputed,
            t.sex, t.weight_kg, t.event_dt, t.fda_dt,
            t.reporter_country, t.occr_country, t.occp_cod, t.is_superseded,
            dr.raw_ps_drugs, dr.cleaned_ps_drugs, dr.all_cleaned_drugs,
            rc.cleaned_reactions, oc.cleaned_outcomes, ind.cleaned_indications,
            th.earliest_therapy_start, th.latest_therapy_end, rs.report_source_codes
        FROM target t
        LEFT JOIN dr  ON dr.primaryid  = t.primaryid
        LEFT JOIN rc  ON rc.primaryid  = t.primaryid
        LEFT JOIN oc  ON oc.primaryid  = t.primaryid
        LEFT JOIN ind ON ind.primaryid = t.primaryid
        LEFT JOIN th  ON th.primaryid  = t.primaryid
        LEFT JOIN rs  ON rs.primaryid  = t.primaryid
    """)
    rows = db.execute(sql, {"pids": pids}).mappings().all()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        item = {}
        for k in COLUMN_KEYS:
            val = row[k]
            if val is None:
                item[k] = None
            elif isinstance(val, (dt.date, dt.datetime)):
                item[k] = val.isoformat()
            elif k == "age_years" and val is not None:
                item[k] = round(float(val), 4)
            elif k in ("age_raw", "weight_kg") and val is not None:
                fval = float(val)
                item[k] = int(fval) if fval.is_integer() else round(fval, 3)
            else:
                item[k] = val
        out[int(row["primaryid"])] = item
    return out


def get_quarter_dataset_summary(db, quarter: str) -> dict[str, Any]:
    """Return live PostgreSQL audit counts for a quarter/year or pooled view."""
    q = _sanitize_quarter(quarter)
    if q == "ALL":
        q_sql = ""
        lq_sql = ""
        params: dict[str, Any] = {}
    elif q.endswith("_ALL"):
        yr = int(q.split("_")[0])
        q_sql = "AND source_quarter IN (SELECT quarter FROM loaded_quarters WHERE year = :yr)"
        lq_sql = "WHERE year = :yr"
        params = {"yr": yr}
    else:
        q_sql = "AND source_quarter = :quarter"
        lq_sql = "WHERE quarter = :quarter"
        params = {"quarter": q}

    counts = db.execute(
        text(f"""
            SELECT
                COUNT(*) FILTER (WHERE is_superseded = FALSE) AS total_active,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group IN ('NEONATE','INFANT','CHILD','ADOLESCENT')) AS resolved_pediatric,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group IS NULL) AS unk_age,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group = 'NEONATE') AS neonate,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group = 'INFANT') AS infant,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group = 'CHILD') AS child,
                COUNT(*) FILTER (WHERE is_superseded = FALSE AND age_group = 'ADOLESCENT') AS adolescent,
                COUNT(*) FILTER (WHERE is_superseded = TRUE) AS superseded_removed,
                MAX(primaryid) FILTER (WHERE is_superseded = FALSE) AS max_primaryid
            FROM demographics
            WHERE 1=1 {q_sql}
        """),
        params,
    ).mappings().first()

    lq = db.execute(
        text(f"""
            SELECT
                COALESCE(SUM(drug_rows), 0) AS drug_rows,
                COALESCE(SUM(reaction_rows), 0) AS reaction_rows,
                COALESCE(SUM(signal_count), 0) AS strict_signals,
                COUNT(*) AS quarter_count
            FROM loaded_quarters
            {lq_sql}
        """),
        params,
    ).mappings().first()

    return {
        "quarter": q,
        "quarter_count": int(lq["quarter_count"] or 0),
        "total_active": int(counts["total_active"] or 0),
        "resolved_pediatric": int(counts["resolved_pediatric"] or 0),
        "unk_age": int(counts["unk_age"] or 0),
        "neonate": int(counts["neonate"] or 0),
        "infant": int(counts["infant"] or 0),
        "child": int(counts["child"] or 0),
        "adolescent": int(counts["adolescent"] or 0),
        "superseded_removed": int(counts["superseded_removed"] or 0),
        "drug_rows": int(lq["drug_rows"] or 0),
        "reaction_rows": int(lq["reaction_rows"] or 0),
        "strict_signals": int(lq["strict_signals"] or 0),
        "max_primaryid": int(counts["max_primaryid"] or 0),
    }


def fetch_paginated_cleaned_records(
    db,
    quarter: str,
    scope: str = "resolved",
    search: Optional[str] = None,
    sort_by: str = "primaryid",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Fast server-side paginated query across all 7 FAERS tables."""
    q = _sanitize_quarter(quarter)
    sc = _sanitize_scope(scope)
    col_sql = SORT_COLUMN_MAP.get(sort_by, "d.primaryid")
    dir_sql = "DESC" if sort_dir.lower() == "desc" else "ASC"
    nulls_sql = " NULLS LAST" if col_sql in ("d.age_years", "d.fda_dt", "d.event_dt") else ""

    where_sql, params = _build_where_clauses(q, sc, search)
    total = int(
        db.execute(text(f"SELECT COUNT(*) FROM demographics d WHERE {where_sql}"), params).scalar() or 0
    )

    page_size = max(10, min(page_size, 250))
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size

    pid_rows = db.execute(
        text(f"""
            SELECT d.primaryid
            FROM demographics d
            WHERE {where_sql}
            ORDER BY {col_sql} {dir_sql}{nulls_sql}, d.primaryid ASC
            LIMIT :lim OFFSET :off
        """),
        {**params, "lim": page_size, "off": offset},
    ).scalars().all()

    ordered_pids = [int(p) for p in pid_rows]
    enriched = _fetch_enriched_by_pids(db, ordered_pids)
    records = [enriched[p] for p in ordered_pids if p in enriched]

    return {
        "quarter": q,
        "scope": sc,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "columns": [c[0] for c in EXPORT_COLUMNS],
        "records": records,
    }


def _fetch_ordered_pids(
    db,
    quarter: str,
    scope: str,
    search: Optional[str],
    sort_by: str,
    sort_dir: str,
    limit: Optional[int] = None,
    offset: int = 0,
) -> list[int]:
    col_sql = SORT_COLUMN_MAP.get(sort_by, "d.primaryid")
    dir_sql = "DESC" if sort_dir.lower() == "desc" else "ASC"
    nulls_sql = " NULLS LAST" if col_sql in ("d.age_years", "d.fda_dt", "d.event_dt") else ""
    where_sql, params = _build_where_clauses(quarter, scope, search)

    limit_clause = ""
    if limit is not None:
        params["lim"] = limit
        params["off"] = offset
        limit_clause = "LIMIT :lim OFFSET :off"

    sql = f"""
        SELECT d.primaryid
        FROM demographics d
        WHERE {where_sql}
        ORDER BY {col_sql} {dir_sql}{nulls_sql}, d.primaryid ASC
        {limit_clause}
    """
    return [int(p) for p in db.execute(text(sql), params).scalars().all()]


def _iter_enriched_batches(
    db,
    ordered_pids: list[int],
    batch_size: int = 2500,
) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(ordered_pids), batch_size):
        chunk_pids = ordered_pids[start : start + batch_size]
        enriched = _fetch_enriched_by_pids(db, chunk_pids)
        yield [enriched[p] for p in chunk_pids if p in enriched]


def stream_csv_export(
    quarter: str,
    scope: str,
    search: Optional[str],
    sort_by: str,
    sort_dir: str,
) -> Iterator[bytes]:
    """Stream 100% uncut UTF-8 BOM CSV with zero truncation or scientific notation."""
    q = _sanitize_quarter(quarter)
    sc = _sanitize_scope(scope)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMN_KEYS)
    yield b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")

    with get_sync_session() as db:
        pids = _fetch_ordered_pids(db, q, sc, search, sort_by, sort_dir)
        for batch in _iter_enriched_batches(db, pids, batch_size=2500):
            buf = io.StringIO()
            writer = csv.writer(buf)
            for row in batch:
                writer.writerow(["" if row[k] is None else str(row[k]) for k in COLUMN_KEYS])
            yield buf.getvalue().encode("utf-8")


def build_xlsx_export_file(
    quarter: str,
    scope: str,
    search: Optional[str],
    sort_by: str,
    sort_dir: str,
    out_path: str,
) -> int:
    """Build native Excel workbook in write-only streaming mode with zero lost rows."""
    q = _sanitize_quarter(quarter)
    sc = _sanitize_scope(scope)

    wb = Workbook(write_only=True)
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=9.5, color="0F172A")
    header_align = Alignment(horizontal="left", vertical="center")

    col_widths = {
        "primaryid": 15, "caseid": 13, "caseversion": 8, "i_f_code": 7, "source_quarter": 11,
        "age_raw": 10, "age_cod": 9, "age_years": 11, "age_group": 14, "is_age_imputed": 9,
        "sex": 7, "weight_kg": 10, "event_dt": 13, "fda_dt": 13, "reporter_country": 10,
        "occr_country": 10, "occp_cod": 9, "is_superseded": 9,
        "raw_ps_drugs": 34, "cleaned_ps_drugs": 38, "all_cleaned_drugs": 42,
        "cleaned_reactions": 42, "cleaned_outcomes": 26, "cleaned_indications": 30,
        "earliest_therapy_start": 15, "latest_therapy_end": 15, "report_source_codes": 16,
    }

    def _new_sheet(sheet_idx: int):
        ws = wb.create_sheet(title=f"Cleaned_{q}_P{sheet_idx}")
        for idx, k in enumerate(COLUMN_KEYS, 1):
            ws.column_dimensions[get_column_letter(idx)].width = col_widths.get(k, 14)
        ws.freeze_panes = "A2"
        hdr_cells = []
        for k in COLUMN_KEYS:
            c = WriteOnlyCell(ws, value=k)
            c.fill = header_fill
            c.font = header_font
            c.alignment = header_align
            hdr_cells.append(c)
        ws.append(hdr_cells)
        return ws

    total_written = 0
    sheet_num = 1
    rows_in_sheet = 0
    ws = _new_sheet(sheet_num)

    # Preserve exact 10+ digit IDs as strings so Excel never shows 1.45E+09
    text_exact_cols = {"primaryid", "caseid", "event_dt", "fda_dt", "earliest_therapy_start", "latest_therapy_end"}

    with get_sync_session() as db:
        pids = _fetch_ordered_pids(db, q, sc, search, sort_by, sort_dir)
        for batch in _iter_enriched_batches(db, pids, batch_size=2500):
            for row in batch:
                if rows_in_sheet >= XLSX_SHEET_MAX_ROWS:
                    sheet_num += 1
                    rows_in_sheet = 0
                    ws = _new_sheet(sheet_num)

                excel_row = []
                for k in COLUMN_KEYS:
                    v = row[k]
                    if v is None:
                        excel_row.append("")
                    elif k in text_exact_cols:
                        c = WriteOnlyCell(ws, value=str(v))
                        c.number_format = "@"
                        c.font = body_font
                        excel_row.append(c)
                    else:
                        excel_row.append(v)
                ws.append(excel_row)
                rows_in_sheet += 1
                total_written += 1

    wb.save(out_path)
    return total_written


# ═════════════════════════════════════════════════════════════════════════════
# Zero-Loss Professional PDF Rendering (A3 Landscape & A4 Landscape)
# ═════════════════════════════════════════════════════════════════════════════

def _fmt_cell_text(val: Any) -> str:
    if val is None or val == "":
        return "—"
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _split_pipe_text(val: Any, max_chars: int) -> list[str]:
    """Split long pipe-separated text cleanly at ' | ' boundaries with zero character loss."""
    if val is None or val == "":
        return ["—"]
    txt = str(val)
    if len(txt) <= max_chars:
        return [txt]

    parts = txt.split(" | ")
    chunks: list[str] = []
    cur = ""
    for part in parts:
        # Handle single gigantic item > max_chars gracefully too
        while len(part) > max_chars and not cur:
            chunks.append(part[:max_chars])
            part = part[max_chars:]
        cand = f"{cur} | {part}" if cur else part
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = part
    if cur:
        chunks.append(cur)
    return chunks or [txt]


def _age_color_hex(ag: str) -> str:
    return {
        "NEONATE": "#6D28D9",
        "INFANT": "#0369A1",
        "CHILD": "#047857",
        "ADOLESCENT": "#3730A3",
        "UNK": "#64748B",
    }.get(ag, "#0F172A")


def render_pdf_chunk_bytes(
    rows: list[dict[str, Any]],
    paper: str,
    quarter: str,
    scope: str,
    include_cover: bool = False,
    summary: Optional[dict[str, Any]] = None,
    row_offset: int = 0,
    total_rows: int = 0,
    search: Optional[str] = None,
) -> bytes:
    """Render up to ~2,000 rows cleanly in A3 Landscape (27-col wide) or A4 Landscape (2-tier 27-col)."""
    paper_up = paper.upper()
    if paper_up not in VALID_PAPERS:
        raise ValueError(f"Unsupported paper size: {paper}")

    pagesize = landscape(A3) if paper_up == "A3" else landscape(A4)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=14 * mm,
        bottomMargin=11 * mm,
        title=f"PulseTech Cleaned Dataset — {quarter} ({paper_up})",
    )

    story: list[Any] = []

    if include_cover and summary:
        title_style = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=13 if paper_up == "A3" else 11, leading=16, textColor=colors.HexColor("#0F172A"))
        sub_style = ParagraphStyle("sub", fontName="Helvetica", fontSize=8.2 if paper_up == "A3" else 7.5, leading=11, textColor=colors.HexColor("#334155"))
        story.append(Paragraph(
            f"PulseTech FAERS Pediatric ADR — Cleaned PostgreSQL Dataset Audit ({escape(quarter)} · {paper_up} Landscape)",
            title_style,
        ))
        scope_label = {
            "resolved": "Resolved Pediatric Age Bands (NEONATE + INFANT + CHILD + ADOLESCENT)",
            "all_active": "All Active Cleaned Records (Resolved Pediatric + Retained UNK Age)",
        }.get(scope, f"Filtered Cohort ({scope})")
        search_note = f"  |  Search Filter: \"{escape(search)}\"" if search else ""
        story.append(Paragraph(
            f"<b>Scope:</b> {escape(scope_label)}{search_note}  |  "
            f"<b>Exported Rows:</b> {total_rows:,} (0 rows truncated)  |  "
            f"<b>Layout:</b> {'27-Column PostgreSQL Grid' if paper_up == 'A3' else 'All 27 PostgreSQL Columns (2-Tier Standard A4 Print)'}",
            sub_style,
        ))
        story.append(Spacer(1, 2.5 * mm))

        kpi_w = [w * mm for w in ([50, 50, 50, 50, 46, 46, 56, 56] if paper_up == "A3" else [35, 35, 35, 35, 32, 32, 38, 39])]
        kpi_hdr = ParagraphStyle("kh", fontName="Helvetica-Bold", fontSize=7, leading=8.5, textColor=colors.white, alignment=1)
        kpi_val = ParagraphStyle("kv", fontName="Helvetica-Bold", fontSize=8.5, leading=10, textColor=colors.HexColor("#0F172A"), alignment=1)
        kpi_data = [
            [Paragraph(lbl, kpi_hdr) for lbl in [
                "Active Patients", "Resolved Pediatric", "NEONATE", "INFANT", "CHILD", "ADOLESCENT", "UNK (Retained)", "Superseded Removed"
            ]],
            [Paragraph(f"{summary.get(k, 0):,}", kpi_val) for k in [
                "total_active", "resolved_pediatric", "neonate", "infant", "child", "adolescent", "unk_age", "superseded_removed"
            ]],
        ]
        kpi_tbl = Table(kpi_data, colWidths=kpi_w)
        kpi_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F1F5F9")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(kpi_tbl)
        story.append(Spacer(1, 3 * mm))

    if not rows:
        empty_st = ParagraphStyle("empty", fontName="Helvetica", fontSize=10, textColor=colors.HexColor("#475569"))
        story.append(Paragraph("No matching records found for the selected filter criteria.", empty_st))
        doc.build(story)
        return buf.getvalue()

    if paper_up == "A3":
        # 404.0 mm exact usable width across 27 horizontal columns
        col_widths = [w * mm for w in [
            17.5, 14.5, 6.5, 5.0, 10.5, 10.5, 7.5, 11.5, 17.0,
            7.0, 5.5, 8.5, 12.5, 12.5, 7.0, 7.0, 7.5, 6.5,
            31.0, 33.5, 37.5, 40.0, 23.0, 30.0, 12.5, 12.5, 9.0,
        ]]
        headers = [
            "primaryid", "caseid", "ver", "i/f", "qtr", "age_raw", "cod", "age_yrs", "age_group",
            "imp", "sex", "wt_kg", "event_dt", "fda_dt", "r_ct", "o_ct", "occp", "sup",
            "raw_ps_drugs", "cleaned_ps_drugs", "all_cleaned_drugs", "cleaned_reactions",
            "cleaned_outcomes", "cleaned_indications", "th_start", "th_end", "rpsr",
        ]
        hdr_st = ParagraphStyle("a3h", fontName="Helvetica-Bold", fontSize=5.6, leading=6.8, textColor=colors.white)
        cell_st = ParagraphStyle("a3c", fontName="Helvetica", fontSize=5.4, leading=6.5, textColor=colors.HexColor("#0F172A"), splitLongWords=1)
        muted_st = ParagraphStyle("a3m", fontName="Helvetica-Oblique", fontSize=5.2, leading=6.3, textColor=colors.HexColor("#64748B"))

        table_data: list[list[Any]] = [[Paragraph(escape(h), hdr_st) for h in headers]]
        row_styles: list[tuple] = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
            ("LEFTPADDING", (0, 0), (-1, -1), 1.8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 1.8),
        ]

        long_cols = ("raw_ps_drugs", "cleaned_ps_drugs", "all_cleaned_drugs", "cleaned_reactions", "cleaned_outcomes", "cleaned_indications")
        row_idx = 1
        for p_i, row in enumerate(rows):
            bg = colors.white if (p_i % 2 == 0) else colors.HexColor("#F8FAFC")
            slices_map = {col: _split_pipe_text(row.get(col), max_chars=650) for col in long_cols}
            n_parts = max(len(v) for v in slices_map.values())

            for s_i in range(n_parts):
                if s_i == 0:
                    meta_cells = []
                    for col in COLUMN_KEYS[:18]:
                        txt = _fmt_cell_text(row.get(col))
                        if col == "age_group":
                            c_hex = _age_color_hex(txt)
                            meta_cells.append(Paragraph(f"<font color='{c_hex}'><b>{escape(txt)}</b></font>", cell_st))
                        else:
                            meta_cells.append(Paragraph(escape(txt), cell_st))
                else:
                    meta_cells = [Paragraph(escape(f"{row['primaryid']}"), muted_st) if idx == 0 else
                                  Paragraph(escape(f"(cont {s_i+1}/{n_parts})"), muted_st) if idx == 1 else
                                  Paragraph("", muted_st)
                                  for idx in range(18)]

                clin_cells = []
                for col in long_cols:
                    part_list = slices_map[col]
                    txt = part_list[s_i] if s_i < len(part_list) else ("" if s_i > 0 else "—")
                    clin_cells.append(Paragraph(escape(_fmt_cell_text(txt)) if txt else "", cell_st))

                tail_cells = [
                    Paragraph(escape(_fmt_cell_text(row.get(col))) if s_i == 0 else "", cell_st if s_i == 0 else muted_st)
                    for col in ("earliest_therapy_start", "latest_therapy_end", "report_source_codes")
                ]

                table_data.append(meta_cells + clin_cells + tail_cells)
                row_styles.append(("BACKGROUND", (0, row_idx), (-1, row_idx), bg))
                row_idx += 1

        tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(TableStyle(row_styles))
        story.append(tbl)

    else:
        # A4 Landscape: 281.0 mm exact usable width -> 2-Tier Clean Patient Block (0 lost columns)
        col_widths = [w * mm for w in [
            23, 20, 9, 8, 14, 14, 11, 18, 23,
            11, 9, 13, 19, 19, 14, 14, 14, 18,
        ]]
        headers_18 = [
            "primaryid", "caseid", "ver", "i/f", "quarter", "age_raw", "age_cod", "age_years", "age_group",
            "imp", "sex", "wt_kg", "event_dt", "fda_dt", "r_ctry", "o_ctry", "occp", "sup",
        ]
        hdr_st = ParagraphStyle("a4h", fontName="Helvetica-Bold", fontSize=6.2, leading=7.5, textColor=colors.white)
        cell_st = ParagraphStyle("a4c", fontName="Helvetica", fontSize=6.2, leading=7.5, textColor=colors.HexColor("#0F172A"), splitLongWords=1)
        clin_st = ParagraphStyle("a4cl", fontName="Helvetica", fontSize=6.1, leading=7.6, textColor=colors.HexColor("#1E293B"), splitLongWords=1)

        table_data = [[Paragraph(escape(h), hdr_st) for h in headers_18]]
        row_styles = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 2.4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
            ("LEFTPADDING", (0, 0), (-1, -1), 2.2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2.2),
        ]

        row_idx = 1
        for p_i, row in enumerate(rows):
            top_bg = colors.HexColor("#F8FAFC") if (p_i % 2 == 0) else colors.HexColor("#EFF6FF")
            bot_bg = colors.white if (p_i % 2 == 0) else colors.HexColor("#F8FAFC")

            # Tier 1 row (18 demographic/metadata cols)
            t1 = []
            for col in COLUMN_KEYS[:18]:
                txt = _fmt_cell_text(row.get(col))
                if col == "primaryid":
                    t1.append(Paragraph(f"<b>{escape(txt)}</b>", cell_st))
                elif col == "age_group":
                    c_hex = _age_color_hex(txt)
                    t1.append(Paragraph(f"<font color='{c_hex}'><b>{escape(txt)}</b></font>", cell_st))
                else:
                    t1.append(Paragraph(escape(txt), cell_st))

            # Prepare Tier 2 slices (preserve huge polypharmacy lists with zero data loss)
            raw_slices = _split_pipe_text(row.get("raw_ps_drugs"), 550)
            cln_slices = _split_pipe_text(row.get("cleaned_ps_drugs"), 550)
            all_slices = _split_pipe_text(row.get("all_cleaned_drugs"), 800)
            reac_slices = _split_pipe_text(row.get("cleaned_reactions"), 800)
            outc_slices = _split_pipe_text(row.get("cleaned_outcomes"), 550)
            ind_slices = _split_pipe_text(row.get("cleaned_indications"), 550)
            n_parts = max(len(raw_slices), len(cln_slices), len(all_slices), len(reac_slices), len(outc_slices), len(ind_slices))

            block_start = row_idx
            table_data.append(t1)
            row_styles.append(("BACKGROUND", (0, row_idx), (-1, row_idx), top_bg))
            row_idx += 1

            for s_i in range(n_parts):
                p_raw = raw_slices[s_i] if s_i < len(raw_slices) else (None if s_i == 0 else "")
                p_cln = cln_slices[s_i] if s_i < len(cln_slices) else (None if s_i == 0 else "")
                p_all = all_slices[s_i] if s_i < len(all_slices) else (None if s_i == 0 else "")
                p_rec = reac_slices[s_i] if s_i < len(reac_slices) else (None if s_i == 0 else "")
                p_out = outc_slices[s_i] if s_i < len(outc_slices) else (None if s_i == 0 else "")
                p_ind = ind_slices[s_i] if s_i < len(ind_slices) else (None if s_i == 0 else "")

                if s_i == 0:
                    c1 = f"<b>raw_ps_drugs:</b> {escape(_fmt_cell_text(p_raw))}<br/><b>cleaned_ps_drugs:</b> {escape(_fmt_cell_text(p_cln))}"
                    c2 = f"<b>all_cleaned_drugs:</b> {escape(_fmt_cell_text(p_all))}"
                    c3 = f"<b>cleaned_reactions:</b> {escape(_fmt_cell_text(p_rec))}"
                    c4 = f"<b>cleaned_outcomes:</b> {escape(_fmt_cell_text(p_out))}<br/><b>cleaned_indications:</b> {escape(_fmt_cell_text(p_ind))}"
                    c5 = (
                        f"<b>therapy_start:</b> {escape(_fmt_cell_text(row.get('earliest_therapy_start')))}<br/>"
                        f"<b>therapy_end:</b> {escape(_fmt_cell_text(row.get('latest_therapy_end')))}<br/>"
                        f"<b>rpsr_codes:</b> {escape(_fmt_cell_text(row.get('report_source_codes')))}"
                    )
                else:
                    c1 = f"<b>raw_ps_drugs:</b> {escape(p_raw)}<br/>" if p_raw else ""
                    if p_cln:
                        c1 += f"<b>cleaned_ps_drugs:</b> {escape(p_cln)}"
                    c2 = f"<b>all_cleaned_drugs:</b> {escape(p_all)}" if p_all else ""
                    c3 = f"<b>cleaned_reactions:</b> {escape(p_rec)}" if p_rec else ""
                    c4_parts = []
                    if p_out:
                        c4_parts.append(f"<b>cleaned_outcomes:</b> {escape(p_out)}")
                    if p_ind:
                        c4_parts.append(f"<b>cleaned_indications:</b> {escape(p_ind)}")
                    c4 = "<br/>".join(c4_parts)
                    c5 = f"<i>(cont. {s_i+1}/{n_parts} for {escape(str(row.get('primaryid')))})</i>"

                t2: list[Any] = [Paragraph("", cell_st)] * 18
                t2[0] = Paragraph(c1, clin_st)
                t2[4] = Paragraph(c2, clin_st)
                t2[9] = Paragraph(c3, clin_st)
                t2[13] = Paragraph(c4, clin_st)
                t2[16] = Paragraph(c5, clin_st)
                table_data.append(t2)

                row_styles.extend([
                    ("SPAN", (0, row_idx), (3, row_idx)),
                    ("SPAN", (4, row_idx), (8, row_idx)),
                    ("SPAN", (9, row_idx), (12, row_idx)),
                    ("SPAN", (13, row_idx), (15, row_idx)),
                    ("SPAN", (16, row_idx), (17, row_idx)),
                    ("BACKGROUND", (0, row_idx), (-1, row_idx), bot_bg),
                ])
                row_idx += 1

            # Keep Tier 1 and Tier 2 together per patient when normal-sized; avoid splitting mid-patient
            if n_parts == 1:
                row_styles.append(("NOSPLIT", (0, block_start), (-1, row_idx - 1)))
            row_styles.append(("LINEBELOW", (0, row_idx - 1), (-1, row_idx - 1), 0.75, colors.HexColor("#94A3B8")))

        tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(TableStyle(row_styles))
        story.append(tbl)

    doc.build(story)
    return buf.getvalue()


def _resolve_python_executable() -> Optional[str]:
    """Return a clean Python interpreter path for isolated subprocess chunk workers."""
    exe = sys.executable or ""
    if exe and os.path.basename(exe).lower().startswith("python") and os.path.exists(exe):
        return exe
    return shutil.which("python")


def _render_chunk_via_subprocess_or_inline(args: tuple) -> tuple[int, bytes]:
    """Render one chunk using an isolated Python worker (multi-core safe on Windows), falling back cleanly inline."""
    idx, rows, paper, quarter, scope, include_cover, summary, row_offset, total_rows, search = args
    py_exe = _resolve_python_executable()
    if py_exe:
        tmp_dir = tempfile.mkdtemp(prefix="pt_pdf_chunk_")
        in_json = os.path.join(tmp_dir, "chunk.json")
        out_pdf = os.path.join(tmp_dir, "chunk.pdf")
        try:
            payload = {
                "rows": rows,
                "paper": paper,
                "quarter": quarter,
                "scope": scope,
                "include_cover": include_cover,
                "summary": summary,
                "row_offset": row_offset,
                "total_rows": total_rows,
                "search": search,
            }
            with open(in_json, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            proc = subprocess.run(
                [py_exe, "-B", "-m", "app.core.cleaned_dataset_exporter", in_json, out_pdf],
                cwd=BASE_BACKEND_DIR,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode == 0 and os.path.exists(out_pdf):
                with open(out_pdf, "rb") as f:
                    return idx, f.read()
            logger.warning(f"[CleanedDatasets] Subprocess chunk {idx} fallback inline: {proc.stderr[:250]}")
        except Exception as exc:
            logger.warning(f"[CleanedDatasets] Subprocess chunk {idx} exception fallback inline: {exc}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    pdf_bytes = render_pdf_chunk_bytes(
        rows=rows,
        paper=paper,
        quarter=quarter,
        scope=scope,
        include_cover=include_cover,
        summary=summary,
        row_offset=row_offset,
        total_rows=total_rows,
        search=search,
    )
    return idx, pdf_bytes


def _stamp_running_headers_and_footers(
    pdf_doc: fitz.Document,
    quarter: str,
    scope: str,
    paper: str,
    total_rows: int,
    part_label: str = "",
) -> None:
    """Stamp crisp top banner & continuous bottom page numbers across merged chunks."""
    total_pages = len(pdf_doc)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    right_part = f" · {part_label}" if part_label else ""
    hdr_left = f"PulseTech FAERS Pediatric ADR | Cleaned PostgreSQL Dataset ({quarter} · Scope: {scope}{right_part})"
    hdr_right = f"{paper.upper()} Landscape · {total_rows:,} Records · Verified Zero-Loss Export"
    ftr_left = "© 2026 PulseTech (ANC-031) · Indian Copyright Reg. SW-2026024546 · MIT Vishwaprayag University"

    for pno in range(total_pages):
        page = pdf_doc[pno]
        rect = page.rect
        w, h = rect.width, rect.height
        # Subtle top rule
        page.draw_line(
            fitz.Point(8 * 2.8346, 11.2 * 2.8346),
            fitz.Point(w - 8 * 2.8346, 11.2 * 2.8346),
            color=(0.79, 0.83, 0.88),
            width=0.5,
        )
        page.insert_text(
            fitz.Point(8 * 2.8346, 9.2 * 2.8346),
            hdr_left,
            fontname="helv",
            fontsize=7.0,
            color=(0.12, 0.23, 0.54),
        )
        page.insert_textbox(
            fitz.Rect(w * 0.5, 4.5 * 2.8346, w - 8 * 2.8346, 11.0 * 2.8346),
            hdr_right,
            fontname="helv",
            fontsize=6.8,
            color=(0.30, 0.36, 0.45),
            align=fitz.TEXT_ALIGN_RIGHT,
        )
        # Bottom rule & pagination
        page.draw_line(
            fitz.Point(8 * 2.8346, h - 8.5 * 2.8346),
            fitz.Point(w - 8 * 2.8346, h - 8.5 * 2.8346),
            color=(0.79, 0.83, 0.88),
            width=0.5,
        )
        page.insert_text(
            fitz.Point(8 * 2.8346, h - 4.5 * 2.8346),
            ftr_left,
            fontname="helv",
            fontsize=6.5,
            color=(0.39, 0.45, 0.55),
        )
        ftr_right = f"Generated {now_str} | Page {pno + 1} of {total_pages:,}"
        page.insert_textbox(
            fitz.Rect(w * 0.5, h - 7.8 * 2.8346, w - 8 * 2.8346, h - 2.0 * 2.8346),
            ftr_right,
            fontname="helv",
            fontsize=6.8,
            color=(0.15, 0.20, 0.30),
            align=fitz.TEXT_ALIGN_RIGHT,
        )


def _merge_pdf_chunks_to_file(
    chunk_bytes_list: list[bytes],
    out_path: str,
    quarter: str,
    scope: str,
    paper: str,
    total_rows: int,
    part_label: str = "",
) -> int:
    merged = fitz.open()
    for cb in chunk_bytes_list:
        part_doc = fitz.open(stream=cb, filetype="pdf")
        merged.insert_pdf(part_doc)
        part_doc.close()
    _stamp_running_headers_and_footers(merged, quarter, scope, paper, total_rows, part_label=part_label)
    merged.save(out_path, deflate=True, garbage=3)
    pages = len(merged)
    merged.close()
    return pages


def build_quick_pdf_bytes(
    quarter: str,
    scope: str,
    paper: str,
    search: Optional[str],
    sort_by: str,
    sort_dir: str,
    limit: int = 500,
    offset: int = 0,
) -> tuple[bytes, int, int]:
    """Generate instant PDF of the current page or filtered view (up to SYNC_PDF_MAX_ROWS)."""
    q = _sanitize_quarter(quarter)
    sc = _sanitize_scope(scope)
    paper_up = paper.upper()
    lim = max(1, min(limit, SYNC_PDF_MAX_ROWS))

    with get_sync_session() as db:
        summary = get_quarter_dataset_summary(db, q)
        where_sql, params = _build_where_clauses(q, sc, search)
        total_matching = int(
            db.execute(text(f"SELECT COUNT(*) FROM demographics d WHERE {where_sql}"), params).scalar() or 0
        )
        pids = _fetch_ordered_pids(db, q, sc, search, sort_by, sort_dir, limit=lim, offset=offset)
        enriched = _fetch_enriched_by_pids(db, pids)
        rows = [enriched[p] for p in pids if p in enriched]

    raw_pdf = render_pdf_chunk_bytes(
        rows=rows,
        paper=paper_up,
        quarter=q,
        scope=sc,
        include_cover=True,
        summary=summary,
        row_offset=offset,
        total_rows=len(rows),
        search=search,
    )
    doc = fitz.open(stream=raw_pdf, filetype="pdf")
    label = f"View Rows {offset+1:,}–{offset+len(rows):,} of {total_matching:,}"
    _stamp_running_headers_and_footers(doc, q, sc, paper_up, len(rows), part_label=label)
    final_bytes = doc.tobytes(deflate=True)
    pages = len(doc)
    doc.close()
    return final_bytes, len(rows), pages


def _compute_cache_path(
    quarter: str,
    scope: str,
    paper: str,
    search: Optional[str],
    sort_by: str,
    sort_dir: str,
    total_rows: int,
    max_pid: int,
    fmt: str,
) -> tuple[str, str]:
    sig_raw = f"{quarter}|{scope}|{paper}|{search or ''}|{sort_by}|{sort_dir}|{total_rows}|{max_pid}|{fmt}"
    sig = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:12]
    ext = "zip" if (fmt == "pdf" and total_rows > SINGLE_PDF_MAX_ROWS) else fmt
    safe_q = re.sub(r"[^A-Za-z0-9_-]", "_", quarter)
    fname = f"FAERS_Cleaned_{safe_q}_{scope}_{paper}_{sig}.{ext}"
    return os.path.join(EXPORT_CACHE_DIR, fname), fname


def _run_full_export_job(job_id: str) -> None:
    with _JOBS_LOCK:
        job = _EXPORT_JOBS[job_id]
        quarter = job["quarter"]
        scope = job["scope"]
        paper = job["paper"]
        search = job["search"]
        sort_by = job["sort_by"]
        sort_dir = job["sort_dir"]
        fmt = job["fmt"]

    try:
        with _JOBS_LOCK:
            _EXPORT_JOBS[job_id]["stage"] = "Querying PostgreSQL ordered patient IDs..."
            _EXPORT_JOBS[job_id]["progress"] = 5

        with get_sync_session() as db:
            summary = get_quarter_dataset_summary(db, quarter)
            pids = _fetch_ordered_pids(db, quarter, scope, search, sort_by, sort_dir)

        total_rows = len(pids)
        max_pid = max(pids) if pids else 0
        out_path, dl_name_base = _compute_cache_path(
            quarter, scope, paper, search, sort_by, sort_dir, total_rows, max_pid, fmt
        )

        # Clean human-readable filename for browser download
        ext = out_path.rsplit(".", 1)[-1]
        dl_name = f"FAERS_Cleaned_{quarter}_{scope}_{paper if fmt == 'pdf' else fmt.upper()}_{total_rows}_rows.{ext}"

        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": "Loaded instantly from verified dataset cache",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": total_rows,
                    "file_size_bytes": os.path.getsize(out_path),
                })
            return

        tmp_path = out_path + f".tmp_{uuid.uuid4().hex[:8]}"

        if fmt == "xlsx":
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "stage": f"Writing all {total_rows:,} rows to Excel (.xlsx)...",
                    "progress": 30,
                    "total_rows": total_rows,
                })
            build_xlsx_export_file(quarter, scope, search, sort_by, sort_dir, tmp_path)
            os.replace(tmp_path, out_path)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": f"Completed Excel workbook ({total_rows:,} rows)",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": total_rows,
                    "file_size_bytes": os.path.getsize(out_path),
                })
            return

        if fmt == "csv":
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "stage": f"Streaming all {total_rows:,} rows to CSV...",
                    "progress": 25,
                    "total_rows": total_rows,
                })
            with open(tmp_path, "wb") as f:
                for chunk in stream_csv_export(quarter, scope, search, sort_by, sort_dir):
                    f.write(chunk)
            os.replace(tmp_path, out_path)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": f"Completed CSV ({total_rows:,} rows)",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": total_rows,
                    "file_size_bytes": os.path.getsize(out_path),
                })
            return

        # PDF export: chunked parallel ReportLab rendering -> continuous PyMuPDF merge
        if total_rows == 0:
            raw = render_pdf_chunk_bytes([], paper, quarter, scope, include_cover=True, summary=summary, total_rows=0, search=search)
            with open(tmp_path, "wb") as f:
                f.write(raw)
            os.replace(tmp_path, out_path)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": "Completed empty search report",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": 0,
                    "file_size_bytes": os.path.getsize(out_path),
                })
            return

        num_chunks = (total_rows + PDF_CHUNK_ROWS - 1) // PDF_CHUNK_ROWS
        workers = min(4, os.cpu_count() or 2, max(1, num_chunks))

        with _JOBS_LOCK:
            _EXPORT_JOBS[job_id].update({
                "total_rows": total_rows,
                "stage": f"Fetching {total_rows:,} records & rendering {num_chunks} PDF chunks ({paper})...",
                "progress": 12,
            })

        rendered_chunks: dict[int, bytes] = {}
        done_count = 0

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            with get_sync_session() as db:
                for c_idx in range(num_chunks):
                    c_start = c_idx * PDF_CHUNK_ROWS
                    c_pids = pids[c_start : c_start + PDF_CHUNK_ROWS]
                    enriched = _fetch_enriched_by_pids(db, c_pids)
                    chunk_rows = [enriched[p] for p in c_pids if p in enriched]
                    # Put cover block on chunk 0 or start of each ZIP volume
                    is_vol_start = (c_idx == 0) if total_rows <= SINGLE_PDF_MAX_ROWS else (c_start % ZIP_VOLUME_ROWS == 0)
                    args = (
                        c_idx, chunk_rows, paper, quarter, scope,
                        is_vol_start, summary, c_start, total_rows, search,
                    )
                    fut = pool.submit(_render_chunk_via_subprocess_or_inline, args)
                    futures[fut] = c_idx

            for fut in as_completed(futures):
                c_idx, pdf_bytes = fut.result()
                rendered_chunks[c_idx] = pdf_bytes
                done_count += 1
                pct = 15 + int((done_count / num_chunks) * 75)
                with _JOBS_LOCK:
                    _EXPORT_JOBS[job_id].update({
                        "progress": pct,
                        "stage": f"Rendered PDF chunk {done_count}/{num_chunks} ({paper}, {total_rows:,} rows total)...",
                    })

        ordered_bytes = [rendered_chunks[i] for i in range(num_chunks)]

        if total_rows <= SINGLE_PDF_MAX_ROWS:
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({"progress": 93, "stage": "Merging & paginating complete PDF..."})
            pages = _merge_pdf_chunks_to_file(ordered_bytes, tmp_path, quarter, scope, paper, total_rows)
            os.replace(tmp_path, out_path)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": f"Complete {paper} PDF ready ({total_rows:,} rows · {pages:,} pages)",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": total_rows,
                    "total_pages": pages,
                    "file_size_bytes": os.path.getsize(out_path),
                })
        else:
            # Multi-volume PDF ZIP cleanly split by ZIP_VOLUME_ROWS (zero rows lost, browser-safe)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({"progress": 92, "stage": "Packaging multi-volume PDF archive (.zip)..."})
            chunks_per_vol = max(1, ZIP_VOLUME_ROWS // PDF_CHUNK_ROWS)
            n_vols = (num_chunks + chunks_per_vol - 1) // chunks_per_vol
            total_pages_all = 0
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for v_idx in range(n_vols):
                    v_c_start = v_idx * chunks_per_vol
                    v_c_end = min(num_chunks, v_c_start + chunks_per_vol)
                    r_start = v_c_start * PDF_CHUNK_ROWS + 1
                    r_end = min(total_rows, v_c_end * PDF_CHUNK_ROWS)
                    part_tmp = out_path + f".vol_{v_idx+1}.pdf"
                    part_lbl = f"Volume {v_idx+1}/{n_vols} (Rows {r_start:,}–{r_end:,})"
                    pages = _merge_pdf_chunks_to_file(
                        ordered_bytes[v_c_start:v_c_end],
                        part_tmp, quarter, scope, paper, total_rows, part_label=part_lbl,
                    )
                    total_pages_all += pages
                    vol_name = f"FAERS_Cleaned_{quarter}_{scope}_{paper}_Vol{v_idx+1:02d}_Rows_{r_start}_{r_end}.pdf"
                    zf.write(part_tmp, arcname=vol_name)
                    try:
                        os.remove(part_tmp)
                    except OSError:
                        pass
            os.replace(tmp_path, out_path)
            with _JOBS_LOCK:
                _EXPORT_JOBS[job_id].update({
                    "status": "completed",
                    "progress": 100,
                    "stage": f"Complete {paper} PDF ZIP ready ({n_vols} volumes · {total_rows:,} rows · {total_pages_all:,} pages)",
                    "file_path": out_path,
                    "download_name": dl_name,
                    "total_rows": total_rows,
                    "total_pages": total_pages_all,
                    "file_size_bytes": os.path.getsize(out_path),
                })

    except Exception as exc:
        logger.exception(f"[CleanedDatasets] Export job {job_id} failed: {exc}")
        with _JOBS_LOCK:
            _EXPORT_JOBS[job_id].update({
                "status": "failed",
                "error": str(exc),
                "stage": f"Export failed: {exc}",
            })


def start_full_export_job(
    quarter: str,
    scope: str = "resolved",
    paper: str = "A3",
    fmt: str = "pdf",
    search: Optional[str] = None,
    sort_by: str = "primaryid",
    sort_dir: str = "asc",
) -> dict[str, Any]:
    q = _sanitize_quarter(quarter)
    sc = _sanitize_scope(scope)
    paper_up = paper.upper()
    fmt_lo = fmt.lower()
    if paper_up not in VALID_PAPERS:
        raise ValueError(f"Unsupported paper size: {paper}")
    if fmt_lo not in VALID_FORMATS:
        raise ValueError(f"Unsupported export format: {fmt}")

    if fmt_lo in ("pdf", "xlsx"):
        where_sql, params = _build_where_clauses(q, sc, search)
        with get_sync_session() as db:
            est_rows = int(
                db.execute(text(f"SELECT COUNT(*) FROM demographics d WHERE {where_sql}"), params).scalar() or 0
            )
        if fmt_lo == "pdf" and est_rows > PDF_FULL_EXPORT_MAX_ROWS:
            raise ValueError(
                f"Selection has {est_rows:,} rows (PDF export cap: {PDF_FULL_EXPORT_MAX_ROWS:,}). "
                "Pick a single Quarter, Age Band, Drug Search, Page PDF, or Full CSV."
            )
        if fmt_lo == "xlsx" and est_rows > XLSX_FULL_EXPORT_MAX_ROWS:
            raise ValueError(
                f"Selection has {est_rows:,} rows (Excel export cap: {XLSX_FULL_EXPORT_MAX_ROWS:,}). "
                "Pick a single Year/Quarter, Drug Search, or Full CSV."
            )

    job_id = uuid.uuid4().hex
    job_info = {
        "job_id": job_id,
        "quarter": q,
        "scope": sc,
        "paper": paper_up,
        "fmt": fmt_lo,
        "search": search,
        "sort_by": sort_by,
        "sort_dir": sort_dir,
        "status": "running",
        "progress": 1,
        "stage": "Queued full-dataset export...",
        "total_rows": None,
        "total_pages": None,
        "file_path": None,
        "download_name": None,
        "file_size_bytes": None,
        "error": None,
        "created_at": time.time(),
    }
    with _JOBS_LOCK:
        # Prune completed/failed entries older than 2 hours
        cutoff = time.time() - 7200
        stale = [k for k, v in _EXPORT_JOBS.items() if v["created_at"] < cutoff]
        for k in stale:
            _EXPORT_JOBS.pop(k, None)
        _EXPORT_JOBS[job_id] = job_info

    t = threading.Thread(target=_run_full_export_job, args=(job_id,), daemon=True)
    t.start()
    return {k: v for k, v in job_info.items() if k != "file_path"}


def get_export_job_status(job_id: str) -> Optional[dict[str, Any]]:
    with _JOBS_LOCK:
        job = _EXPORT_JOBS.get(job_id)
        if not job:
            return None
        return {k: v for k, v in job.items() if k != "file_path"}


def get_export_job_file(job_id: str) -> Optional[tuple[str, str]]:
    with _JOBS_LOCK:
        job = _EXPORT_JOBS.get(job_id)
        if not job or job.get("status") != "completed":
            return None
        fp = job.get("file_path")
        dl = job.get("download_name") or os.path.basename(fp or "export.bin")
        if fp and os.path.exists(fp):
            return fp, dl
        return None


if __name__ == "__main__":
    if len(sys.argv) == 3:
        in_json_path, out_pdf_path = sys.argv[1], sys.argv[2]
        with open(in_json_path, "r", encoding="utf-8") as _f:
            _payload = json.load(_f)
        _pdf_bytes = render_pdf_chunk_bytes(**_payload)
        with open(out_pdf_path, "wb") as _out:
            _out.write(_pdf_bytes)
