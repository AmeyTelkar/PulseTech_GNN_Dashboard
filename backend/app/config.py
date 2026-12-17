"""Application configuration read from environment variables (MIT License)."""
import os
from pathlib import Path
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
if _BACKEND_ENV.exists():
    load_dotenv(_BACKEND_ENV)


class Settings(BaseSettings):
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    DATABASE_URL_SYNC: str = os.getenv("DATABASE_URL_SYNC", "")
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    RXNORM_API_BASE: str = "https://rxnav.nlm.nih.gov/REST"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")

    # Pipeline & model settings
    SKIP_RXNORM: str = "0"
    GNN_CHECKPOINT_DIR: str = "./gnn/checkpoints/"
    GNN_DEVICE: str = "cpu"
    SIGNAL_MIN_N: int = 3
    ACTIVE_QUARTERS: str = ""

    # Free-tier Dual RAG LLM settings (Groq / Gemini; leave blank for offline PG-grounded mode)
    RAG_LLM_PROVIDER: str = os.getenv("RAG_LLM_PROVIDER", "auto")
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    # Runtime auth & CORS (set via environment / .env; no defaults)
    PULSETECH_SECRET_KEY: str = os.getenv("PULSETECH_SECRET_KEY", "")
    PULSETECH_ADMIN_USER: str = os.getenv("PULSETECH_ADMIN_USER", "")
    PULSETECH_ADMIN_PASS: str = os.getenv("PULSETECH_ADMIN_PASS", "")
    ALLOWED_ORIGIN: str = "http://localhost:5173"
    PULSETECH_IP_WHITELIST: str = ""
    PULSETECH_RATE_LIMIT: int = 100
    PULSETECH_AUDIT_LOG: str = "security_audit.log"
    PULSETECH_PRODUCTION: str = ""
    PULSETECH_SKIP_PREWARM: str = os.getenv("PULSETECH_SKIP_PREWARM", "")

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
