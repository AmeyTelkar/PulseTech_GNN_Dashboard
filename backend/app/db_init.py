"""
Idempotent PostgreSQL schema and stored-procedure initialization (MIT License).
Ensures all tables, multi-quarter columns/indexes, cache tables, and
public.compute_faers_report() exist on a fresh database startup.
"""
from __future__ import annotations

import logging
from pathlib import Path
from sqlalchemy import text

logger = logging.getLogger("pulsetech.db_init")

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS upload_sessions (
        session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        quarter VARCHAR(6) NOT NULL,
        year INTEGER NOT NULL,
        files_uploaded TEXT[] NOT NULL,
        status VARCHAR(20) DEFAULT 'pending',
        row_stats JSONB,
        created_at TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS demographics (
        primaryid BIGINT PRIMARY KEY,
        caseid BIGINT NOT NULL,
        caseversion INTEGER NOT NULL,
        i_f_code VARCHAR(1),
        event_dt DATE,
        fda_dt DATE,
        rept_cod VARCHAR(10),
        age_raw NUMERIC,
        age_cod VARCHAR(5),
        age_years NUMERIC,
        age_group VARCHAR(20),
        is_age_imputed BOOLEAN DEFAULT FALSE,
        sex VARCHAR(1),
        weight_kg NUMERIC,
        occp_cod VARCHAR(5),
        reporter_country VARCHAR(5),
        occr_country VARCHAR(5),
        event_dt_partial BOOLEAN DEFAULT FALSE,
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE,
        session_id UUID REFERENCES upload_sessions(session_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS drugs (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        drug_seq INTEGER NOT NULL,
        role_cod VARCHAR(2),
        drugname_original TEXT,
        drugname_normalized TEXT,
        rxcui VARCHAR(20),
        route VARCHAR(50),
        dose_amt VARCHAR(20),
        dose_unit VARCHAR(20),
        dose_form VARCHAR(50),
        dose_freq VARCHAR(20),
        dechal VARCHAR(1),
        rechal VARCHAR(1),
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reactions (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        pt_term TEXT NOT NULL,
        drug_rec_act TEXT,
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS outcomes (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        outc_cod VARCHAR(2) NOT NULL,
        severity_score INTEGER NOT NULL,
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS report_sources (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        rpsr_cod VARCHAR(5),
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS therapy (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        dsg_drug_seq INTEGER,
        start_dt DATE,
        end_dt DATE,
        duration_days NUMERIC,
        start_dt_partial BOOLEAN DEFAULT FALSE,
        end_dt_partial BOOLEAN DEFAULT FALSE,
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS indications (
        id BIGSERIAL PRIMARY KEY,
        primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
        caseid BIGINT NOT NULL,
        drug_seq INTEGER,
        indi_pt TEXT,
        source_quarter VARCHAR(6) NOT NULL,
        is_superseded BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS drug_norm_cache (
        drugname_original_lower TEXT PRIMARY KEY,
        drugname_normalized TEXT,
        rxcui VARCHAR(20),
        lookup_source VARCHAR(20),
        created_at TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS signal_cache (
        id BIGSERIAL PRIMARY KEY,
        drugname_normalized TEXT NOT NULL,
        pt_term TEXT NOT NULL,
        age_group VARCHAR(20) NOT NULL,
        n11 INTEGER NOT NULL,
        n1x INTEGER NOT NULL,
        nx1 INTEGER NOT NULL,
        nxx INTEGER NOT NULL,
        n10 INTEGER,
        n01 INTEGER,
        n00 INTEGER,
        prr NUMERIC,
        prr_ci_lower NUMERIC,
        prr_chi2 NUMERIC,
        ror NUMERIC,
        ror_ci_lower NUMERIC,
        ror_ci_upper NUMERIC,
        ic NUMERIC,
        ic025 NUMERIC,
        ebgm NUMERIC,
        eb05 NUMERIC,
        is_signal BOOLEAN DEFAULT FALSE,
        computed_at TIMESTAMPTZ DEFAULT NOW(),
        source_quarters TEXT[] NOT NULL,
        quarter_filter VARCHAR(50) NOT NULL DEFAULT 'ALL',
        CONSTRAINT uix_signal_drug_adr_age_qf
            UNIQUE (drugname_normalized, pt_term, age_group, quarter_filter)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gnn_checkpoints (
        id BIGSERIAL PRIMARY KEY,
        age_group VARCHAR(15) NOT NULL,
        val_auc NUMERIC,
        test_auc NUMERIC,
        epochs INTEGER,
        n_drugs INTEGER,
        n_adrs INTEGER,
        n_edges INTEGER,
        checkpoint_path TEXT,
        created_at TIMESTAMPTZ DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS loaded_quarters (
        quarter VARCHAR(6) PRIMARY KEY,
        year INTEGER NOT NULL,
        quarter_num INTEGER NOT NULL,
        quarter_label VARCHAR(30) NOT NULL,
        pediatric_rows INTEGER,
        drug_rows INTEGER,
        reaction_rows INTEGER,
        signal_count INTEGER DEFAULT 0,
        gnn_trained BOOLEAN DEFAULT FALSE,
        superseded_rows INTEGER DEFAULT 0,
        loaded_at TIMESTAMPTZ DEFAULT NOW(),
        session_id UUID REFERENCES upload_sessions(session_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS api_response_cache (
        cache_key TEXT PRIMARY KEY,
        payload JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    # Backfill multi-quarter columns idempotently on legacy 001 databases
    "ALTER TABLE demographics ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE drugs ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE reactions ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE outcomes ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE therapy ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE indications ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE report_sources ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n10 INTEGER",
    "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n01 INTEGER",
    "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n00 INTEGER",
    "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS is_signal BOOLEAN DEFAULT FALSE",
    "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS quarter_filter VARCHAR(50) NOT NULL DEFAULT 'ALL'",
    "ALTER TABLE signal_cache DROP CONSTRAINT IF EXISTS signal_cache_drugname_normalized_pt_term_age_group_key",
    "ALTER TABLE signal_cache DROP CONSTRAINT IF EXISTS uix_signal_drug_adr_age",
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conname = 'uix_signal_drug_adr_age_qf'
        ) THEN
            ALTER TABLE signal_cache
                ADD CONSTRAINT uix_signal_drug_adr_age_qf
                UNIQUE (drugname_normalized, pt_term, age_group, quarter_filter);
        END IF;
    END$$
    """,
    # Core & partial indexes
    "CREATE INDEX IF NOT EXISTS idx_demo_age_group ON demographics(age_group)",
    "CREATE INDEX IF NOT EXISTS idx_demo_quarter ON demographics(source_quarter)",
    "CREATE INDEX IF NOT EXISTS idx_demo_caseid ON demographics(caseid)",
    "CREATE INDEX IF NOT EXISTS idx_demo_active ON demographics(is_superseded) WHERE is_superseded = FALSE",
    "CREATE INDEX IF NOT EXISTS idx_drugs_primaryid ON drugs(primaryid)",
    "CREATE INDEX IF NOT EXISTS idx_drugs_normalized ON drugs(drugname_normalized)",
    "CREATE INDEX IF NOT EXISTS idx_drugs_role ON drugs(role_cod)",
    "CREATE INDEX IF NOT EXISTS idx_drug_active ON drugs(is_superseded) WHERE is_superseded = FALSE",
    "CREATE INDEX IF NOT EXISTS idx_reac_primaryid ON reactions(primaryid)",
    "CREATE INDEX IF NOT EXISTS idx_reac_pt ON reactions(pt_term)",
    "CREATE INDEX IF NOT EXISTS idx_reac_active ON reactions(is_superseded) WHERE is_superseded = FALSE",
    "CREATE INDEX IF NOT EXISTS idx_outc_active ON outcomes(is_superseded) WHERE is_superseded = FALSE",
    "CREATE INDEX IF NOT EXISTS idx_signal_drug ON signal_cache(drugname_normalized)",
    "CREATE INDEX IF NOT EXISTS idx_signal_adr ON signal_cache(pt_term)",
    "CREATE INDEX IF NOT EXISTS idx_signal_age_group ON signal_cache(age_group)",
    "CREATE INDEX IF NOT EXISTS idx_signal_qf ON signal_cache(quarter_filter)",
]


def ensure_schema(engine=None) -> bool:
    """Create all tables, columns, indexes, and stored procedures if missing."""
    if engine is None:
        from app.database import sync_engine
        engine = sync_engine

    stored_proc_path = Path(__file__).resolve().parent.parent / "stored_proc.sql"

    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(948271)"))
            for stmt in SCHEMA_STATEMENTS:
                conn.execute(text(stmt))
            if stored_proc_path.exists():
                conn.execute(text(stored_proc_path.read_text(encoding="utf-8")))
        logger.info("[DB_INIT] Schema and compute_faers_report() verified/initialized.")
        return True
    except Exception as exc:
        logger.warning(f"[DB_INIT] Schema initialization skipped/failed: {exc}")
        return False
