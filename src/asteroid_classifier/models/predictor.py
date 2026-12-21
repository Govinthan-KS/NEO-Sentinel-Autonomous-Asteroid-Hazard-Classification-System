from dataclasses import dataclass
import re
import threading
from typing import Any, Optional, Tuple

import mlflow
import numpy as np
import pandas as pd

from asteroid_classifier.core.exceptions import ModelNotLoadedError, PredictionError
from asteroid_classifier.core.logging import get_logger


@dataclass
class PredictionResult:
    is_hazardous: bool
    confidence: float
    pha_probability: Optional[float] = None
    is_anomaly: Optional[bool] = None
    anomaly_score: Optional[float] = None
    explanations: Optional[list[dict[str, Any]]] = None
    base_value: Optional[float] = None
    output_space: Optional[str] = None


class AsteroidPredictor:
    def __init__(self, model_uri: str):
        self.logger = get_logger()
        self.model_uri = model_uri
        self.model = None
        self.run_id: str | None = None
        self.model_version: str | None = None
        self.explainer = None
        self.anomaly_detector = None
        self.output_space: str = "log_odds"
        self._inference_lock = threading.Lock()
        self._load_model()

    def _unwrap_pipeline(self) -> Any:
        pipeline = getattr(self.model, "_model_impl", None)
        if hasattr(pipeline, "sklearn_model"):
            pipeline = pipeline.sklearn_model
        return pipeline

    def _load_model(self) -> None:
        try:
            resolved_uri = self.model_uri
            version = re.fullmatch(r"models:/([^/@]+)(?:@([^/]+)|/(\d+))", self.model_uri)
            registered = None
            if version:
                name, alias, number = version.groups()
                client = mlflow.MlflowClient()
                registered = (
                    client.get_model_version_by_alias(name, alias) if alias else client.get_model_version(name, number)
                )
                resolved_uri = f"models:/{name}/{registered.version}"

            self.model = mlflow.pyfunc.load_model(resolved_uri)
            artifact_run = getattr(self.model.metadata, "run_id", None)
            if registered is not None:
                if not registered.run_id or (artifact_run and artifact_run != registered.run_id):
                    raise ModelNotLoadedError("Loaded artifact does not match the resolved model version")
                self.model_version = str(registered.version)
            self.run_id = artifact_run or (registered.run_id if registered else None)
            try:
                if self.run_id:
                    client = mlflow.MlflowClient()
                    artifacts = [a.path for a in client.list_artifacts(self.run_id)]
                    if "anomaly_detector" in artifacts:
                        anomaly_uri = f"runs:/{self.run_id}/anomaly_detector"
                        self.logger.info(f"[NEO-Sentinel] Attempting to load anomaly detector from {anomaly_uri}")
                        self.anomaly_detector = mlflow.sklearn.load_model(anomaly_uri)
                    else:
                        self.logger.info(f"[NEO-Sentinel] No 'anomaly_detector' artifact found in run {self.run_id}.")
            except Exception as exc:
                self.logger.warning(f"[NEO-Sentinel] Could not load anomaly detector: {type(exc).__name__}")

            try:
                import shap

                pipeline = self._unwrap_pipeline()
                if pipeline is not None and hasattr(pipeline, "named_steps"):
                    classifier = pipeline.named_steps.get("classifier")
                    if classifier is not None:
                        self.logger.info("[NEO-Sentinel] Caching SHAP TreeExplainer for the loaded champion model.")
                        self.explainer = shap.TreeExplainer(classifier)
                        cls_name = type(classifier).__name__.lower()
                        if cls_name == "randomforestclassifier":
                            self.output_space = "probability"
                        elif cls_name not in {"xgbclassifier", "lgbmclassifier"}:
                            self.explainer = None
            except ImportError:
                self.logger.warning("[NEO-Sentinel] SHAP is not installed, explain endpoint will fail.")
            except Exception as exc:
                self.logger.error(f"[NEO-Sentinel] Failed to cache SHAP explainer: {type(exc).__name__}")

        except Exception as exc:
            self.logger.error(f"[NEO-Sentinel] Failed to load model: {type(exc).__name__}")
            raise ModelNotLoadedError("Model artifact is unavailable") from None

    def _raw_feature_value(self, clean_name: str, features_dict: dict) -> float:
        if clean_name in features_dict:
            raw = features_dict[clean_name]
            if isinstance(raw, (int, float)):
                return float(raw)
        if clean_name.startswith("orbiting_body_"):
            expected_body = clean_name.removeprefix("orbiting_body_")
            return 1.0 if features_dict.get("orbiting_body") == expected_body else 0.0
        return 0.0

    def _extract_base_value(self) -> float | None:
        if self.explainer is None:
            return None
        ev = getattr(self.explainer, "expected_value", None)
        if ev is None:
            return None
        arr = np.ravel(np.asarray(ev, dtype=float))
        if arr.size == 0:
            return None
        if arr.size >= 2:
            return float(arr[1])
        return float(arr[0])

    def predict(self, features_dict: dict) -> PredictionResult:
        return self._predict(features_dict, include_explanation=False)

    def predict_and_explain(self, features_dict: dict) -> PredictionResult:
        return self._predict(features_dict, include_explanation=True)

    def _predict(self, features_dict: dict, include_explanation: bool) -> PredictionResult:
        if self.model is None:
            raise ModelNotLoadedError("Model is not initialized")

        try:
            with self._inference_lock:
                df = pd.DataFrame([features_dict])
                pipeline = self._unwrap_pipeline()
                steps = getattr(pipeline, "named_steps", {})
                preprocessor = steps.get("preprocessor")
                classifier = steps.get("classifier")
                transformed = preprocessor.transform(df) if preprocessor is not None else None
                if (
                    transformed is not None
                    and len(steps) == 2
                    and type(classifier).__name__ in {"RandomForestClassifier", "XGBClassifier", "LGBMClassifier"}
                    and np.array_equal(classifier.classes_, [0, 1])
                ):
                    probabilities = classifier.predict_proba(transformed)[0]
                    verdict = bool(np.argmax(probabilities))
                    confidence = float(max(probabilities))
                    pha_probability = float(probabilities[1])
                else:
                    verdict = bool(self.model.predict(df)[0])
                    if hasattr(pipeline, "predict_proba"):
                        probabilities = pipeline.predict_proba(df)[0]
                        confidence = float(max(probabilities))
                        pha_probability = (
                            float(probabilities[1])
                            if len(probabilities) >= 2
                            else (confidence if verdict else 1.0 - confidence)
                        )
                    else:
                        confidence = 1.0
                        pha_probability = 1.0 if verdict else 0.0

                result = PredictionResult(
                    is_hazardous=verdict,
                    confidence=confidence,
                    pha_probability=pha_probability,
                )
                if transformed is not None and self.anomaly_detector is not None:
                    try:
                        score = float(self.anomaly_detector.decision_function(transformed)[0])
                        if np.isfinite(score):
                            result.anomaly_score = score
                            result.is_anomaly = score < 0
                    except Exception as exc:
                        self.logger.warning(f"Anomaly scoring unavailable ({type(exc).__name__})")
                if include_explanation and self.explainer is not None and transformed is not None:
                    try:
                        result.explanations = self._contributions(preprocessor, transformed, features_dict)
                        result.base_value = self._extract_base_value()
                        result.output_space = self.output_space
                    except Exception as exc:
                        self.logger.warning(f"SHAP explanation unavailable ({type(exc).__name__})")
                return result
        except Exception as exc:
            self.logger.error(f"Prediction failed ({type(exc).__name__})")
            raise PredictionError("Prediction failed") from None

    def _contributions(self, preprocessor, transformed, features_dict: dict) -> list[dict[str, Any]]:
        if hasattr(preprocessor, "get_feature_names_out"):
            names = preprocessor.get_feature_names_out()
        else:
            names = [f"feature_{i}" for i in range(transformed.shape[1])]
        values = self.explainer.shap_values(transformed)
        if isinstance(values, list):
            values = values[1]
        values = np.asarray(values)
        if values.ndim == 3:
            values = values[0, :, 1]
        elif values.ndim == 2:
            values = values[0]
        if values.shape != (len(names),) or not np.isfinite(values).all():
            raise ValueError("Unexpected SHAP output")
        contributions = [
            {
                "feature_name": str(name),
                "feature_value": self._raw_feature_value(
                    str(name).removeprefix("num__").removeprefix("cat__"), features_dict
                ),
                "shap_contribution": float(value),
            }
            for name, value in zip(names, values, strict=True)
        ]
        return sorted(contributions, key=lambda item: abs(item["shap_contribution"]), reverse=True)

    def explain(self, features_dict: dict) -> Tuple[bool, float, list]:
        """Backward-compatible tuple interface delegating to predict_and_explain."""
        res = self.predict_and_explain(features_dict)
        return res.is_hazardous, res.confidence, res.explanations or []
