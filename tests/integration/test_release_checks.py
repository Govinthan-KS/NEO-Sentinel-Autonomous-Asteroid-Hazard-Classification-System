import importlib.util
import io
import json
import ssl
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

script = Path(__file__).resolve().parents[2] / ".github/scripts/space_release.py"
spec = importlib.util.spec_from_file_location("space_release", script)
space_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(space_release)


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self, _limit: int = -1) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(code: int, retry_after: str | None = None) -> HTTPError:
    hdrs = Message()
    if retry_after is not None:
        hdrs["Retry-After"] = retry_after
    return HTTPError("https://dagshub.com/test", code, f"HTTP {code}", hdrs, io.BytesIO(b""))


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


def test_champion_recovers_after_transient_timeout_429_and_503(monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://dagshub.com/owner/repo.mlflow")
    monkeypatch.setenv("DAGSHUB_REPO_OWNER", "owner")
    monkeypatch.setenv("DAGSHUB_TOKEN", "super-secret-token")

    run_id = "6135e4948c8a442f946d6ab656659e1b"
    outcomes = [
        TimeoutError("timed out"),
        _http_error(429, retry_after="3"),
        _http_error(503),
        _FakeResponse(json.dumps({"model_version": {"version": "18", "run_id": run_id}}).encode()),
    ]
    calls = []
    sleeps = []

    class FakeOpener:
        def open(self, req, timeout=None):
            calls.append((req.full_url, timeout))
            result = outcomes.pop(0)
            if isinstance(result, BaseException):
                raise result
            return result

    monkeypatch.setattr(space_release, "build_opener", lambda *a, **kw: FakeOpener())
    monkeypatch.setattr(space_release.random, "uniform", lambda lo, hi: hi)
    monkeypatch.setattr(space_release.time, "sleep", lambda s: sleeps.append(s))

    version, resolved_run = space_release.champion()
    assert (version, resolved_run) == ("18", run_id)
    assert len(calls) == 4
    assert all(t <= 25.0 for _, t in calls)
    # Attempt 1 -> 1.0s backoff; Attempt 2 -> HTTP 429 Retry-After=3s >= 2.0s; Attempt 3 -> 4.0s backoff
    assert sleeps == [1.0, 3.0, 4.0]


def test_champion_exhausts_max_four_attempts_and_never_substitutes(monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://dagshub.com/owner/repo.mlflow")
    monkeypatch.setenv("DAGSHUB_REPO_OWNER", "owner")
    monkeypatch.setenv("DAGSHUB_TOKEN", "super-secret-token")

    attempts = 0

    class FakeOpener:
        def open(self, req, timeout=None):
            nonlocal attempts
            attempts += 1
            raise TimeoutError("read timed out")

    monkeypatch.setattr(space_release, "build_opener", lambda *a, **kw: FakeOpener())
    monkeypatch.setattr(space_release.time, "sleep", lambda _s: None)

    with pytest.raises(TimeoutError):
        space_release.champion()
    assert attempts == 4


def test_retry_after_exceeding_total_budget_fails_immediately(monkeypatch):
    sleeps = []

    class FakeOpener:
        def open(self, req, timeout=None):
            raise _http_error(429, retry_after="120")

    monkeypatch.setattr(space_release, "build_opener", lambda *a, **kw: FakeOpener())
    monkeypatch.setattr(space_release.time, "sleep", lambda s: sleeps.append(s))

    with pytest.raises(HTTPError) as exc_info:
        space_release.request_json("https://dagshub.com/test", timeout=25.0, max_attempts=4, total_budget=90.0)
    assert exc_info.value.code == 429
    assert sleeps == []


@pytest.mark.parametrize(
    "error",
    [
        _http_error(401),
        _http_error(403),
        _http_error(302),
        ssl.SSLCertVerificationError(1, "cert verify failed"),
        URLError(ssl.SSLCertVerificationError(1, "wrapped cert verify failed")),
        _FakeResponse(b"not-valid-json"),
        _FakeResponse(b'["not-a-dict"]'),
    ],
)
def test_non_retryable_errors_fail_immediately_on_first_attempt(monkeypatch, error):
    attempts = 0
    sleeps = []

    class FakeOpener:
        def open(self, req, timeout=None):
            nonlocal attempts
            attempts += 1
            if isinstance(error, BaseException):
                raise error
            return error

    monkeypatch.setattr(space_release, "build_opener", lambda *a, **kw: FakeOpener())
    monkeypatch.setattr(space_release.time, "sleep", lambda s: sleeps.append(s))

    with pytest.raises((HTTPError, URLError, ssl.SSLError, ValueError)):
        space_release.request_json("https://dagshub.com/test", timeout=25.0, max_attempts=4, total_budget=90.0)
    assert attempts == 1
    assert sleeps == []


def test_champion_rejects_non_https_or_untrusted_host(monkeypatch):
    monkeypatch.setenv("DAGSHUB_REPO_OWNER", "owner")
    monkeypatch.setenv("DAGSHUB_TOKEN", "secret")
    for bad_uri in (
        "http://dagshub.com/owner/repo.mlflow",
        "https://evil.example.com/owner/repo.mlflow",
        "https://dagshub.com/owner/repo.mlflow?redirect=1",
    ):
        monkeypatch.setenv("MLFLOW_TRACKING_URI", bad_uri)
        with pytest.raises(ValueError, match="HTTPS DagsHub"):
            space_release.champion()


def test_prepare_enforces_exact_pinned_model_version_and_run(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docker").mkdir()
    monkeypatch.setenv("HF_SPACE_ID", "owner/space")
    monkeypatch.setenv("HF_SPACE_HOST", "owner-space.hf.space")
    monkeypatch.setenv("GITHUB_SHA", "4f3033ebfb99670e5b81fd9c95d78553a20e7c0c")
    approved_run = "6135e4948c8a442f946d6ab656659e1b"

    monkeypatch.setattr(space_release, "champion", lambda: ("18", approved_run))

    # Version mismatch fails closed and does not write docker/release.json
    monkeypatch.setenv("EXPECTED_VERSION", "19")
    monkeypatch.setenv("EXPECTED_RUN", approved_run)
    with pytest.raises(ValueError, match="no longer matches"):
        space_release.prepare()
    assert not (tmp_path / "docker/release.json").exists()

    # Run ID mismatch fails closed
    monkeypatch.setenv("EXPECTED_VERSION", "18")
    monkeypatch.setenv("EXPECTED_RUN", "0" * 32)
    with pytest.raises(ValueError, match="no longer matches"):
        space_release.prepare()
    assert not (tmp_path / "docker/release.json").exists()

    # Exact match writes docker/release.json
    monkeypatch.setenv("EXPECTED_VERSION", "18")
    monkeypatch.setenv("EXPECTED_RUN", approved_run)
    space_release.prepare()
    written = json.loads((tmp_path / "docker/release.json").read_text(encoding="utf-8"))
    assert written == {
        "source_sha": "4f3033ebfb99670e5b81fd9c95d78553a20e7c0c",
        "model_version": "18",
        "run_id": approved_run,
    }
