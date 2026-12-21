import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import mlflow
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline

from asteroid_classifier.api import main
from asteroid_classifier.api.dashboard_routes import _BoundedTTLCache
from asteroid_classifier.core.exceptions import ModelNotLoadedError
from asteroid_classifier.models.predictor import AsteroidPredictor


def test_liveness_and_recovery_after_failed_first_load(monkeypatch):
    retry = threading.Event()
    predictor = SimpleNamespace(model=object(), run_id="run", model_version="18", explainer=object())
    load = MagicMock(side_effect=[RuntimeError("internal diagnostics"), None])

    def attempt():
        load()
        assert retry.wait(3)
        return predictor, "a" * 40

    monkeypatch.setattr(main, "_load_predictor", attempt)
    monkeypatch.setattr(main, "RETRY_MODEL_SECONDS", 0.01)
    monkeypatch.setattr(main, "check_db_health", lambda: {
        "healthy": True, "configured": True, "user_id_column_present": True,
    })

    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        retry.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            response = client.get("/ready")
            if response.status_code == 200:
                break
            time.sleep(0.01)
        assert response.json()["status"] == "ready"
        assert response.json()["source_sha"] == "a" * 40
        assert response.json()["loaded_model"]["run_id"] == "run"
    assert load.call_count == 2


def test_rf_pyfunc_roundtrip_and_probability_space_additivity(tmp_path, monkeypatch):
    frame = pd.DataFrame({"absolute_magnitude_h": [10., 11., 12., 24., 25., 26.]})
    pipeline = Pipeline([
        ("preprocessor", ColumnTransformer([("num", "passthrough", ["absolute_magnitude_h"])])),
        ("classifier", RandomForestClassifier(n_estimators=5, random_state=2)),
    ])
    pipeline.fit(frame, [0, 0, 0, 1, 1, 1])
    artifact_path = tmp_path / "legacy-rf"
    mlflow.sklearn.save_model(pipeline, str(artifact_path), pip_requirements=[])
    predictor = AsteroidPredictor(str(artifact_path))
    loaded_pipeline = predictor._unwrap_pipeline()
    transform = MagicMock(wraps=loaded_pipeline.named_steps["preprocessor"].transform)
    monkeypatch.setattr(loaded_pipeline.named_steps["preprocessor"], "transform", transform)
    result = predictor.predict_and_explain({"absolute_magnitude_h": 25.})
    assert transform.call_count == 1
    assert result.is_hazardous
    assert result.output_space == "probability"
    assert result.base_value + sum(feature["shap_contribution"] for feature in result.explanations) == pytest.approx(
        pipeline.predict_proba(pd.DataFrame({"absolute_magnitude_h": [25.]}))[0, 1]
    )


def test_alias_resolves_before_loading_and_conflicting_artifact_rejected(monkeypatch):
    client = MagicMock()
    client.get_model_version_by_alias.return_value = SimpleNamespace(version="18", run_id="expected")
    monkeypatch.setattr(mlflow, "MlflowClient", lambda: client)
    load = MagicMock(return_value=SimpleNamespace(metadata=SimpleNamespace(run_id="different")))
    monkeypatch.setattr(mlflow.pyfunc, "load_model", load)
    with pytest.raises(ModelNotLoadedError):
        AsteroidPredictor("models:/asteroid-hazard-classifier@champion")
    load.assert_called_once_with("models:/asteroid-hazard-classifier/18")


def test_cache_single_flight_and_stale_fallback():
    cache = _BoundedTTLCache(maxsize=2, ttl_seconds=-1)
    cache.set("champion", 18)
    entered, release = threading.Event(), threading.Event()

    def fail():
        entered.set()
        release.wait(3)
        raise OSError("network")

    worker = threading.Thread(target=lambda: cache.fetch("champion", fail))
    worker.start()
    try:
        assert entered.wait(2)
        assert cache.fetch("champion", MagicMock()) == (18, True)
    finally:
        release.set()
        worker.join(3)
    blocked = MagicMock()
    assert cache.fetch("champion", blocked) == (18, True)
    blocked.assert_not_called()
