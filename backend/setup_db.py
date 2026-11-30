"""Setup PostgreSQL database, full multi-quarter schema, and stored procedures (MIT License)."""
import os
import re
import sys
import psycopg2
from psycopg2 import sql
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import create_engine, text
from app.db_init import ensure_schema


def main() -> None:
    pg_host = os.getenv("PGHOST", "localhost")
    pg_port = int(os.getenv("PGPORT", "5432"))
    pg_user = os.getenv("PGUSER", "postgres")
    pg_pass = os.getenv("PGPASSWORD", "")
    pg_db = os.getenv("PGDATABASE", "faers_pediatric")

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", pg_db):
        raise ValueError(f"Unsafe PGDATABASE identifier: {pg_db!r}")

    conn = psycopg2.connect(host=pg_host, port=pg_port, user=pg_user, password=pg_pass, dbname="postgres")
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (pg_db,))
    exists = cur.fetchone()
    if not exists:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(pg_db)))
        print(f"[OK] Created database {pg_db!r}")
    else:
        print(f"[OK] Database {pg_db!r} already exists")
    cur.close()
    conn.close()

    sync_url = os.getenv(
        "DATABASE_URL_SYNC",
        f"postgresql+psycopg2://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}",
    )
    engine = create_engine(sync_url)
    try:
        if not ensure_schema(engine):
            raise RuntimeError("Schema initialization failed.")
        with engine.connect() as c:
            tables = [
                r[0]
                for r in c.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
                ).fetchall()
            ]
        print(f"[OK] Tables verified ({len(tables)}): {tables}")
        print("[OK] Stored procedure public.compute_faers_report() initialized.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
