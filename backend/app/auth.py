"""
Authentication module for PulseTech FAERS Dashboard (MIT License).
JWT-based auth with bcrypt hashing, IP binding, and session fingerprinting.
"""
import os
import secrets
import jwt
import bcrypt
import hashlib
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from fastapi import HTTPException, Depends, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
if _BACKEND_ENV.exists():
    load_dotenv(_BACKEND_ENV)

logger = logging.getLogger("pulsetech.auth")

SECRET_KEY = os.getenv("PULSETECH_SECRET_KEY", "") or secrets.token_hex(32)
ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 12

ADMIN_USERNAME = os.getenv("PULSETECH_ADMIN_USER", "")
_raw_admin_pass = os.getenv("PULSETECH_ADMIN_PASS", "")
ADMIN_PASSWORD_HASH = (
    bcrypt.hashpw(_raw_admin_pass.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    if _raw_admin_pass
    else ""
)

_raw_whitelist = os.getenv("PULSETECH_IP_WHITELIST", "")
IP_WHITELIST = [ip.strip() for ip in _raw_whitelist.split(",") if ip.strip()] if _raw_whitelist else []

security = HTTPBearer(auto_error=False)


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(username: str, client_ip: str, user_agent: str = "") -> str:
    """Create JWT with optional IP binding and user-agent fingerprint."""
    fingerprint = hashlib.sha256(f"{client_ip}:{user_agent}".encode()).hexdigest()[:16]
    payload = {
        "sub": username,
        "bound_ip": client_ip,
        "fingerprint": fingerprint,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS),
        "iss": "PulseTech",
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired. Please login again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token.")


async def require_auth(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)):
    """FastAPI dependency — validates JWT, IP binding, and fingerprint."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please login.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(credentials.credentials)

    client_ip = request.client.host if request.client else "unknown"
    bound_ip = payload.get("bound_ip")
    if bound_ip and bound_ip != client_ip:
        raise HTTPException(status_code=401, detail="Session IP mismatch. Please re-authenticate.")

    user_agent = request.headers.get("user-agent", "")
    expected_fp = hashlib.sha256(f"{client_ip}:{user_agent}".encode()).hexdigest()[:16]
    token_fp = payload.get("fingerprint")
    if token_fp and token_fp != expected_fp:
        raise HTTPException(status_code=401, detail="Session fingerprint mismatch. Please re-authenticate.")

    return payload
