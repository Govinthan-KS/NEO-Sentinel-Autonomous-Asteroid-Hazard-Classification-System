"""Prepare and verify a Space release, or inspect Hub state without waking it."""

import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, headers=None):
    req = Request(url, headers=headers or {})
    with build_opener(NoRedirect).open(req, timeout=12) as response:
        body = json.loads(response.read(1024 * 1024))
    if not isinstance(body, dict):
        raise ValueError("Expected an upstream JSON object")
    return body


def space_config():
    space = os.environ["HF_SPACE_ID"]
    host = os.environ["HF_SPACE_HOST"]
    if not re.fullmatch(r"[\w-]+/[\w.-]+", space, re.ASCII):
        raise ValueError("Invalid HF_SPACE_ID")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.hf\.space", host):
        raise ValueError("Invalid HF_SPACE_HOST")
    return space, f"https://{host}"


def champion():
    uri = urlsplit(os.environ["MLFLOW_TRACKING_URI"])
    if uri.scheme != "https" or uri.netloc != "dagshub.com" or uri.query or uri.fragment:
        raise ValueError("Expected an HTTPS DagsHub MLflow endpoint")
    credentials = f'{os.environ["DAGSHUB_REPO_OWNER"]}:{os.environ["DAGSHUB_TOKEN"]}'
    authorization = base64.b64encode(credentials.encode()).decode()
    params = urlencode({"name": "asteroid-hazard-classifier", "alias": "champion"})
    model = request_json(
        f"https://dagshub.com{uri.path.rstrip('/')}/api/2.0/mlflow/registered-models/alias?{params}",
        {"Authorization": f"Basic {authorization}"},
    )["model_version"]
    version, run_id = str(model["version"]), model["run_id"]
    if not re.fullmatch(r"[1-9]\d*", version) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid champion identity")
    return version, run_id


def prepare():
    space_config()
    version, run_id = champion()
    source = os.environ["GITHUB_SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Invalid tested commit")
    expected = os.getenv("EXPECTED_VERSION", ""), os.getenv("EXPECTED_RUN", "")
    if any(expected) and expected != (version, run_id):
        raise ValueError("Promoted model no longer matches the registry champion")
    Path("docker/release.json").write_text(
        json.dumps({"source_sha": source, "model_version": version, "run_id": run_id}) + "\n",
        encoding="utf-8",
    )
    print(f"Prepared {source[:12]}, model v{version}, run {run_id}.")


def runtime_stage(space):
    data = request_json(f"https://huggingface.co/api/spaces/{space}/runtime")
    return data.get("stage")


def check_app(base, release=None):
    if request_json(f"{base}/health").get("status") != "ok":
        raise ValueError("Liveness check failed")
    ready = request_json(f"{base}/ready")
    loaded = ready["loaded_model"]
    db = ready["dependencies"]["database"]
    if not (
        ready["status"] == "ready"
        and loaded["loaded"] is True
        and loaded["shap_explainer_loaded"] is True
        and loaded["run_id"]
        and loaded["model_version"]
        and db["healthy"] is True
        and db["user_id_column_present"] is True
    ):
        raise ValueError("Loaded model or telemetry readiness check failed")
    if release and (ready.get("source_sha"), loaded["model_version"], loaded["run_id"]) != (
        release["source_sha"], release["model_version"], release["run_id"]
    ):
        raise ValueError("Running source/model differs from the prepared release")
    dependencies = request_json(f"{base}/health/dependencies")
    if dependencies.get("status") != "healthy":
        raise ValueError("Dependency check failed")


def verify():
    _, base = space_config()
    release = json.loads(Path("docker/release.json").read_text(encoding="utf-8"))
    deadline = time.monotonic() + 600
    while True:
        try:
            check_app(base, release)
        except (HTTPError, URLError, OSError, ValueError, KeyError) as exc:
            print(f"Waiting for the prepared Space release ({type(exc).__name__}).", flush=True)
            if time.monotonic() >= deadline:
                raise ValueError("Space release verification timed out") from None
            time.sleep(10)
        else:
            print(f"Verified source {release['source_sha']} and model v{release['model_version']}.")
            return


def monitor():
    space, base = space_config()
    stage = runtime_stage(space)
    if stage in {"SLEEPING", "BUILDING", "RUNNING_BUILDING", "APP_STARTING"}:
        print(f"Hub runtime stage is {stage}. No application request was sent.")
        return
    if stage != "RUNNING":
        known_failures = {"PAUSED", "STOPPED", "NO_APP_FILE", "CONFIG_ERROR", "BUILD_ERROR", "RUNTIME_ERROR"}
        raise ValueError(f"Unexpected Hub runtime stage: {stage if stage in known_failures else 'UNKNOWN'}")
    if os.getenv("PROBE_APP") == "true":
        check_app(base)
        print("Running Space passed application health and dependency checks.")
    else:
        print("Hub reports RUNNING. This scheduled check queried Hub state only.")


if __name__ == "__main__":
    try:
        command = sys.argv[1]
        {"prepare": prepare, "verify": verify, "monitor": monitor,
         "champion": lambda: print(" ".join(champion()))}[command]()
    except (HTTPError, URLError, OSError, ValueError, KeyError) as error:
        # Upstream exception text may include authenticated URLs or response content.
        message = str(error) if type(error) is ValueError and not isinstance(error, json.JSONDecodeError) else ""
        print(f"::error::Space/registry operation failed ({type(error).__name__}). {message}", file=sys.stderr)
        sys.exit(1)
