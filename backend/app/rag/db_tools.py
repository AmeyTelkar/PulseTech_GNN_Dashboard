"""
Zero-Hallucination PostgreSQL Data & Cleaning-Lineage Tools for PulseTech RAG Copilot.
Reuses cleaned_dataset_exporter, gnn_records_exporter, and utils dynamically so all
currently loaded (2021Q1-2025Q4) AND future uploaded quarters (2026Q1+) work automatically.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cache import get_cached_report, get_or_compute, set_cached_report
from app.core.cleaned_dataset_exporter import (
    _fetch_enriched_by_pids,
    fetch_paginated_cleaned_records,
    get_quarter_dataset_summary,
)
from app.core.gnn_records_exporter import (
    fetch_paginated_gnn_emerging,
    get_gnn_records_summary,
)
from app.routers.utils import build_quarter_filter, resolve_signal_quarter_filter

logger = logging.getLogger("pulsetech.rag.db_tools")

OUTCOME_MAP = {
    "DE": ("Death", 7),
    "LT": ("Life-Threatening", 6),
    "HO": ("Hospitalization (Initial or Prolonged)", 5),
    "DS": ("Disability", 4),
    "CA": ("Congenital Anomaly", 3),
    "RI": ("Required Intervention", 2),
    "OT": ("Other Serious (Important Medical Event)", 1),
}

AGE_UNIT_DESC = {
    "DY": "days (/365.25 -> years)",
    "WK": "weeks (*7/365.25 -> years)",
    "MON": "months (/12 -> years)",
    "YR": "years (direct decimal)",
    "DEC": "decades (*10 -> years)",
    "HR": "hours (/8766 -> years)",
}


def get_system_inventory(db: Session) -> dict[str, Any]:
    """Return dynamic inventory of all quarters loaded in PostgreSQL (cached via get_or_compute)."""
    def _build():
        rows = db.execute(
            text("""
                SELECT quarter, quarter_label, year, pediatric_rows, superseded_rows,
                       drug_rows, reaction_rows, signal_count, gnn_trained
                FROM loaded_quarters
                ORDER BY quarter ASC
            """)
        ).mappings().all()

        quarters = []
        tot_active = 0
        tot_sup = 0
        tot_drugs = 0
        tot_reacs = 0
        for r in rows:
            pr = int(r["pediatric_rows"] or 0)
            sr = int(r["superseded_rows"] or 0)
            dr = int(r["drug_rows"] or 0)
            rr = int(r["reaction_rows"] or 0)
            tot_active += pr
            tot_sup += sr
            tot_drugs += dr
            tot_reacs += rr
            quarters.append({
                "quarter": r["quarter"],
                "year": int(r["year"]),
                "active_patients": pr,
                "superseded_removed": sr,
                "drug_rows": dr,
                "reaction_rows": rr,
                "signal_count": int(r["signal_count"] or 0),
                "gnn_trained": bool(r["gnn_trained"]),
            })

        # Use fast report_cache_data ALL summary first so zero full-table signal_cache scan occurs
        all_rep = get_cached_report(None, None) or {}
        pooled_signals = int((all_rep.get("summary") or {}).get("total_signals") or 0)
        if not pooled_signals:
            pooled_signals = int(
                db.execute(
                    text("SELECT COUNT(*) FROM signal_cache WHERE is_signal = TRUE AND quarter_filter IN ('ALL_POOLED','5YR_POOLED')")
                ).scalar() or 0
            )

        checkpoints = [
            {
                "age_group": c["age_group"],
                "val_auc": round(float(c["val_auc"]), 4) if c["val_auc"] is not None else None,
                "test_auc": round(float(c["test_auc"]), 4) if c["test_auc"] is not None else None,
                "epochs": c["epochs"],
            }
            for c in db.execute(
                text("SELECT age_group, val_auc, test_auc, epochs FROM gnn_checkpoints ORDER BY created_at DESC LIMIT 6")
            ).mappings().all()
        ]

        return {
            "quarters_loaded_count": len(quarters),
            "quarter_range": f"{quarters[0]['quarter']} to {quarters[-1]['quarter']}" if quarters else "None",
            "total_active_patients": tot_active,
            "total_superseded_removed": tot_sup,
            "total_active_drug_rows": tot_drugs,
            "total_active_reaction_rows": tot_reacs,
            "pooled_flagged_signals": pooled_signals,
            "quarters": quarters,
            "gnn_checkpoints": checkpoints,
        }

    return get_or_compute("rag:system_inventory:v1", _build)


def _explain_row_cleaning(
    rec: dict[str, Any],
    versions: list[dict[str, Any]],
    drug_details: list[dict[str, Any]],
    outcome_details: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build exact deterministic 13-Step Cleaning Lineage for one patient record."""
    steps: list[dict[str, str]] = []

    # Step 2: Deduplication
    n_vers = len(versions)
    ver_summary = ", ".join(
        f"v{v['caseversion']} (pid={v['primaryid']}, {v['source_quarter']}, {'superseded' if v['is_superseded'] else 'ACTIVE'})"
        for v in versions[:5]
    )
    if rec.get("is_superseded"):
        s2_txt = (
            f"Marked is_superseded=TRUE (caseversion={rec.get('caseversion')}, i_f_code={rec.get('i_f_code')}). "
            f"A newer follow-up version of caseid {rec.get('caseid')} superseded it across: {ver_summary}."
        )
    else:
        extra = f" (older superseded versions found across {n_vers} submissions: {ver_summary})" if n_vers > 1 else ""
        s2_txt = f"Retained as active canonical report (caseversion={rec.get('caseversion')}, i_f_code={rec.get('i_f_code')}){extra}."
    steps.append({"step": "Step 2 · Deduplication", "detail": s2_txt})

    # Steps 3, 4, 6: Age + ICH E11 Cohort
    age_raw = rec.get("age_raw")
    age_cod = rec.get("age_cod")
    age_yrs = rec.get("age_years")
    ag = rec.get("age_group") or "UNK"
    imp = bool(rec.get("is_age_imputed"))
    if imp:
        s34_txt = (
            f"Raw numeric age was absent/empty; pipeline imputed midpoint age_years={age_yrs} from age_grp metadata "
            f"(is_age_imputed=TRUE) and assigned ICH E11 band '{ag}'."
        )
    elif age_yrs is not None:
        unit_note = AGE_UNIT_DESC.get(str(age_cod or "").upper(), str(age_cod or "unit"))
        s34_txt = (
            f"Converted raw age={age_raw} {age_cod} via {unit_note} -> age_years={age_yrs}, "
            f"verified <18 years (Step 6 Pediatric Filter) -> classified ICH E11 '{ag}' (is_age_imputed=FALSE)."
        )
    else:
        s34_txt = (
            "Both numeric age and age_grp were blank in raw DEMO -> classified 'UNK' and retained cleanly in "
            "population denominators (Step 6 safeguard against >80% missing-age deletion)."
        )
    steps.append({"step": "Steps 3–6 · Age & ICH E11", "detail": s34_txt})

    # Step 5 & 7: Weight & Dates
    wt = rec.get("weight_kg")
    wt_note = f"weight_kg={wt} kg normalized" if wt is not None else "raw weight blank -> NULL preserved"
    dt_note = f"event_dt={rec.get('event_dt') or 'NULL'}, fda_dt={rec.get('fda_dt') or 'NULL'} (ISO-8601 verified)"
    steps.append({"step": "Steps 5 & 7 · Weight & Dates", "detail": f"{wt_note}; {dt_note}."})

    # Steps 9–10: Drugs & RxNorm
    if drug_details:
        ps_items = [d for d in drug_details if d["role_cod"] == "PS"]
        rx_matched = sum(1 for d in drug_details if d.get("rxcui"))
        sample_pairs = "; ".join(
            f"'{d['drugname_original']}' -> '{d['drugname_normalized']}' [RxCUI:{d['rxcui'] or 'fuzzy/none'}, {d['role_cod']}]"
            for d in (ps_items or drug_details)[:4]
        )
        s910_txt = (
            f"{len(drug_details)} active drug rows kept after removing val_vbm=2 and role_cod='DN' "
            f"({rx_matched}/{len(drug_details)} matched official RxCUI). Examples: {sample_pairs}."
        )
    else:
        s910_txt = "No non-superseded drug rows present after Step 9 (val_vbm=2 / DN removal)."
    steps.append({"step": "Steps 9–10 · RxNorm & Hygiene", "detail": s910_txt})

    # Step 11–13: Outcomes, Indications, Quarter Gate
    if outcome_details:
        out_str = ", ".join(
            f"{o['outc_cod']} ({OUTCOME_MAP.get(o['outc_cod'], ('Outcome', o['severity_score']))[0]}, sev={o['severity_score']})"
            for o in outcome_details
        )
    else:
        out_str = "No outcome codes reported (OUTC empty)"
    indi_str = rec.get("cleaned_indications") or "NULL (empty or stripped UNKNOWN/placeholder terms)"
    steps.append({
        "step": "Steps 11–13 · Outcomes, INDI & Quarter",
        "detail": (
            f"Outcomes scored: {out_str}. Indications: {indi_str}. "
            f"Approved & stamped source_quarter={rec.get('source_quarter')}."
        ),
    })

    return steps


