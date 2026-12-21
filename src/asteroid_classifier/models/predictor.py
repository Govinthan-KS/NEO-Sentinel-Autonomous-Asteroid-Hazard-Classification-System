from dataclasses import dataclass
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
        self._explainer_lock = threading.Lock()
        self._load_model()

    def _unwrap_pipeline(self) -> Any:
        pipeline = getattr(self.model, "_model_impl", None)
        if hasattr(pipeline, "sklearn_model"):
            pipeline = pipeline.sklearn_model
        return pipeline

    def _load_model(self) -> None:
        try:
            self.logger.info(f"[NEO-Sentinel] Loading MLflow model from: {self.model_uri}")
            self.model = mlflow.pyfunc.load_model(self.model_uri)
            self.logger.info("[NEO-Sentinel] Model loaded successfully.")

            try:
                self.run_id = getattr(self.model.metadata, "run_id", None)
            except Exception as exc:
                self.run_id = None
                self.logger.warning(f"[NEO-Sentinel] Could not extract run_id from champion model: {exc}")

            try:
                client = mlflow.MlflowClient()
                if "@" in self.model_uri and self.model_uri.startswith("models:/"):
                    model_part, alias_part = self.model_uri.removeprefix("models:/").split("@", 1)
                    mv = client.get_model_version_by_alias(model_part, alias_part)
                    self.model_version = str(mv.version)
                    if not self.run_id:
                        self.run_id = mv.run_id
            except Exception as exc:
                self.logger.warning(f"[NEO-Sentinel] Could not resolve registry version: {type(exc).__name__}")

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
                self.logger.warning(f"[NEO-Sentinel] Could not load anomaly detector: {exc}")

            try:
                import shap

                pipeline = self._unwrap_pipeline()
                if pipeline is not None and hasattr(pipeline, "named_steps"):
                    classifier = pipeline.named_steps.get("classifier")
                    if classifier is not None:
                        self.logger.info("[NEO-Sentinel] Caching SHAP TreeExplainer for the loaded champion model.")
                        self.explainer = shap.TreeExplainer(classifier)
                        cls_name = type(classifier).__name__.lower()
                        self.output_space = "probability" if "randomforest" in cls_name else "log_odds"
            except ImportError:
                self.logger.warning("[NEO-Sentinel] SHAP is not installed, explain endpoint will fail.")
            except Exception as exc:
                self.logger.error(f"[NEO-Sentinel] Failed to cache SHAP explainer: {exc}")

        except Exception as exc:
            self.logger.error(f"[NEO-Sentinel] Failed to load model from {self.model_uri}: {exc}")
            raise ModelNotLoadedError(str(exc))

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
        if self.model is None:
            raise ModelNotLoadedError("Model is not initialized.")

        try:
            df = pd.DataFrame([features_dict])
            prediction = self.model.predict(df)
            pipeline = self._unwrap_pipeline()

            if pipeline is not None and hasattr(pipeline, "predict_proba"):
                proba = pipeline.predict_proba(df)[0]
                confidence = float(max(proba))
            else:
                confidence = 1.0

            pred_val = bool(prediction[0])
            is_anomaly = None
            anomaly_score = None

            if self.anomaly_detector is not None and pipeline is not None and hasattr(pipeline, "named_steps"):
                preprocessor = pipeline.named_steps.get("preprocessor")
                if preprocessor is not None:
                    transformed_features = preprocessor.transform(df)
                    iso_pred = self.anomaly_detector.predict(transformed_features)[0]
                    is_anomaly = bool(iso_pred == -1)
                    anomaly_score = float(self.anomaly_detector.decision_function(transformed_features)[0])

            return PredictionResult(
                is_hazardous=pred_val,
                confidence=confidence,
                is_anomaly=is_anomaly,
                anomaly_score=anomaly_score,
            )
        except Exception as exc:
            self.logger.error(f"Prediction failed: {exc}")
            raise PredictionError(str(exc))

    def predict_and_explain(self, features_dict: dict) -> PredictionResult:
        """Compute prediction, anomaly signal, and SHAP explanations in a single pass."""
        if self.model is None:
            raise ModelNotLoadedError("Model is not initialized.")
        if self.explainer is None:
            raise PredictionError("SHAP Explainer was not successfully cached during model load.")

        try:
            res = self.predict(features_dict)
            pipeline = self._unwrap_pipeline()
            preprocessor = pipeline.named_steps.get("preprocessor") if pipeline is not None else None
            if preprocessor is None:
                raise PredictionError("Pipeline preprocessor unavailable for SHAP explanation.")

            df = pd.DataFrame([features_dict])
            transformed_features = preprocessor.transform(df)

            if hasattr(preprocessor, "get_feature_names_out"):
                feature_names = preprocessor.get_feature_names_out()
            else:
                feature_names = [f"feature_{i}" for i in range(transformed_features.shape[1])]

            with self._explainer_lock:
                shap_vals = self.explainer.shap_values(transformed_features)

            if isinstance(shap_vals, list):
                shap_vals = shap_vals[1]

            shap_arr = np.asarray(shap_vals)
            if shap_arr.ndim == 3:
                shap_arr = shap_arr[0, :, 1]
            elif shap_arr.ndim == 2:
                shap_arr = shap_arr[0]

            contributions = []
            for raw_name, shap_val in zip(feature_names, shap_arr):
                clean_name = str(raw_name).removeprefix("num__").removeprefix("cat__")
                if isinstance(shap_val, np.ndarray) and shap_val.size > 1:
                    scalar_shap = float(np.ravel(shap_val)[1])
                else:
                    scalar_shap = float(np.ravel(shap_val)[0]) if isinstance(shap_val, np.ndarray) else float(shap_val)

                contributions.append(
                    {
                        "feature_name": str(raw_name),
                        "feature_value": self._raw_feature_value(clean_name, features_dict),
                        "shap_contribution": scalar_shap,
                    }
                )

            contributions.sort(key=lambda x: abs(x["shap_contribution"]), reverse=True)
            res.explanations = contributions
            res.base_value = self._extract_base_value()
            res.output_space = self.output_space
            return res
        except (ModelNotLoadedError, PredictionError):
            raise
        except Exception as exc:
            self.logger.error(f"Explanation failed: {exc}")
            raise PredictionError(f"Failed to generate SHAP explanation: {exc}")

    def explain(self, features_dict: dict) -> Tuple[bool, float, list]:
        """Backward-compatible tuple interface delegating to predict_and_explain."""
        res = self.predict_and_explain(features_dict)
        return res.is_hazardous, res.confidence, res.explanations or []
