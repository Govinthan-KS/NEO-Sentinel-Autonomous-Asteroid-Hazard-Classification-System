import importlib.util
import io
import json
import os
import shutil
import ssl
import subprocess
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
script = REPO_ROOT / ".github/scripts/space_release.py"
PUBLISH_SCRIPT = REPO_ROOT / ".github/scripts/publish_space.sh"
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


def _resolve_bash() -> str:
    if os.name == "nt":
        for candidate in (
            Path(r"C:\Program Files\Git\bin\bash.exe"),
            Path(r"C:\Program Files\Git\usr\bin\bash.exe"),
        ):
            if candidate.is_file():
                return str(candidate)
    bash = shutil.which("bash")
    assert bash is not None, "bash executable is required to test publish_space.sh"
    return bash


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _setup_unrelated_publish_repos(tmp_path: Path) -> tuple[Path, Path, str, str]:
    """Create a bare HF Space repo and a divergent source repo with unrelated histories."""
    remote_space = tmp_path / "remote_space.git"
    subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(remote_space)], check=True, capture_output=True)

    space_seed = tmp_path / "space_seed"
    subprocess.run(["git", "init", "--initial-branch=main", str(space_seed)], check=True, capture_output=True)
    _git(space_seed, "config", "user.name", "Space Seed")
    _git(space_seed, "config", "user.email", "seed@example.test")
    (space_seed / "README.md").write_text("previous space revision\n", encoding="utf-8")
    _git(space_seed, "add", "README.md")
    _git(space_seed, "commit", "-m", "Previous Space release")
    prev_sha = _git(space_seed, "rev-parse", "HEAD")
    _git(space_seed, "push", str(remote_space), "HEAD:refs/heads/main")

    source_repo = tmp_path / "source_repo"
    subprocess.run(["git", "init", "--initial-branch=main", str(source_repo)], check=True, capture_output=True)
    _git(source_repo, "config", "user.name", "Source Author")
    _git(source_repo, "config", "user.email", "author@example.test")
    (source_repo / "src").mkdir()
    (source_repo / "docker").mkdir()
    (source_repo / "src/app.py").write_text("VERSION = 1\n", encoding="utf-8")
    _git(source_repo, "add", "src/app.py")
    _git(source_repo, "commit", "-m", "Initial source commit")
    (source_repo / "src/app.py").write_text("VERSION = 2\n", encoding="utf-8")
    _git(source_repo, "add", "src/app.py")
    _git(source_repo, "commit", "-m", "Divergent tested source commit")
    source_sha = _git(source_repo, "rev-parse", "HEAD")

    release_payload = {
        "source_sha": source_sha,
        "model_version": "18",
        "run_id": "6135e4948c8a442f946d6ab656659e1b",
    }
    (source_repo / "docker/release.json").write_text(json.dumps(release_payload) + "\n", encoding="utf-8")
    return remote_space, source_repo, prev_sha, source_sha


def _build_publish_env(
    remote_space: Path, source_sha: str, summary_path: Path, git_log: Path
) -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_SPY_LOG"] = git_log.as_posix()
    env["HF_TOKEN"] = "hf_test_secret_token_do_not_leak"
    env["HF_SPACE_ID"] = "owner/space"
    env["GITHUB_SHA"] = source_sha
    env["GITHUB_STEP_SUMMARY"] = str(summary_path)
    # Route the script's hardcoded HF HTTPS URL to the local bare test repo without altering the script.
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = f"url.{remote_space.as_uri()}.insteadOf"
    env["GIT_CONFIG_VALUE_0"] = "https://huggingface.co/spaces/owner/space"
    return env


def _run_publish_script(source_repo: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    wrapper = (
        'git() { printf "%s\\n" "$*" >> "$GIT_SPY_LOG"; command git "$@"; }\n'
        "export -f git\n"
        'bash "$1"\n'
    )
    return subprocess.run(
        [_resolve_bash(), "-c", wrapper, "_", PUBLISH_SCRIPT.as_posix()],
        cwd=source_repo,
        env=env,
        capture_output=True,
        text=True,
    )


def test_publish_space_fast_forwards_unrelated_history_with_noop_negotiation(tmp_path):
    remote_space, source_repo, prev_sha, source_sha = _setup_unrelated_publish_repos(tmp_path)
    summary_path = tmp_path / "step_summary.md"
    git_log = tmp_path / "git_calls.log"
    env = _build_publish_env(remote_space, source_sha, summary_path, git_log)

    proc = _run_publish_script(source_repo, env)
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"

    published_sha = _git(remote_space, "rev-parse", "refs/heads/main")
    assert published_sha != prev_sha
    # Fast-forward lineage: published commit must be a direct child of the previous Space revision.
    assert _git(remote_space, "rev-parse", f"{published_sha}^1") == prev_sha
    # Source attestation: tree matches GITHUB_SHA everywhere except docker/release.json.
    _git(source_repo, "diff", "--exit-code", source_sha, published_sha, "--", ".", ":(exclude)docker/release.json")
    published_release = json.loads(_git(remote_space, "show", f"{published_sha}:docker/release.json"))
    assert published_release == {
        "source_sha": source_sha,
        "model_version": "18",
        "run_id": "6135e4948c8a442f946d6ab656659e1b",
    }

    summary_text = summary_path.read_text(encoding="utf-8")
    assert f"Space release {published_sha} replaces {prev_sha} (source {source_sha})." in summary_text
    assert env["HF_TOKEN"] not in summary_text

    invocations = git_log.read_text(encoding="utf-8").splitlines()
    fetch_calls = [line for line in invocations if "fetch " in line]
    push_calls = [line for line in invocations if line.startswith("push ")]
    assert len(fetch_calls) == 1
    assert "-c fetch.negotiationAlgorithm=noop" in fetch_calls[0]
    assert "--no-tags" in fetch_calls[0]
    assert "refs/heads/main" in fetch_calls[0]
    assert len(push_calls) == 1
    assert not any(
        flag in line
        for line in invocations
        for flag in ("--force", " -f ", "--force-with-lease", "protocol.version=", "config --global", env["HF_TOKEN"])
    )
    assert not any(f"+{published_sha}" in line for line in push_calls)


def test_publish_space_rejects_unattested_tree_drift_outside_release_json(tmp_path):
    remote_space, source_repo, prev_sha, source_sha = _setup_unrelated_publish_repos(tmp_path)
    # Introduce unauthorized staged drift outside docker/release.json; publish must fail closed before push.
    (source_repo / "src/app.py").write_text("VERSION = 999\n", encoding="utf-8")
    _git(source_repo, "add", "src/app.py")

    summary_path = tmp_path / "step_summary.md"
    git_log = tmp_path / "git_calls.log"
    env = _build_publish_env(remote_space, source_sha, summary_path, git_log)

    proc = _run_publish_script(source_repo, env)
    assert proc.returncode != 0
    assert _git(remote_space, "rev-parse", "refs/heads/main") == prev_sha
    assert not summary_path.exists()
    invocations = git_log.read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("push ") for line in invocations)
