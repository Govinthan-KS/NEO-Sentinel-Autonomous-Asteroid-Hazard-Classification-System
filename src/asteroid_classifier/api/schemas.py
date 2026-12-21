import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class AsteroidFeatures(BaseModel):
    absolute_magnitude_h: float = Field(..., gt=0, lt=50, description="Absolute magnitude H (brightness proxy)")
    estimated_diameter_min_km: float = Field(..., gt=0, le=1000, description="Minimum estimated diameter in km")
    estimated_diameter_max_km: float = Field(..., gt=0, le=1000, description="Maximum estimated diameter in km")
    relative_velocity_kmph: float = Field(..., ge=0, le=300000, description="Speed relative to Earth in km/h")
    miss_distance_km: float = Field(..., ge=0, allow_inf_nan=False, description="Closest approach distance in km")
    orbiting_body: Literal["Earth"] = Field(default="Earth", description="Body it orbits (must be Earth)")

    @model_validator(mode="after")
    def check_diameters(self):
        if self.estimated_diameter_max_km < self.estimated_diameter_min_km:
            raise ValueError("estimated_diameter_max_km must be greater than or equal to estimated_diameter_min_km")
        return self


class FeatureContribution(BaseModel):
    feature_name: str = Field(..., description="Name of the feature")
    feature_value: float = Field(..., description="Raw input value of the feature")
    shap_contribution: float = Field(..., description="SHAP contribution toward the hazardous class")


class PredictionResponse(BaseModel):
    is_hazardous: bool = Field(..., description="Predicted PHA classification outcome")
    confidence: float = Field(..., ge=0, le=1, description="Predicted class confidence score")
    pha_probability: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Uncalibrated model score for the PHA class P(PHA) (not an Earth-impact probability)",
    )
    is_anomaly: bool | None = Field(default=None, description="Flagged as statistical anomaly")
    anomaly_score: float | None = Field(
        default=None, description="Isolation Forest decision score (lower indicates stronger outlier)"
    )
    model_alias: str = Field(default="champion", description="Registry alias serving inference")
    model_version: str | None = Field(default=None, description="Loaded MLflow model version")
    model_run_id: str | None = Field(default=None, description="Loaded MLflow run ID")
    explanations: list[FeatureContribution] | None = Field(
        default=None, description="Optional consolidated SHAP explanations"
    )
    base_value: float | None = Field(default=None, description="SHAP explainer expected value for class 1")
    output_space: str | None = Field(default=None, description="SHAP attribution space ('probability' or 'log_odds')")


class ExplainResponse(PredictionResponse):
    explanations: list[FeatureContribution] = Field(..., description="List of feature contributions via SHAP")


class ErrorResponse(BaseModel):
    error: str
    message: str
    request_id: str | None = None


class LoadedModelInfo(BaseModel):
    model_uri: str | None = None
    model_alias: str = "champion"
    model_version: str | None = None
    run_id: str | None = None
    loaded: bool = False
    anomaly_detector_loaded: bool = False
    shap_explainer_loaded: bool = False


class DependencyStatus(BaseModel):
    healthy: bool
    configured: bool
    latency_ms: float | None = None
    error_type: str | None = None
    user_id_column_present: bool | None = None


class ReadinessResponse(BaseModel):
    source_sha: str | None = None
    status: Literal["ready", "degraded", "unavailable"]
    service: str = "NEO-Sentinel"
    uptime_seconds: float
    loaded_model: LoadedModelInfo
    dependencies: dict[str, DependencyStatus]


class DependencyHealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]
    timestamp_utc: str
    dependencies: dict[str, DependencyStatus]


class ChampionMetricsResponse(BaseModel):
    version: str | None = None
    run_id: str | None = None
    recall: float | None = None
    f1: float | None = None
    roc_auc: float | None = None
    dvc_hash: str | None = None
    model_name: str | None = None
    run_name: str | None = None
    trained_date: str | None = None
    days_since_trained: int | None = None
    last_challenged_date: str | None = None
    days_since_last_challenge: int | None = None
    loaded_run_id: str | None = None
    loaded_version: str | None = None
    serving_matches_registry: bool | None = None


class LeaderboardRun(BaseModel):
    run_id: str
    display_name: str
    recall: float | None
    precision: float | None
    f1: float | None
    roc_auc: float | None
    run_date: str
    is_champion: bool


class DashboardSummaryResponse(BaseModel):
    total_predictions: int
    hazard_rate: float
    anomaly_rate: float
    current_model_run_id: str | None


class PersonalSummaryResponse(BaseModel):
    total_predictions: int
    predicted_pha_count: int
    hazard_rate: float
    anomaly_count: int
    anomaly_rate: float
    last_prediction_at: str | None = None
    current_model_run_id: str | None = None


class RecentPrediction(BaseModel):
    timestamp: str
    absolute_magnitude_h: float | None
    estimated_diameter_min_km: float | None
    estimated_diameter_max_km: float | None
    relative_velocity_kmph: float | None
    miss_distance_km: float | None
    orbiting_body: str | None
    is_hazardous: bool | None
    confidence: float | None
    is_anomaly: bool | None
    anomaly_score: float | None
    model_run_id: str | None


class TrendPoint(BaseModel):
    date: str
    total: int
    hazardous: int
    anomalies: int


class ContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Name of sender")
    email: str = Field(..., min_length=3, max_length=254, description="Email of sender")
    subject: str = Field(..., min_length=1, max_length=150, description="Subject of message")
    message: str = Field(..., min_length=1, max_length=4000, description="Body of message")
    honeypot: str | None = Field(default=None, max_length=200, description="Honeypot field for bots")

    @field_validator("name", "subject", "message")
    @classmethod
    def strip_and_require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("subject", mode="before")
    @classmethod
    def reject_subject_controls(cls, value):
        if isinstance(value, str) and any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Subject must be a single line without control characters")
        return value

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        cleaned = value.strip()
        if not _EMAIL_PATTERN.match(cleaned):
            raise ValueError("Invalid email address format")
        return cleaned
