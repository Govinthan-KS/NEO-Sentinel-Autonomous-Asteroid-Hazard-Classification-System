import importlib.util
from pathlib import Path

import pytest

script = Path(__file__).resolve().parents[2] / ".github/scripts/space_release.py"
spec = importlib.util.spec_from_file_location("space_release", script)
space_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(space_release)


@pytest.mark.parametrize("stage", ["SLEEPING", "BUILDING", "APP_STARTING", "RUNNING"])
def test_scheduled_monitor_does_not_contact_app(monkeypatch, stage):
    monkeypatch.setenv("HF_SPACE_HOST", "owner-project.hf.space")
    monkeypatch.setenv("HF_SPACE_ID", "owner/project")
    monkeypatch.delenv("PROBE_APP", raising=False)
    urls = []

    def request_json(url):
        urls.append(url)
        return {"stage": stage}

    monkeypatch.setattr(space_release, "request_json", request_json)
    space_release.monitor()
    assert urls == ["https://huggingface.co/api/spaces/owner/project/runtime"]


def test_health_cannot_pass_with_old_code_or_model(monkeypatch):
    ready = {
        "status": "ready",
        "source_sha": "old",
        "loaded_model": {
            "loaded": True, "shap_explainer_loaded": True, "run_id": "serving-run", "model_version": "18",
        },
        "dependencies": {"database": {"healthy": True, "user_id_column_present": True}},
    }
    responses = {"/health": {"status": "ok"}, "/ready": ready, "/health/dependencies": {"status": "healthy"}}
    host = "https://owner-project.hf.space"
    monkeypatch.setattr(space_release, "request_json", lambda url: responses[url.removeprefix(host)])
    release = {"source_sha": "new", "model_version": "18", "run_id": "serving-run"}
    with pytest.raises(ValueError, match="differs"):
        space_release.check_app(host, release)
    ready["source_sha"] = "new"
    ready["loaded_model"]["run_id"] = "different-run"
    with pytest.raises(ValueError, match="differs"):
        space_release.check_app(host, release)
    ready["loaded_model"]["run_id"] = "serving-run"
    space_release.check_app(host, release)
