"""
prediction_logger.py — Resilient Supabase PostgreSQL Telemetry Layer
===================================================================
Provides thread-safe, transaction-pooler-compatible (Supavisor/PgBouncer port 6543)
connection management, TLS enforcement, dead-connection eviction, bounded
statement timeouts, health checks, and per-user attributed prediction logging.

Never silently masks database outages with fake empty results and never logs
raw DSNs, credentials, or personal email addresses.
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg2
from psycopg2 import pool

from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.core.logging import get_logger

logger = get_logger()

_pool_lock = threading.Lock()
_db_pool: pool.ThreadedConnectionPool | None = None
_db_url: str | None = None
_db_last_error_type: str | None = None
_has_user_id_column: bool | None = None
_last_init_attempt_ts: float = 0.0
_REINIT_COOLDOWN_SECONDS: float = 15.0
_STATEMENT_TIMEOUT_MS: int = 5000


def parse_database_url(db_url: str) -> dict[str, Any]:
    """
    Parse a PostgreSQL DSN safely for Supabase Transaction Pooler (port 6543)
    or direct PostgreSQL connections.

    Supports both properly RFC-3986 percent-encoded credentials and legacy
    DSNs containing unescaped '?' or '%' inside passwords (emitting a sanitized
    warning without ever printing the password or full DSN).
    Defaults `sslmode='require'` unless explicitly overridden via query param.
    """
    if not db_url or "://" not in db_url:
        raise ValueError("Invalid database URL format")

    parsed = urllib.parse.urlparse(db_url)
    # Standard urlparse breaks cleanly unless an unescaped '?' in the password
    # caused urlparse to treat password tail + host as the query string.
    if parsed.hostname and parsed.path:
        query_params = urllib.parse.parse_qs(parsed.query) if parsed.query else {}
        dbname = parsed.path.lstrip("/") or "postgres"
        user = urllib.parse.unquote(parsed.username or "")
        password = urllib.parse.unquote(parsed.password or "")
        host = parsed.hostname
        port = parsed.port or 5432
    else:
        logger.warning(
            "[NEO-Sentinel] Database URL appears to contain unescaped special characters "
            "(such as '?' or '%') in credentials; using defensive fallback parser. "
            "Rotate or RFC-3986 URL-encode the password."
        )
        _, rest = db_url.split("://", 1)
        if "@" not in rest or "/" not in rest.split("@", 1)[1]:
            raise ValueError("Invalid database URL structure")
        auth, host_path = rest.split("@", 1)
        user_raw, pwd_raw = auth.split(":", 1)
        host_port, dbname_and_query = host_path.split("/", 1)
        if "?" in dbname_and_query:
            dbname, q_raw = dbname_and_query.split("?", 1)
            query_params = urllib.parse.parse_qs(q_raw)
        else:
            dbname = dbname_and_query or "postgres"
            query_params = {}
        host, port_str = host_port.split(":", 1) if ":" in host_port else (host_port, "5432")
        port = int(port_str)
        user = user_raw
        password = pwd_raw

    sslmode = query_params.get("sslmode", ["require"])[0]
    return {
        "host": host,
        "port": int(port),
        "user": user,
        "password": password,
        "dbname": dbname,
        "sslmode": sslmode,
        "connect_timeout": 5,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }


def _probe_connection_and_schema(conn: Any) -> bool:
    """Verify connection liveness and detect whether predictions.user_id exists."""
    with conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = %s", (str(_STATEMENT_TIMEOUT_MS),))
        cur.execute("SELECT 1")
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'predictions'
                  AND column_name = 'user_id'
            )
            """
        )
        row = cur.fetchone()
    conn.commit()
    return bool(row and row[0])


def get_db_pool() -> pool.ThreadedConnectionPool | None:
    return _db_pool


def is_user_id_column_present() -> bool | None:
    return _has_user_id_column


