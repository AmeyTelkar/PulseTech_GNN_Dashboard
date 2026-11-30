"""
Demographics Router — age pyramid, country distribution, summary stats.
Uses SYNC database session and two-tier RAM + DB JSONB cache for instant tab reloads.
"""
from fastapi import APIRouter, Query, Depends
from typing import Optional
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import get_sync_db
from app.core.cache import get_or_compute
from app.routers.utils import build_quarter_filter, resolve_signal_quarter_filter

router = APIRouter()


def _build_where(quarter: Optional[str], extra: Optional[dict] = None, prefix: str = ""):
    """Build WHERE clause with is_superseded and optional quarter filter."""
    clauses = ["is_superseded = FALSE"]

    q_filter, params = build_quarter_filter(quarter, prefix)
    if q_filter:
        clauses.append(q_filter[4:])

    if extra:
        for k, v in extra.items():
            clauses.append(k)
            params.update(v)
    return " AND ".join(clauses), params


@router.get("/quarters")
def get_loaded_quarters(db: Session = Depends(get_sync_db)):
    """Return list of loaded quarters with live deduplicated patients and flagged signal counts."""
    def _compute():
        result = db.execute(text("""
            WITH demo_counts AS (
                SELECT source_quarter,
                       COUNT(*) FILTER (WHERE is_superseded = FALSE) AS active_patients,
                       COUNT(*) FILTER (WHERE is_superseded = TRUE) AS superseded_patients,
                       COUNT(*) AS raw_patients
                FROM demographics
                GROUP BY source_quarter
            ),
            signal_counts AS (
                SELECT quarter_filter,
                       COUNT(*) FILTER (WHERE is_signal = TRUE AND n11 >= 3) AS flagged_signals,
                       COUNT(*) AS candidate_pairs
                FROM signal_cache
                GROUP BY quarter_filter
            )
            SELECT lq.quarter, lq.quarter_label,
                   COALESCE(dc.active_patients, 0) AS active_patients,
                   lq.loaded_at,
                   COALESCE(sc.flagged_signals, 0) AS flagged_signals,
                   lq.gnn_trained,
                   COALESCE(dc.superseded_patients, 0) AS superseded_patients,
                   COALESCE(dc.raw_patients, 0) AS raw_patients,
                   COALESCE(sc.candidate_pairs, 0) AS candidate_pairs
            FROM loaded_quarters lq
            LEFT JOIN demo_counts dc ON dc.source_quarter = lq.quarter
            LEFT JOIN signal_counts sc ON sc.quarter_filter = lq.quarter
            ORDER BY lq.year DESC, lq.quarter_num DESC
        """))
        quarters = result.fetchall()
        return {
            "quarters": [
                {
                    "value": q[0],
                    "label": q[1],
                    "patients": int(q[2] or 0),
                    "loaded_at": str(q[3]) if q[3] else None,
                    "signals": int(q[4] or 0),
                    "gnn_trained": q[5],
                    "superseded": int(q[6] or 0),
                    "raw_patients": int(q[7] or 0),
                    "candidate_pairs": int(q[8] or 0),
                }
                for q in quarters
            ],
            "total_quarters": len(quarters),
        }

    return get_or_compute("demo:quarters", _compute)


@router.get("/years")
def get_loaded_years(db: Session = Depends(get_sync_db)):
    """Return per-year and pooled corpus summaries computed dynamically from live tables."""
    def _compute():
        pooled_qf = resolve_signal_quarter_filter(db, "ALL")
        result = db.execute(text("""
            WITH demo_by_q AS (
                SELECT source_quarter,
                       COUNT(*) FILTER (WHERE is_superseded = FALSE) AS active_patients,
                       COUNT(*) FILTER (WHERE is_superseded = TRUE) AS superseded_patients,
                       COUNT(*) AS raw_patients
                FROM demographics
                GROUP BY source_quarter
            ),
            sig_by_qf AS (
                SELECT quarter_filter,
                       COUNT(*) FILTER (WHERE is_signal = TRUE AND n11 >= 3) AS flagged_signals
                FROM signal_cache
                GROUP BY quarter_filter
            )
            SELECT lq.year,
                   array_agg(lq.quarter ORDER BY lq.quarter_num) AS quarters,
                   COALESCE(SUM(dq.active_patients), 0) AS total_patients,
                   COALESCE(MAX(sy.flagged_signals), SUM(sq.flagged_signals), 0) AS total_signals,
                   COUNT(*) AS quarter_count,
                   COALESCE(SUM(dq.raw_patients), 0) AS raw_patients,
                   COALESCE(SUM(dq.superseded_patients), 0) AS superseded_patients,
                   COALESCE(SUM(sq.flagged_signals), 0) AS quarter_signals_sum
            FROM loaded_quarters lq
            LEFT JOIN demo_by_q dq ON dq.source_quarter = lq.quarter
            LEFT JOIN sig_by_qf sq ON sq.quarter_filter = lq.quarter
            LEFT JOIN sig_by_qf sy ON sy.quarter_filter = CAST(lq.year AS TEXT) || '_ALL'
            GROUP BY lq.year
            ORDER BY lq.year DESC
        """))
        rows = result.fetchall()
        years = [
            {
                "year": int(r[0]),
                "label": str(r[0]),
                "quarters": r[1],
                "total_patients": int(r[2] or 0),
                "total_signals": int(r[3] or 0),
                "quarter_count": int(r[4] or 0),
                "raw_patients": int(r[5] or 0),
                "superseded": int(r[6] or 0),
                "quarter_signals_sum": int(r[7] or 0),
            }
            for r in rows
        ]

        pooled_row = db.execute(text("""
            SELECT COUNT(*) FILTER (WHERE is_signal = TRUE AND n11 >= 3) AS flagged,
                   COUNT(*) AS pairs
            FROM signal_cache
            WHERE quarter_filter = :qf
        """), {"qf": pooled_qf}).first()

        pooled_signals = int(pooled_row[0] or 0) if pooled_row else 0
        pooled_pairs = int(pooled_row[1] or 0) if pooled_row else 0
        if pooled_signals == 0 and years:
            pooled_signals = sum(y["total_signals"] for y in years)

        return {
            "years": years,
            "summary": {
                "total_patients": sum(y["total_patients"] for y in years),
                "raw_patients": sum(y["raw_patients"] for y in years),
                "superseded": sum(y["superseded"] for y in years),
                "pooled_signals": pooled_signals,
                "pooled_pairs": pooled_pairs,
                "pooled_quarter_filter": pooled_qf,
            },
        }

    return get_or_compute("demo:years", _compute)


