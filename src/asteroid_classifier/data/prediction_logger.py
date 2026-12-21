"""Transaction-scoped PostgreSQL telemetry for Supabase's transaction pooler."""

from __future__ import annotations

import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator
from urllib.parse import parse_qs, unquote, urlsplit

import psycopg2

from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.core.logging import get_logger

logger = get_logger()
_MAX_CONNECTIONS = 10
_STATEMENT_TIMEOUT_MS = 5000
_db_pool: _ConnectionPool | None = None
_db_configured = False


def parse_database_url(db_url: str) -> dict[str, Any]:
    """Decode URI components exactly once and require server identity verification."""
    try:
        parsed = urlsplit(db_url)
        if (
            parsed.scheme not in {"postgres", "postgresql"}
            or not parsed.hostname
            or not parsed.username
            or parsed.password is None
            or parsed.fragment
            or parsed.netloc.count("@") != 1
            or re.search(r"%(?![0-9a-fA-F]{2})", parsed.netloc + parsed.path)
        ):
            raise ValueError
        port = parsed.port or 5432
        user = unquote(parsed.username, errors="strict")
        password = unquote(parsed.password, errors="strict")
        dbname = unquote(parsed.path.lstrip("/"), errors="strict") or "postgres"
        params = parse_qs(parsed.query, strict_parsing=True)
        if set(params) - {"sslmode", "sslrootcert"} or any(len(values) != 1 for values in params.values()):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid PostgreSQL URL; percent-encode credentials and check TLS options") from None

    sslmode = params.get("sslmode", ["verify-full"])[0]
    local_plaintext = sslmode == "disable" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if sslmode != "verify-full" and not local_plaintext:
        raise ValueError("Remote PostgreSQL connections require sslmode=verify-full")
    kwargs = {
        "host": parsed.hostname,
        "port": port,
        "user": user,
        "password": password,
        "dbname": dbname,
        "sslmode": sslmode,
        "connect_timeout": 5,
        "keepalives": 1,
        "keepalives_idle": 10,
        "keepalives_interval": 5,
        "keepalives_count": 3,
        "tcp_user_timeout": 15000,
        "gssencmode": "disable",
    }
    if not local_plaintext:
        kwargs["sslrootcert"] = params.get("sslrootcert", [os.getenv("DATABASE_SSL_ROOT_CERT", "system")])[0]
    if sys.platform == "win32":
        kwargs.pop("tcp_user_timeout")
    return kwargs


class _ConnectionPool:
    def __init__(self, kwargs: dict[str, Any], capacity: int = _MAX_CONNECTIONS):
        self.kwargs = kwargs
        self._slots = threading.BoundedSemaphore(capacity)
        self._lock = threading.Lock()
        self._idle: list[Any] = []
        self._closed = False
        self._retry_at = 0.0

    @contextmanager
    def connection(self) -> Iterator[Any]:
        if not self._slots.acquire(blocking=False):
            raise DatabaseTelemetryError("Database connection pool exhausted")
        conn = None
        reusable = False
        try:
            for attempt in range(2):
                with self._lock:
                    if self._closed:
                        raise DatabaseTelemetryError("Database pool closed")
                    conn = self._idle.pop() if self._idle else None
                    if conn is None and time.monotonic() < self._retry_at:
                        raise DatabaseTelemetryError("Database connection retry cooling down")
                if conn is None:
                    try:
                        conn = psycopg2.connect(**self.kwargs)
                    except psycopg2.Error as exc:
                        with self._lock:
                            self._retry_at = time.monotonic() + 5
                        raise DatabaseTelemetryError(type(exc).__name__) from None
                try:
                    with conn.cursor() as cur:
                        cur.execute("SET LOCAL statement_timeout = %s", (str(_STATEMENT_TIMEOUT_MS),))
                    break
                except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
                    conn.close()
                    conn = None
                    if attempt:
                        raise DatabaseTelemetryError(type(exc).__name__) from None

            try:
                yield conn
                conn.commit()
                reusable = True
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
                # The transaction or commit may have reached the server. Never replay it.
                raise DatabaseTelemetryError(type(exc).__name__) from None
            except BaseException as exc:
                try:
                    conn.rollback()
                    reusable = True
                except psycopg2.Error:
                    pass
                if isinstance(exc, psycopg2.Error):
                    raise DatabaseTelemetryError(type(exc).__name__) from None
                raise
        finally:
            if conn is not None:
                with self._lock:
                    if reusable and not self._closed and not conn.closed:
                        self._idle.append(conn)
                        conn = None
                if conn is not None:
                    conn.close()
            self._slots.release()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()


def init_db_pool(db_url: str | None) -> bool:
    """Configure lazy, bounded connections without delaying API startup."""
    global _db_pool, _db_configured
    close_db_pool()
    _db_configured = bool(db_url)
    try:
        if db_url:
            _db_pool = _ConnectionPool(parse_database_url(db_url))
    except ValueError:
        logger.error("Invalid telemetry database configuration")
    return _db_pool is not None


def close_db_pool() -> None:
    global _db_pool, _db_configured
    active_pool, _db_pool = _db_pool, None
    _db_configured = False
    if active_pool is not None:
        active_pool.close()


@contextmanager
def get_db_connection() -> Iterator[Any]:
    active_pool = _db_pool
    if active_pool is None:
        raise DatabaseTelemetryError("Database unavailable or misconfigured")
    with active_pool.connection() as conn:
        yield conn


def is_user_id_column_present(conn: Any) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT EXISTS (
                SELECT FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'predictions'
                  AND column_name = 'user_id' AND udt_name = 'uuid'
            )
            """
        )
        return bool(cur.fetchone()[0])


def check_db_health() -> dict[str, Any]:
    started = time.monotonic()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM public.predictions LIMIT 0")
                cur.execute("SELECT has_table_privilege('public.predictions', 'INSERT')")
                writable = cur.fetchone()[0]
            ownership = is_user_id_column_present(conn)
        return {
            "healthy": bool(writable),
            "configured": _db_configured,
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
            "error_type": None if writable else "MissingInsertPrivilege",
            "user_id_column_present": ownership,
        }
    except DatabaseTelemetryError as exc:
        return {"healthy": False, "configured": _db_configured, "error_type": str(exc)}


def log_prediction(
    features_dict: dict,
    prediction_result: Any,
    model_run_id: str,
    user_id: str | None = None,
) -> bool:
    """Persist attribution atomically and report failed background writes."""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.predictions (
                    absolute_magnitude_h, estimated_diameter_min_km, estimated_diameter_max_km,
                    relative_velocity_kmph, miss_distance_km, orbiting_body,
                    is_hazardous, confidence, is_anomaly, anomaly_score, model_run_id, user_id
                ) VALUES (
                    %(absolute_magnitude_h)s, %(estimated_diameter_min_km)s, %(estimated_diameter_max_km)s,
                    %(relative_velocity_kmph)s, %(miss_distance_km)s, %(orbiting_body)s,
                    %(is_hazardous)s, %(confidence)s, %(is_anomaly)s, %(anomaly_score)s,
                    %(model_run_id)s, %(user_id)s
                )
                """,
                {
                    **features_dict,
                    "is_hazardous": prediction_result.is_hazardous,
                    "confidence": prediction_result.confidence,
                    "is_anomaly": prediction_result.is_anomaly,
                    "anomaly_score": prediction_result.anomaly_score,
                    "model_run_id": model_run_id,
                    "user_id": user_id,
                },
            )
        return True
    except DatabaseTelemetryError as exc:
        logger.warning(f"Prediction telemetry write failed ({exc})")
        return False
