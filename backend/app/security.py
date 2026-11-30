"""
PulseTech API Middleware Stack (MIT License): Rate Limiting, IP Allowlist, Request Logging.
"""
import os
import time
import logging
from collections import defaultdict
from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("pulsetech.security")

RATE_LIMIT = int(os.getenv("PULSETECH_RATE_LIMIT", "100"))
RATE_WINDOW = 60
_request_log: dict[str, list[float]] = defaultdict(list)


async def rate_limit_middleware(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    _request_log[client_ip] = [t for t in _request_log[client_ip] if now - t < RATE_WINDOW]
    _request_log[client_ip].append(now)
    if len(_request_log[client_ip]) > RATE_LIMIT:
        return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded."})
    response = await call_next(request)
    response.headers["X-RateLimit-Limit"] = str(RATE_LIMIT)
    response.headers["X-RateLimit-Remaining"] = str(max(0, RATE_LIMIT - len(_request_log[client_ip])))
    return response


_raw = os.getenv("PULSETECH_IP_WHITELIST", "")
IP_WHITELIST = [ip.strip() for ip in _raw.split(",") if ip.strip()] if _raw else []


async def ip_whitelist_middleware(request: Request, call_next):
    if not IP_WHITELIST:
        return await call_next(request)
    client_ip = request.client.host if request.client else "unknown"
    if client_ip in ("127.0.0.1", "::1", "localhost") or client_ip in IP_WHITELIST:
        return await call_next(request)
    return JSONResponse(status_code=403, content={"detail": "Access denied."})


_LOG_FILE = os.getenv("PULSETECH_AUDIT_LOG", "security_audit.log")
_audit_logger = logging.getLogger("pulsetech.audit")
if not _audit_logger.handlers:
    _audit_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
    _audit_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
    _audit_logger.addHandler(_audit_handler)
    _audit_logger.setLevel(logging.INFO)


async def request_logging_middleware(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    start = time.time()
    response = await call_next(request)
    elapsed = round((time.time() - start) * 1000, 1)
    auth = request.headers.get("authorization", "")
    user = "anonymous"
    if auth.startswith("Bearer "):
        try:
            import jwt
            payload = jwt.decode(auth[7:], options={"verify_signature": False})
            user = payload.get("sub", "unknown")
        except Exception:
            user = "invalid_token"
    _audit_logger.info(f"IP={client_ip} | USER={user} | {request.method} {request.url.path} | {response.status_code} | {elapsed}ms")
    return response