def lookup_patient_lineage(db: Session, identifier: int) -> dict[str, Any] | None:
    """Look up any patient by primaryid OR caseid, returning full 27 columns + 13-step cleaning lineage."""
    matches = db.execute(
        text("""
            SELECT primaryid, caseid, caseversion, is_superseded, source_quarter
            FROM demographics
            WHERE primaryid = :ident OR caseid = :ident
            ORDER BY is_superseded ASC, caseversion DESC, primaryid DESC
            LIMIT 5
        """),
        {"ident": identifier},
    ).mappings().all()

    if not matches:
        return None

    best = matches[0]
    pid = int(best["primaryid"])
    cid = int(best["caseid"])

    versions: list[dict[str, Any]] = [
        dict(v)
        for v in db.execute(
            text("""
                SELECT primaryid, caseid, caseversion, i_f_code, fda_dt, source_quarter, is_superseded
                FROM demographics
                WHERE caseid = :cid
                ORDER BY caseversion DESC, primaryid DESC
                LIMIT 10
            """),
            {"cid": cid},
        ).mappings().all()
    ]
    for v in versions:
        if v.get("fda_dt") is not None:
            v["fda_dt"] = v["fda_dt"].isoformat()

    enriched = _fetch_enriched_by_pids(db, [pid]).get(pid)
    if not enriched:
        return None

    drug_details: list[dict[str, Any]] = [
        dict(r)
        for r in db.execute(
            text("""
                SELECT drug_seq, role_cod, drugname_original, drugname_normalized, rxcui, route, is_superseded
                FROM drugs
                WHERE primaryid = :pid
                ORDER BY drug_seq ASC
                LIMIT 20
            """),
            {"pid": pid},
        ).mappings().all()
    ]

    outcome_details: list[dict[str, Any]] = [
        dict(r)
        for r in db.execute(
            text("""
                SELECT outc_cod, severity_score
                FROM outcomes
                WHERE primaryid = :pid
                ORDER BY severity_score DESC
            """),
            {"pid": pid},
        ).mappings().all()
    ]

    lineage = _explain_row_cleaning(enriched, versions, drug_details, outcome_details)
    return {
        "queried_id": identifier,
        "matched_primaryid": pid,
        "matched_caseid": cid,
        "record_27_cols": enriched,
        "case_versions": versions,
        "drugs_detail": drug_details[:10],
        "outcomes_detail": outcome_details,
        "cleaning_lineage_13_steps": lineage,
    }


