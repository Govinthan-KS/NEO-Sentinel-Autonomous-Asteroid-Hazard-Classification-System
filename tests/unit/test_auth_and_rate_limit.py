from concurrent.futures import ThreadPoolExecutor
import time
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from asteroid_classifier.api import auth
from asteroid_classifier.api.main import app

DUMMY_FEATURES = {
    "absolute_magnitude_h": 20.0,
    "estimated_diameter_min_km": 0.1,
    "estimated_diameter_max_km": 0.3,
    "relative_velocity_kmph": 10000.0,
    "miss_distance_km": 5000000.0,
}


@pytest.fixture
def signed_session(monkeypatch):
    monkeypatch.setattr(auth, "SUPABASE_URL", "https://example.supabase.co")
    client = jwt.PyJWKClient("https://example.supabase.co/local-jwks", cache_jwk_set=False)
    monkeypatch.setattr(auth, "jwks_client", client)
    monkeypatch.setattr(auth, "_next_jwks_lookup", 0.0)
    monkeypatch.setattr(auth, "_last_jwks_error_until", 0.0)
    monkeypatch.setattr(auth, "_jwks_refresh_in_progress", False)
    private_key = ec.generate_private_key(ec.SECP256R1())
    public = jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    public.update(kid="signing-key", use="sig", alg="ES256")
    jwks = {"keys": [public]}
    fetch = MagicMock(return_value=jwks)
    monkeypatch.setattr(client, "fetch_data", fetch)
    monkeypatch.setattr(auth, "_cached_signing_keys", (0.0, {}))
    claims = {
        "sub": str(uuid4()),
        "iss": f"{auth.SUPABASE_URL}/auth/v1",
        "aud": "authenticated",
        "role": "authenticated",
        "exp": int(time.time()) + 600,
    }

    def encode(**overrides):
        payload = {key: value for key, value in (claims | overrides).items() if value is not None}
        return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": "signing-key"})

    return encode, fetch


def test_auth_requires_real_valid_claims(signed_session):
    encode, _ = signed_session
    assert auth._decode_token(encode())["role"] == "authenticated"


@pytest.mark.parametrize("claims", [
    {"iss": "https://other.example/auth/v1"},
    {"aud": "wrong"},
    {"exp": None},
    {"exp": 1},
    {"sub": None},
    {"sub": "not-a-uuid"},
    {"role": "service_role"},
    {"role": None},
    {"nbf": 4000000000},
])
def test_ineligible_claims_return_401(signed_session, claims):
    encode, _ = signed_session
    response = TestClient(app).post(
        "/predict", json=DUMMY_FEATURES, headers={"Authorization": f"Bearer {encode(**claims)}"}
    )
    assert response.status_code == 401


def test_symmetric_token_rejected_before_key_lookup(signed_session):
    _, fetch = signed_session
    token = jwt.encode({"sub": str(uuid4())}, "unit-test-only" * 4, algorithm="HS256", headers={"kid": "test"})
    with pytest.raises(jwt.InvalidTokenError):
        auth._decode_token(token)
    fetch.assert_not_called()


def test_jwks_repeated_unknown_keys_are_throttled(signed_session):
    _, fetch = signed_session
    with pytest.raises(jwt.InvalidTokenError):
        auth._signing_key("unknown-a")
    with pytest.raises(jwt.InvalidTokenError):
        auth._signing_key("unknown-b")
    assert fetch.call_count == 1
    assert auth._signing_key("signing-key").algorithm_name == "ES256"


def test_jwks_single_flight_concurrent_cold_cache_requests(signed_session, monkeypatch):
    encode, _ = signed_session
    call_count = 0
    orig_fetch = auth.jwks_client.fetch_data

    def slow_fetch():
        nonlocal call_count
        call_count += 1
        time.sleep(0.15)
        return orig_fetch()

    monkeypatch.setattr(auth.jwks_client, "fetch_data", slow_fetch)
    tokens = [encode() for _ in range(5)]

    with ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(auth._decode_token, tokens))

    assert len(results) == 5
    assert all(r["role"] == "authenticated" for r in results)
    assert call_count == 1


