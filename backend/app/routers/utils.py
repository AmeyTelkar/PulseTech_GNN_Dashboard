"""
Shared utilities for routers.
"""
from typing import Optional
from sqlalchemy import text
from sqlalchemy.orm import Session

# Canonical pooled key stored for any multi-year/full-corpus ingestion (2021-2025, 2021-2026, etc.)
POOLED_FILTER = "ALL_POOLED"
# Read compatibility with existing historical snapshots labeled '5YR_POOLED'
LEGACY_POOLED_FILTERS = ("ALL_POOLED", "5YR_POOLED")


def is_all_quarters(quarter: Optional[str]) -> bool:
    """True when quarter selects the full pooled corpus across all loaded years."""
    return quarter in (None, "", "ALL", "ALL_POOLED", "5YR_POOLED")


def resolve_signal_quarter_filter(db: Session, quarter: Optional[str]) -> str:
    """
    Resolve quarter string to its signal_cache.quarter_filter key.
    Accepts any future year/quarter (e.g. '2026Q1', '2026_ALL') verbatim, and
    maps 'ALL' dynamically to whichever pooled key is currently populated.
    """
    if not is_all_quarters(quarter):
        return str(quarter)
    for cand in LEGACY_POOLED_FILTERS:
        hit = db.execute(
            text("SELECT 1 FROM signal_cache WHERE quarter_filter = :qf LIMIT 1"),
            {"qf": cand},
        ).fetchone()
        if hit:
            return cand
    return POOLED_FILTER


def build_quarter_filter(quarter: Optional[str] = None, prefix: str = "") -> tuple[str, dict]:
    """
    Builds the WHERE clause for quarter filtering.
    quarter = None / 'ALL' / 'ALL_POOLED' / '5YR_POOLED' -> no filter (all active data)
    quarter = '2026Q1'                                    -> specific quarter
    quarter = '2026_ALL'                                  -> all quarters in that year

    prefix: Optional table alias e.g., 'd.' or 'r.'
    """
    if is_all_quarters(quarter):
        return "", {}

    col = f"{prefix}source_quarter" if prefix else "source_quarter"

    if str(quarter).endswith("_ALL"):
        year = int(str(quarter).split("_")[0])
        return f"AND {col} IN (SELECT quarter FROM loaded_quarters WHERE year = :yr)", {"yr": year}

    return f"AND {col} = :quarter", {"quarter": quarter}
