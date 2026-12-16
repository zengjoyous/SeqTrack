from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {command[0]} {command[1]}")
    return result


def request(base_url: str, path: str) -> dict:
    try:
        with urllib.request.urlopen(base_url + path, timeout=10) as response:
            return {
                "status": response.status,
                "content_type": response.headers.get_content_type(),
                "body": response.read().decode("utf-8"),
            }
    except urllib.error.HTTPError as error:
        return {
            "status": error.code,
            "content_type": error.headers.get_content_type(),
            "body": error.read().decode("utf-8"),
        }


def wait_healthy(compose: list[str], base_url: str) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            health = request(base_url, "/api/v1/health")
            frontend = request(base_url, "/healthz")
            if health["status"] == 200 and frontend["status"] == 200:
                for service in ("db", "backend", "frontend"):
                    container_id = run(compose + ["ps", "-q", service]).stdout.strip()
                    if not container_id:
                        raise RuntimeError(f"Missing container for {service}")
                    status = run([
                        "docker", "inspect", "--format", "{{.State.Health.Status}}", container_id,
                    ]).stdout.strip()
                    if status != "healthy":
                        raise RuntimeError(f"Container {service} is {status}")
                return
        except (OSError, RuntimeError):
            pass
        time.sleep(2)
    raise RuntimeError("Compose services did not become healthy within 120 seconds")


def database_counts(compose: list[str]) -> dict:
    query = """
    SELECT json_build_object(
        'projects', (SELECT count(*) FROM project),
        'samples', (SELECT count(*) FROM sample),
        'analysis_runs', (SELECT count(*) FROM analysis_run),
        'status_events', (SELECT count(*) FROM status_event),
        'run_outputs', (SELECT count(*) FROM run_output)
    )
    """
    output = run(compose + [
        "exec", "-T", "db", "sh", "-c",
        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1"', "sh", query,
    ]).stdout.strip()
    return json.loads(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify the running SeqTrack Compose deployment")
    parser.add_argument("--restart", action="store_true", help="Also restart db/backend/frontend and compare persistent data")
    args = parser.parse_args()
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker CLI is required")
    values = dotenv_values(ROOT / ".env")
    port = int(values.get("HTTP_PORT") or 8080)
    base_url = f"http://127.0.0.1:{port}"
    compose = [docker, "compose", "-p", "seqtrack-p08", "--env-file", ".env"]

    wait_healthy(compose, base_url)
    before = database_counts(compose)
    init_result = run(compose + ["run", "--rm", "--no-deps", "init"])
    after_init = database_counts(compose)
    if before != after_init:
        raise AssertionError("Idempotent initialization changed persistent row counts")

    routes = {}
    for path in ("/healthz", "/api/v1/health", "/projects/1", "/api/v1/not-a-route", "/api/not-v1"):
        response = request(base_url, path)
        routes[path] = {
            "status": response["status"],
            "content_type": response["content_type"],
        }
        if path == "/healthz":
            assert response["status"] == 200 and response["body"] == "ok\n"
        elif path == "/api/v1/health":
            assert response["status"] == 200 and json.loads(response["body"])["data"]["status"] == "ok"
        elif path == "/projects/1":
            assert response["status"] == 200 and response["content_type"] == "text/html"
            assert '<div id="root"></div>' in response["body"]
        else:
            assert response["status"] == 404 and response["content_type"] == "application/json"
            assert json.loads(response["body"])["error"]["code"] == "NOT_FOUND"

    backend_uid = run(compose + ["exec", "-T", "backend", "id", "-u"]).stdout.strip()
    if backend_uid == "0":
        raise AssertionError("Backend must not run as root")
    credential_presence = json.loads(run(compose + [
        "exec", "-T", "backend", "python", "-c",
        "import json, os; print(json.dumps({key: bool(os.environ.get(key)) for key in ('POSTGRES_PASSWORD', 'ADMIN_DATABASE_URL', 'PGPASSWORD')}))",
    ]).stdout)
    if any(credential_presence.values()):
        raise AssertionError("Backend container received an administrator credential")

    restart = None
    if args.restart:
        run(compose + ["restart", "db", "backend", "frontend"], timeout=180)
        wait_healthy(compose, base_url)
        after_restart = database_counts(compose)
        if after_restart != before:
            raise AssertionError("Persistent row counts changed after container restart")
        restart = {"performed": True, "counts_unchanged": True}

    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url,
        "database_backend_frontend_healthy": True,
        "initialization_rerun": {
            "exit_code": init_result.returncode,
            "persistent_counts_before": before,
            "persistent_counts_after": after_init,
            "counts_unchanged": True,
        },
        "routes": routes,
        "backend_runs_as_non_root": True,
        "backend_administrator_credentials_absent": True,
        "restart_persistence": restart or {"performed": False},
        "scope_note": "These are actual requests and container/database checks against the local Compose deployment; no production or external service is implied.",
    }
    destination = ROOT / "docs" / "evidence" / "compose_runtime_results.json"
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Compose runtime, idempotent initialization and Nginx route checks passed")
    if restart:
        print("Container restart persistence checks passed")
    print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
