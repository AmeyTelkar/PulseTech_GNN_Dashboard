from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.database import get_sync_db
from app.core.cache import get_cached_report, set_cached_report, get_or_compute

router = APIRouter()


@router.get("/summary")
def get_report_summary(
    quarter: str | None = Query(None),
    age_group: str | None = Query(None),
    signal_limit: int = Query(50),
    db: Session = Depends(get_sync_db),
):
    # 1. Try cache first
    cached = get_cached_report(quarter, age_group)

    if not cached:
        # 2. Call stored procedure inside PostgreSQL
        result = db.execute(
            text("SELECT compute_faers_report(:quarter, :age_group)"),
            {"quarter": quarter, "age_group": age_group},
        ).scalar()
        cached = dict(result or {})
        # 3. Write to cache
        set_cached_report(quarter, age_group, cached)

    response_data = dict(cached)

    q_range = get_or_compute(
        "meta:quarter_range",
        lambda: _fetch_quarter_range(db),
    )

    response_data["filters"] = {
        "quarter": quarter or "ALL",
        "age_group": age_group or "All Age Groups",
        "quarter_range": q_range,
    }

    if "top_signals" in response_data and signal_limit > 0:
        response_data["top_signals"] = response_data["top_signals"][:signal_limit]

    return response_data


def _fetch_quarter_range(db: Session) -> str:
    row = db.execute(text(
        "SELECT MIN(quarter), MAX(quarter) FROM loaded_quarters"
    )).first()
    return f"{row[0]}-{row[1]}" if row and row[0] and row[1] else "All Loaded Quarters"
