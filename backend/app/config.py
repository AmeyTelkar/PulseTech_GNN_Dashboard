"""Application configuration read from environment variables (MIT License)."""
import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    DATABASE_URL_SYNC: str = os.getenv("DATABASE_URL_SYNC", "")
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    RXNORM_API_BASE: str = "https://rxnav.nlm.nih.gov/REST"

    # Pipeline & model settings
    SKIP_RXNORM: str = "0"
    GNN_CHECKPOINT_DIR: str = "./gnn/checkpoints/"
    GNN_DEVICE: str = "cpu"
    SIGNAL_MIN_N: int = 3
    ACTIVE_QUARTERS: str = ""

    # Runtime auth & CORS (set via environment / .env; no defaults)
    PULSETECH_SECRET_KEY: str = ""
    PULSETECH_ADMIN_USER: str = ""
    PULSETECH_ADMIN_PASS: str = ""
    ALLOWED_ORIGIN: str = "http://localhost:5173"
    PULSETECH_IP_WHITELIST: str = ""
    PULSETECH_RATE_LIMIT: int = 100
    PULSETECH_AUDIT_LOG: str = "security_audit.log"
    PULSETECH_PRODUCTION: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
