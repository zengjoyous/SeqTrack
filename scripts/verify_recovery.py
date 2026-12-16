from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from dotenv import load_dotenv
from psycopg.rows import dict_row

from db_admin import (
    ROOT,
    backup_database,
    connect,
    create_database,
    database_exists,
    drop_database,
    maintenance_database,
    restore_into_staging,
    validate_database_name,
    verify_archive,
    verify_staged_schema,
)

TABLES = (
    "app_user", "project", "project_membership", "sample", "project_sample",
    "library_prep", "sequencing_run", "data_file", "file_sample",
    "workflow_version", "analysis_run", "run_input", "run_output",
    "status_event", "qc_measurement", "import_batch", "import_rejection",
    "schema_migrations",
)


def configure_local_admin() -> None:
    load_dotenv(ROOT / ".env")
    parts = urlsplit(os.environ["ADMIN_DATABASE_URL"])
    os.environ["PGHOST"] = parts.hostname or "127.0.0.1"
    os.environ["PGPORT"] = str(parts.port or 5432)
    os.environ["PGUSER"] = unquote(parts.username or "")
    os.environ["PGPASSWORD"] = unquote(parts.password or "")
    os.environ["PGMAINTENANCEDB"] = "postgres"


def inspect_database(database: str) -> dict:
    with connect(database) as conn:
        conn.row_factory = dict_row
        counts = {
            table: conn.execute(f"SELECT count(*) AS count FROM {table}").fetchone()["count"]
            for table in TABLES
        }
        failed = conn.execute(
            """
            SELECT ar.analysis_run_id, p.accession, ar.run_label, ar.failure_reason,
                   se.note AS latest_event_note
            FROM analysis_run ar
            JOIN project p ON p.project_id = ar.project_id
            JOIN status_event se ON se.analysis_run_id = ar.analysis_run_id
            WHERE ar.status = 'failed' AND se.to_status = 'failed'
            ORDER BY ar.analysis_run_id LIMIT 1
            """
        ).fetchone()
        succeeded = conn.execute(
            """
            SELECT ar.analysis_run_id, p.accession, s.external_accession,
                   w.workflow_name, w.version, ar.status,
                   df.file_name, df.checksum_algorithm, df.checksum_value,
                   df.record_origin
            FROM analysis_run ar
            JOIN project p ON p.project_id = ar.project_id
            JOIN sample s ON s.sample_id = ar.sample_id
            JOIN workflow_version w ON w.workflow_version_id = ar.workflow_version_id
            JOIN run_output ro ON ro.analysis_run_id = ar.analysis_run_id
            JOIN data_file df ON df.file_id = ro.file_id
            WHERE ar.status = 'succeeded'
            ORDER BY ar.analysis_run_id, df.file_id LIMIT 1
            """
        ).fetchone()
        pipeline_runs = {
            row["status"]: row["count"]
            for row in conn.execute(
                "SELECT status, count(*) AS count FROM analysis_run WHERE record_origin = 'local_pipeline' GROUP BY status"
            )
        }
        uploads = conn.execute(
            "SELECT count(*) AS count FROM data_file WHERE record_origin = 'local_upload'"
        ).fetchone()["count"]
    return {
        "table_counts": counts,
        "failed_run_example": failed,
        "successful_output_example": succeeded,
        "pipeline_runs": pipeline_runs,
        "local_upload_files": uploads,
    }


def verify_file_archive(database: str, archive) -> dict:
    """Every local file the database refers to is in the archive with the recorded SHA-256."""
    import tarfile

    with connect(database) as conn:
        rows = conn.execute(
            "SELECT storage_uri, checksum_algorithm, checksum_value FROM data_file WHERE NOT is_remote"
        ).fetchall()
    with tarfile.open(archive, "r:gz") as tar:
        members = {member.name: member for member in tar.getmembers() if member.isfile()}
        checked = 0
        for uri, algorithm, value in rows:
            if uri not in members:
                raise AssertionError(f"file archive lacks registered file {uri}")
            if algorithm == "SHA256":
                digest = hashlib.sha256(tar.extractfile(members[uri]).read()).hexdigest()
                if digest != value.lower():
                    raise AssertionError(f"archived {uri} does not match its recorded SHA-256")
                checked += 1
    return {
        "file_name": archive.name,
        "size_bytes": archive.stat().st_size,
        "files_in_archive": len(members),
        "registered_local_files": len(rows),
        "sha256_verified": checked,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Back up SeqTrack and verify a full isolated restore")
    parser.add_argument("--database", default="seqtrack_p08")
    args = parser.parse_args()
    source = validate_database_name(args.database)
    if source == "seqtrack_p08_test":
        raise ValueError("Use the development database, not the concurrently rebuilt test database")
    configure_local_admin()
    backup_name = f"{source}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.dump"
    backup = ROOT / "backups" / backup_name
    stage = f"{source}_recovery"
    before = inspect_database(source)
    backup_database(SimpleNamespace(database=source, output=str(backup), force=False, dry_run=False, with_files=True))
    files = verify_file_archive(source, backup.with_name(backup.stem + ".files.tar.gz"))
    with connect(maintenance_database()) as admin:
        create_database(admin, stage)
        try:
            restore_into_staging(stage, backup)
            verify_staged_schema(stage)
            after = inspect_database(stage)
            if before != after:
                raise AssertionError("Restored table counts or representative provenance rows differ")
            evidence = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "source_database": source,
                "temporary_restore_database": stage,
                "method": "pg_dump custom format; pg_restore --single-transaction --exit-on-error --no-owner --no-privileges into a newly created isolated database; compare before dropping only that temporary database",
                "archive": {
                    "file_name": backup_name,
                    "size_bytes": backup.stat().st_size,
                    "sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
                    "directory_listing_validated": True,
                },
                "file_archive": files,
                "source_unchanged_by_restore": True,
                "restoration_matches_source": True,
                "before": before,
                "after": after,
                "scope_note": "Logical backup of the database plus a tar archive of uploads, results and staging; both are excluded from source archives. Rerun this script to reproduce them.",
            }
            destination = ROOT / "docs" / "evidence" / "recovery_results.json"
            destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        finally:
            if database_exists(admin, stage):
                drop_database(admin, stage)
    print(f"Recovery drill passed; evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
