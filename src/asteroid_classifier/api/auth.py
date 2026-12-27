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
_JWKS_CLIENT_TIMEOUT_SECONDS = 5
_JWKS_TTL_SECONDS = 300.0
_JWKS_UNKNOWN_KID_COOLDOWN_SECONDS = 15.0
_JWKS_ERROR_COOLDOWN_SECONDS = 2.0
_JWKS_WAIT_TIMEOUT_SECONDS = 8.0
_JWKS_FETCH_MAX_ATTEMPTS = 2
_JWKS_FETCH_RETRY_DELAY_SECONDS = 0.35
JWT_CLOCK_SKEW_LEEWAY_SECONDS = 10

jwks_client = None
if _issuer.scheme == "https" and _issuer.hostname and not (_issuer.username or _issuer.query or _issuer.fragment):
    jwks_client = jwt.PyJWKClient(
        f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json",
        cache_jwk_set=False,
        timeout=_JWKS_CLIENT_TIMEOUT_SECONDS,
    )
else:
    logger.warning("A valid HTTPS SUPABASE_URL is required for JWT verification.")

_jwks_condition = threading.Condition()
_jwks_refresh_in_progress = False
_cached_signing_keys: tuple[float, dict[str, jwt.PyJWK]] = (0.0, {})
_next_jwks_lookup = 0.0
_last_jwks_error_until = 0.0

# Strictly asymmetric algorithms for JWKS verification — HS256 intentionally excluded.
ALLOWED_JWT_ALGORITHMS = ["ES256", "ES384", "RS256", "PS256"]

security = HTTPBearer(auto_error=False)


class AuthenticationServiceUnavailableError(RuntimeError):
    """Raised when upstream JWKS signing keys cannot be fetched."""


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def is_platform_dashboard_auth_required() -> bool:
    """Fail-closed default: require authentication on platform dashboard endpoints."""
    raw = os.getenv("REQUIRE_AUTH_FOR_PLATFORM_DASHBOARD", "true").strip().lower()
    return raw not in {"false", "0", "no", "off"}


def _fetch_jwks_with_bounded_retry(client: jwt.PyJWKClient, deadline: float) -> dict[str, jwt.PyJWK]:
    last_exc: Exception | None = None
    for attempt in range(1, _JWKS_FETCH_MAX_ATTEMPTS + 1):
        try:
            signing_keys = client.get_signing_keys()
            return {
                key.key_id: key
                for key in signing_keys
                if key.algorithm_name in ALLOWED_JWT_ALGORITHMS and key.key_id
            }
        except Exception as exc:
            last_exc = exc
            remaining = deadline - time.monotonic()
            if attempt < _JWKS_FETCH_MAX_ATTEMPTS and remaining > _JWKS_FETCH_RETRY_DELAY_SECONDS:
                time.sleep(min(_JWKS_FETCH_RETRY_DELAY_SECONDS, remaining))
                continue
            break
    raise AuthenticationServiceUnavailableError(
        f"JWKS refresh failed ({type(last_exc).__name__ if last_exc else 'unknown'})"
    ) from last_exc


def _signing_key(kid: str) -> jwt.PyJWK:
    """Single-flight JWKS lookup with bounded wait, retry, and unknown-kid throttling."""
    global _cached_signing_keys, _next_jwks_lookup, _jwks_refresh_in_progress, _last_jwks_error_until

    now = time.monotonic()
    expires_at, keys = _cached_signing_keys
    if now < expires_at and kid in keys:
        return keys[kid]

    deadline = now + _JWKS_WAIT_TIMEOUT_SECONDS
    is_leader = False

    with _jwks_condition:
        while True:
            now = time.monotonic()
            expires_at, keys = _cached_signing_keys
            if now < expires_at and kid in keys:
                return keys[kid]

            if _jwks_refresh_in_progress:
                remaining = deadline - now
                if remaining <= 0:
                    raise AuthenticationServiceUnavailableError("Timed out waiting for JWKS refresh")
                _jwks_condition.wait(timeout=remaining)
                now = time.monotonic()
                expires_at, keys = _cached_signing_keys
                if now < expires_at and kid in keys:
                    return keys[kid]
                if not _jwks_refresh_in_progress:
                    if now < _last_jwks_error_until:
                        raise AuthenticationServiceUnavailableError("Signing keys temporarily unavailable")
                    if now < expires_at:
                        raise jwt.InvalidTokenError("Unknown signing key")
                continue

            if jwks_client is None:
                raise AuthenticationServiceUnavailableError("Authentication signing keys are not configured")

            # Prevent repeated bogus key IDs from causing upstream JWKS storms while
            # preserving upstream 503 reporting during an active outage cooldown.
            if now < _next_jwks_lookup:
                if now < _last_jwks_error_until and (not keys or now >= expires_at):
                    raise AuthenticationServiceUnavailableError("Signing keys temporarily unavailable")
                raise jwt.InvalidTokenError("Unknown signing key")

            _jwks_refresh_in_progress = True
            client = jwks_client
            is_leader = True
            break

    if not is_leader:
        raise AuthenticationServiceUnavailableError("Signing keys temporarily unavailable")

    refreshed_keys: dict[str, jwt.PyJWK] | None = None
    refresh_error: Exception | None = None
    try:
        refreshed_keys = _fetch_jwks_with_bounded_retry(client, deadline)
    except Exception as exc:
        refresh_error = exc
    finally:
        with _jwks_condition:
            finished_at = time.monotonic()
            if refreshed_keys is not None:
                _cached_signing_keys = (finished_at + _JWKS_TTL_SECONDS, refreshed_keys)
                _last_jwks_error_until = 0.0
                if kid not in refreshed_keys:
                    _next_jwks_lookup = finished_at + _JWKS_UNKNOWN_KID_COOLDOWN_SECONDS
                else:
                    _next_jwks_lookup = 0.0
            else:
                _last_jwks_error_until = finished_at + _JWKS_ERROR_COOLDOWN_SECONDS
                _next_jwks_lookup = finished_at + _JWKS_ERROR_COOLDOWN_SECONDS
            _jwks_refresh_in_progress = False
            _jwks_condition.notify_all()

    if refresh_error is not None:
        logger.warning(f"JWKS refresh unavailable: {type(refresh_error).__name__}")
        raise AuthenticationServiceUnavailableError("Signing keys temporarily unavailable") from None

    assert refreshed_keys is not None
    if kid not in refreshed_keys:
        raise jwt.InvalidTokenError("Unknown signing key")
    return refreshed_keys[kid]


def _decode_token(token: str) -> dict:
    if not SUPABASE_URL:
        raise AuthenticationServiceUnavailableError("Authentication is unavailable")
    if len(token) > 8192:
        raise jwt.InvalidTokenError("Token exceeds maximum length")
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
        leeway=JWT_CLOCK_SKEW_LEEWAY_SECONDS,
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
    except AuthenticationServiceUnavailableError:
        logger.warning("JWT validation unavailable: upstream JWKS fetch failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable. Please retry shortly.",
            headers={"Retry-After": "2"},
        )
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


def require_platform_dashboard_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict | None:
    """Enforce authentication on shared platform dashboard routes unless temporary compat mode is set."""
    if not is_platform_dashboard_auth_required():
        return None
    override = request.app.dependency_overrides.get(get_current_user)
    if override is not None:
        return override()
    return get_current_user(credentials)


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
