import os
import threading
import time
from typing import Dict, List
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from asteroid_classifier.core.logging import get_logger

load_dotenv()
logger = get_logger()

# Setup Supabase JWKS client
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
_issuer = urlsplit(SUPABASE_URL)
jwks_client = None
if _issuer.scheme == "https" and _issuer.hostname and not (_issuer.username or _issuer.query or _issuer.fragment):
    jwks_client = jwt.PyJWKClient(
        f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json", cache_jwk_set=False, timeout=3
    )
else:
    logger.warning("A valid HTTPS SUPABASE_URL is required for JWT verification.")
_jwks_refresh_lock = threading.Lock()
_cached_signing_keys: tuple[float, dict[str, jwt.PyJWK]] = (0.0, {})
_next_jwks_lookup = 0.0

# Strictly asymmetric algorithms for JWKS verification — HS256 intentionally excluded.
ALLOWED_JWT_ALGORITHMS = ["ES256", "ES384", "RS256", "PS256"]

security = HTTPBearer(auto_error=False)


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _signing_key(kid: str) -> jwt.PyJWK:
    """Throttle network refreshes, including on unknown key IDs and upstream failures."""
    global _cached_signing_keys, _next_jwks_lookup
    expires_at, keys = _cached_signing_keys
    if time.monotonic() < expires_at and kid in keys:
        return keys[kid]
    if jwks_client is None or not _jwks_refresh_lock.acquire(blocking=False):
        raise jwt.InvalidTokenError("Signing keys unavailable")
    try:
        expires_at, keys = _cached_signing_keys
        if time.monotonic() < expires_at and kid in keys:
            return keys[kid]
        if time.monotonic() < _next_jwks_lookup:
            raise jwt.InvalidTokenError("Signing key unavailable")
        _next_jwks_lookup = time.monotonic() + 5
        signing_keys = jwks_client.get_signing_keys()
        keys = {key.key_id: key for key in signing_keys if key.algorithm_name in ALLOWED_JWT_ALGORITHMS}
        _cached_signing_keys = (time.monotonic() + 300, keys)
        if kid not in keys:
            raise jwt.InvalidTokenError("Unknown signing key")
        return keys[kid]
    finally:
        _jwks_refresh_lock.release()


def _decode_token(token: str) -> dict:
    if not SUPABASE_URL or len(token) > 8192:
        raise jwt.InvalidTokenError("Authentication is unavailable")
    header = jwt.get_unverified_header(token)
    algorithm, kid = header.get("alg"), header.get("kid")
    if algorithm not in ALLOWED_JWT_ALGORITHMS or not isinstance(kid, str) or not 1 <= len(kid) <= 128:
        raise jwt.InvalidTokenError("Unsupported token header")
    signing_key = _signing_key(kid)
    if signing_key.algorithm_name != algorithm:
        raise jwt.InvalidTokenError("Signing algorithm mismatch")
    payload = jwt.decode(
        token,
        signing_key.key,
        algorithms=[algorithm],
        audience="authenticated",
        issuer=f"{SUPABASE_URL}/auth/v1",
        options={"require": ["exp", "sub", "aud", "iss", "role"]},
    )
    user_id = UUID(payload["sub"])
    if not user_id.int or payload["role"] != "authenticated":
        raise jwt.InvalidTokenError("Invalid authenticated user")
    return {
        "user_id": str(user_id),
        "role": payload["role"],
    }


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required.", headers={"WWW-Authenticate": "Bearer"})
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

    now = time.monotonic()
    with _rate_limit_lock:
        for uid in list(RATE_LIMIT_STATE.keys()):
            valid = [t for t in RATE_LIMIT_STATE[uid] if now - t < RATE_LIMIT_WINDOW]
            if not valid:
                del RATE_LIMIT_STATE[uid]
            else:
                RATE_LIMIT_STATE[uid] = valid

        user_timestamps = RATE_LIMIT_STATE.get(user_id, [])
        if len(user_timestamps) >= MAX_REQUESTS_PER_WINDOW:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Maximum {MAX_REQUESTS_PER_WINDOW} predictions per minute allowed.",
            )

        user_timestamps.append(now)
        RATE_LIMIT_STATE[user_id] = user_timestamps

    return current_user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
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

    now = time.monotonic()
    with _contact_limit_lock:
        for cid in list(CONTACT_RATE_LIMIT_STATE.keys()):
            valid = [t for t in CONTACT_RATE_LIMIT_STATE[cid] if now - t < CONTACT_RATE_LIMIT_WINDOW]
            if not valid:
                del CONTACT_RATE_LIMIT_STATE[cid]
            else:
                CONTACT_RATE_LIMIT_STATE[cid] = valid

        user_timestamps = CONTACT_RATE_LIMIT_STATE.get(client_id, [])
        if len(user_timestamps) >= CONTACT_MAX_REQUESTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Maximum {CONTACT_MAX_REQUESTS} contact messages per 24 hours allowed.",
            )

        user_timestamps.append(now)
        CONTACT_RATE_LIMIT_STATE[client_id] = user_timestamps

    return current_user
