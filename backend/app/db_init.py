"""
Idempotent PostgreSQL schema and stored-procedure initialization (MIT License).
Checks PostgreSQL metadata before issuing DDL so already-initialized
databases acquire zero exclusive table locks on multi-worker startup.
"""
from __future__ import annotations

import logging
from pathlib import Path
from sqlalchemy import text

logger = logging.getLogger("pulsetech.db_init")

EXPECTED_TABLES = {
    "upload_sessions": """
        CREATE TABLE IF NOT EXISTS upload_sessions (
            session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            quarter VARCHAR(30) NOT NULL,
            year INTEGER NOT NULL,
            files_uploaded TEXT[] NOT NULL,
            status VARCHAR(20) DEFAULT 'pending',
            row_stats JSONB,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
    """,
    "demographics": """
        CREATE TABLE IF NOT EXISTS demographics (
            primaryid BIGINT PRIMARY KEY,
            caseid BIGINT NOT NULL,
            caseversion INTEGER NOT NULL,
            i_f_code VARCHAR(10),
            event_dt DATE,
            fda_dt DATE,
            rept_cod VARCHAR(50),
            age_raw NUMERIC,
            age_cod VARCHAR(20),
            age_years NUMERIC,
            age_group VARCHAR(30),
            is_age_imputed BOOLEAN DEFAULT FALSE,
            sex VARCHAR(10),
            weight_kg NUMERIC,
            occp_cod VARCHAR(20),
            reporter_country VARCHAR(50),
            occr_country VARCHAR(50),
            event_dt_partial BOOLEAN DEFAULT FALSE,
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE,
            session_id UUID REFERENCES upload_sessions(session_id)
        )
    """,
    "drugs": """
        CREATE TABLE IF NOT EXISTS drugs (
            id BIGSERIAL PRIMARY KEY,
            primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
            caseid BIGINT NOT NULL,
            drug_seq INTEGER NOT NULL,
            role_cod VARCHAR(10),
            drugname_original TEXT,
            drugname_normalized TEXT,
            rxcui VARCHAR(50),
            route VARCHAR(100),
            dose_amt VARCHAR(100),
            dose_unit VARCHAR(50),
            dose_form VARCHAR(100),
            dose_freq VARCHAR(50),
            dechal VARCHAR(10),
            rechal VARCHAR(10),
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "reactions": """
        CREATE TABLE IF NOT EXISTS reactions (
            id BIGSERIAL PRIMARY KEY,
            primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
            caseid BIGINT NOT NULL,
            pt_term TEXT NOT NULL,
            drug_rec_act TEXT,
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "outcomes": """
        CREATE TABLE IF NOT EXISTS outcomes (
            id BIGSERIAL PRIMARY KEY,
            primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
            caseid BIGINT NOT NULL,
            outc_cod VARCHAR(10) NOT NULL,
            severity_score INTEGER NOT NULL,
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "report_sources": """
        CREATE TABLE IF NOT EXISTS report_sources (
            id BIGSERIAL PRIMARY KEY,
            primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
            caseid BIGINT NOT NULL,
            rpsr_cod VARCHAR(20),
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "therapy": """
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
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "indications": """
        CREATE TABLE IF NOT EXISTS indications (
            id BIGSERIAL PRIMARY KEY,
            primaryid BIGINT NOT NULL REFERENCES demographics(primaryid),
            caseid BIGINT NOT NULL,
            drug_seq INTEGER,
            indi_pt TEXT,
            source_quarter VARCHAR(20) NOT NULL,
            is_superseded BOOLEAN NOT NULL DEFAULT FALSE
        )
    """,
    "drug_norm_cache": """
        CREATE TABLE IF NOT EXISTS drug_norm_cache (
            drugname_original_lower TEXT PRIMARY KEY,
            drugname_normalized TEXT,
            rxcui VARCHAR(20),
            lookup_source VARCHAR(20),
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
    """,
    "signal_cache": """
        CREATE TABLE IF NOT EXISTS signal_cache (
            id BIGSERIAL PRIMARY KEY,
            drugname_normalized TEXT NOT NULL,
            pt_term TEXT NOT NULL,
            age_group VARCHAR(30) NOT NULL,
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
    "gnn_checkpoints": """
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
    "loaded_quarters": """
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
    "api_response_cache": """
        CREATE TABLE IF NOT EXISTS api_response_cache (
            cache_key TEXT PRIMARY KEY,
            payload JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """,
}

EXPECTED_COLUMNS = [
    ("demographics", "is_superseded", "ALTER TABLE demographics ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("drugs", "is_superseded", "ALTER TABLE drugs ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("reactions", "is_superseded", "ALTER TABLE reactions ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("outcomes", "is_superseded", "ALTER TABLE outcomes ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("therapy", "is_superseded", "ALTER TABLE therapy ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("indications", "is_superseded", "ALTER TABLE indications ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("report_sources", "is_superseded", "ALTER TABLE report_sources ADD COLUMN IF NOT EXISTS is_superseded BOOLEAN NOT NULL DEFAULT FALSE"),
    ("signal_cache", "n10", "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n10 INTEGER"),
    ("signal_cache", "n01", "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n01 INTEGER"),
    ("signal_cache", "n00", "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS n00 INTEGER"),
    ("signal_cache", "is_signal", "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS is_signal BOOLEAN DEFAULT FALSE"),
    ("signal_cache", "quarter_filter", "ALTER TABLE signal_cache ADD COLUMN IF NOT EXISTS quarter_filter VARCHAR(50) NOT NULL DEFAULT 'ALL'"),
]

EXPECTED_INDEXES = [
    ("idx_demo_age_group", "CREATE INDEX IF NOT EXISTS idx_demo_age_group ON demographics(age_group)"),
    ("idx_demo_quarter", "CREATE INDEX IF NOT EXISTS idx_demo_quarter ON demographics(source_quarter)"),
    ("idx_demo_caseid", "CREATE INDEX IF NOT EXISTS idx_demo_caseid ON demographics(caseid)"),
    ("idx_demo_active", "CREATE INDEX IF NOT EXISTS idx_demo_active ON demographics(is_superseded) WHERE is_superseded = FALSE"),
    ("idx_drugs_primaryid", "CREATE INDEX IF NOT EXISTS idx_drugs_primaryid ON drugs(primaryid)"),
    ("idx_drugs_normalized", "CREATE INDEX IF NOT EXISTS idx_drugs_normalized ON drugs(drugname_normalized)"),
    ("idx_drugs_role", "CREATE INDEX IF NOT EXISTS idx_drugs_role ON drugs(role_cod)"),
    ("idx_drug_active", "CREATE INDEX IF NOT EXISTS idx_drug_active ON drugs(is_superseded) WHERE is_superseded = FALSE"),
    ("idx_reac_primaryid", "CREATE INDEX IF NOT EXISTS idx_reac_primaryid ON reactions(primaryid)"),
    ("idx_reac_pt", "CREATE INDEX IF NOT EXISTS idx_reac_pt ON reactions(pt_term)"),
    ("idx_reac_active", "CREATE INDEX IF NOT EXISTS idx_reac_active ON reactions(is_superseded) WHERE is_superseded = FALSE"),
    ("idx_outc_active", "CREATE INDEX IF NOT EXISTS idx_outc_active ON outcomes(is_superseded) WHERE is_superseded = FALSE"),
    ("idx_signal_drug", "CREATE INDEX IF NOT EXISTS idx_signal_drug ON signal_cache(drugname_normalized)"),
    ("idx_signal_adr", "CREATE INDEX IF NOT EXISTS idx_signal_adr ON signal_cache(pt_term)"),
    ("idx_signal_age_group", "CREATE INDEX IF NOT EXISTS idx_signal_age_group ON signal_cache(age_group)"),
    ("idx_signal_qf", "CREATE INDEX IF NOT EXISTS idx_signal_qf ON signal_cache(quarter_filter)"),
    ("idx_demo_q_act_pid", "CREATE INDEX IF NOT EXISTS idx_demo_q_act_pid ON demographics(source_quarter, primaryid) WHERE is_superseded = FALSE"),
    ("idx_drugs_q_act_id", "CREATE INDEX IF NOT EXISTS idx_drugs_q_act_id ON drugs(source_quarter, id) WHERE is_superseded = FALSE"),
    ("idx_reac_q_act_id", "CREATE INDEX IF NOT EXISTS idx_reac_q_act_id ON reactions(source_quarter, id) WHERE is_superseded = FALSE"),
    ("idx_outc_q_act_id", "CREATE INDEX IF NOT EXISTS idx_outc_q_act_id ON outcomes(source_quarter, id) WHERE is_superseded = FALSE"),
    ("idx_indi_q_act_id", "CREATE INDEX IF NOT EXISTS idx_indi_q_act_id ON indications(source_quarter, id) WHERE is_superseded = FALSE"),
    ("idx_ther_q_act_id", "CREATE INDEX IF NOT EXISTS idx_ther_q_act_id ON therapy(source_quarter, id) WHERE is_superseded = FALSE"),
    ("idx_rpsr_q_act_id", "CREATE INDEX IF NOT EXISTS idx_rpsr_q_act_id ON report_sources(source_quarter, id) WHERE is_superseded = FALSE"),
]


def ensure_schema(engine=None, *, sync_stored_proc: bool = False) -> bool:
    """Create missing tables, columns, indexes, and stored procedures safely."""
    if engine is None:
        from app.database import sync_engine
        engine = sync_engine

    stored_proc_path = Path(__file__).resolve().parent.parent / "stored_proc.sql"

    try:
        with engine.connect() as conn:
            existing_tables = {
                r[0] for r in conn.execute(text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                ))
            }
            existing_cols = {
                (r[0], r[1]) for r in conn.execute(text(
                    "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"
                ))
            }
            existing_indexes = {
                r[0] for r in conn.execute(text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
                ))
            }
            existing_constraints = {
                r[0] for r in conn.execute(text(
                    "SELECT conname FROM pg_constraint"
                ))
            }
            has_sp = bool(conn.execute(text(
                "SELECT 1 FROM pg_proc WHERE proname = 'compute_faers_report'"
            )).scalar())

        missing_tables = [ddl for tbl, ddl in EXPECTED_TABLES.items() if tbl not in existing_tables]
        missing_cols = [ddl for tbl, col, ddl in EXPECTED_COLUMNS if (tbl, col) not in existing_cols]
        missing_indexes = [ddl for idx, ddl in EXPECTED_INDEXES if idx not in existing_indexes]
        need_constraint = "uix_signal_drug_adr_age_qf" not in existing_constraints
        need_sp = (not has_sp or sync_stored_proc) and stored_proc_path.exists()

        if not (missing_tables or missing_cols or missing_indexes or need_constraint or need_sp):
            logger.info("[DB_INIT] Schema and compute_faers_report() already present.")
            return True

        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(948271)"))
            for ddl in missing_tables:
                conn.execute(text(ddl))
            for ddl in missing_cols:
                conn.execute(text(ddl))
            if need_constraint:
                conn.execute(text("ALTER TABLE signal_cache DROP CONSTRAINT IF EXISTS signal_cache_drugname_normalized_pt_term_age_group_key"))
                conn.execute(text("ALTER TABLE signal_cache DROP CONSTRAINT IF EXISTS uix_signal_drug_adr_age"))
                conn.execute(text("""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uix_signal_drug_adr_age_qf') THEN
                            ALTER TABLE signal_cache
                                ADD CONSTRAINT uix_signal_drug_adr_age_qf
                                UNIQUE (drugname_normalized, pt_term, age_group, quarter_filter);
                        END IF;
                    END$$
                """))
            for ddl in missing_indexes:
                conn.execute(text(ddl))
            if need_sp:
                conn.execute(text(stored_proc_path.read_text(encoding="utf-8")))
        logger.info("[DB_INIT] Schema and compute_faers_report() verified/initialized.")
        return True
    except Exception as exc:
        logger.warning(f"[DB_INIT] Schema initialization skipped/failed: {exc}")
        return False
