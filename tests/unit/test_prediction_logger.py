from unittest.mock import MagicMock
import psycopg2
import pytest

from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.data import prediction_logger as pl


@pytest.fixture(autouse=True)
def reset_logger_state():
    pl.close_db_pool()
    pl._db_url = None
    pl._db_last_error_type = None
    pl._has_user_id_column = None
    pl._last_init_attempt_ts = 0.0
    yield
    pl.close_db_pool()
    pl._db_url = None


def test_parse_database_url_percent_encoded_port_6543():
    cfg = pl.parse_database_url(
        "postgresql://postgres.proj:p%3Fss%25w0rd@aws-1-ap.pooler.supabase.com:6543/postgres?sslmode=require"
    )
    assert cfg["host"] == "aws-1-ap.pooler.supabase.com"
    assert cfg["port"] == 6543
    assert cfg["password"] == "p?ss%w0rd"
    assert cfg["dbname"] == "postgres"
    assert cfg["sslmode"] == "require"
    assert cfg["connect_timeout"] == 5
    assert cfg["keepalives"] == 1


def test_parse_database_url_legacy_unescaped_qmark_fallback():
    cfg = pl.parse_database_url(
        "postgresql://user:raw?pass%here@aws-1-ap.pooler.supabase.com:6543/postgres"
    )
    assert cfg["host"] == "aws-1-ap.pooler.supabase.com"
    assert cfg["port"] == 6543
    assert cfg["password"] == "raw?pass%here"
    assert cfg["dbname"] == "postgres"
    assert cfg["sslmode"] == "require"


def test_get_db_connection_evicts_dead_socket_and_recovers(monkeypatch):
    dead_conn = MagicMock()
    dead_cursor = MagicMock()
    dead_cursor.execute.side_effect = psycopg2.OperationalError("server closed connection")
    dead_conn.cursor.return_value.__enter__.return_value = dead_cursor

    good_conn = MagicMock()
    good_cursor = MagicMock()
    good_cursor.fetchone.return_value = (1,)
    good_conn.cursor.return_value.__enter__.return_value = good_cursor

    fake_pool = MagicMock()
    fake_pool.getconn.side_effect = [dead_conn, good_conn]
    pl._db_pool = fake_pool
    pl._db_url = "postgresql://u:p@localhost:6543/postgres"

    with pl.get_db_connection() as conn:
        assert conn is good_conn

    fake_pool.putconn.assert_any_call(dead_conn, close=True)
    fake_pool.putconn.assert_any_call(good_conn, close=False)


def test_get_db_connection_raises_when_unconfigured():
    with pytest.raises(DatabaseTelemetryError):
        with pl.get_db_connection():
            pass


def test_log_prediction_uses_user_id_when_column_present():
    fake_pool = MagicMock()
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    fake_pool.getconn.return_value = conn

    pl._db_pool = fake_pool
    pl._db_url = "postgresql://u:p@localhost:6543/postgres"
    pl._has_user_id_column = True

    res = MagicMock(is_hazardous=False, confidence=0.88, is_anomaly=False, anomaly_score=0.04)
    ok = pl.log_prediction(
        {"absolute_magnitude_h": 24.0, "orbiting_body": "Earth"},
        res,
        "run_abc",
        user_id="user-uuid-1",
    )
    assert ok is True
    executed_sql = " ".join(str(call.args[0]) for call in cur.execute.call_args_list)
    assert "INSERT INTO predictions" in executed_sql
    assert "user_id" in executed_sql
