"""
GNN Cleaned Records Query, Emerging Drug Tracker, HANConv Bridge, and A3/A4 PDF / XLSX / CSV Exporter.
Reads directly from signal_cache, drugs, demographics, reactions, and loaded_quarters
plus in-session PediatricADRHAN checkpoints without altering any existing GNN training/signal logic.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import math
import os
import re
import sys
from typing import Any, Optional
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

from app.routers.utils import build_quarter_filter, resolve_signal_quarter_filter

AGE_BANDS = ("NEONATE", "INFANT", "CHILD", "ADOLESCENT")
VALID_AGE_FILTERS = {"ALL", *AGE_BANDS}
VALID_GRAPH_MODES = {"visual500", "all"}
VALID_PAPERS = {"A3", "A4"}

GRAPH_SIGNAL_SQL = """(
    (COALESCE(sc.prr, 0) >= 2 AND COALESCE(sc.prr_chi2, 0) >= 4)
    OR (COALESCE(sc.ror, 0) >= 2 AND COALESCE(sc.ror_ci_lower, 0) > 1)
    OR (COALESCE(sc.ic025, 0) > 0)
    OR (COALESCE(sc.eb05, 0) > 2)
)"""

EDGE_COLUMNS = [
    "quarter_filter", "age_group", "drug_node", "rxcui", "adr_node",
    "n11_count", "gnn_edge_weight", "role_ps", "role_ss", "role_c", "role_i",
    "prr", "prr_chi2", "ror", "ror_ci_lower", "ror_ci_upper",
    "ic", "ic025", "ebgm", "eb05",
    "graph_edge_type", "strict_4gate_signal", "prev_quarter_n11", "emerging_status",
]

HUB_COLUMNS = [
    "quarter_filter", "age_group", "drug_node", "rxcui",
    "adr_degree", "red_signal_edges", "strict_signal_edges",
    "total_n11_links", "prev_quarter_n11", "qoq_growth_pct",
    "role_ps", "role_ss", "role_c", "role_i", "emerging_category", "top_linked_adrs",
]


def _sanitize_quarter_input(quarter: Optional[str]) -> str:
    if not quarter or quarter.strip().upper() in ("ALL", "ALL_POOLED", "5YR_POOLED"):
        return "ALL"
    q = quarter.strip().upper()
    if re.fullmatch(r"\d{4}Q[1-4]", q) or re.fullmatch(r"\d{4}_ALL", q):
        return q
    raise ValueError(f"Invalid quarter selector: {quarter}")


def _sanitize_age_group(age_group: Optional[str]) -> str:
    ag = (age_group or "ALL").strip().upper()
    if ag not in VALID_AGE_FILTERS:
        raise ValueError(f"Invalid pediatric age group: {age_group}")
    return ag


def _sanitize_graph_mode(mode: Optional[str]) -> str:
    m = (mode or "visual500").strip().lower()
    if m not in VALID_GRAPH_MODES:
        raise ValueError(f"Invalid graph mode: {mode}")
    return m


def _previous_quarter_key(db, qf: str) -> Optional[str]:
    """Resolve the chronologically preceding quarter_filter for QoQ emerging comparison."""
    if not re.fullmatch(r"\d{4}Q[1-4]", qf):
        return None
    row = db.execute(
        text("SELECT quarter FROM loaded_quarters WHERE quarter < :qf ORDER BY quarter DESC LIMIT 1"),
        {"qf": qf},
    ).scalar()
    if not row:
        return None
    # Verify signal_cache actually holds rows for that prior quarter
    has_sc = db.execute(
        text("SELECT 1 FROM signal_cache WHERE quarter_filter = :pq LIMIT 1"),
        {"pq": row},
    ).scalar()
    return str(row) if has_sc else None


def _resolve_raw_quarter_for_roles(quarter_input: str, qf: str) -> str:
    """Map ALL/5YR_POOLED to 'ALL' for demographics/drugs joins."""
    if qf in ("ALL", "ALL_POOLED", "5YR_POOLED") or quarter_input == "ALL":
        return "ALL"
    return qf


def _fetch_drug_metadata_map(
    db,
    quarter_input: str,
    qf: str,
    age_group: str,
    drug_names: list[str],
) -> tuple[dict[str, dict[str, int]], dict[str, str]]:
    """Fetch per-drug role_cod breakdown (PS/SS/C/I) and canonical RxCUI from live drugs table."""
    if not drug_names:
        return {}, {}

    raw_q = _resolve_raw_quarter_for_roles(quarter_input, qf)
    q_sql, q_params = build_quarter_filter(raw_q, "d.")
    age_sql = "AND dem.age_group = :age_group" if age_group != "ALL" else "AND dem.age_group IN ('NEONATE','INFANT','CHILD','ADOLESCENT')"
    params: dict[str, Any] = {**q_params, "drug_list": drug_names}
    if age_group != "ALL":
        params["age_group"] = age_group

    role_rows = db.execute(
        text(f"""
            SELECT
                d.drugname_normalized,
                d.role_cod,
                COUNT(*) AS cnt,
                MAX(d.rxcui) FILTER (WHERE d.rxcui IS NOT NULL AND d.rxcui <> '') AS rxcui
            FROM drugs d
            JOIN demographics dem ON d.primaryid = dem.primaryid AND dem.is_superseded = FALSE
            WHERE d.is_superseded = FALSE
              {age_sql}
              AND d.drugname_normalized = ANY(:drug_list)
              AND d.role_cod IN ('PS', 'SS', 'C', 'I')
              {q_sql}
            GROUP BY d.drugname_normalized, d.role_cod
        """),
        params,
    ).fetchall()

    role_map: dict[str, dict[str, int]] = {}
    rxcui_map: dict[str, str] = {}
    for dname, rcod, cnt, rxcui in role_rows:
        if dname not in role_map:
            role_map[dname] = {"PS": 0, "SS": 0, "C": 0, "I": 0}
        role_map[dname][rcod] = int(cnt or 0)
        if rxcui and dname not in rxcui_map:
            rxcui_map[dname] = str(rxcui)

    return role_map, rxcui_map


def _build_edge_filter_clauses(
    qf: str,
    age_group: str,
    signal_only: bool = False,
    search: Optional[str] = None,
) -> tuple[str, dict[str, Any]]:
    clauses = ["sc.quarter_filter = :qf"]
    params: dict[str, Any] = {"qf": qf}

    if age_group != "ALL":
        clauses.append("sc.age_group = :age_group")
        params["age_group"] = age_group

    if signal_only:
        clauses.append(GRAPH_SIGNAL_SQL)

    if search and search.strip():
        params["s_pat"] = f"%{search.strip()}%"
        clauses.append("(sc.drugname_normalized ILIKE :s_pat OR sc.pt_term ILIKE :s_pat)")

    return " AND ".join(clauses), params


def _load_gnn_edge_dataset(
    db,
    quarter: str,
    age_group: str,
    graph_mode: str = "visual500",
    signal_only: bool = False,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Build structured GNN graph edge records + previous-quarter comparison + role counts.
    In 'visual500' mode (when age_group != ALL), takes the exact top 500 edges displayed in Sigma.js GNN Network;
    if age_group == 'ALL' in visual500 mode, takes up to 500 top edges per cohort or overall top 500.
    """
    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    gm = _sanitize_graph_mode(graph_mode)
    qf = resolve_signal_quarter_filter(db, q_clean)
    prev_qf = _previous_quarter_key(db, qf)

    where_sql, params = _build_edge_filter_clauses(qf, ag, signal_only=signal_only, search=search)

    # Order matches routers/gnn.py get_graph_data exactly
    if gm == "visual500" and not search and not signal_only:
        base_cte = f"""
            WITH base_edges AS (
                SELECT
                    sc.quarter_filter, sc.age_group, sc.drugname_normalized, sc.pt_term,
                    sc.n11, sc.prr, sc.prr_chi2, sc.ror, sc.ror_ci_lower, sc.ror_ci_upper,
                    sc.ic, sc.ic025, sc.ebgm, sc.eb05, COALESCE(sc.is_signal, FALSE) AS strict_is_signal,
                    CASE WHEN {GRAPH_SIGNAL_SQL} THEN TRUE ELSE FALSE END AS is_graph_signal
                FROM signal_cache sc
                WHERE {where_sql}
                ORDER BY sc.n11 DESC, sc.drugname_normalized ASC, sc.pt_term ASC
                LIMIT 500
            )
        """
    else:
        base_cte = f"""
            WITH base_edges AS (
                SELECT
                    sc.quarter_filter, sc.age_group, sc.drugname_normalized, sc.pt_term,
                    sc.n11, sc.prr, sc.prr_chi2, sc.ror, sc.ror_ci_lower, sc.ror_ci_upper,
                    sc.ic, sc.ic025, sc.ebgm, sc.eb05, COALESCE(sc.is_signal, FALSE) AS strict_is_signal,
                    CASE WHEN {GRAPH_SIGNAL_SQL} THEN TRUE ELSE FALSE END AS is_graph_signal
                FROM signal_cache sc
                WHERE {where_sql}
            )
        """

    total = int(db.execute(text(f"{base_cte} SELECT COUNT(*) FROM base_edges"), params).scalar() or 0)

    lim_sql = ""
    fetch_params = dict(params)
    if limit is not None:
        fetch_params["lim"] = limit
        fetch_params["off"] = offset
        lim_sql = "LIMIT :lim OFFSET :off"

    if prev_qf:
        fetch_params["prev_qf"] = prev_qf
        rows_sql = f"""
            {base_cte},
            prev_edges AS (
                SELECT drugname_normalized, pt_term, age_group, n11 AS prev_n11
                FROM signal_cache
                WHERE quarter_filter = :prev_qf
            )
            SELECT
                b.*,
                COALESCE(p.prev_n11, 0) AS prev_quarter_n11
            FROM base_edges b
            LEFT JOIN prev_edges p
              ON p.drugname_normalized = b.drugname_normalized
             AND p.pt_term = b.pt_term
             AND p.age_group = b.age_group
            ORDER BY b.n11 DESC, b.drugname_normalized ASC, b.pt_term ASC
            {lim_sql}
        """
    else:
        rows_sql = f"""
            {base_cte}
            SELECT b.*, NULL::INTEGER AS prev_quarter_n11
            FROM base_edges b
            ORDER BY b.n11 DESC, b.drugname_normalized ASC, b.pt_term ASC
            {lim_sql}
        """

    rows = db.execute(text(rows_sql), fetch_params).mappings().all()
    drug_names = sorted({str(r["drugname_normalized"]) for r in rows})
    role_map, rxcui_map = _fetch_drug_metadata_map(db, q_clean, qf, ag, drug_names)

    records: list[dict[str, Any]] = []
    for r in rows:
        dname = str(r["drugname_normalized"])
        n11 = int(r["n11"] or 0)
        rc = role_map.get(dname, {})
        prev_n11 = r["prev_quarter_n11"]
        if prev_qf is None or prev_n11 is None:
            emg = "Pooled Baseline" if q_clean in ("ALL", "5YR_POOLED") or q_clean.endswith("_ALL") else "First Quarter Baseline"
        elif int(prev_n11) == 0:
            emg = "NEW Pair in Quarter"
        elif n11 >= int(prev_n11) * 1.5 and n11 >= 5:
            emg = "Surge >= +50% QoQ"
        else:
            emg = "Recurring Pair"

        records.append({
            "quarter_filter": str(r["quarter_filter"]),
            "age_group": str(r["age_group"]),
            "drug_node": dname,
            "rxcui": rxcui_map.get(dname, "—"),
            "adr_node": str(r["pt_term"]),
            "n11_count": n11,
            "gnn_edge_weight": round(math.log1p(n11), 4),
            "role_ps": rc.get("PS", 0),
            "role_ss": rc.get("SS", 0),
            "role_c": rc.get("C", 0),
            "role_i": rc.get("I", 0),
            "prr": round(float(r["prr"] or 0), 3),
            "prr_chi2": round(float(r["prr_chi2"] or 0), 2),
            "ror": round(float(r["ror"] or 0), 3),
            "ror_ci_lower": round(float(r["ror_ci_lower"] or 0), 3),
            "ror_ci_upper": round(float(r["ror_ci_upper"] or 0), 3),
            "ic": round(float(r["ic"] or 0), 3),
            "ic025": round(float(r["ic025"] or 0), 3),
            "ebgm": round(float(r["ebgm"] or 0), 3),
            "eb05": round(float(r["eb05"] or 0), 3),
            "graph_edge_type": "Red Signal Edge" if r["is_graph_signal"] else "Indigo Normal Edge",
            "strict_4gate_signal": bool(r["strict_is_signal"]),
            "prev_quarter_n11": int(prev_n11) if prev_n11 is not None else None,
            "emerging_status": emg,
        })

    return {
        "quarter": q_clean,
        "quarter_filter": qf,
        "prev_quarter_filter": prev_qf,
        "age_group": ag,
        "graph_mode": gm,
        "total": total,
        "records": records,
    }


