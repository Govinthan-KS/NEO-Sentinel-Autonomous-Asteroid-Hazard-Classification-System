import pytest
from pydantic import ValidationError

from asteroid_classifier.api.schemas import (
    AsteroidFeatures,
    ContactRequest,
    PredictionResponse,
)


def test_asteroid_features_valid():
    f = AsteroidFeatures(
        absolute_magnitude_h=19.8,
        estimated_diameter_min_km=0.28,
        estimated_diameter_max_km=0.63,
        relative_velocity_kmph=41200.0,
        miss_distance_km=4200000.0,
    )
    assert f.orbiting_body == "Earth"


def test_asteroid_features_rejects_max_lt_min():
    with pytest.raises(ValidationError):
        AsteroidFeatures(
            absolute_magnitude_h=20.0,
            estimated_diameter_min_km=0.5,
            estimated_diameter_max_km=0.2,
            relative_velocity_kmph=10000.0,
            miss_distance_km=1000000.0,
        )


def test_contact_request_rejects_invalid_email_and_oversized_body():
    with pytest.raises(ValidationError):
        ContactRequest(name="Alice", email="not-an-email", subject="Hi", message="Hello")

    with pytest.raises(ValidationError):
        ContactRequest(name="   ", email="alice@example.com", subject="Hi", message="Hello")

    with pytest.raises(ValidationError):
        ContactRequest(
            name="Alice",
            email="alice@example.com",
            subject="Oversized",
            message="x" * 4001,
        )


def test_prediction_response_supports_optional_explanations():
    resp = PredictionResponse(
        is_hazardous=False,
        confidence=0.92,
        model_version="18",
        model_run_id="run123",
        base_value=-0.42,
        output_space="log_odds",
        explanations=[
            {
                "feature_name": "num__absolute_magnitude_h",
                "feature_value": 24.1,
                "shap_contribution": -1.35,
            }
        ],
    )
    assert resp.explanations is not None
    assert resp.explanations[0].feature_value == 24.1
