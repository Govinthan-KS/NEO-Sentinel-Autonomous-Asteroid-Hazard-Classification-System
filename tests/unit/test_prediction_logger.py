from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import MagicMock

import psycopg2
import pytest

from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.data import prediction_logger as pl


@pytest.fixture(autouse=True)
def reset_pool():
    pl.close_db_pool()
    yield
    pl.close_db_pool()


def test_percent_encoded_single_decode_and_certificate_verification():
    config = pl.parse_database_url(
        "postgresql://neo.proj:p%3Fss%2525%40%2B@pooler.supabase.com:6543/db%2Bname"
        "?sslmode=verify-full&sslrootcert=%2Fapp%2Fca.pem"
    )
    assert (config["host"], config["port"], config["user"]) == ("pooler.supabase.com", 6543, "neo.proj")
    assert config["password"] == "p?ss%25@+"
    assert config["dbname"] == "db+name"
    assert config["sslmode"] == "verify-full"
    assert config["sslrootcert"] == "/app/ca.pem"


@pytest.mark.parametrize("dsn", [
    "postgresql://u:raw?pass%here@pooler.supabase.com:6543/postgres",
    "postgresql://u:pw@pooler.supabase.com:6543/postgres?sslmode=require",
    "postgresql://u:pw@pooler.supabase.com:6543/postgres?sslmode=disable",
])
def test_reject_unencoded_and_unverified_remote_dsn(dsn):
    with pytest.raises(ValueError):
        pl.parse_database_url(dsn)


def test_stale_socket_evicted_before_query(monkeypatch):
    dead, good = MagicMock(), MagicMock(closed=0)
    dead.cursor.return_value.__enter__.return_value.execute.side_effect = psycopg2.OperationalError()
    connect = MagicMock(side_effect=[dead, good])
    monkeypatch.setattr(pl.psycopg2, "connect", connect)
    active = pl._ConnectionPool({})
    with active.connection() as conn:
        assert conn is good
    with active.connection() as conn:
        assert conn is good
    assert connect.call_count == 2
    dead.close.assert_called_once()
    assert good.commit.call_count == 2


def test_pool_checkout_never_waits_for_inflight_connect(monkeypatch):
    started, ready = Event(), Event()

    def connect():
        started.set()
        assert ready.wait(3)
        return MagicMock(closed=0)

    monkeypatch.setattr(pl.psycopg2, "connect", connect)
    pool = pl._ConnectionPool({}, capacity=1)

    def checkout():
        with pool.connection():
            pass

    with ThreadPoolExecutor(max_workers=1) as executor:
        waiter = executor.submit(checkout)
        try:
            assert started.wait(2)
            with pytest.raises(DatabaseTelemetryError, match="exhausted"):
                checkout()
        finally:
            ready.set()
        waiter.result(timeout=3)
    checkout()


def test_transaction_rollback_and_no_commit_replay(monkeypatch):
    conn = MagicMock(closed=0)
    connect = MagicMock(return_value=conn)
    monkeypatch.setattr(pl.psycopg2, "connect", connect)
    active = pl._ConnectionPool({})
    with pytest.raises(DatabaseTelemetryError, match="UndefinedColumn"):
        with active.connection():
            raise psycopg2.errors.UndefinedColumn()
    conn.rollback.assert_called_once()
    conn.commit.side_effect = psycopg2.OperationalError()
    with pytest.raises(DatabaseTelemetryError, match="OperationalError"):
        with active.connection():
            pass
    conn.close.assert_called_once()
    connect.assert_called_once()


def test_get_db_connection_raises_when_unconfigured():
    with pytest.raises(DatabaseTelemetryError):
        with pl.get_db_connection():
            pass
