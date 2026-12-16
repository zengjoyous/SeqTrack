from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import yaml
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

from bootstrap import digest, import_snapshot, migrate, seed_demo
from db_admin import connect, create_database, database_exists, drop_database, maintenance_database
from verify_recovery import configure_local_admin, inspect_database

EXPECTED_COUNTS = {
    "app_user": 7,
    "project": 3,
    "project_membership": 15,
    "sample": 36,
    "project_sample": 36,
    "library_prep": 48,
    "sequencing_run": 48,
    "data_file": 96,
    "file_sample": 102,
    "workflow_version": 6,
    "analysis_run": 29,
    "run_input": 37,
    "run_output": 24,
    "status_event": 76,
    "qc_measurement": 113,
    "import_batch": 1,
    "import_rejection": 0,
    "schema_migrations": 7,
}


def at_database(url: str, database: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{database}"))


def main() -> None:
    load_dotenv(ROOT / ".env")
    # Seeded uploads and executed pipelines write files; keep them out of the repo copy.
    scratch = Path(tempfile.mkdtemp(prefix="seqtrack-rebuild-"))
    shutil.copytree(ROOT / "data" / "results", scratch / "results",
                    ignore=shutil.ignore_patterns("runs", ".work"))
    os.environ["DATA_ROOT"] = str(scratch)
    configure_local_admin()
    target = "seqtrack_p08_rebuild"
    admin_url = os.environ["ADMIN_DATABASE_URL"]
    with connect(maintenance_database()) as admin:
        create_database(admin, target)
        try:
            with psycopg.connect(
                at_database(admin_url, target), row_factory=dict_row, options="-c client_encoding=UTF8"
            ) as conn:
                migrate(conn)
                imported = import_snapshot(conn)
                seed_demo(conn)
            with psycopg.connect(
                at_database(os.environ["DATABASE_URL"], target),
                row_factory=dict_row,
                autocommit=True,
                options="-c client_encoding=UTF8",
            ) as conn:
                runtime_sample_count = conn.execute("SELECT count(*) AS count FROM sample").fetchone()["count"]
            result = inspect_database(target)
            if result["table_counts"] != EXPECTED_COUNTS:
                raise AssertionError("Fresh database counts differ from the fixed snapshot and seed contract")
            if runtime_sample_count != 36:
                raise AssertionError("The restricted runtime role cannot read the rebuilt schema")
            if imported["inserted"] != 48 or imported["rejected"] != 0:
                raise AssertionError("Unexpected initial snapshot import result")
            if result["failed_run_example"]["failure_reason"] != "教学模拟：输入质量未达到流程阈值":
                raise AssertionError("Chinese failure reason was not preserved")
            if result["successful_output_example"]["record_origin"] != "teaching_simulation":
                raise AssertionError("Simulation origin was not preserved")
            if result.get("pipeline_runs") != {"succeeded": 5, "created": 1}:
                raise AssertionError("Built-in pipeline runs were not executed as expected")
            manifest_path = ROOT / "data" / "raw" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            evidence = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "method": "Create a previously absent seqtrack_p08_rebuild database, apply all migrations, import the bundled snapshot, seed demo data, query with both administrator and seqtrack_app, then drop only the temporary rebuild database",
                "temporary_database": target,
                "initial_import": imported,
                "restricted_runtime_role_read_succeeded": True,
                "manifest_sha256": digest(manifest_path),
                "raw_sha256": manifest["raw_sha256"],
                "subset_sha256": manifest["subset_sha256"],
                "checks_passed": True,
                "result": result,
            }
            destination = ROOT / "docs" / "evidence" / "rebuild_results.json"
            destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        finally:
            if database_exists(admin, target):
                drop_database(admin, target)
            shutil.rmtree(scratch, ignore_errors=True)
    print(f"Empty-database rebuild passed; evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
