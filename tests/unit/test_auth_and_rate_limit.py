import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import MagicMock, patch

from asteroid_classifier.api.auth import (
    ALLOWED_JWT_ALGORITHMS,
    CONTACT_RATE_LIMIT_STATE,
    RATE_LIMIT_STATE,
    get_client_ip,
    rate_limit_contact,
)
from asteroid_classifier.api.main import app


class MockPrediction:
    is_hazardous = True
    confidence = 0.99
    is_anomaly = False
    anomaly_score = 0.1


DUMMY_FEATURES = {
    "absolute_magnitude_h": 20.0,
    "estimated_diameter_min_km": 0.1,
    "estimated_diameter_max_km": 0.3,
    "relative_velocity_kmph": 10000.0,
    "miss_distance_km": 5000000.0,
}


@pytest.fixture(autouse=True)
def reset_state():
    RATE_LIMIT_STATE.clear()
    CONTACT_RATE_LIMIT_STATE.clear()
    app.state.predictor = MagicMock()
    app.state.predictor.run_id = "run_test_123"
    app.state.predictor.model_version = "18"
    app.state.predictor.predict.return_value = MockPrediction()
    yield
    RATE_LIMIT_STATE.clear()
    CONTACT_RATE_LIMIT_STATE.clear()


def test_hs256_excluded_from_jwks_algorithms():
    assert "HS256" not in ALLOWED_JWT_ALGORITHMS
    assert set(ALLOWED_JWT_ALGORITHMS) == {"ES256", "ES384", "RS256", "PS256"}


def test_unauthenticated_request_rejected():
    client = TestClient(app)
    response = client.post("/predict", json=DUMMY_FEATURES)
    assert response.status_code in (401, 403)


@patch("asteroid_classifier.api.auth.jwks_client.get_signing_key_from_jwt")
@patch("asteroid_classifier.api.auth.jwt.decode")
def test_authenticated_request_passes(mock_jwt_decode, mock_get_signing_key):
    mock_jwt_decode.return_value = {
        "sub": "test_user_123",
        "email": "test@example.com",
        "role": "authenticated",
    }
    client = TestClient(app)
    headers = {"Authorization": "Bearer fake-jwt-token"}
    response = client.post("/predict", json=DUMMY_FEATURES, headers=headers)
    assert response.status_code == 200
    assert response.json()["is_hazardous"] is True
    _, kwargs = mock_jwt_decode.call_args
    assert kwargs["algorithms"] == ALLOWED_JWT_ALGORITHMS


@patch("asteroid_classifier.api.auth.jwks_client.get_signing_key_from_jwt")
@patch("asteroid_classifier.api.auth.jwt.decode")
def test_rate_limiting_predict_10_per_minute(mock_jwt_decode, mock_get_signing_key):
    mock_jwt_decode.return_value = {
        "sub": "test_user_rate_limit",
        "email": "test@example.com",
        "role": "authenticated",
    }
    client = TestClient(app)
    headers = {"Authorization": "Bearer fake-jwt-token"}
    for i in range(10):
        resp = client.post("/predict", json=DUMMY_FEATURES, headers=headers)
        assert resp.status_code == 200, f"Request {i+1} failed: {resp.text}"
    resp11 = client.post("/predict", json=DUMMY_FEATURES, headers=headers)
    assert resp11.status_code == 429
    assert "Rate limit exceeded" in resp11.json()["detail"]


def test_forwarded_headers_not_trusted_by_default(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    req = MagicMock()
    req.client.host = "198.51.100.10"
    req.headers = {"x-forwarded-for": "1.2.3.4, 5.6.7.8"}
    assert get_client_ip(req) == "198.51.100.10"


def test_forwarded_headers_select_rightmost_untrusted_hop(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "1")
    req = MagicMock()
    req.client.host = "10.0.0.1"
    # Attacker prepended 127.0.0.1; trusted proxy appended real client IP 203.0.113.50
    req.headers = {"x-forwarded-for": "127.0.0.1, 203.0.113.50"}
    assert get_client_ip(req) == "203.0.113.50"


def test_contact_rate_limit_ignores_spoofed_xff_when_disabled(monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    test_app = FastAPI()

    @test_app.post("/c")
    def _c(u=None):
        return {"ok": True}

    req1 = MagicMock()
    req1.client.host = "198.51.100.99"
    req1.headers = {"x-forwarded-for": "1.1.1.1"}
    req2 = MagicMock()
    req2.client.host = "198.51.100.99"
    req2.headers = {"x-forwarded-for": "2.2.2.2"}

    for _ in range(3):
        rate_limit_contact(req1, current_user=None)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        rate_limit_contact(req2, current_user=None)
    assert exc_info.value.status_code == 429