@router.get("/age-pyramid")
def age_pyramid(
    quarter: Optional[str] = Query(None),
    db: Session = Depends(get_sync_db),
):
    """Return age_group x sex counts for building an age pyramid chart."""
    def _compute():
        query = """
            SELECT age_group, sex, COUNT(*) as count
            FROM demographics
            WHERE is_superseded = FALSE AND age_group IS NOT NULL
        """
        q_filter, params = build_quarter_filter(quarter)
        query += " " + q_filter + " GROUP BY age_group, sex ORDER BY age_group, sex"
        rows = db.execute(text(query), params).fetchall()
        return [{"age_group": r[0], "sex": r[1], "count": int(r[2])} for r in rows]

    return get_or_compute(f"demo:age_pyramid:{quarter or 'ALL'}", _compute)


@router.get("/country-dist")
def country_distribution(
    quarter: Optional[str] = Query(None),
    limit: int = Query(20, le=100),
    db: Session = Depends(get_sync_db),
):
    """Return top reporter countries by count."""
    def _compute():
        query = """
            SELECT reporter_country, COUNT(*) as count
            FROM demographics
            WHERE is_superseded = FALSE
            AND reporter_country IS NOT NULL AND reporter_country != ''
        """
        q_filter, params = build_quarter_filter(quarter)
        query += " " + q_filter + " GROUP BY reporter_country ORDER BY count DESC LIMIT :limit"
        params["limit"] = limit
        rows = db.execute(text(query), params).fetchall()
        return [{"country": r[0], "count": int(r[1])} for r in rows]

    return get_or_compute(f"demo:country_dist:{quarter or 'ALL'}:{limit}", _compute)


@router.get("/summary")
def demographics_summary(
    quarter: Optional[str] = Query(None),
    db: Session = Depends(get_sync_db),
):
    """Return aggregate demographic statistics."""
    def _compute():
        base_where = "WHERE is_superseded = FALSE"
        q_filter, params = build_quarter_filter(quarter)
        base_where += " " + q_filter

        total = int(db.execute(text(f"SELECT COUNT(*) FROM demographics {base_where}"), params).scalar() or 0)

        r_ag = db.execute(text(f"""
            SELECT age_group, COUNT(*) as count
            FROM demographics {base_where} AND age_group IS NOT NULL
            GROUP BY age_group ORDER BY count DESC
        """), params)
        age_groups = {row[0]: int(row[1]) for row in r_ag.fetchall()}

        r_sex = db.execute(text(f"""
            SELECT sex, COUNT(*) as count
            FROM demographics {base_where} AND sex IS NOT NULL
            GROUP BY sex
        """), params)
        sex_dist = {row[0]: int(row[1]) for row in r_sex.fetchall()}

        age_stats = db.execute(text(f"""
            SELECT AVG(age_years), MIN(age_years), MAX(age_years), COUNT(age_years),
                   PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY age_years)
            FROM demographics {base_where} AND age_years IS NOT NULL
        """), params).fetchone()

        quarters = [
            row[0]
            for row in db.execute(text(
                "SELECT quarter FROM loaded_quarters ORDER BY year, quarter_num"
            )).fetchall()
        ]

        return {
            "total_patients": total,
            "age_group_distribution": age_groups,
            "sex_distribution": sex_dist,
            "age_stats": {
                "mean": round(float(age_stats[0]), 2) if age_stats and age_stats[0] is not None else None,
                "median": round(float(age_stats[4]), 2) if age_stats and age_stats[4] is not None else None,
                "min": round(float(age_stats[1]), 2) if age_stats and age_stats[1] is not None else None,
                "max": round(float(age_stats[2]), 2) if age_stats and age_stats[2] is not None else None,
                "age_known_count": int(age_stats[3]) if age_stats and age_stats[3] is not None else 0,
            },
            "quarters_available": quarters,
            "active_quarter": quarter or "ALL",
        }

    return get_or_compute(f"demo:summary:{quarter or 'ALL'}", _compute)
