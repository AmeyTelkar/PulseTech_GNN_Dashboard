"""
Signals Router — compute, cache, and serve signal detection results.
Uses SYNC database session, serialized recomputation locks, and two-tier RAM + DB cache.
"""
from datetime import datetime
from decimal import Decimal
import threading
from fastapi import APIRouter, Query, Depends
from typing import Optional
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import get_sync_db
from app.core.cache import get_or_compute, invalidate_all_report_cache
from app.routers.utils import (
    POOLED_FILTER,
    build_quarter_filter,
    is_all_quarters,
    resolve_signal_quarter_filter,
)

router = APIRouter()

_RECOMPUTE_LOCKS_GUARD = threading.Lock()
_RECOMPUTE_LOCKS: dict[str, threading.Lock] = {}


def _get_recompute_lock(qf: str) -> threading.Lock:
    with _RECOMPUTE_LOCKS_GUARD:
        if qf not in _RECOMPUTE_LOCKS:
            _RECOMPUTE_LOCKS[qf] = threading.Lock()
        return _RECOMPUTE_LOCKS[qf]


def _serialize_signal_row(columns, row) -> dict:
    out = {}
    for col, val in zip(columns, row):
        if isinstance(val, Decimal):
            out[col] = float(val)
        elif isinstance(val, datetime):
            out[col] = val.isoformat()
        else:
            out[col] = val
    return out


@router.get("/compute")
def compute_signals(
    age_group: Optional[str] = Query(None),
    quarter: Optional[str] = Query(None),
    min_n: int = Query(3, ge=1),
    drug: Optional[str] = Query(None),
    adr: Optional[str] = Query(None),
    signal_only: bool = Query(False),
    limit: int = Query(100, le=5000),
    db: Session = Depends(get_sync_db),
):
    """Return signal_cache rows. If cache is empty, trigger recompute once under lock."""
    qf = resolve_signal_quarter_filter(db, quarter)

    def _run_query():
        lock = _get_recompute_lock(qf)
        with lock:
            cache_count = db.execute(
                text("SELECT COUNT(*) FROM signal_cache WHERE quarter_filter = :qf"),
                {"qf": qf},
            ).scalar() or 0
            if cache_count == 0:
                target_qf = POOLED_FILTER if is_all_quarters(quarter) else qf
                _recompute_signals(db, min_n, quarter_filter=target_qf)
                effective_qf = target_qf
            else:
                effective_qf = qf

        query = "SELECT * FROM signal_cache WHERE n11 >= :min_n AND quarter_filter = :qf"
        params = {"min_n": min_n, "qf": effective_qf}

        if age_group:
            ag_list = [ag.strip() for ag in age_group.split(",") if ag.strip()]
            if ag_list:
                placeholders = ", ".join([f":ag_{i}" for i in range(len(ag_list))])
                query += f" AND age_group IN ({placeholders})"
                for i, ag in enumerate(ag_list):
                    params[f"ag_{i}"] = ag
        if drug:
            query += " AND drugname_normalized ILIKE :drug"
            params["drug"] = f"%{drug}%"
        if adr:
            query += " AND pt_term ILIKE :adr"
            params["adr"] = f"%{adr}%"
        if signal_only:
            query += """ AND (
                (prr >= 2 AND prr_chi2 >= 4) OR
                (ror >= 2 AND ror_ci_lower > 1) OR
                (ic025 > 0) OR
                (eb05 > 2)
            )"""

        query += " ORDER BY n11 DESC LIMIT :limit"
        params["limit"] = limit

        result = db.execute(text(query), params)
        rows = result.fetchall()
        columns = list(result.keys())
        return [_serialize_signal_row(columns, row) for row in rows]

    # Cache non-search browse queries (including all default age-band / quarter tab switches)
    if not drug and not adr and limit <= 2000:
        c_key = f"sig:list:{qf}:{min_n}:{int(signal_only)}:{age_group or 'ALL'}:{limit}"
        return get_or_compute(c_key, _run_query)

    return _run_query()


