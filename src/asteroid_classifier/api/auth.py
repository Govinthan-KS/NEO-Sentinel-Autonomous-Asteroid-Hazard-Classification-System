import hashlib
import os
import threading
import time
from typing import Dict, List

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from asteroid_classifier.core.logging import get_logger

load_dotenv()
logger = get_logger()

# Setup Supabase JWKS client
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
if not SUPABASE_URL:
    logger.warning("SUPABASE_URL is not set. JWT verification will fail.")

JWKS_URL = f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json"
jwks_client = jwt.PyJWKClient(JWKS_URL)

# Strictly asymmetric algorithms for JWKS verification — HS256 intentionally excluded.
ALLOWED_JWT_ALGORITHMS = ["ES256", "ES384", "RS256", "PS256"]

security = HTTPBearer()
security_optional = HTTPBearer(auto_error=False)


def hash_identifier(value: str | None) -> str:
    """One-way truncated SHA-256 hash for privacy-safe structured logging."""
    if not value:
        return "anonymous"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def get_client_ip(request: Request) -> str:
    """
    Resolve client IP safely. Never blindly trusts X-Forwarded-For unless
    TRUST_PROXY_HEADERS=true is explicitly enabled, and selects the rightmost
    untrusted hop based on TRUSTED_PROXY_COUNT to resist header spoofing.
    """
    direct_ip = request.client.host if request.client and request.client.host else "unknown"
    if os.getenv("TRUST_PROXY_HEADERS", "false").lower() != "true":
        return direct_ip

    xff = request.headers.get("x-forwarded-for", "")
    if not xff:
        return direct_ip

    hops = [part.strip() for part in xff.split(",") if part.strip()]
    if not hops:
        return direct_ip

    try:
        trusted_count = max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
    except ValueError:
        trusted_count = 1

    # With N trusted proxies appending left-to-right, client IP is N hops from the right.
    idx = max(0, len(hops) - trusted_count)
    return hops[idx]


def _decode_token(token: str) -> dict:
    signing_key = jwks_client.get_signing_key_from_jwt(token)
    payload = jwt.decode(
        token,
        signing_key.key,
        algorithms=ALLOWED_JWT_ALGORITHMS,
        audience="authenticated",
        issuer=f"{SUPABASE_URL}/auth/v1",
    )
    return {
        "user_id": payload.get("sub"),
        "email": payload.get("email"),
        "role": payload.get("role"),
    }


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    token = credentials.credentials
    try:
        return _decode_token(token)
    except jwt.ExpiredSignatureError:
        logger.warning("JWT validation failed: Expired signature")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as exc:
        logger.warning(f"JWT validation failed: {type(exc).__name__}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )


# Thread-safe in-memory rate limiting state
_rate_limit_lock = threading.Lock()
RATE_LIMIT_STATE: Dict[str, List[float]] = {}
RATE_LIMIT_WINDOW = 60  # seconds
MAX_REQUESTS_PER_WINDOW = 10


def rate_limit_predict(current_user: dict = Depends(get_current_user)):
    user_id = current_user.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User ID not found in token.",
        )

    now = time.time()
    with _rate_limit_lock:
        for uid in list(RATE_LIMIT_STATE.keys()):
            valid = [t for t in RATE_LIMIT_STATE[uid] if now - t < RATE_LIMIT_WINDOW]
            if not valid:
                del RATE_LIMIT_STATE[uid]
            else:
                RATE_LIMIT_STATE[uid] = valid

        user_timestamps = RATE_LIMIT_STATE.get(user_id, [])
        if len(user_timestamps) >= MAX_REQUESTS_PER_WINDOW:
            logger.warning(f"Rate limit exceeded for user ref {hash_identifier(user_id)}")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Maximum {MAX_REQUESTS_PER_WINDOW} predictions per minute allowed.",
            )

        user_timestamps.append(now)
        RATE_LIMIT_STATE[user_id] = user_timestamps

    return current_user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_optional),
) -> dict | None:
    if not credentials:
        return None
    try:
        return _decode_token(credentials.credentials)
    except Exception:
        return None


_contact_limit_lock = threading.Lock()
CONTACT_RATE_LIMIT_STATE: Dict[str, List[float]] = {}
CONTACT_RATE_LIMIT_WINDOW = 86400  # 24 hours
CONTACT_MAX_REQUESTS = 3


def rate_limit_contact(request: Request, current_user: dict | None = Depends(get_optional_user)):
    client_id = (
        f"user:{current_user['user_id']}"
        if current_user and current_user.get("user_id")
        else f"ip:{get_client_ip(request)}"
    )

    now = time.time()
    with _contact_limit_lock:
        for cid in list(CONTACT_RATE_LIMIT_STATE.keys()):
            valid = [t for t in CONTACT_RATE_LIMIT_STATE[cid] if now - t < CONTACT_RATE_LIMIT_WINDOW]
            if not valid:
                del CONTACT_RATE_LIMIT_STATE[cid]
            else:
                CONTACT_RATE_LIMIT_STATE[cid] = valid

        user_timestamps = CONTACT_RATE_LIMIT_STATE.get(client_id, [])
        if len(user_timestamps) >= CONTACT_MAX_REQUESTS:
            logger.warning(f"Contact rate limit exceeded for ref {hash_identifier(client_id)}")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Maximum {CONTACT_MAX_REQUESTS} contact messages per 24 hours allowed.",
            )

        user_timestamps.append(now)
        CONTACT_RATE_LIMIT_STATE[client_id] = user_timestamps

    return current_user
