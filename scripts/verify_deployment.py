from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=45)


def main() -> None:
    for relative in (
        "compose.yaml", "backend/Dockerfile", "frontend/Dockerfile",
        "deploy/nginx.conf", "deploy/entrypoint.sh", ".dockerignore",
    ):
        if not (ROOT / relative).is_file():
            raise FileNotFoundError(relative)
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    if set(services) != {"db", "init", "backend", "frontend", "dbadmin"}:
        raise AssertionError("Unexpected Compose service set")
    if "ports" in services["db"] or "ports" in services["backend"]:
        raise AssertionError("Database/backend must not be exposed on host ports")
    backend_environment = services["backend"]["environment"]
    for variable in ("DATABASE_URL", "ADMIN_DATABASE_URL", "POSTGRES_PASSWORD", "PGPASSWORD"):
        if backend_environment.get(variable) != "":
            raise AssertionError(f"Backend must explicitly clear local {variable}")
    if "postgres_data" not in compose["volumes"] or "app_data" not in compose["volumes"]:
        raise AssertionError("Persistent volumes are missing")
    nginx = (ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    if "proxy_pass http://backend:8000;" not in nginx or "try_files $uri $uri/ /index.html;" not in nginx:
        raise AssertionError("Nginx API proxy or SPA fallback is missing")
    if "location ^~ /api/" not in nginx:
        raise AssertionError("Unknown API paths must not fall back to the React page")
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker CLI is required for deployment checks")
    if not (ROOT / ".env").is_file():
        raise RuntimeError("Create a local .env from .env.example before running Compose validation")
    config = run([docker, "compose", "--env-file", ".env", "config", "--quiet"])
    if config.returncode != 0:
        raise RuntimeError(f"Compose configuration validation failed with exit code {config.returncode}")
    engine = run([docker, "version", "--format", "{{.Server.Version}}"])
    running_services = []
    if engine.returncode == 0:
        ps = run([
            docker, "compose", "-p", "seqtrack-p08", "--env-file", ".env",
            "ps", "--status", "running", "--services",
        ])
        if ps.returncode == 0:
            running_services = sorted(line.strip() for line in ps.stdout.splitlines() if line.strip())
    containers_started = {"db", "backend", "frontend"}.issubset(running_services)
    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "static_structure_checks_passed": True,
        "services": list(services),
        "persistent_volumes": list(compose["volumes"]),
        "database_and_backend_have_no_host_ports": True,
        "nginx_preserves_api_prefix_and_has_spa_fallback": True,
        "unknown_api_paths_cannot_use_spa_fallback": True,
        "compose_config_exit_code": config.returncode,
        "docker_cli_version": run([docker, "version", "--format", "{{.Client.Version}}"]).stdout.strip(),
        "docker_engine_reachable": engine.returncode == 0,
        "docker_engine_version": engine.stdout.strip() if engine.returncode == 0 else None,
        "running_services": running_services,
        "containers_built_and_started": containers_started,
        "runtime_note": "Static/configuration checks and observed Compose service state only. Image pulls, container startup, reverse-proxy requests, initialization reruns and restart persistence are not claimed by this script.",
    }
    destination = ROOT / "docs" / "evidence" / "deployment_validation.json"
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Deployment static/config checks passed; Docker engine reachable: {engine.returncode == 0}")
    print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