def _init_db_pool_locked(db_url: str) -> bool:
    global _db_pool, _db_url, _db_last_error_type, _has_user_id_column, _last_init_attempt_ts
    _db_url = db_url
    _last_init_attempt_ts = time.monotonic()

    if not db_url:
        _db_last_error_type = "MissingDatabaseUrl"
        logger.warning("[NEO-Sentinel] DATABASE_URL is not configured; telemetry DB disabled.")
        return False

    try:
        conn_kwargs = parse_database_url(db_url)
        new_pool = psycopg2.pool.ThreadedConnectionPool(minconn=1, maxconn=10, **conn_kwargs)
        conn = new_pool.getconn()
        try:
            has_uid = _probe_connection_and_schema(conn)
        finally:
            new_pool.putconn(conn)

        _db_pool = new_pool
        _has_user_id_column = has_uid
        _db_last_error_type = None
        if not has_uid:
            logger.warning(
                "[NEO-Sentinel] predictions.user_id column not found; "
                "per-user history endpoint will fail closed until migration 0002 is applied."
            )
        logger.info(
            f"[NEO-Sentinel] Postgres pool initialized (port={conn_kwargs['port']}, "
            f"sslmode={conn_kwargs['sslmode']}, user_id_column={has_uid})."
        )
        return True
    except Exception as exc:
        _db_pool = None
        _has_user_id_column = None
        _db_last_error_type = type(exc).__name__
        # Never log str(exc) to avoid any possibility of leaking DSN credentials
        logger.error(
            f"[NEO-Sentinel] Failed to initialize Postgres pool. Error type: {_db_last_error_type}."
        )
        return False


def init_db_pool(db_url: str | None) -> bool:
    """Initialize the Postgres connection pool safely without leaking credentials."""
    with _pool_lock:
        if _db_pool is not None:
            return True
        return _init_db_pool_locked(db_url or "")


def close_db_pool() -> None:
    """Close the Postgres connection pool."""
    global _db_pool, _db_last_error_type, _has_user_id_column
    with _pool_lock:
        if _db_pool is not None:
            try:
                _db_pool.closeall()
                logger.info("[NEO-Sentinel] Postgres connection pool closed.")
            except Exception as exc:
                logger.error(
                    f"[NEO-Sentinel] Failed to cleanly close Postgres pool. Error type: {type(exc).__name__}"
                )
            finally:
                _db_pool = None
                _has_user_id_column = None


def _ensure_pool_ready() -> pool.ThreadedConnectionPool:
    """Return active pool or perform cooldown-gated lazy re-initialization."""
    global _db_last_error_type
    with _pool_lock:
        if _db_pool is not None:
            return _db_pool
        if not _db_url:
            raise DatabaseTelemetryError("Database URL is not configured")
        elapsed = time.monotonic() - _last_init_attempt_ts
        if elapsed < _REINIT_COOLDOWN_SECONDS:
            raise DatabaseTelemetryError(
                f"Database pool unavailable (last error: {_db_last_error_type or 'uninitialized'})"
            )
        if _init_db_pool_locked(_db_url) and _db_pool is not None:
            return _db_pool
        raise DatabaseTelemetryError(
            f"Database pool recovery failed ({_db_last_error_type or 'UnknownError'})"
        )


def _checkout_healthy_connection(active_pool: pool.ThreadedConnectionPool) -> Any:
    """Checkout a connection verified with `SELECT 1`, evicting stale sockets once."""
    last_exc: Exception | None = None
    for _attempt in range(2):
        conn = None
        try:
            conn = active_pool.getconn()
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = %s", (str(_STATEMENT_TIMEOUT_MS),))
                cur.execute("SELECT 1")
            conn.commit()
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            last_exc = exc
            if conn is not None:
                try:
                    active_pool.putconn(conn, close=True)
                except Exception:
                    pass
        except Exception as exc:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
                try:
                    active_pool.putconn(conn, close=True)
                except Exception:
                    pass
            raise DatabaseTelemetryError(f"Database checkout error ({type(exc).__name__})") from exc
    raise DatabaseTelemetryError(
        f"Database connection unhealthy ({type(last_exc).__name__ if last_exc else 'UnknownError'})"
    )


@contextmanager
def get_db_connection() -> Iterator[Any]:
    """
    Context manager yielding a live transaction-scoped Postgres connection.
    Enforces bounded statement timeout and cleans up broken sockets on error.
    """
    global _db_last_error_type
    active_pool = _ensure_pool_ready()
    conn = _checkout_healthy_connection(active_pool)
    broken = False
    try:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = %s", (str(_STATEMENT_TIMEOUT_MS),))
        yield conn
        conn.commit()
        _db_last_error_type = None
    except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
        broken = True
        _db_last_error_type = type(exc).__name__
        logger.error(f"[NEO-Sentinel] Database operational error: {_db_last_error_type}")
        raise DatabaseTelemetryError(f"Database operational failure ({_db_last_error_type})") from exc
    except DatabaseTelemetryError:
        try:
            conn.rollback()
        except Exception:
            broken = True
        raise
    except Exception as exc:
        _db_last_error_type = type(exc).__name__
        try:
            conn.rollback()
        except Exception:
            broken = True
        logger.error(f"[NEO-Sentinel] Database query error: {_db_last_error_type}")
        raise DatabaseTelemetryError(f"Database query failure ({_db_last_error_type})") from exc
    finally:
        try:
            active_pool.putconn(conn, close=broken)
        except Exception as put_exc:
            logger.warning(
                f"[NEO-Sentinel] Failed to return connection to pool. Error type: {type(put_exc).__name__}"
            )


