"""
PulseTech FAERS Pediatric ADR API — Main Application (MIT License).
"""
import asyncio
from contextlib import asynccontextmanager
import io
import logging
import os
import sys
from urllib.parse import urlparse
from dotenv import load_dotenv

load_dotenv()

if sys.platform == "win32":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("pulsetech")

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from app.routers import (
    upload,
    demographics,
    signals,
    reactions,
    outcomes,
    gnn,
    reports,
    pdf_export,
    cleaned_datasets,
    gnn_records,
    raw_files,
    chatbot,
)
from app.routers import auth_router
from app.auth import require_auth
from app.core.warmer import prewarm_dashboard_and_reports_sync
from app.db_init import ensure_schema
from app.security import rate_limit_middleware, ip_whitelist_middleware, request_logging_middleware


async def prewarm_report_cache():
    try:
        await asyncio.to_thread(prewarm_dashboard_and_reports_sync)
    except Exception as exc:
        logger.warning(f"[PREWARM] Skipped (database may still be empty): {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(ensure_schema)
    if not os.getenv("PULSETECH_SKIP_PREWARM"):
        asyncio.create_task(prewarm_report_cache())
    yield


app = FastAPI(
    title="PulseTech FAERS Pediatric ADR API",
    description="Open-source API for pediatric pharmacovigilance on FDA FAERS (MIT License)",
    version="1.8.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

ALLOWED_ORIGIN = os.getenv("ALLOWED_ORIGIN", "http://localhost:5173,http://localhost:80,http://localhost")
allowed_origins = [o.strip() for o in ALLOWED_ORIGIN.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.middleware("http")(request_logging_middleware)
app.middleware("http")(rate_limit_middleware)
app.middleware("http")(ip_whitelist_middleware)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Powered-By"] = "PulseTech ANC-031"
    response.headers["X-Copyright"] = "2026 MIT Vishwaprayag University | Indian Copyright Reg. SW-2026024546"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


app.include_router(auth_router.router, prefix="/api/auth", tags=["auth"])
app.include_router(upload.router, prefix="/api/upload", tags=["upload"], dependencies=[Depends(require_auth)])
app.include_router(demographics.router, prefix="/api/demographics", tags=["demographics"], dependencies=[Depends(require_auth)])
app.include_router(signals.router, prefix="/api/signals", tags=["signals"], dependencies=[Depends(require_auth)])
app.include_router(reactions.router, prefix="/api/reactions", tags=["reactions"], dependencies=[Depends(require_auth)])
app.include_router(outcomes.router, prefix="/api/outcomes", tags=["outcomes"], dependencies=[Depends(require_auth)])
app.include_router(gnn.router, prefix="/api/gnn", tags=["gnn"], dependencies=[Depends(require_auth)])
app.include_router(reports.router, prefix="/api/reports", tags=["reports"], dependencies=[Depends(require_auth)])
app.include_router(pdf_export.router, prefix="/api/reports", tags=["PDF Export"], dependencies=[Depends(require_auth)])
app.include_router(cleaned_datasets.router, prefix="/api/cleaned-datasets", tags=["Cleaned Datasets"], dependencies=[Depends(require_auth)])
app.include_router(gnn_records.router, prefix="/api/gnn-records", tags=["GNN Cleaned Records"], dependencies=[Depends(require_auth)])
app.include_router(raw_files.router, prefix="/api/raw-files", tags=["Raw Files"], dependencies=[Depends(require_auth)])
app.include_router(chatbot.router, prefix="/api/chatbot", tags=["AI Copilot RAG"], dependencies=[Depends(require_auth)])


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    import socket

    parsed = urlparse(os.getenv("DATABASE_URL", "postgresql+asyncpg://localhost:5432/faers_pediatric"))
    pg_host = parsed.hostname or "localhost"
    pg_port = parsed.port or 5432
    pg_status = "disconnected"
    try:
        s = socket.create_connection((pg_host, pg_port), timeout=2)
        s.close()
        pg_status = "connected"
    except Exception:
        pass

    return {
        "status": "ok",
        "service": "PulseTech FAERS Pediatric ADR API",
        "license": "MIT",
        "copyright_registration": "Indian ROC SW-2026024546 (SW-26162/2026-CO)",
        "postgresql": pg_status,
    }
