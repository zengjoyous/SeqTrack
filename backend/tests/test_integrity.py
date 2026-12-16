"""Migration 007: provenance rules that the database now enforces on its own."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege, RaiseException, UniqueViolation

from test_transactions import complete, output, stage


def test_every_ena_fastq_points_at_its_sequencing_run(admin_test_url):
    with psycopg.connect(admin_test_url) as conn:
        unlinked = conn.execute(
            "SELECT count(*) FROM data_file WHERE record_origin = 'public_ena' AND sequencing_run_id IS NULL"
        ).fetchone()[0]
        wrong_sample = conn.execute(
            """
            SELECT count(*) FROM data_file df
            JOIN sequencing_run sr ON sr.sequencing_run_id = df.sequencing_run_id
            JOIN library_prep lp ON lp.library_id = sr.library_id
            JOIN file_sample fs ON fs.file_id = df.file_id
            WHERE fs.sample_id <> lp.sample_id
            """
        ).fetchone()[0]
        paired = conn.execute(
            """
            SELECT count(*) FROM (
                SELECT sequencing_run_id FROM data_file WHERE sequencing_run_id IS NOT NULL
                GROUP BY 1 HAVING count(*) = 2
            ) pairs
            """
        ).fetchone()[0]
    assert (unlinked, wrong_sample) == (0, 0)
    assert paired == 12  # PRJDB2980 paired-end runs keep both mates on the same run


def test_file_cannot_be_tied_to_another_samples_run(admin_test_url):
    with psycopg.connect(admin_test_url) as conn, pytest.raises(CheckViolation), conn.transaction():
        conn.execute(
            """
            UPDATE data_file SET sequencing_run_id = (
                SELECT sr.sequencing_run_id FROM sequencing_run sr
                JOIN library_prep lp ON lp.library_id = sr.library_id
                WHERE lp.sample_id <> (SELECT min(sample_id) FROM file_sample WHERE file_id = data_file.file_id)
                LIMIT 1
            ) WHERE file_id = (SELECT min(file_id) FROM data_file WHERE record_origin = 'public_ena')
            """
        )


def test_a_failure_is_retried_once_and_names_continue_the_chain(client, maintainer_headers, run_factory):
    failed = run_factory("failed")
    first = client.post(f"/api/v1/analysis-runs/{failed['analysis_run_id']}/retry", headers=maintainer_headers, json={})
    assert first.status_code == 201
    assert first.get_json()["data"]["run_label"] == f"{failed['run_label']}-R1"
    again = client.post(f"/api/v1/analysis-runs/{failed['analysis_run_id']}/retry", headers=maintainer_headers, json={})
    assert again.status_code == 409
    assert again.get_json()["error"]["code"] == "RETRY_EXISTS"

    retry_id = first.get_json()["data"]["analysis_run_id"]
    for step, body in (("start", None), ("fail", {"reason": "测试：再次失败"})):
        assert client.post(f"/api/v1/analysis-runs/{retry_id}/{step}", headers=maintainer_headers, json=body).status_code == 200
    second = client.post(f"/api/v1/analysis-runs/{retry_id}/retry", headers=maintainer_headers, json={})
    assert second.get_json()["data"]["run_label"] == f"{failed['run_label']}-R2"


def test_database_refuses_a_second_retry(admin_test_url, run_factory, client, maintainer_headers):
    failed = run_factory("failed")
    client.post(f"/api/v1/analysis-runs/{failed['analysis_run_id']}/retry", headers=maintainer_headers, json={})
    with psycopg.connect(admin_test_url) as conn, pytest.raises(UniqueViolation), conn.transaction():
        conn.execute(
            """
            INSERT INTO analysis_run(project_id, sample_id, run_label, workflow_version_id, parameters,
                created_by, retry_of_run_id, record_origin)
            SELECT project_id, sample_id, run_label || '-direct', workflow_version_id, parameters,
                created_by, analysis_run_id, record_origin
            FROM analysis_run WHERE analysis_run_id = %s
            """,
            (failed["analysis_run_id"],),
        )


def test_database_checks_output_roles_against_the_definition(admin_test_url, run_factory, client, maintainer_headers, data_root):
    run_id = run_factory("running")["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"roles-{uuid.uuid4().hex}.vcf")
    with psycopg.connect(admin_test_url) as conn:
        file_id = conn.execute(
            """
            INSERT INTO data_file(file_name, storage_uri, file_format, is_remote, record_origin)
            VALUES (%s, %s, 'VCF', FALSE, 'teaching_simulation') RETURNING file_id
            """,
            (name, f"staging/PRJDB3559/{name}"),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO file_sample(file_id, sample_id) SELECT %s, sample_id FROM analysis_run WHERE analysis_run_id = %s",
            (file_id, run_id),
        )
        conn.commit()
        for role, required in (("bam", True), ("variants", False)):
            with pytest.raises(CheckViolation), conn.transaction():
                conn.execute("INSERT INTO run_output VALUES (%s, %s, %s, %s)", (run_id, file_id, role, required))
        # An optional role is accepted, but success still needs the required "variants".
        conn.execute("INSERT INTO run_output VALUES (%s, %s, 'qc_summary', FALSE)", (run_id, file_id))
        conn.commit()
        with pytest.raises(RaiseException, match="variants|required"), conn.transaction():
            conn.execute("UPDATE analysis_run SET status = 'succeeded', finished_at = now() WHERE analysis_run_id = %s", (run_id,))


def test_sample_verdict_must_match_latest_measurement(admin_test_url, client, maintainer_headers, resources):
    sample_id = resources["samples"][0]["sample_id"]
    with psycopg.connect(admin_test_url) as conn:
        current = conn.execute("SELECT qc_status FROM sample WHERE sample_id = %s", (sample_id,)).fetchone()[0]
        flipped = "failed" if current == "passed" else "passed"
        with pytest.raises(CheckViolation), conn.transaction():
            conn.execute("UPDATE sample SET qc_status = %s WHERE sample_id = %s", (flipped, sample_id))
    registered = client.post(
        f"/api/v1/samples/{sample_id}/qc", headers=maintainer_headers,
        json={"project_id": resources["project"]["project_id"], "metric_name": "concentration",
              "metric_value": 31.5, "unit": "ng/uL", "qc_status": flipped},
    )
    assert registered.status_code == 201, registered.get_json()
    with psycopg.connect(admin_test_url) as conn:
        assert conn.execute("SELECT qc_status FROM sample WHERE sample_id = %s", (sample_id,)).fetchone()[0] == flipped


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM status_event WHERE status_event_id = 1",
        "DELETE FROM analysis_run WHERE analysis_run_id = 1",
        "UPDATE analysis_run SET parameters = '{}'::jsonb WHERE analysis_run_id = 1",
        "UPDATE data_file SET checksum_value = NULL, checksum_algorithm = NULL WHERE file_id = 1",
        "DELETE FROM qc_measurement WHERE qc_measurement_id = 1",
        "UPDATE sample SET scientific_name = 'x' WHERE sample_id = 1",
        "DELETE FROM import_batch",
        "UPDATE workflow_version SET version = 'x'",
    ],
)
def test_runtime_account_cannot_rewrite_history(app_test_url, statement):
    with psycopg.connect(app_test_url) as conn, pytest.raises(InsufficientPrivilege):
        conn.execute(statement)