def query_quarter_overview(db: Session, quarter: str = "ALL") -> dict[str, Any]:
    """Return exact PostgreSQL counts, top suspect drugs, top ADRs, and outcome severity (<50ms via cache)."""
    def _compute_overview():
        summary = get_quarter_dataset_summary(db, quarter)
        rep_q = None if quarter in ("ALL", "", None) else quarter
        cached_rep = get_cached_report(rep_q, None)
        if not cached_rep:
            res = db.execute(
                text("SELECT compute_faers_report(:q, NULL)"),
                {"q": rep_q},
            ).scalar()
            cached_rep = dict(res or {})
            if cached_rep:
                set_cached_report(rep_q, None, cached_rep)

        top_drugs_raw = cached_rep.get("top_suspect_drugs") or cached_rep.get("top_drugs") or []
        top_adrs_raw = cached_rep.get("top_adverse_reactions") or cached_rep.get("top_reactions") or []
        outcomes_raw = cached_rep.get("outcomes") or []

        top_drugs = [
            {"drug": d.get("drug") or d.get("drugname_normalized"), "reports": int(d.get("count") or d.get("reports") or 0)}
            for d in top_drugs_raw[:5]
        ]
        top_adrs = [
            {"adr": a.get("adr") or a.get("pt_term"), "reports": int(a.get("count") or a.get("reports") or 0)}
            for a in top_adrs_raw[:5]
        ]
        outcomes = [
            {"outc_cod": o.get("outc_cod") or o.get("code"), "count": int(o.get("count") or 0)}
            for o in outcomes_raw[:7]
        ] if isinstance(outcomes_raw, list) else outcomes_raw

        return {
            "quarter_summary": summary,
            "top_suspect_drugs": top_drugs,
            "top_adverse_reactions": top_adrs,
            "outcomes_breakdown": outcomes,
        }

    return get_or_compute(f"rag:q_overview:{quarter}:v1", _compute_overview)


