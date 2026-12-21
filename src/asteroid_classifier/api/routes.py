import datetime
import html
import os

import resend
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from asteroid_classifier.api.auth import (
    get_current_user,
    hash_identifier,
    rate_limit_contact,
    rate_limit_predict,
)
from asteroid_classifier.api.schemas import (
    AsteroidFeatures,
    ContactRequest,
    ExplainResponse,
    FeatureContribution,
    PredictionResponse,
)
from asteroid_classifier.core.exceptions import ModelNotLoadedError
from asteroid_classifier.core.logging import get_logger
from asteroid_classifier.data.prediction_logger import log_prediction

router = APIRouter()
logger = get_logger()


@router.post("/predict", response_model=PredictionResponse)
def predict(
    request: Request,
    features: AsteroidFeatures,
    background_tasks: BackgroundTasks,
    include_explanation: bool = Query(
        default=False,
        description="Compute SHAP explanations inside the same single inference call",
    ),
    current_user: dict = Depends(get_current_user),
    _: dict = Depends(rate_limit_predict),
):
    user_ref = hash_identifier(current_user.get("user_id"))
    logger.info(f"Received prediction request (include_explanation={include_explanation}) for user ref {user_ref}")

    predictor = getattr(request.app.state, "predictor", None)
    if predictor is None:
        raise ModelNotLoadedError("Champion model is not currently loaded.")

    features_dict = features.model_dump()
    if include_explanation:
        res = predictor.predict_and_explain(features_dict)
    else:
        res = predictor.predict(features_dict)

    run_id = getattr(predictor, "run_id", None)
    model_version = getattr(predictor, "model_version", None)
    raw_explanations = getattr(res, "explanations", None)
    explanations = (
        [FeatureContribution(**item) for item in raw_explanations]
        if raw_explanations is not None
        else None
    )

    response = PredictionResponse(
        is_hazardous=res.is_hazardous,
        confidence=res.confidence,
        is_anomaly=getattr(res, "is_anomaly", None),
        anomaly_score=getattr(res, "anomaly_score", None),
        model_alias="champion",
        model_version=model_version,
        model_run_id=run_id,
        explanations=explanations,
        base_value=getattr(res, "base_value", None),
        output_space=getattr(res, "output_space", None),
    )
    logger.info(
        f"Returning prediction (model_version={model_version}): "
        f"is_hazardous={res.is_hazardous}, confidence={res.confidence:.4f}"
    )

    background_tasks.add_task(
        log_prediction,
        features_dict,
        res,
        run_id or "unknown",
        current_user.get("user_id"),
    )
    return response


@router.post("/explain", response_model=ExplainResponse)
def explain(
    request: Request,
    features: AsteroidFeatures,
    current_user: dict = Depends(get_current_user),
    _: dict = Depends(rate_limit_predict),
):
    user_ref = hash_identifier(current_user.get("user_id"))
    logger.info(f"Received legacy /explain request for user ref {user_ref}")

    predictor = getattr(request.app.state, "predictor", None)
    if predictor is None:
        raise ModelNotLoadedError("Champion model is not currently loaded.")

    res = predictor.predict_and_explain(features.model_dump())
    explanations = [FeatureContribution(**item) for item in (res.explanations or [])]

    return ExplainResponse(
        is_hazardous=res.is_hazardous,
        confidence=res.confidence,
        is_anomaly=res.is_anomaly,
        anomaly_score=res.anomaly_score,
        model_alias="champion",
        model_version=getattr(predictor, "model_version", None),
        model_run_id=getattr(predictor, "run_id", None),
        explanations=explanations,
        base_value=res.base_value,
        output_space=res.output_space,
    )


@router.post("/contact", response_model=dict)
def contact(
    request: Request,
    payload: ContactRequest,
    current_user: dict | None = Depends(rate_limit_contact),
):
    if payload.honeypot:
        logger.info("Bot detected via honeypot. Ignoring contact request.")
        return {"status": "ok"}

    resend_api_key = os.getenv("RESEND_API_KEY", "")
    dest_email = os.getenv("CONTACT_DESTINATION_EMAIL", "")
    if not dest_email or not resend_api_key:
        logger.error("Resend API key or destination email not configured.")
        raise HTTPException(status_code=503, detail="Contact email service unavailable.")

    user_ref = hash_identifier(current_user.get("user_id")) if current_user else "Guest"
    safe_name = html.escape(payload.name, quote=True)
    safe_email = html.escape(payload.email, quote=True)
    safe_subject = html.escape(payload.subject, quote=True)
    safe_message = html.escape(payload.message, quote=True).replace("\n", "<br>")
    submitted_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()

    html_content = f"""
    <div style="font-family: monospace; background-color: #05070d; color: #c7d3ee; padding: 20px;">
        <h2 style="color: #a3e635; border-bottom: 1px solid #1a2333; padding-bottom: 10px;">NEO-Sentinel Support Request</h2>
        <p><strong>From:</strong> {safe_name} &lt;{safe_email}&gt;</p>
        <p><strong>User Ref:</strong> {user_ref}</p>
        <p><strong>Submitted (UTC):</strong> {submitted_utc}</p>
        <p><strong>Subject:</strong> {safe_subject}</p>
        <div style="background-color: #0a0d16; padding: 15px; border: 1px solid #1a2333; border-radius: 5px; margin-top: 20px;">
            {safe_message}
        </div>
    </div>
    """

    try:
        resend.api_key = resend_api_key
        resend.Emails.send(
            {
                "from": "NEO-Sentinel <onboarding@resend.dev>",
                "to": dest_email,
                "subject": f"Support Request: {payload.subject[:120]}",
                "html": html_content,
                "reply_to": payload.email,
            }
        )
        logger.info(f"Contact email sent successfully (sender_ref={hash_identifier(payload.email)})")
        return {"status": "ok", "message": "Email sent successfully"}
    except Exception as exc:
        logger.error(f"Failed to send email via Resend: {type(exc).__name__}")
        raise HTTPException(status_code=502, detail="Failed to deliver contact message.")
