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
