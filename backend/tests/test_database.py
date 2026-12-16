import psycopg
import pytest
from psycopg.errors import CheckViolation, RaiseException
from psycopg.rows import dict_row

from conftest import ROOT
from bootstrap import import_snapshot


def test_used_workflow_version_cannot_be_rewritten(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        workflow = conn.execute(
            """
            SELECT w.workflow_version_id, w.definition_checksum
            FROM workflow_version w WHERE EXISTS (
                SELECT 1 FROM analysis_run ar WHERE ar.workflow_version_id = w.workflow_version_id
            ) LIMIT 1
            """
        ).fetchone()
        with pytest.raises(RaiseException):
            with conn.transaction():
                conn.execute(
                    "UPDATE workflow_version SET container_image = 'changed' WHERE workflow_version_id = %s",
                    (workflow["workflow_version_id"],),
                )
        unchanged = conn.execute(
            "SELECT definition_checksum FROM workflow_version WHERE workflow_version_id = %s",
            (workflow["workflow_version_id"],),
        ).fetchone()
    assert unchanged["definition_checksum"] == workflow["definition_checksum"]


def test_database_rejects_success_without_required_output(run_factory, admin_test_url):
    run_id = run_factory("running")["analysis_run_id"]
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        with pytest.raises(RaiseException):
            with conn.transaction():
                conn.execute(
                    "UPDATE analysis_run SET status = 'succeeded', finished_at = now() WHERE analysis_run_id = %s",
                    (run_id,),
                )
        status = conn.execute(
            "SELECT status FROM analysis_run WHERE analysis_run_id = %s", (run_id,)
        ).fetchone()["status"]
    assert status == "running"


def test_status_event_is_append_only(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        event = conn.execute("SELECT status_event_id FROM status_event LIMIT 1").fetchone()
        with pytest.raises(RaiseException):
            with conn.transaction():
                conn.execute(
                    "UPDATE status_event SET note = 'rewrite' WHERE status_event_id = %s",
                    (event["status_event_id"],),
                )


def test_qc_measurement_requires_exactly_one_target(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        user_id = conn.execute("SELECT user_id FROM app_user LIMIT 1").fetchone()["user_id"]
        with pytest.raises(CheckViolation):
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO qc_measurement(
                        metric_name, metric_value, unit, qc_status, measured_by
                    ) VALUES ('invalid', 1, 'x', 'passed', %s)
                    """,
                    (user_id,),
                )


def test_snapshot_reimport_is_idempotent(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        before = conn.execute(
            "SELECT (SELECT count(*) FROM project) AS projects, (SELECT count(*) FROM sample) AS samples, (SELECT count(*) FROM sequencing_run) AS runs"
        ).fetchone()
        result = import_snapshot(conn)
        after = conn.execute(
            "SELECT (SELECT count(*) FROM project) AS projects, (SELECT count(*) FROM sample) AS samples, (SELECT count(*) FROM sequencing_run) AS runs"
        ).fetchone()
    assert before == after
    assert result["inserted"] == 0
    assert result["duplicates"] == 48
    assert result["rejected"] == 0


def test_real_and_simulated_records_are_explicit(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        counts = conn.execute(
            """
            SELECT
                count(*) FILTER (WHERE record_origin = 'public_ena') AS public_samples,
                count(*) FILTER (WHERE record_origin <> 'public_ena') AS unexpected_samples
            FROM sample
            """
        ).fetchone()
        analyses = conn.execute(
            """
            SELECT count(*) FILTER (
                WHERE NOT (ar.record_origin = 'teaching_simulation' AND w.record_origin = 'teaching_simulation')
                  AND NOT (ar.record_origin = 'local_pipeline' AND w.record_origin = 'builtin_pipeline')
            ) AS invalid
            FROM analysis_run ar JOIN workflow_version w USING (workflow_version_id)
            """
        ).fetchone()
        migrations = conn.execute("SELECT count(*) AS count FROM schema_migrations").fetchone()["count"]
    assert counts == {"public_samples": 36, "unexpected_samples": 0}
    assert analyses["invalid"] == 0
    assert migrations == 7


def test_failed_run_requires_nonblank_reason_at_database_level(run_factory, admin_test_url):
    run_id = run_factory("running")["analysis_run_id"]
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        with pytest.raises(CheckViolation):
            with conn.transaction():
                conn.execute(
                    "UPDATE analysis_run SET status = 'failed', finished_at = now() WHERE analysis_run_id = %s",
                    (run_id,),
                )
        assert conn.execute(
            "SELECT status FROM analysis_run WHERE analysis_run_id = %s", (run_id,)
        ).fetchone()["status"] == "running"


def test_terminal_run_output_cannot_be_added_by_direct_sql(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        candidate = conn.execute(
            """
            SELECT ar.analysis_run_id, fs.file_id
            FROM analysis_run ar
            JOIN file_sample fs ON fs.sample_id = ar.sample_id
            WHERE ar.status = 'succeeded'
              AND NOT EXISTS (
                  SELECT 1 FROM run_output ro
                  WHERE ro.analysis_run_id = ar.analysis_run_id AND ro.file_id = fs.file_id
              )
            LIMIT 1
            """
        ).fetchone()
        with pytest.raises(RaiseException):
            with conn.transaction():
                conn.execute(
                    "INSERT INTO run_output(analysis_run_id, file_id, output_role) VALUES (%s, %s, 'late')",
                    (candidate["analysis_run_id"], candidate["file_id"]),
                )