@router.get("/top-drugs")
def top_drugs(
    age_group: Optional[str] = Query(None),
    quarter: Optional[str] = Query(None),
    limit: int = Query(20, le=100),
    db: Session = Depends(get_sync_db),
):
    """Top suspect drugs by report count for given age group."""
    cache_key = f"sig:top_drugs:{age_group or 'ALL'}:{quarter or 'ALL'}:{limit}"

    def _compute():
        query = """
            SELECT dr.drugname_normalized, COUNT(DISTINCT dr.primaryid) as report_count
            FROM drugs dr
            JOIN demographics d ON dr.primaryid = d.primaryid
            WHERE dr.role_cod = 'PS'
            AND dr.drugname_normalized IS NOT NULL
            AND dr.is_superseded = FALSE AND d.is_superseded = FALSE
        """
        params = {}
        if age_group:
            query += " AND d.age_group = :age_group"
            params["age_group"] = age_group

        q_filter, q_params = build_quarter_filter(quarter, "dr.")
        if q_filter:
            query += " " + q_filter
            params.update(q_params)
        query += " GROUP BY dr.drugname_normalized ORDER BY report_count DESC LIMIT :limit"
        params["limit"] = limit

        rows = db.execute(text(query), params).fetchall()
        return [{"drug": r[0], "report_count": int(r[1])} for r in rows]

    return get_or_compute(cache_key, _compute)


@router.post("/recompute")
def recompute_signals(
    quarter: Optional[str] = Query("ALL"),
    min_n: int = Query(3, ge=1),
    db: Session = Depends(get_sync_db),
):
    """Force-rebuild signal_cache dynamically for any quarter, year, or full corpus."""
    qf = POOLED_FILTER if (quarter is None or is_all_quarters(quarter)) else quarter
    lock = _get_recompute_lock(qf)
    with lock:
        if qf == POOLED_FILTER:
            db.execute(text("DELETE FROM signal_cache WHERE quarter_filter IN ('ALL_POOLED', '5YR_POOLED')"))
            db.commit()
        count = _recompute_signals(db, min_n, quarter_filter=qf)
        invalidate_all_report_cache(db)
    return {"status": "completed", "signals_computed": count, "quarter_filter": qf}


