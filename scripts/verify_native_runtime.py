"""Verify a SeqTrack deployment that runs without containers.

Same checks as verify_compose_runtime.py, for the production topology
(Nginx -> Gunicorn -> PostgreSQL) installed directly on a Linux host:

  * Nginx /healthz and the proxied /api/v1/health answer 200;
  * a React sub-route falls back to index.html; unknown API paths are JSON 404;
  * re-running initialisation leaves persistent row counts unchanged;
  * the Gunicorn master runs as a non-root user and its environment holds no
    administrator database credential;
  * optionally, after restarting every service the counts are unchanged.

Usage (all commands are supplied by the operator, so the script makes no
assumption about service managers):

    python scripts/verify_native_runtime.py \
        --base-url http://127.0.0.1:8080 \
        --init-command "./init.sh" \
        --restart-command "./stop.sh && ./start.sh" \
        --backend-pidfile /run/seqtrack-gunicorn.pid

Database counts are read with the administrator connection taken from
ADMIN_DATABASE_URL or the standard PG* variables. Linux only (/proc).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = ("POSTGRES_PASSWORD", "ADMIN_DATABASE_URL", "PGPASSWORD")


def request(base_url: str, path: str) -> dict:
    try:
        with urllib.request.urlopen(base_url + path, timeout=10) as response:
            return {"status": response.status, "content_type": response.headers.get_content_type(),
                    "body": response.read().decode("utf-8")}
    except urllib.error.HTTPError as error:
        return {"status": error.code, "content_type": error.headers.get_content_type(),
                "body": error.read().decode("utf-8")}


def wait_ready(base_url: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            if request(base_url, "/healthz")["status"] == 200 and request(base_url, "/api/v1/health")["status"] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("Services did not become ready within 90 seconds")


def counts() -> dict:
    url = os.environ.get("ADMIN_DATABASE_URL") or ""
    with psycopg.connect(url) as conn:
        row = conn.execute("""
            SELECT json_build_object(
                'projects', (SELECT count(*) FROM project),
                'samples', (SELECT count(*) FROM sample),
                'analysis_runs', (SELECT count(*) FROM analysis_run),
                'status_events', (SELECT count(*) FROM status_event),
                'run_outputs', (SELECT count(*) FROM run_output),
                'data_files', (SELECT count(*) FROM data_file),
                'uploaded_files', (SELECT count(*) FROM data_file WHERE record_origin = 'local_upload'),
                'qc_measurements', (SELECT count(*) FROM qc_measurement),
                'import_batches', (SELECT count(*) FROM import_batch),
                'migrations', (SELECT count(*) FROM schema_migrations)
            )""").fetchone()
    return row[0]


def shell(command: str) -> int:
    return subprocess.run(command, shell=True, check=True, capture_output=True, text=True, timeout=300).returncode


def backend_identity(pidfile: str) -> dict:
    pid = Path(pidfile).read_text().strip()
    status = Path(f"/proc/{pid}/status").read_text()
    uid = int(next(line for line in status.splitlines() if line.startswith("Uid:")).split()[1])
    environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    names = {item.split(b"=", 1)[0].decode() for item in environ if b"=" in item}
    return {"uid": uid, "non_root": uid != 0,
            "administrator_credentials_absent": not any(name in names for name in FORBIDDEN),
            "uses_application_role_variables": "APP_DB_PASSWORD" in names}


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a non-container SeqTrack deployment")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--init-command", required=True)
    parser.add_argument("--restart-command")
    parser.add_argument("--backend-pidfile", required=True)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    wait_ready(base)
    before = counts()
    init_exit = shell(args.init_command)
    after_init = counts()
    if before != after_init:
        raise AssertionError(f"Initialisation rerun changed counts: {before} -> {after_init}")

    routes = {}
    for path in ("/healthz", "/api/v1/health", "/projects/1", "/runs/3", "/api/v1/not-a-route", "/api/not-v1"):
        response = request(base, path)
        routes[path] = {"status": response["status"], "content_type": response["content_type"]}
        if path == "/healthz":
            assert response["status"] == 200 and response["body"] == "ok\n"
        elif path == "/api/v1/health":
            assert response["status"] == 200 and json.loads(response["body"])["data"]["status"] == "ok"
        elif path in ("/projects/1", "/runs/3"):
            assert response["status"] == 200 and response["content_type"] == "text/html"
            assert '<div id="root"></div>' in response["body"]
        else:
            assert response["status"] == 404 and response["content_type"] == "application/json"
            assert json.loads(response["body"])["error"]["code"] == "NOT_FOUND"

    identity = backend_identity(args.backend_pidfile)
    if not identity["non_root"] or not identity["administrator_credentials_absent"]:
        raise AssertionError(f"Backend identity check failed: {identity}")

    restart = {"performed": False}
    if args.restart_command:
        shell(args.restart_command)
        wait_ready(base)
        after_restart = counts()
        if after_restart != before:
            raise AssertionError(f"Counts changed after restart: {before} -> {after_restart}")
        restart = {"performed": True, "counts_after_restart": after_restart, "counts_unchanged": True,
                   "backend_identity_after_restart": backend_identity(args.backend_pidfile)}

    with psycopg.connect(os.environ.get("ADMIN_DATABASE_URL") or "") as conn:
        server = conn.execute("SELECT version()").fetchone()[0].split(" on ")[0]
    nginx = subprocess.run(["nginx", "-v"], capture_output=True, text=True).stderr.strip()
    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "topology": "Nginx (deploy/nginx.conf, upstream changed to 127.0.0.1:8000) -> Gunicorn 2 workers x 4 threads -> PostgreSQL; no containers",
        "versions": {"postgresql": server, "nginx": nginx},
        "base_url": base,
        "initialization_rerun": {"exit_code": init_exit, "counts_before": before,
                                 "counts_after": after_init, "counts_unchanged": True},
        "routes": routes,
        "backend": identity,
        "restart_persistence": restart,
        "scope_note": "Actual HTTP requests and database counts against a local non-container deployment. It checks the same items as verify_compose_runtime.py but is not evidence that the Docker images build or start.",
    }
    destination = ROOT / "docs" / "evidence" / "native_runtime_results.json"
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Native runtime checks passed" + (" (including restart persistence)" if restart["performed"] else ""))
    print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
