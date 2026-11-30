import time
import os
import json
import threading
import logging
from typing import Any, Callable, Optional
from sqlalchemy import text

logger = logging.getLogger("pulsetech.cache")

CACHE_DIR = "report_cache_data"
REACTION_CACHE_DIR = "reaction_cache_data"
CACHE_TTL_SECONDS = 86400 * 7  # 7 days
API_CACHE_TTL_SECONDS = 86400 * 30  # 30 days (invalidated explicitly on data mutation)

for _d in (CACHE_DIR, REACTION_CACHE_DIR):
    if not os.path.exists(_d):
        os.makedirs(_d, exist_ok=True)

_MEM_LOCK = threading.RLock()
_MEM_CACHE: dict[str, tuple[float, Any]] = {}
_TABLE_ENSURED = False
_TABLE_LOCK = threading.Lock()


def ensure_api_cache_table(db=None) -> bool:
    """Create the PostgreSQL api_response_cache table if needed (idempotent)."""
    global _TABLE_ENSURED
    if _TABLE_ENSURED:
        return True
    with _TABLE_LOCK:
        if _TABLE_ENSURED:
            return True
        own_session = None
        try:
            if db is None:
                from app.database import sync_session_factory
                own_session = sync_session_factory()
                sess = own_session
            else:
                sess = db
            sess.execute(text("""
                CREATE TABLE IF NOT EXISTS api_response_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """))
            sess.commit()
            _TABLE_ENSURED = True
            return True
        except Exception as e:
            logger.warning(f"[cache] ensure_api_cache_table skipped: {e}")
            try:
                if own_session is not None:
                    own_session.rollback()
                elif db is not None:
                    db.rollback()
            except Exception:
                pass
            return False
        finally:
            if own_session is not None:
                own_session.close()


def _read_pg_cache(cache_key: str) -> Any:
    """Read cached JSON payload from PostgreSQL using an isolated session."""
    if not ensure_api_cache_table():
        return None
    from app.database import sync_session_factory
    sess = sync_session_factory()
    try:
        row = sess.execute(
            text("SELECT payload FROM api_response_cache WHERE cache_key = :k"),
            {"k": cache_key},
        ).first()
        return row[0] if row is not None else None
    except Exception as e:
        logger.debug(f"[cache] PG read miss/error for {cache_key}: {e}")
        return None
    finally:
        sess.close()


def _write_pg_cache(cache_key: str, data: Any) -> None:
    """Persist JSON payload into PostgreSQL api_response_cache using an isolated session."""
    if not ensure_api_cache_table():
        return
    from app.database import sync_session_factory
    sess = sync_session_factory()
    try:
        serialized = json.dumps(data, default=str)
        sess.execute(
            text("""
                INSERT INTO api_response_cache (cache_key, payload, updated_at)
                VALUES (:k, CAST(:p AS jsonb), NOW())
                ON CONFLICT (cache_key) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    updated_at = NOW()
            """),
            {"k": cache_key, "p": serialized},
        )
        sess.commit()
    except Exception as e:
        logger.warning(f"[cache] PG write failed for {cache_key}: {e}")
        try:
            sess.rollback()
        except Exception:
            pass
    finally:
        sess.close()


def get_mem_cache(cache_key: str, ttl: int = API_CACHE_TTL_SECONDS) -> Any:
    with _MEM_LOCK:
        entry = _MEM_CACHE.get(cache_key)
        if entry is not None:
            ts, val = entry
            if (time.time() - ts) < ttl:
                return val
            _MEM_CACHE.pop(cache_key, None)
    return None


def set_mem_cache(cache_key: str, data: Any) -> None:
    with _MEM_LOCK:
        _MEM_CACHE[cache_key] = (time.time(), data)


def get_or_compute(
    cache_key: str,
    compute_fn: Callable[[], Any],
    ttl: int = API_CACHE_TTL_SECONDS,
) -> Any:
    """
    Two-tier RAM + PostgreSQL JSONB cache for instant (<20 ms) dashboard tab reloads.
    Persisted across server restarts and invalidated explicitly on Step 13 upload/dedup/recompute.
    """
    hit = get_mem_cache(cache_key, ttl=ttl)
    if hit is not None:
        return hit

    pg_hit = _read_pg_cache(cache_key)
    if pg_hit is not None:
        set_mem_cache(cache_key, pg_hit)
        return pg_hit

    data = compute_fn()
    set_mem_cache(cache_key, data)
    _write_pg_cache(cache_key, data)
    return data


def cache_key(quarter: str | None, age_group: str | None) -> str:
    q = quarter or "ALL"
    a = (age_group or "all").replace(" ", "_").replace("<", "lt").replace(">", "gt")
    return f"faers_report_{q}_{a}.json"


def get_cached_report(quarter, age_group) -> dict | None:
    mem_k = f"report:{quarter or 'ALL'}:{age_group or 'all'}"
    mem_hit = get_mem_cache(mem_k, ttl=CACHE_TTL_SECONDS)
    if mem_hit is not None:
        return mem_hit

    filename = cache_key(quarter, age_group)
    filepath = os.path.join(CACHE_DIR, filename)

    if os.path.exists(filepath):
        if (time.time() - os.path.getmtime(filepath)) < CACHE_TTL_SECONDS:
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                set_mem_cache(mem_k, data)
                return data
            except Exception:
                pass
    return None


def set_cached_report(quarter, age_group, data: dict):
    mem_k = f"report:{quarter or 'ALL'}:{age_group or 'all'}"
    set_mem_cache(mem_k, data)

    filename = cache_key(quarter, age_group)
    filepath = os.path.join(CACHE_DIR, filename)
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, default=str)
    except Exception as e:
        print(f"Failed to write cache to disk: {e}")


def invalidate_all_report_cache(db=None):
    """Call after new data upload, dedup, or signal recompute to clear RAM, disk, and DB caches."""
    global _TABLE_ENSURED
    with _MEM_LOCK:
        _MEM_CACHE.clear()

    for target_dir in (CACHE_DIR, REACTION_CACHE_DIR):
        if not os.path.exists(target_dir):
            continue
        for filename in os.listdir(target_dir):
            if filename.endswith(".json"):
                try:
                    os.remove(os.path.join(target_dir, filename))
                except Exception:
                    pass

    own_session = None
    try:
        if ensure_api_cache_table(db):
            if db is None:
                from app.database import sync_session_factory
                own_session = sync_session_factory()
                sess = own_session
            else:
                sess = db
            sess.execute(text("DELETE FROM api_response_cache"))
            sess.commit()
    except Exception as e:
        logger.warning(f"[cache] Failed to clear api_response_cache: {e}")
        try:
            if own_session is not None:
                own_session.rollback()
        except Exception:
            pass
    finally:
        if own_session is not None:
            own_session.close()