def _recompute_signals(db: Session, min_n: int = 3, quarter_filter: str = POOLED_FILTER) -> int:
    """Internal function to recompute all signals and populate cache."""
    import pandas as pd
    from psycopg2.extras import execute_values
    from app.analytics.signal_engine import compute_signals_for_age_group

    q_filter, q_params = build_quarter_filter(quarter_filter, "dem.")
    q_where = "AND dem.is_superseded = FALSE"
    if q_filter:
        q_where += " " + q_filter

    demo_result = db.execute(
        text(f"SELECT dem.primaryid, dem.age_group FROM demographics dem WHERE dem.age_group IS NOT NULL {q_where}"),
        q_params,
    )
    demo_df = pd.DataFrame(demo_result.fetchall(), columns=["primaryid", "age_group"])

    drug_result = db.execute(
        text(f"""SELECT dr.primaryid, dr.drugname_normalized, dr.role_cod
            FROM drugs dr
            JOIN demographics dem ON dr.primaryid = dem.primaryid
            WHERE dr.is_superseded = FALSE AND dr.role_cod = 'PS'
              AND dem.age_group IS NOT NULL {q_where}"""),
        q_params,
    )
    drug_df = pd.DataFrame(drug_result.fetchall(), columns=["primaryid", "drugname_normalized", "role_cod"])

    reac_result = db.execute(
        text(f"""SELECT r.primaryid, r.pt_term
            FROM reactions r
            JOIN demographics dem ON r.primaryid = dem.primaryid
            WHERE r.is_superseded = FALSE
              AND dem.age_group IS NOT NULL {q_where}"""),
        q_params,
    )
    reac_df = pd.DataFrame(reac_result.fetchall(), columns=["primaryid", "pt_term"])

    if demo_df.empty or drug_df.empty or reac_df.empty:
        return 0

    quarters = [
        r[0]
        for r in db.execute(
            text("SELECT DISTINCT source_quarter FROM demographics WHERE is_superseded = FALSE ORDER BY source_quarter")
        ).fetchall()
    ]

    db.execute(text("DELETE FROM signal_cache WHERE quarter_filter = :qf"), {"qf": quarter_filter})

    age_groups = sorted(demo_df["age_group"].dropna().unique().tolist())
    total_signals = 0
    flagged_signals = 0
    raw_conn = db.connection().connection
    cur = raw_conn.cursor()

    insert_sql = """
        INSERT INTO signal_cache (
            drugname_normalized, pt_term, age_group,
            n11, n1x, nx1, nxx, n10, n01, n00,
            prr, prr_ci_lower, prr_chi2,
            ror, ror_ci_lower, ror_ci_upper,
            ic, ic025, ebgm, eb05, is_signal,
            source_quarters, quarter_filter
        ) VALUES %s
        ON CONFLICT (drugname_normalized, pt_term, age_group, quarter_filter)
        DO UPDATE SET
            n11 = EXCLUDED.n11, n1x = EXCLUDED.n1x,
            nx1 = EXCLUDED.nx1, nxx = EXCLUDED.nxx,
            n10 = EXCLUDED.n10, n01 = EXCLUDED.n01, n00 = EXCLUDED.n00,
            prr = EXCLUDED.prr, prr_ci_lower = EXCLUDED.prr_ci_lower,
            prr_chi2 = EXCLUDED.prr_chi2,
            ror = EXCLUDED.ror, ror_ci_lower = EXCLUDED.ror_ci_lower,
            ror_ci_upper = EXCLUDED.ror_ci_upper,
            ic = EXCLUDED.ic, ic025 = EXCLUDED.ic025,
            ebgm = EXCLUDED.ebgm, eb05 = EXCLUDED.eb05,
            is_signal = EXCLUDED.is_signal,
            computed_at = NOW()
    """

    for ag in age_groups:
        print(f"  [SIGNAL] Computing signals for {ag} (filter={quarter_filter})...")
        signals = compute_signals_for_age_group(drug_df, reac_df, demo_df, ag, min_n)
        if not signals:
            continue

        rows_to_insert = [
            (
                s["drugname_normalized"], s["pt_term"], s["age_group"],
                s["n11"], s["n1x"], s["nx1"], s["nxx"], s["n10"], s["n01"], s["n00"],
                s.get("prr"), s.get("prr_ci_lower"), s.get("prr_chi2"),
                s.get("ror"), s.get("ror_ci_lower"), s.get("ror_ci_upper"),
                s.get("ic"), s.get("ic025"), s.get("ebgm"), s.get("eb05"),
                bool(s.get("is_signal", False)),
                quarters, quarter_filter,
            )
            for s in signals
        ]
        execute_values(cur, insert_sql, rows_to_insert, page_size=2000)
        total_signals += len(rows_to_insert)
        flagged_signals += sum(1 for s in signals if s.get("is_signal"))

    cur.close()
    db.commit()

    try:
        if not (is_all_quarters(quarter_filter) or str(quarter_filter).endswith("_ALL")):
            db.execute(
                text("UPDATE loaded_quarters SET signal_count = :cnt WHERE quarter = :q"),
                {"cnt": flagged_signals, "q": quarter_filter},
            )
            db.commit()
    except Exception:
        pass

    print(f"  [SIGNAL] Total: {flagged_signals} flagged signals across {total_signals} evaluated pairs (filter={quarter_filter})")
    return total_signals