def _load_gnn_emerging_drugs(
    db,
    quarter: str,
    age_group: str,
    search: Optional[str] = None,
    limit: Optional[int] = None,
    offset: int = 0,
) -> dict[str, Any]:
    """
    Aggregate GNN Drug Nodes & QoQ Emerging Drug detection directly from signal_cache + drugs.
    """
    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    qf = resolve_signal_quarter_filter(db, q_clean)
    prev_qf = _previous_quarter_key(db, qf)

    where_sql, params = _build_edge_filter_clauses(qf, ag, signal_only=False, search=search)

    base_cte = f"""
        WITH drug_agg AS (
            SELECT
                sc.quarter_filter,
                sc.age_group,
                sc.drugname_normalized AS drug_node,
                COUNT(DISTINCT sc.pt_term) AS adr_degree,
                COUNT(*) FILTER (WHERE {GRAPH_SIGNAL_SQL}) AS red_signal_edges,
                COUNT(*) FILTER (WHERE COALESCE(sc.is_signal, FALSE) = TRUE) AS strict_signal_edges,
                SUM(sc.n11) AS total_n11_links,
                STRING_AGG(sc.pt_term || ' (' || sc.n11 || ')', ' | ' ORDER BY sc.n11 DESC, sc.pt_term ASC) AS all_adrs
            FROM signal_cache sc
            WHERE {where_sql}
            GROUP BY sc.quarter_filter, sc.age_group, sc.drugname_normalized
        )
    """

    total = int(db.execute(text(f"{base_cte} SELECT COUNT(*) FROM drug_agg"), params).scalar() or 0)
    fetch_params = dict(params)
    lim_sql = ""
    if limit is not None:
        fetch_params["lim"] = limit
        fetch_params["off"] = offset
        lim_sql = "LIMIT :lim OFFSET :off"

    if prev_qf:
        fetch_params["prev_qf"] = prev_qf
        age_prev_sql = "AND age_group = :age_group" if ag != "ALL" else ""
        rows_sql = f"""
            {base_cte},
            prev_drug AS (
                SELECT age_group, drugname_normalized, SUM(n11) AS prev_n11
                FROM signal_cache
                WHERE quarter_filter = :prev_qf {age_prev_sql}
                GROUP BY age_group, drugname_normalized
            )
            SELECT d.*, COALESCE(p.prev_n11, 0) AS prev_quarter_n11
            FROM drug_agg d
            LEFT JOIN prev_drug p
              ON p.drugname_normalized = d.drug_node AND p.age_group = d.age_group
            ORDER BY d.red_signal_edges DESC, d.total_n11_links DESC, d.drug_node ASC
            {lim_sql}
        """
    else:
        rows_sql = f"""
            {base_cte}
            SELECT d.*, NULL::INTEGER AS prev_quarter_n11
            FROM drug_agg d
            ORDER BY d.red_signal_edges DESC, d.total_n11_links DESC, d.drug_node ASC
            {lim_sql}
        """

    rows = db.execute(text(rows_sql), fetch_params).mappings().all()
    drug_names = sorted({str(r["drug_node"]) for r in rows})
    role_map, rxcui_map = _fetch_drug_metadata_map(db, q_clean, qf, ag, drug_names)

    hubs: list[dict[str, Any]] = []
    for r in rows:
        dname = str(r["drug_node"])
        cur_n11 = int(r["total_n11_links"] or 0)
        prev_n11 = r["prev_quarter_n11"]
        rc = role_map.get(dname, {})

        if prev_qf is None or prev_n11 is None:
            qoq = None
            cat = "Pooled Hub" if q_clean in ("ALL", "5YR_POOLED") or q_clean.endswith("_ALL") else "Initial Quarter"
        else:
            pn = int(prev_n11)
            if pn == 0:
                qoq = None
                cat = "NEW Drug in Quarter"
            else:
                qoq = round(((cur_n11 - pn) / pn) * 100.0, 1)
                if qoq >= 50.0 and cur_n11 >= 5:
                    cat = "Fast-Rising (+50%+)"
                else:
                    cat = "Established Hub"

        top_adrs_list = str(r["all_adrs"] or "").split(" | ")[:5]
        hubs.append({
            "quarter_filter": str(r["quarter_filter"]),
            "age_group": str(r["age_group"]),
            "drug_node": dname,
            "rxcui": rxcui_map.get(dname, "—"),
            "adr_degree": int(r["adr_degree"] or 0),
            "red_signal_edges": int(r["red_signal_edges"] or 0),
            "strict_signal_edges": int(r["strict_signal_edges"] or 0),
            "total_n11_links": cur_n11,
            "prev_quarter_n11": int(prev_n11) if prev_n11 is not None else None,
            "qoq_growth_pct": qoq,
            "role_ps": rc.get("PS", 0),
            "role_ss": rc.get("SS", 0),
            "role_c": rc.get("C", 0),
            "role_i": rc.get("I", 0),
            "emerging_category": cat,
            "top_linked_adrs": " | ".join(top_adrs_list),
        })

    return {
        "quarter": q_clean,
        "quarter_filter": qf,
        "prev_quarter_filter": prev_qf,
        "age_group": ag,
        "total": total,
        "hubs": hubs,
    }