def query_signals_and_gnn(
    db: Session,
    term: Optional[str] = None,
    quarter: str = "ALL",
    age_group: Optional[str] = None,
) -> dict[str, Any]:
    """Query signal_cache (PRR/ROR/IC025/EB05) + GNN emerging hubs & checkpoints."""
    qf = resolve_signal_quarter_filter(db, quarter)
    sql = """
        SELECT drugname_normalized, pt_term, age_group, n11,
               ROUND(prr::numeric, 2) AS prr,
               ROUND(ror::numeric, 2) AS ror,
               ROUND(ror_ci_lower::numeric, 2) AS ror_ci_lower,
               ROUND(ic025::numeric, 2) AS ic025,
               ROUND(ebgm::numeric, 2) AS ebgm,
               ROUND(eb05::numeric, 2) AS eb05,
               is_signal
        FROM signal_cache
        WHERE quarter_filter = :qf
    """
    params: dict[str, Any] = {"qf": qf}
    if age_group and age_group != "ALL":
        sql += " AND age_group = :ag"
        params["ag"] = age_group
    if term:
        sql += " AND (drugname_normalized ILIKE :term OR pt_term ILIKE :term)"
        params["term"] = f"%{term.strip()}%"
    else:
        sql += " AND is_signal = TRUE"
    sql += " ORDER BY n11 DESC, COALESCE(prr, 0) DESC LIMIT 8"

    rows = [dict(r) for r in db.execute(text(sql), params).mappings().all()]
    for r in rows:
        for k in ("prr", "ror", "ror_ci_lower", "ic025", "ebgm", "eb05"):
            if r.get(k) is not None:
                r[k] = float(r[k])

    gnn_summary = None
    emerging = []
    try:
        q_gnn = "ALL" if quarter in ("ALL", "ALL_POOLED", "5YR_POOLED", None) else quarter
        ag_gnn = age_group if age_group in ("NEONATE", "INFANT", "CHILD", "ADOLESCENT") else "CHILD"
        gnn_summary = get_gnn_records_summary(db, quarter=q_gnn, age_group=ag_gnn)
        emg_res = fetch_paginated_gnn_emerging(
            db, quarter=q_gnn, age_group=ag_gnn, search=term, page=1, page_size=5
        )
        emerging = emg_res.get("rows", [])
    except Exception as exc:
        logger.debug(f"GNN summary skip for {quarter}: {exc}")

    return {
        "quarter_filter_used": qf,
        "signals": rows,
        "gnn_summary": gnn_summary,
        "top_emerging_hubs": emerging,
    }


def search_patient_records(
    db: Session,
    quarter: str = "2021Q1",
    scope: str = "resolved",
    search: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch matching sample rows cleanly using tab 8's 2-phase keyset pagination helper."""
    return fetch_paginated_cleaned_records(
        db=db,
        quarter=quarter,
        scope=scope,
        search=search,
        sort_by="primaryid",
        sort_dir="asc",
        page=1,
        page_size=5,
    )
