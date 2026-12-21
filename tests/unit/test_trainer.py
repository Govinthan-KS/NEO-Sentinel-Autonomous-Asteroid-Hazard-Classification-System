from unittest.mock import MagicMock, patch
import numpy as np
import pandas as pd

from asteroid_classifier.models.trainer import train_single_model


@patch("asteroid_classifier.models.trainer.mlflow")
def test_train_single_model_xgboost_scale_pos_weight_fallback(mock_mlflow):
    X_train = pd.DataFrame(
        {
            "absolute_magnitude_h": [20.0, 22.1, 21.0, 19.5],
            "estimated_diameter_min_km": [0.1, 0.3, 0.2, 0.4],
            "estimated_diameter_max_km": [0.2, 0.5, 0.3, 0.6],
            "relative_velocity_kmph": [15000, 20000, 18000, 16000],
            "miss_distance_km": [1e6, 2e6, 1.5e6, 1.2e6],
            "orbiting_body": ["Earth", "Earth", "Earth", "Earth"],
        }
    )
    y_train = np.array([0, 0, 0, 1])  # minority=1 -> triggers scale_pos_weight fallback

    training_config = {
        "use_smote": True,
        "random_state": 42,
        "thresholds": {"recall": 0.0, "f1": 0.0, "roc_auc": 0.0},
    }
    model_config = {
        "model_type": "xgboost",
        "display_name": "XGBoost-Test",
        "n_estimators": 5,
        "scale_pos_weight": 1,
    }

    mock_run = MagicMock()
    mock_run.info.run_id = "test_run_id_123"
    mock_mlflow.start_run.return_value.__enter__.return_value = mock_run

    with patch("asteroid_classifier.models.trainer.build_estimator") as mock_build_est, patch(
        "asteroid_classifier.models.trainer.evaluate_model",
        return_value={"recall": 1.0, "precision": 0.8, "f1": 0.89, "roc_auc": 0.95},
    ):
        mock_clf = MagicMock()
        mock_clf.predict.return_value = y_train
        mock_clf.predict_proba.return_value = np.array([[0.9, 0.1], [0.8, 0.2], [0.7, 0.3], [0.1, 0.9]])
        mock_build_est.return_value = mock_clf

        res = train_single_model(X_train, y_train, X_train.copy(), y_train.copy(), training_config, model_config)

        mock_build_est.assert_called_once()
        passed_type, passed_params = mock_build_est.call_args[0]
        assert passed_type == "xgboost"
        assert passed_params["scale_pos_weight"] == 3.0
        assert res["passed_threshold"] is True
        mock_mlflow.sklearn.log_model.assert_called_once()