def test_jwks_key_rotation_recovers_after_cooldown(signed_session, monkeypatch):
    _, fetch = signed_session
    assert auth._signing_key("signing-key").key_id == "signing-key"
    assert fetch.call_count == 1

    # Rotate upstream JWKS to include rotated-key
    rotated_priv = ec.generate_private_key(ec.SECP256R1())
    rotated_pub = jwt.algorithms.ECAlgorithm.to_jwk(rotated_priv.public_key(), as_dict=True)
    rotated_pub.update(kid="rotated-key", use="sig", alg="ES256")
    fetch.return_value = {"keys": [rotated_pub]}

    # Immediately allowed since previous refresh succeeded with no unknown-kid cooldown
    key = auth._signing_key("rotated-key")
    assert key.key_id == "rotated-key"
    assert fetch.call_count == 2


def test_jwks_upstream_outage_returns_503_not_401(signed_session, monkeypatch):
    encode, fetch = signed_session
    fetch.side_effect = OSError("network unreachable")
    monkeypatch.setattr(auth, "_JWKS_FETCH_RETRY_DELAY_SECONDS", 0.01)

    resp = TestClient(app).post(
        "/predict", json=DUMMY_FEATURES, headers={"Authorization": f"Bearer {encode()}"}
    )
    assert resp.status_code == 503
    assert resp.headers.get("retry-after") == "2"
    assert fetch.call_count == auth._JWKS_FETCH_MAX_ATTEMPTS


def test_jwt_bounded_clock_skew_leeway_accepts_minor_drift_and_rejects_expired(signed_session):
    encode, _ = signed_session
    now = int(time.time())
    # Fresh OAuth token with nbf 3 seconds ahead of container clock succeeds within leeway=10s
    assert auth._decode_token(encode(nbf=now + 3))["role"] == "authenticated"
    # Token expired well past leeway still fails with 401
    resp = TestClient(app).post(
        "/predict",
        json=DUMMY_FEATURES,
        headers={"Authorization": f"Bearer {encode(exp=now - 60)}"},
    )
    assert resp.status_code == 401


def test_rejected_auth_never_executes_inference_or_telemetry(signed_session, monkeypatch):
    predictor = MagicMock()
    monkeypatch.setattr(app.state, "predictor", predictor, raising=False)
    resp = TestClient(app).post(
        "/predict?include_explanation=true",
        json=DUMMY_FEATURES,
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert resp.status_code == 401
    predictor.predict.assert_not_called()
    predictor.predict_and_explain.assert_not_called()


def test_authenticated_prediction_limit_uses_subject(signed_session, monkeypatch):
    encode, _ = signed_session
    predictor = MagicMock()
    predictor.model_version = "18"
    predictor.run_id = "test-run"
    predictor.predict.return_value = MagicMock(
        is_hazardous=True, confidence=0.99, is_anomaly=False, anomaly_score=0.1,
        explanations=None, base_value=None, output_space=None,
    )
    monkeypatch.setattr(app.state, "predictor", predictor, raising=False)
    client = TestClient(app)
    token = encode()
    for _ in range(auth.MAX_REQUESTS_PER_WINDOW):
        r = client.post("/predict", json=DUMMY_FEATURES, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
    denied = client.post("/explain", json=DUMMY_FEATURES, headers={"Authorization": f"Bearer {encode()}"})
    assert denied.status_code == 429


def test_anonymous_request_rejected():
    assert TestClient(app).post("/predict", json=DUMMY_FEATURES).status_code == 401


def test_contact_quota_ignores_forwarded_headers(monkeypatch):
    monkeypatch.setattr(auth, "CONTACT_RATE_LIMIT_STATE", {})
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("RESEND_API_KEY", "")
    client = TestClient(app)
    form = {"name": "Guest", "email": "guest@example.test", "subject": "Hi", "message": "Message"}
    for _ in range(auth.CONTACT_MAX_REQUESTS):
        assert client.post("/contact", json=form).status_code == 503
    assert client.post("/contact", json=form, headers={"X-Forwarded-For": "192.0.2.42"}).status_code == 429
