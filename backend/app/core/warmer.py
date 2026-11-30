"""
Background cache warmer for instant (<20 ms) dashboard tab switching and post-upload readiness.
"""
import logging
import threading
from sqlalchemy import text
from app.database import sync_session_factory
from app.core.cache import (
    get_cached_report,
    set_cached_report,
    invalidate_all_report_cache,
)

logger = logging.getLogger("pulsetech.warmer")
_WARM_LOCK = threading.Lock()
AGE_BANDS = ("NEONATE", "INFANT", "CHILD", "ADOLESCENT")


def _warm_quarter_slice(db, quarter_param: str | None) -> None:
    """Warm core endpoints for a given quarter filter (None/'ALL', YYYY_ALL, or YYYYQn)."""
    from app.routers import demographics, reactions, outcomes, signals, gnn, reports

    q_api = quarter_param  # None for ALL pooled
    q_str = quarter_param or "ALL"

    demographics.demographics_summary(quarter=q_api, db=db)
    demographics.age_pyramid(quarter=q_api, db=db)
    demographics.country_distribution(quarter=q_api, limit=15, db=db)

    reactions.top_pt_terms(age_group=None, quarter=q_api, limit=20, db=db)
    reactions.soc_heatmap(quarter=q_api, limit=30, db=db)
    reactions.drug_adr_pairs(age_group=None, quarter=q_api, min_count=3, limit=50, db=db)

    outcomes.outcome_distribution(age_group=None, quarter=q_api, db=db)
    outcomes.severity_trend(age_group=None, quarter=q_api, db=db)
    outcomes.outcomes_by_drug(age_group=None, quarter=q_api, limit=15, db=db)

    signals.compute_signals(
        age_group=",".join(AGE_BANDS),
        quarter=q_str,
        min_n=3,
        drug=None,
        adr=None,
        signal_only=False,
        limit=1000,
        db=db,
    )

    for ag in AGE_BANDS:
        gnn.get_graph_data(age_group=ag, quarter=q_str, db=db)

    if not get_cached_report(q_api, None):
        result = db.execute(
            text("SELECT compute_faers_report(:quarter, :age_group)"),
            {"quarter": q_api, "age_group": None},
        ).scalar()
        if result:
            set_cached_report(q_api, None, dict(result))
        db.commit()


def prewarm_dashboard_and_reports_sync(extra_quarters: list[str] | None = None) -> None:
    """Warm all default ALL-corpus tabs, per-band slices, and all report summaries."""
    if not _WARM_LOCK.acquire(blocking=False):
        return
    db = sync_session_factory()
    try:
        from app.routers import demographics, reactions, outcomes

        # Global TopBar / Upload Hub metadata
        demographics.get_loaded_quarters(db=db)
        demographics.get_loaded_years(db=db)

        # Warm full pooled corpus (ALL) + per-age-band ADR/Outcome views
        _warm_quarter_slice(db, None)
        for ag in AGE_BANDS:
            reactions.top_pt_terms(age_group=ag, quarter=None, limit=20, db=db)
            reactions.drug_adr_pairs(age_group=ag, quarter=None, min_count=3, limit=50, db=db)
            outcomes.outcome_distribution(age_group=ag, quarter=None, db=db)
            outcomes.severity_trend(age_group=ag, quarter=None, db=db)
            outcomes.outcomes_by_drug(age_group=ag, quarter=None, limit=15, db=db)

        # Warm per-quarter and per-year report summaries (all-band)
        quarters = db.execute(
            text("SELECT quarter FROM loaded_quarters ORDER BY quarter")
        ).scalars().all()
        years = db.execute(
            text("SELECT DISTINCT year FROM loaded_quarters ORDER BY year")
        ).scalars().all()
        for q in [*quarters, *[f"{y}_ALL" for y in years]]:
            if not get_cached_report(q, None):
                result = db.execute(
                    text("SELECT compute_faers_report(:quarter, :age_group)"),
                    {"quarter": q, "age_group": None},
                ).scalar()
                if result:
                    set_cached_report(q, None, dict(result))
                db.commit()

        # Also warm newly ingested quarter & its year scope if supplied
        for q in (extra_quarters or []):
            try:
                _warm_quarter_slice(db, q)
            except Exception as exc:
                logger.warning(f"[warmer] Slice warm failed for {q}: {exc}")

        logger.info("[warmer] Dashboard & report caches ready.")
    except Exception as e:
        logger.error(f"[warmer] Pre-warm error: {e}")
    finally:
        db.close()
        _WARM_LOCK.release()


def warm_after_upload_async(quarter: str, year: int) -> None:
    """Recompute affected signal_cache scopes and warm caches after Step 13 Approve."""
    def _job():
        from app.routers.signals import _recompute_signals, _get_recompute_lock
        from app.routers.utils import POOLED_FILTER

        db = sync_session_factory()
        try:
            for qf in (quarter, f"{year}_ALL", POOLED_FILTER):
                lock = _get_recompute_lock(qf)
                with lock:
                    _recompute_signals(db, min_n=3, quarter_filter=qf)
            try:
                for tbl in ("demographics", "drugs", "reactions", "outcomes", "signal_cache", "loaded_quarters"):
                    db.execute(text(f"ANALYZE {tbl}"))
                db.commit()
            except Exception:
                db.rollback()
            invalidate_all_report_cache(db)
        except Exception as e:
            logger.error(f"[warmer] Post-upload recompute error: {e}")
        finally:
            db.close()

        prewarm_dashboard_and_reports_sync(extra_quarters=[quarter, f"{year}_ALL"])

    t = threading.Thread(target=_job, daemon=True, name=f"warm-{quarter}")
    t.start()