def check_db_health() -> dict[str, Any]:
    """Run an active, bounded database health probe for /ready and /health/dependencies."""
    global _has_user_id_column
    t0 = time.monotonic()
    try:
        with get_db_connection() as conn:
            has_uid = _probe_connection_and_schema(conn)
            _has_user_id_column = has_uid
        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return {
            "healthy": True,
            "configured": bool(_db_url),
            "latency_ms": latency_ms,
            "error_type": None,
            "user_id_column_present": _has_user_id_column,
        }
    except DatabaseTelemetryError as exc:
        return {
            "healthy": False,
            "configured": bool(_db_url),
            "latency_ms": None,
            "error_type": _db_last_error_type or type(exc).__name__,
            "user_id_column_present": _has_user_id_column,
        }


def log_prediction(
    features_dict: dict,
    prediction_result: Any,
    model_run_id: str,
    user_id: str | None = None,
) -> bool:
    """
    Persist a prediction event to Postgres with optional authenticated user_id
    attribution. Returns True on commit, False on failure (never raises inside
    BackgroundTasks while still surfacing sanitized warnings).
    """
    if _db_pool is None and not _db_url:
        return False

    data = {
        "absolute_magnitude_h": features_dict.get("absolute_magnitude_h"),
        "estimated_diameter_min_km": features_dict.get("estimated_diameter_min_km"),
        "estimated_diameter_max_km": features_dict.get("estimated_diameter_max_km"),
        "relative_velocity_kmph": features_dict.get("relative_velocity_kmph"),
        "miss_distance_km": features_dict.get("miss_distance_km"),
        "orbiting_body": features_dict.get("orbiting_body"),
        "is_hazardous": prediction_result.is_hazardous,
        "confidence": prediction_result.confidence,
        "is_anomaly": prediction_result.is_anomaly,
        "anomaly_score": prediction_result.anomaly_score,
        "model_run_id": model_run_id,
        "user_id": user_id,
    }

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if _has_user_id_column:
                    cur.execute(
                        """
                        INSERT INTO predictions (
                            absolute_magnitude_h,
                            estimated_diameter_min_km,
                            estimated_diameter_max_km,
                            relative_velocity_kmph,
                            miss_distance_km,
                            orbiting_body,
                            is_hazardous,
                            confidence,
                            is_anomaly,
                            anomaly_score,
                            model_run_id,
                            user_id
                        ) VALUES (
                            %(absolute_magnitude_h)s,
                            %(estimated_diameter_min_km)s,
                            %(estimated_diameter_max_km)s,
                            %(relative_velocity_kmph)s,
                            %(miss_distance_km)s,
                            %(orbiting_body)s,
                            %(is_hazardous)s,
                            %(confidence)s,
                            %(is_anomaly)s,
                            %(anomaly_score)s,
                            %(model_run_id)s,
                            %(user_id)s
                        )
                        """,
                        data,
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO predictions (
                            absolute_magnitude_h,
                            estimated_diameter_min_km,
                            estimated_diameter_max_km,
                            relative_velocity_kmph,
                            miss_distance_km,
                            orbiting_body,
                            is_hazardous,
                            confidence,
                            is_anomaly,
                            anomaly_score,
                            model_run_id
                        ) VALUES (
                            %(absolute_magnitude_h)s,
                            %(estimated_diameter_min_km)s,
                            %(estimated_diameter_max_km)s,
                            %(relative_velocity_kmph)s,
                            %(miss_distance_km)s,
                            %(orbiting_body)s,
                            %(is_hazardous)s,
                            %(confidence)s,
                            %(is_anomaly)s,
                            %(anomaly_score)s,
                            %(model_run_id)s
                        )
                        """,
                        data,
                    )
        return True
    except DatabaseTelemetryError as exc:
        logger.warning(
            f"[NEO-Sentinel] Failed to log prediction to database. Error type: {type(exc).__name__}"
        )
        return False
