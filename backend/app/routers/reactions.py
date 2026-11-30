"""
Reactions Router — SOC heatmap, top PT terms, drug-ADR pairs.
Uses SYNC database session and unified two-tier RAM + PostgreSQL JSONB cache.
"""
from fastapi import APIRouter, Query, Depends
from typing import Optional
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import get_sync_db
from app.core.cache import get_or_compute
from app.routers.utils import build_quarter_filter, resolve_signal_quarter_filter

router = APIRouter()


@router.get("/top-pt")
def top_pt_terms(
    age_group: Optional[str] = Query(None),
    quarter: Optional[str] = Query(None),
    limit: int = Query(20, le=100),
    db: Session = Depends(get_sync_db),
):
    """Top preferred terms (ADRs) by report count."""
    cache_key = f"reac:top_pt:{age_group or 'ALL'}:{quarter or 'ALL'}:{limit}"

    def _compute():
        query = """
            SELECT r.pt_term, COUNT(*) as count
            FROM reactions r
            JOIN demographics d ON r.primaryid = d.primaryid
            WHERE r.pt_term IS NOT NULL
            AND r.is_superseded = FALSE AND d.is_superseded = FALSE
        """
        params = {}
        if age_group:
            query += " AND d.age_group = :age_group"
            params["age_group"] = age_group

        q_filter, q_params = build_quarter_filter(quarter, "r.")
        if q_filter:
            query += " " + q_filter
            params.update(q_params)

        query += " GROUP BY r.pt_term ORDER BY count DESC LIMIT :limit"
        params["limit"] = limit

        rows = db.execute(text(query), params).fetchall()
        return [{"pt_term": r[0], "count": int(r[1])} for r in rows]

    return get_or_compute(cache_key, _compute)


@router.get("/soc-heatmap")
def soc_heatmap(
    quarter: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_sync_db),
):
    """ADR counts by age_group x pt_term for heatmap visualization."""
    cache_key = f"reac:soc_heatmap:{quarter or 'ALL'}:{limit}"

    def _compute():
        top_query = """
            SELECT r.pt_term, COUNT(*) as cnt
            FROM reactions r
            JOIN demographics d ON r.primaryid = d.primaryid
            WHERE r.pt_term IS NOT NULL AND d.age_group IS NOT NULL
            AND r.is_superseded = FALSE AND d.is_superseded = FALSE
        """
        params = {}
        q_filter, q_params = build_quarter_filter(quarter, "r.")
        if q_filter:
            top_query += " " + q_filter
            params.update(q_params)

        top_query += " GROUP BY r.pt_term ORDER BY cnt DESC LIMIT :limit"
        params["limit"] = limit

        top_adrs = [r[0] for r in db.execute(text(top_query), params).fetchall()]
        if not top_adrs:
            return []

        heatmap_query = """
            SELECT d.age_group, r.pt_term, COUNT(*) as count
            FROM reactions r
            JOIN demographics d ON r.primaryid = d.primaryid
            WHERE r.pt_term = ANY(:top_adrs)
            AND d.age_group IS NOT NULL
            AND r.is_superseded = FALSE AND d.is_superseded = FALSE
        """
        adr_params = {"top_adrs": top_adrs}
        if q_filter:
            heatmap_query += " " + q_filter
            adr_params.update(q_params)
        heatmap_query += " GROUP BY d.age_group, r.pt_term ORDER BY d.age_group, count DESC"

        rows = db.execute(text(heatmap_query), adr_params).fetchall()
        return [{"age_group": r[0], "pt_term": r[1], "count": int(r[2])} for r in rows]

    return get_or_compute(cache_key, _compute)


@router.get("/drug-adr-pairs")
def drug_adr_pairs(
    age_group: Optional[str] = Query(None),
    quarter: Optional[str] = Query(None),
    min_count: int = Query(3, ge=1),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_sync_db),
):
    """Top drug-ADR co-occurrence pairs (Primary Suspect only)."""
    cache_key = f"reac:pairs:{age_group or 'ALL'}:{quarter or 'ALL'}:{min_count}:{limit}"

    def _compute():
        if min_count >= 3:
            qf = resolve_signal_quarter_filter(db, quarter)
            sc_check = db.execute(
                text("SELECT 1 FROM signal_cache WHERE quarter_filter = :qf LIMIT 1"),
                {"qf": qf},
            ).fetchone()
            if sc_check:
                sc_query = """
                    SELECT drugname_normalized, pt_term, age_group, n11
                    FROM signal_cache
                    WHERE quarter_filter = :qf AND n11 >= :min_count
                """
                sc_params = {"qf": qf, "min_count": min_count, "limit": limit}
                if age_group:
                    sc_query += " AND age_group = :age_group"
                    sc_params["age_group"] = age_group
                sc_query += " ORDER BY n11 DESC LIMIT :limit"
                rows = db.execute(text(sc_query), sc_params).fetchall()
                return [
                    {"drug": r[0], "adr": r[1], "age_group": r[2], "count": int(r[3])}
                    for r in rows
                ]

        query = """
            SELECT dr.drugname_normalized, r.pt_term, d.age_group, COUNT(*) as count
            FROM drugs dr
            JOIN reactions r ON dr.primaryid = r.primaryid
            JOIN demographics d ON dr.primaryid = d.primaryid
            WHERE dr.role_cod = 'PS'
            AND dr.drugname_normalized IS NOT NULL
            AND r.pt_term IS NOT NULL
            AND d.age_group IS NOT NULL
            AND dr.is_superseded = FALSE AND r.is_superseded = FALSE AND d.is_superseded = FALSE
        """
        params = {}
        if age_group:
            query += " AND d.age_group = :age_group"
            params["age_group"] = age_group

        q_filter, q_params = build_quarter_filter(quarter, "dr.")
        if q_filter:
            query += " " + q_filter
            params.update(q_params)
        query += """
            GROUP BY dr.drugname_normalized, r.pt_term, d.age_group
            HAVING COUNT(*) >= :min_count
            ORDER BY count DESC
            LIMIT :limit
        """
        params["min_count"] = min_count
        params["limit"] = limit

        rows = db.execute(text(query), params).fetchall()
        return [
            {"drug": r[0], "adr": r[1], "age_group": r[2], "count": int(r[3])}
            for r in rows
        ]

    return get_or_compute(cache_key, _compute)