def get_in_session_hanconv_predictions(quarter: str, age_group: str, top_k: int = 50) -> dict[str, Any]:
    """Read live HANConv novel link predictions if trained for this quarter & band in session."""
    if "app.gnn.trainer" not in sys.modules:
        return {"has_live_models": False, "models": [], "predictions": []}

    from app.gnn.predictor import predict_novel_links
    from app.gnn.trainer import trained_models, training_status

    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    target_bands = AGE_BANDS if ag == "ALL" else (ag,)

    preds: list[dict[str, Any]] = []
    model_metrics: list[dict[str, Any]] = []

    for band in target_bands:
        # Match exact quarter key first, then fallback to ALL key if available
        candidate_keys = [f"{band}_{q_clean}"]
        if q_clean != "ALL":
            candidate_keys.append(f"{band}_ALL")
        matched_key = next((k for k in candidate_keys if k in trained_models), None)
        if not matched_key:
            continue

        st = training_status.get(matched_key, {})
        model_metrics.append({
            "model_key": matched_key,
            "age_group": band,
            "test_auc": st.get("test_auc"),
            "best_val_auc": st.get("best_val_auc"),
            "n_drugs": st.get("n_drugs"),
            "n_adrs": st.get("n_adrs"),
            "n_edges": st.get("n_edges"),
            "epochs": st.get("epochs"),
        })
        per_band_k = top_k if len(target_bands) == 1 else max(15, top_k // len(target_bands))
        for p in predict_novel_links(matched_key, top_k=per_band_k):
            preds.append({
                "drug": p["drug"],
                "adr": p["adr"],
                "confidence": p["confidence"],
                "age_group": band,
                "model_key": matched_key,
            })

    preds.sort(key=lambda x: x["confidence"], reverse=True)
    return {
        "has_live_models": len(model_metrics) > 0,
        "models": model_metrics,
        "predictions": preds[:top_k],
    }


def get_gnn_records_summary(db, quarter: str, age_group: str = "ALL") -> dict[str, Any]:
    """Return GNN graph & emerging drug summary KPIs for the selected quarter and band."""
    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    qf = resolve_signal_quarter_filter(db, q_clean)
    prev_qf = _previous_quarter_key(db, qf)

    where_sql, params = _build_edge_filter_clauses(qf, ag)
    agg = db.execute(
        text(f"""
            SELECT
                COUNT(*) AS total_edges,
                COUNT(DISTINCT sc.drugname_normalized) AS drug_nodes,
                COUNT(DISTINCT sc.pt_term) AS adr_nodes,
                COUNT(*) FILTER (WHERE {GRAPH_SIGNAL_SQL}) AS red_signal_edges,
                COUNT(*) FILTER (WHERE COALESCE(sc.is_signal, FALSE) = TRUE) AS strict_4gate_signals,
                COALESCE(SUM(sc.n11), 0) AS total_co_reports
            FROM signal_cache sc
            WHERE {where_sql}
        """),
        params,
    ).mappings().first()

    # Exact visual subgraph counts (Top 500 matching Sigma.js GNN Network view when single band chosen)
    vis = db.execute(
        text(f"""
            WITH top500 AS (
                SELECT sc.drugname_normalized, sc.pt_term,
                       CASE WHEN {GRAPH_SIGNAL_SQL} THEN 1 ELSE 0 END AS is_red
                FROM signal_cache sc
                WHERE {where_sql}
                ORDER BY sc.n11 DESC, sc.drugname_normalized ASC, sc.pt_term ASC
                LIMIT 500
            )
            SELECT
                COUNT(*) AS visual_edges,
                COUNT(DISTINCT drugname_normalized) AS visual_drug_nodes,
                COUNT(DISTINCT pt_term) AS visual_adr_nodes,
                COALESCE(SUM(is_red), 0) AS visual_red_edges
            FROM top500
        """),
        params,
    ).mappings().first()

    new_drugs = 0
    fast_rising = 0
    if prev_qf:
        age_prev_sql = "AND age_group = :age_group" if ag != "ALL" else ""
        emg = db.execute(
            text(f"""
                WITH cur_d AS (
                    SELECT sc.age_group, sc.drugname_normalized, SUM(sc.n11) AS cur_n11
                    FROM signal_cache sc
                    WHERE {where_sql}
                    GROUP BY sc.age_group, sc.drugname_normalized
                ),
                prev_d AS (
                    SELECT age_group, drugname_normalized, SUM(n11) AS prev_n11
                    FROM signal_cache
                    WHERE quarter_filter = :prev_qf {age_prev_sql}
                    GROUP BY age_group, drugname_normalized
                )
                SELECT
                    COUNT(*) FILTER (WHERE COALESCE(p.prev_n11, 0) = 0) AS new_drugs,
                    COUNT(*) FILTER (WHERE COALESCE(p.prev_n11, 0) > 0 AND c.cur_n11 >= p.prev_n11 * 1.5 AND c.cur_n11 >= 5) AS fast_rising
                FROM cur_d c
                LEFT JOIN prev_d p ON p.drugname_normalized = c.drugname_normalized AND p.age_group = c.age_group
            """),
            {**params, "prev_qf": prev_qf},
        ).mappings().first()
        new_drugs = int(emg["new_drugs"] or 0)
        fast_rising = int(emg["fast_rising"] or 0)

    han_info = get_in_session_hanconv_predictions(q_clean, ag, top_k=30)

    return {
        "quarter": q_clean,
        "quarter_filter": qf,
        "prev_quarter_filter": prev_qf,
        "age_group": ag,
        "total_edges": int(agg["total_edges"] or 0),
        "drug_nodes": int(agg["drug_nodes"] or 0),
        "adr_nodes": int(agg["adr_nodes"] or 0),
        "red_signal_edges": int(agg["red_signal_edges"] or 0),
        "strict_4gate_signals": int(agg["strict_4gate_signals"] or 0),
        "total_co_reports": int(agg["total_co_reports"] or 0),
        "visual_edges": int(vis["visual_edges"] or 0),
        "visual_drug_nodes": int(vis["visual_drug_nodes"] or 0),
        "visual_adr_nodes": int(vis["visual_adr_nodes"] or 0),
        "visual_red_edges": int(vis["visual_red_edges"] or 0),
        "new_emerging_drugs": new_drugs,
        "fast_rising_drugs": fast_rising,
        "han_live_models": han_info["models"],
        "han_predictions_count": len(han_info["predictions"]),
    }


def fetch_paginated_gnn_edges(
    db,
    quarter: str,
    age_group: str = "ALL",
    graph_mode: str = "visual500",
    signal_only: bool = False,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    page_size = max(10, min(page_size, 250))

    # Fetch exact total count first, then single paginated slice
    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    gm = _sanitize_graph_mode(graph_mode)
    qf = resolve_signal_quarter_filter(db, q_clean)
    where_sql, params = _build_edge_filter_clauses(qf, ag, signal_only=signal_only, search=search)

    raw_total = int(db.execute(text(f"SELECT COUNT(*) FROM signal_cache sc WHERE {where_sql}"), params).scalar() or 0)
    effective_total = min(raw_total, 500) if (gm == "visual500" and not search and not signal_only) else raw_total
    total_pages = max(1, (effective_total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size

    res = _load_gnn_edge_dataset(
        db, q_clean, ag, graph_mode=gm, signal_only=signal_only, search=search, limit=page_size, offset=offset
    )
    res["page"] = page
    res["page_size"] = page_size
    res["total_pages"] = total_pages
    return res


def fetch_paginated_gnn_emerging(
    db,
    quarter: str,
    age_group: str = "ALL",
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    page_size = max(10, min(page_size, 250))
    q_clean = _sanitize_quarter_input(quarter)
    ag = _sanitize_age_group(age_group)
    qf = resolve_signal_quarter_filter(db, q_clean)
    where_sql, params = _build_edge_filter_clauses(qf, ag, signal_only=False, search=search)

    total = int(
        db.execute(
            text(f"SELECT COUNT(*) FROM (SELECT 1 FROM signal_cache sc WHERE {where_sql} GROUP BY sc.quarter_filter, sc.age_group, sc.drugname_normalized) t"),
            params,
        ).scalar()
        or 0
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size

    res = _load_gnn_emerging_drugs(db, q_clean, ag, search=search, limit=page_size, offset=offset)
    res["page"] = page
    res["page_size"] = page_size
    res["total_pages"] = total_pages
    return res


# ═════════════════════════════════════════════════════════════════════════════
# CSV, Multi-Sheet Excel (.xlsx), and A3 / A4 PDF Graph Report Exports
# ═════════════════════════════════════════════════════════════════════════════

def build_gnn_csv_bytes(
    db,
    quarter: str,
    age_group: str,
    graph_mode: str,
    signal_only: bool,
    search: Optional[str],
) -> bytes:
    data = _load_gnn_edge_dataset(db, quarter, age_group, graph_mode=graph_mode, signal_only=signal_only, search=search)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(EDGE_COLUMNS)
    for row in data["records"]:
        writer.writerow(["" if row[k] is None else str(row[k]) for k in EDGE_COLUMNS])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def build_gnn_xlsx_bytes(
    db,
    quarter: str,
    age_group: str,
    graph_mode: str,
    signal_only: bool,
    search: Optional[str],
) -> bytes:
    edges_data = _load_gnn_edge_dataset(db, quarter, age_group, graph_mode=graph_mode, signal_only=signal_only, search=search)
    hubs_data = _load_gnn_emerging_drugs(db, quarter, age_group, search=search)
    han_data = get_in_session_hanconv_predictions(quarter, age_group, top_k=50)

    wb = Workbook(write_only=True)
    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    hdr_align = Alignment(horizontal="left", vertical="center")

    def _write_sheet(title: str, cols: list[str], rows: list[dict[str, Any]], widths: dict[str, int]):
        ws = wb.create_sheet(title=title)
        for idx, c in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(idx)].width = widths.get(c, 15)
        ws.freeze_panes = "A2"
        hdr_cells = []
        for c in cols:
            cell = WriteOnlyCell(ws, value=c)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = hdr_align
            hdr_cells.append(cell)
        ws.append(hdr_cells)
        for r in rows:
            ws.append(["" if r.get(c) is None else r.get(c) for c in cols])

    _write_sheet(
        "GNN_Graph_Edges",
        EDGE_COLUMNS,
        edges_data["records"],
        {"drug_node": 28, "adr_node": 32, "emerging_status": 22, "graph_edge_type": 20},
    )
    _write_sheet(
        "Emerging_Drug_Hubs",
        HUB_COLUMNS,
        hubs_data["hubs"],
        {"drug_node": 28, "emerging_category": 22, "top_linked_adrs": 48},
    )
    if han_data["predictions"]:
        han_cols = ["age_group", "drug", "adr", "confidence", "model_key"]
        _write_sheet(
            "HANConv_Novel_Links",
            han_cols,
            han_data["predictions"],
            {"drug": 28, "adr": 32, "model_key": 22},
        )

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _stamp_gnn_pdf_chrome(pdf_bytes: bytes, title_left: str, title_right: str) -> bytes:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total_pages = len(doc)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    ftr_left = "© 2026 PulseTech (ANC-031) · Indian Copyright Reg. SW-2026024546 · MIT Vishwaprayag University"

    for i in range(total_pages):
        page = doc[i]
        rect = page.rect
        w, h = rect.width, rect.height
        page.draw_line(fitz.Point(8 * 2.8346, 11.2 * 2.8346), fitz.Point(w - 8 * 2.8346, 11.2 * 2.8346), color=(0.79, 0.83, 0.88), width=0.5)
        page.insert_text(fitz.Point(8 * 2.8346, 9.2 * 2.8346), title_left, fontname="helv", fontsize=7.0, color=(0.24, 0.14, 0.56))
        page.insert_textbox(fitz.Rect(w * 0.45, 4.5 * 2.8346, w - 8 * 2.8346, 11.0 * 2.8346), title_right, fontname="helv", fontsize=6.8, color=(0.30, 0.36, 0.45), align=fitz.TEXT_ALIGN_RIGHT)
        page.draw_line(fitz.Point(8 * 2.8346, h - 8.5 * 2.8346), fitz.Point(w - 8 * 2.8346, h - 8.5 * 2.8346), color=(0.79, 0.83, 0.88), width=0.5)
        page.insert_text(fitz.Point(8 * 2.8346, h - 4.5 * 2.8346), ftr_left, fontname="helv", fontsize=6.5, color=(0.39, 0.45, 0.55))
        page.insert_textbox(
            fitz.Rect(w * 0.5, h - 7.8 * 2.8346, w - 8 * 2.8346, h - 2.0 * 2.8346),
            f"Generated {now_str} | Page {i + 1} of {total_pages:,}",
            fontname="helv", fontsize=6.8, color=(0.15, 0.20, 0.30), align=fitz.TEXT_ALIGN_RIGHT,
        )
    out = doc.tobytes(deflate=True)
    doc.close()
    return out


def build_gnn_pdf_bytes(
    db,
    quarter: str,
    age_group: str = "ALL",
    paper: str = "A3",
    graph_mode: str = "visual500",
    signal_only: bool = False,
    search: Optional[str] = None,
) -> bytes:
    """
    Generate publication-ready A3 or A4 Landscape PDF containing:
      1. GNN Graph Architecture & Quarter Audit Summary KPI Strip
      2. Section 1 — Drug-ADR Graph Edges (signal_cache + PS/SS/C/I roles + 4 statistical gates + emerging QoQ trend)
      3. Section 2 — Emerging Drugs & GNN Drug Hub Summary (Top 150 hubs / new-in-quarter flags)
      4. Section 3 — Live HANConv Novel Unreported Candidates (when trained in session)
    """
    paper_up = paper.upper()
    if paper_up not in VALID_PAPERS:
        raise ValueError(f"Unsupported paper format: {paper}")

    summary = get_gnn_records_summary(db, quarter, age_group)
    # Include all edges up to 25,000 rows (covers every quarter & year 100% with zero truncation)
    edge_limit = 5000 if (graph_mode == "all" and summary["total_edges"] > 25000) else None
    edges_data = _load_gnn_edge_dataset(
        db, quarter, age_group, graph_mode=graph_mode, signal_only=signal_only, search=search, limit=edge_limit, offset=0
    )
    hub_limit = 500 if summary["drug_nodes"] > 2500 else None
    hubs_data = _load_gnn_emerging_drugs(db, quarter, age_group, search=search, limit=hub_limit, offset=0)
    han_data = get_in_session_hanconv_predictions(quarter, age_group, top_k=50)

    pagesize = landscape(A3) if paper_up == "A3" else landscape(A4)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=pagesize, leftMargin=8 * mm, rightMargin=8 * mm, topMargin=14 * mm, bottomMargin=11 * mm,
        title=f"PulseTech GNN Cleaned Records — {summary['quarter']} ({paper_up})",
    )

    story: list[Any] = []
    title_st = ParagraphStyle("gt", fontName="Helvetica-Bold", fontSize=13 if paper_up == "A3" else 11, leading=16, textColor=colors.HexColor("#1E1B4B"))
    sub_st = ParagraphStyle("gs", fontName="Helvetica", fontSize=8.0 if paper_up == "A3" else 7.2, leading=10.5, textColor=colors.HexColor("#334155"))
    sec_st = ParagraphStyle("gsec", fontName="Helvetica-Bold", fontSize=10 if paper_up == "A3" else 9, leading=13, textColor=colors.HexColor("#312E81"))
    hdr_st = ParagraphStyle("gh", fontName="Helvetica-Bold", fontSize=6.0 if paper_up == "A3" else 5.8, leading=7.2, textColor=colors.white)
    cell_st = ParagraphStyle("gc", fontName="Helvetica", fontSize=5.8 if paper_up == "A3" else 5.5, leading=7.0, textColor=colors.HexColor("#0F172A"), splitLongWords=1)

    qf_label = summary["quarter_filter"]
    prev_label = summary["prev_quarter_filter"] or "Pooled/Baseline"
    story.append(Paragraph(
        f"PulseTech GNN Cleaned Graph & Emerging Drug Report — {escape(summary['quarter'])} ({escape(age_group)} Cohort · {paper_up} Landscape)",
        title_st,
    ))
    story.append(Paragraph(
        f"<b>Graph Schema:</b> HeteroData [Drug (blue circle), ADR (amber diamond), Cohort] · Edge Weight = ln(1 + n11) · "
        f"<b>Graph Source:</b> signal_cache ({escape(qf_label)}) + active FAERS drugs/demographics · "
        f"<b>QoQ Emerging Baseline:</b> vs {escape(prev_label)} · <b>Mode:</b> {'Top 500 Visual Graph' if graph_mode == 'visual500' else 'All Quarter Edges'}",
        sub_st,
    ))
    story.append(Spacer(1, 2.5 * mm))

    # Audit KPI Strip (8 columns)
    kpi_w = [w * mm for w in ([50, 50, 50, 50, 51, 51, 51, 51] if paper_up == "A3" else [35, 35, 35, 35, 35, 35, 35, 36])]
    kpi_hdr = ParagraphStyle("gkh", fontName="Helvetica-Bold", fontSize=6.8, leading=8.2, textColor=colors.white, alignment=1)
    kpi_val = ParagraphStyle("gkv", fontName="Helvetica-Bold", fontSize=8.5, leading=10, textColor=colors.HexColor("#0F172A"), alignment=1)
    kpi_tbl = Table([
        [Paragraph(lbl, kpi_hdr) for lbl in [
            "Total Edges", "Drug Nodes", "ADR Nodes", "Red Signal Edges", "Strict 4-Gate Signals", "New Emerging Drugs", "Fast-Rising (+50%)", "HANConv Novel"
        ]],
        [Paragraph(f"{val:,}", kpi_val) for val in [
            summary["total_edges"], summary["drug_nodes"], summary["adr_nodes"],
            summary["red_signal_edges"], summary["strict_4gate_signals"],
            summary["new_emerging_drugs"], summary["fast_rising_drugs"], summary["han_predictions_count"],
        ]],
    ], colWidths=kpi_w)
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#312E81")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#EEF2FF")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # ── Section 1: GNN Drug-ADR Graph Edges ────────────────────────────
    story.append(Paragraph(
        f"Section 1 — GNN Drug-ADR Graph Edges & Disproportionality Signals ({len(edges_data['records']):,} rows exported)",
        sec_st,
    ))
    story.append(Spacer(1, 1.5 * mm))

    if paper_up == "A3":
        # Exact 404.0 mm across 18 clean columns
        e_widths = [w * mm for w in [15, 20, 44, 17, 48, 13, 14, 24, 14, 16, 26, 15, 16, 26, 24, 14, 14, 44]]
        e_headers = [
            "quarter", "age_group", "drug_node", "rxcui", "adr_node", "n11", "ln(1+n)",
            "roles (PS/SS/C/I)", "PRR", "chi2", "ROR [95% CI]", "IC025", "EBGM/EB05",
            "graph_edge", "strict_gate", "prev_n11", "qoq_diff", "emerging_status",
        ]
    else:
        # Exact 281.0 mm across 12 readable columns for A4 Landscape
        e_widths = [w * mm for w in [14, 18, 36, 38, 12, 22, 18, 22, 20, 22, 23, 36]]
        e_headers = [
            "qtr", "cohort", "drug_node [RxCUI]", "adr_node (PT)", "n11", "roles PS/SS/C/I",
            "PRR / chi2", "ROR [95% CI]", "IC / IC025", "EBGM / EB05", "signal_status", "emerging_status",
        ]

    e_rows = [[Paragraph(escape(h), hdr_st) for h in e_headers]]
    e_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E1B4B")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 1.8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1.8),
    ]

    for idx, r in enumerate(edges_data["records"], 1):
        bg = colors.white if idx % 2 == 1 else colors.HexColor("#F8FAFC")
        roles_str = f"{r['role_ps']}/{r['role_ss']}/{r['role_c']}/{r['role_i']}"
        sig_color = "#B91C1C" if r["graph_edge_type"].startswith("Red") else "#3730A3"
        emg_color = "#047857" if "NEW" in r["emerging_status"] else ("#B45309" if "Surge" in r["emerging_status"] else "#334155")

        if paper_up == "A3":
            diff_str = "—" if r["prev_quarter_n11"] is None else f"{r['n11_count'] - r['prev_quarter_n11']:+d}"
            row_cells = [
                Paragraph(escape(r["quarter_filter"]), cell_st),
                Paragraph(escape(r["age_group"]), cell_st),
                Paragraph(f"<b>{escape(r['drug_node'])}</b>", cell_st),
                Paragraph(escape(r["rxcui"]), cell_st),
                Paragraph(escape(r["adr_node"]), cell_st),
                Paragraph(f"{r['n11_count']:,}", cell_st),
                Paragraph(f"{r['gnn_edge_weight']:.2f}", cell_st),
                Paragraph(escape(roles_str), cell_st),
                Paragraph(f"{r['prr']:.2f}", cell_st),
                Paragraph(f"{r['prr_chi2']:.1f}", cell_st),
                Paragraph(f"{r['ror']:.2f} [{r['ror_ci_lower']:.2f}-{r['ror_ci_upper']:.2f}]", cell_st),
                Paragraph(f"{r['ic025']:.2f}", cell_st),
                Paragraph(f"{r['ebgm']:.2f} / {r['eb05']:.2f}", cell_st),
                Paragraph(f"<font color='{sig_color}'><b>{escape(r['graph_edge_type'])}</b></font>", cell_st),
                Paragraph("TRUE" if r["strict_4gate_signal"] else "false", cell_st),
                Paragraph("—" if r["prev_quarter_n11"] is None else f"{r['prev_quarter_n11']:,}", cell_st),
                Paragraph(escape(diff_str), cell_st),
                Paragraph(f"<font color='{emg_color}'><b>{escape(r['emerging_status'])}</b></font>", cell_st),
            ]
        else:
            drug_lbl = f"<b>{escape(r['drug_node'])}</b> [{escape(r['rxcui'])}]"
            sig_lbl = f"<font color='{sig_color}'><b>{'RED' if r['graph_edge_type'].startswith('Red') else 'INDIGO'}</b></font> (4G:{'Y' if r['strict_4gate_signal'] else 'N'})"
            row_cells = [
                Paragraph(escape(r["quarter_filter"]), cell_st),
                Paragraph(escape(r["age_group"]), cell_st),
                Paragraph(drug_lbl, cell_st),
                Paragraph(escape(r["adr_node"]), cell_st),
                Paragraph(f"{r['n11_count']:,}", cell_st),
                Paragraph(escape(roles_str), cell_st),
                Paragraph(f"{r['prr']:.2f} / {r['prr_chi2']:.0f}", cell_st),
                Paragraph(f"{r['ror']:.2f} [{r['ror_ci_lower']:.2f}-{r['ror_ci_upper']:.2f}]", cell_st),
                Paragraph(f"{r['ic']:.2f} / {r['ic025']:.2f}", cell_st),
                Paragraph(f"{r['ebgm']:.2f} / {r['eb05']:.2f}", cell_st),
                Paragraph(sig_lbl, cell_st),
                Paragraph(f"<font color='{emg_color}'><b>{escape(r['emerging_status'])}</b></font>", cell_st),
            ]
        e_rows.append(row_cells)
        e_style.append(("BACKGROUND", (0, idx), (-1, idx), bg))

    e_tbl = Table(e_rows, colWidths=e_widths, repeatRows=1)
    e_tbl.setStyle(TableStyle(e_style))
    story.append(e_tbl)
    story.append(Spacer(1, 5 * mm))

    # ── Section 2: Emerging Drugs & GNN Drug Hub Summary ──────────────
    story.append(Paragraph(
        f"Section 2 — GNN Drug Nodes & Emerging Drug Hub Summary (Top {len(hubs_data['hubs']):,} drug hubs)",
        sec_st,
    ))
    story.append(Spacer(1, 1.5 * mm))

    if paper_up == "A3":
        # 404.0 mm exact
        h_widths = [w * mm for w in [16, 22, 46, 18, 18, 18, 18, 22, 22, 20, 30, 34, 122]]
        h_headers = [
            "quarter", "age_group", "drug_node", "rxcui", "adr_deg", "red_sig", "strict_4g",
            "total_n11", "prev_n11", "qoq_%", "roles (PS/SS/C/I)", "emerging_category", "top_connected_adrs (with n11)",
        ]
    else:
        # 281.0 mm exact
        h_widths = [w * mm for w in [16, 20, 38, 16, 16, 20, 20, 18, 24, 30, 63]]
        h_headers = [
            "quarter", "cohort", "drug_node [RxCUI]", "deg", "red_sig", "total_n11", "prev_n11", "qoq_%",
            "PS/SS/C/I", "emerging_category", "top_connected_adrs",
        ]

    h_rows = [[Paragraph(escape(h), hdr_st) for h in h_headers]]
    h_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#064E3B")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 1.8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1.8),
    ]

    for idx, hb in enumerate(hubs_data["hubs"], 1):
        bg = colors.white if idx % 2 == 1 else colors.HexColor("#F8FAFC")
        roles_str = f"{hb['role_ps']}/{hb['role_ss']}/{hb['role_c']}/{hb['role_i']}"
        qoq_str = "NEW" if (hb["emerging_category"].startswith("NEW")) else ("—" if hb["qoq_growth_pct"] is None else f"{hb['qoq_growth_pct']:+.1f}%")
        ec = "#047857" if "NEW" in hb["emerging_category"] else ("#B45309" if "Fast-Rising" in hb["emerging_category"] else "#334155")

        if paper_up == "A3":
            cells = [
                Paragraph(escape(hb["quarter_filter"]), cell_st),
                Paragraph(escape(hb["age_group"]), cell_st),
                Paragraph(f"<b>{escape(hb['drug_node'])}</b>", cell_st),
                Paragraph(escape(hb["rxcui"]), cell_st),
                Paragraph(f"{hb['adr_degree']:,}", cell_st),
                Paragraph(f"{hb['red_signal_edges']:,}", cell_st),
                Paragraph(f"{hb['strict_signal_edges']:,}", cell_st),
                Paragraph(f"{hb['total_n11_links']:,}", cell_st),
                Paragraph("—" if hb["prev_quarter_n11"] is None else f"{hb['prev_quarter_n11']:,}", cell_st),
                Paragraph(escape(qoq_str), cell_st),
                Paragraph(escape(roles_str), cell_st),
                Paragraph(f"<font color='{ec}'><b>{escape(hb['emerging_category'])}</b></font>", cell_st),
                Paragraph(escape(hb["top_linked_adrs"] or "—"), cell_st),
            ]
        else:
            cells = [
                Paragraph(escape(hb["quarter_filter"]), cell_st),
                Paragraph(escape(hb["age_group"]), cell_st),
                Paragraph(f"<b>{escape(hb['drug_node'])}</b> [{escape(hb['rxcui'])}]", cell_st),
                Paragraph(f"{hb['adr_degree']:,}", cell_st),
                Paragraph(f"{hb['red_signal_edges']:,}", cell_st),
                Paragraph(f"{hb['total_n11_links']:,}", cell_st),
                Paragraph("—" if hb["prev_quarter_n11"] is None else f"{hb['prev_quarter_n11']:,}", cell_st),
                Paragraph(escape(qoq_str), cell_st),
                Paragraph(escape(roles_str), cell_st),
                Paragraph(f"<font color='{ec}'><b>{escape(hb['emerging_category'])}</b></font>", cell_st),
                Paragraph(escape(hb["top_linked_adrs"] or "—"), cell_st),
            ]
        h_rows.append(cells)
        h_style.append(("BACKGROUND", (0, idx), (-1, idx), bg))

    h_tbl = Table(h_rows, colWidths=h_widths, repeatRows=1)
    h_tbl.setStyle(TableStyle(h_style))
    story.append(h_tbl)
    story.append(Spacer(1, 5 * mm))

    # ── Section 3: HANConv Live Novel Link Predictions ────────────────
    story.append(Paragraph("Section 3 — HANConv Unreported Drug-ADR Link Predictions (n11 = 0 Hypothesis Leads)", sec_st))
    story.append(Spacer(1, 1.5 * mm))
    if han_data["predictions"]:
        n_widths = [w * mm for w in ([26, 95, 115, 48, 120] if paper_up == "A3" else [24, 70, 88, 35, 64])]
        n_rows = [[Paragraph(escape(h), hdr_st) for h in ["age_group", "drug_node", "predicted_unreported_adr (PT)", "confidence", "model_key_&_basis"]]]
        for idx, pr in enumerate(han_data["predictions"], 1):
            n_rows.append([
                Paragraph(escape(pr["age_group"]), cell_st),
                Paragraph(f"<b>{escape(pr['drug'])}</b>", cell_st),
                Paragraph(escape(pr["adr"]), cell_st),
                Paragraph(f"<font color='#7E22CE'><b>{pr['confidence']*100:.2f}%</b></font>", cell_st),
                Paragraph(escape(pr["model_key"]), cell_st),
            ])
        n_tbl = Table(n_rows, colWidths=n_widths, repeatRows=1)
        n_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#581C87")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAF5FF")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]))
        story.append(n_tbl)
    else:
        story.append(Paragraph(
            "No live PediatricADRHAN session weights are currently in memory for this quarter/cohort. "
            "Click 'Score Live HANConv Predictions' on the GNN Cleaned Records tab (or train in GNN Network) "
            "and re-export to append real PyTorch Geometric n11=0 candidate links here. Sections 1 & 2 above contain 100% live PostgreSQL graph evidence.",
            sub_st,
        ))

    doc.build(story)
    title_left = f"PulseTech GNN Cleaned Records | {summary['quarter']} ({age_group} · Graph Scope: {graph_mode})"
    title_right = f"{paper_up} Landscape · Signal Edges + Emerging Drugs + HANConv Audit"
    return _stamp_gnn_pdf_chrome(buf.getvalue(), title_left, title_right)
