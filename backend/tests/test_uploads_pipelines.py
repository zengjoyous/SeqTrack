"""Uploads with real format validation, built-in pipelines that really execute, and the lab team."""

from __future__ import annotations

import gzip
import io
import json
import random
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.errors import CheckViolation, RaiseException
from psycopg.rows import dict_row


def fastq(reads=200, length=60, quality="I", seed=None):
    rng = random.Random(seed or uuid.uuid4().int)
    lines = []
    for index in range(reads):
        lines += [f"@test_{index}", "".join(rng.choice("ACGT") for _ in range(length)), "+", quality * length]
    return ("\n".join(lines) + "\n").encode()


def upload(client, headers, project_id, sample_id, name, payload):
    return client.post(
        f"/api/v1/projects/{project_id}/uploads",
        headers=headers,
        data={"sample_id": str(sample_id), "file": (io.BytesIO(payload), name)},
        content_type="multipart/form-data",
    )


def workflow_id(client, headers, name):
    workflows = client.get("/api/v1/workflows", headers=headers).get_json()["data"]
    return next(item["workflow_version_id"] for item in workflows if item["workflow_name"] == name)


@pytest.fixture
def sample(resources):
    # The last sample of PRJDB3559 has no seeded uploads.
    return resources["samples"][-1]


@pytest.fixture
def project_id(resources):
    return resources["project"]["project_id"]


def test_valid_upload_is_registered_with_format_check(client, maintainer_headers, project_id, sample, data_root):
    payload = gzip.compress(fastq())
    response = upload(client, maintainer_headers, project_id, sample["sample_id"], "test_R1.fastq.gz", payload)
    assert response.status_code == 201, response.get_json()
    row = response.get_json()["data"]
    assert row["file_format"] == "FASTQ"
    assert row["record_origin"] == "local_upload"
    assert row["format_check"]["compressed"] is True
    assert row["format_check"]["records"] == 200
    assert row["storage_uri"].startswith("uploads/PRJDB3559/")
    assert (data_root / row["storage_uri"]).read_bytes() == payload
    files = client.get(f"/api/v1/samples/{sample['sample_id']}/files", headers=maintainer_headers).get_json()["data"]
    listed = next(item for item in files if item["file_id"] == row["file_id"])
    assert listed["uploaded_by_name"] == "陈晓"


@pytest.mark.parametrize(
    ("name", "payload", "fragment"),
    [
        ("broken.fastq", b"@r1\nACGT\n+\nII\n", "长度"),
        ("broken.vcf", b"chr1\t100\t.\tA\tG\t50\tPASS\t.\n", "VCF"),
        ("broken.bed", b"chr1\t200\t100\n", "BED"),
        ("fake.bam", b"not a bam file at all", "BAM"),
        ("notes.docx", b"PK\x03\x04", "格式"),
    ],
)
def test_invalid_files_are_rejected_and_leave_nothing_behind(
    client, maintainer_headers, project_id, sample, data_root, name, payload, fragment
):
    before = sorted(p.name for p in (data_root / "uploads").rglob("*") if p.is_file())
    response = upload(client, maintainer_headers, project_id, sample["sample_id"], name, payload)
    assert response.status_code == 400
    body = response.get_json()
    assert body["error"]["code"] in {"INVALID_FILE_FORMAT", "UNSUPPORTED_FILE_TYPE", "INVALID_FILE_NAME"}
    assert fragment in body["error"]["message"]
    after = sorted(p.name for p in (data_root / "uploads").rglob("*") if p.is_file())
    assert after == before


def test_duplicate_upload_is_conflict(client, maintainer_headers, project_id, sample):
    payload = fastq()
    first = upload(client, maintainer_headers, project_id, sample["sample_id"], "dup.fastq", payload)
    assert first.status_code == 201
    second = upload(client, maintainer_headers, project_id, sample["sample_id"], "dup.fastq", payload)
    assert second.status_code == 409
    assert second.get_json()["error"]["code"] == "DUPLICATE_UPLOAD"


def test_viewer_and_outsider_cannot_upload(client, viewer_headers, outsider_headers, project_id, sample):
    assert upload(client, viewer_headers, project_id, sample["sample_id"], "v.fastq", fastq()).status_code == 403
    assert upload(client, outsider_headers, project_id, sample["sample_id"], "o.fastq", fastq()).status_code in (403, 404)


def test_upload_size_limit(app, client, maintainer_headers, project_id, sample):
    limit = app.config["UPLOAD_MAX_BYTES"]
    app.config["UPLOAD_MAX_BYTES"] = 1024
    try:
        response = upload(client, maintainer_headers, project_id, sample["sample_id"], "big.fastq", fastq(reads=100))
    finally:
        app.config["UPLOAD_MAX_BYTES"] = limit
    assert response.status_code == 413
    assert response.get_json()["error"]["code"] == "FILE_TOO_LARGE"


def test_sample_must_belong_to_project(client, maintainer_headers, project_id, admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        other = conn.execute(
            "SELECT sample_id FROM sample WHERE sample_id NOT IN (SELECT sample_id FROM project_sample WHERE project_id = %s) LIMIT 1",
            (project_id,),
        ).fetchone()["sample_id"]
    response = upload(client, maintainer_headers, project_id, other, "x.fastq", fastq())
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "SAMPLE_NOT_IN_PROJECT"


def create_pipeline_run(client, headers, project_id, sample_id, workflow, file_ids, parameters=None):
    response = client.post(
        "/api/v1/analysis-runs",
        headers=headers,
        json={
            "project_id": project_id,
            "sample_id": sample_id,
            "workflow_version_id": workflow,
            "run_label": f"TEST-PIPE-{uuid.uuid4().hex[:10]}",
            "parameters": parameters or {},
            "input_file_ids": file_ids,
        },
    )
    return response


def test_fastq_qc_pipeline_executes_and_registers_outputs(client, maintainer_headers, project_id, sample, data_root):
    file_id = upload(
        client, maintainer_headers, project_id, sample["sample_id"], "exec.fastq", fastq(quality="I")
    ).get_json()["data"]["file_id"]
    workflow = workflow_id(client, maintainer_headers, "fastq-qc")
    created = create_pipeline_run(client, maintainer_headers, project_id, sample["sample_id"], workflow, [file_id])
    assert created.status_code == 201, created.get_json()
    run = created.get_json()["data"]
    assert run["record_origin"] == "local_pipeline"

    # The simulated lifecycle endpoints are closed for real pipelines.
    assert client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/start", headers=maintainer_headers).status_code == 409

    executed = client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers)
    assert executed.status_code == 200, executed.get_json()
    assert executed.get_json()["data"]["status"] == "succeeded"

    provenance = client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/provenance", headers=maintainer_headers
    ).get_json()["data"]
    roles = {item["output_role"] for item in provenance["outputs"]}
    assert roles == {"qc_summary", "per_base_quality"}
    for item in provenance["outputs"]:
        assert item["record_origin"] == "local_pipeline"
    summary_uri = next(item["storage_uri"] for item in provenance["outputs"] if item["output_role"] == "qc_summary")
    summary = json.loads((data_root / summary_uri).read_text())
    assert summary["total_reads"] == 200

    qc = client.get(f"/api/v1/analysis-runs/{run['analysis_run_id']}/qc", headers=maintainer_headers).get_json()["data"]
    metrics = {item["metric_name"]: item for item in qc}
    assert metrics["q30_rate"]["metric_value"] == 100
    assert metrics["q30_rate"]["qc_status"] == "passed"
    assert metrics["total_reads"]["metric_value"] == 200

    events = client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/events", headers=maintainer_headers
    ).get_json()["data"]
    assert [event["to_status"] for event in events] == ["created", "running", "succeeded"]

    again = client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers)
    assert again.status_code == 409


def test_low_quality_reads_fail_the_q30_metric(client, maintainer_headers, project_id, sample):
    file_id = upload(
        client, maintainer_headers, project_id, sample["sample_id"], "lowq.fastq", fastq(quality="+")
    ).get_json()["data"]["file_id"]
    workflow = workflow_id(client, maintainer_headers, "fastq-qc")
    run = create_pipeline_run(
        client, maintainer_headers, project_id, sample["sample_id"], workflow, [file_id], {"min_q30_rate": 80}
    ).get_json()["data"]
    client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers)
    qc = client.get(f"/api/v1/analysis-runs/{run['analysis_run_id']}/qc", headers=maintainer_headers).get_json()["data"]
    assert {item["metric_name"]: item["qc_status"] for item in qc}["q30_rate"] == "failed"


def test_builtin_pipeline_rejects_wrong_input_format(client, maintainer_headers, project_id, sample):
    vcf = b"##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t10\t.\tA\tG\t50\tPASS\t.\n"
    file_id = upload(
        client, maintainer_headers, project_id, sample["sample_id"], f"in_{uuid.uuid4().hex[:6]}.vcf", vcf
    ).get_json()["data"]["file_id"]
    workflow = workflow_id(client, maintainer_headers, "fastq-qc")
    response = create_pipeline_run(client, maintainer_headers, project_id, sample["sample_id"], workflow, [file_id])
    assert response.status_code == 400
    assert "FASTQ" in response.get_json()["error"]["message"]


def test_teaching_simulation_runs_are_not_executable(client, maintainer_headers, run_factory):
    run = run_factory("created")
    response = client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "NOT_EXECUTABLE"


def test_viewer_cannot_execute(client, viewer_headers, maintainer_headers):
    runs = client.get(
        "/api/v1/analysis-runs?search=PIPE-PRJDB3559-fastq-qc-pending", headers=maintainer_headers
    ).get_json()["data"]
    response = client.post(f"/api/v1/analysis-runs/{runs[0]['analysis_run_id']}/execute", headers=viewer_headers)
    assert response.status_code == 403


def test_concurrent_execute_runs_once(app, client, maintainer_headers, project_id, sample):
    file_id = upload(
        client, maintainer_headers, project_id, sample["sample_id"], "race.fastq", fastq()
    ).get_json()["data"]["file_id"]
    workflow = workflow_id(client, maintainer_headers, "fastq-qc")
    run = create_pipeline_run(client, maintainer_headers, project_id, sample["sample_id"], workflow, [file_id]).get_json()["data"]

    def execute(_):
        with app.test_client() as own:
            return own.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(execute, range(2)))
    assert codes == [200, 409]
    events = client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/events", headers=maintainer_headers
    ).get_json()["data"]
    assert [event["to_status"] for event in events] == ["created", "running", "succeeded"]


def test_pipeline_failure_is_recorded_as_failed_run(client, maintainer_headers, project_id, sample, data_root):
    file = upload(
        client, maintainer_headers, project_id, sample["sample_id"], "vanish.fastq", fastq()
    ).get_json()["data"]
    workflow = workflow_id(client, maintainer_headers, "fastq-qc")
    run = create_pipeline_run(client, maintainer_headers, project_id, sample["sample_id"], workflow, [file["file_id"]]).get_json()["data"]
    (data_root / file["storage_uri"]).write_bytes(b"@r1\nACGT\n+\nI\n")  # corrupted on disk after upload
    response = client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/execute", headers=maintainer_headers)
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "failed"
    assert data["failure_reason"].startswith("流程执行失败")
    provenance = client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/provenance", headers=maintainer_headers
    ).get_json()["data"]
    assert provenance["outputs"] == []
    assert not (data_root / "results" / "PRJDB3559" / "runs" / str(run["analysis_run_id"])).exists()


def test_seeded_pipeline_runs(client, maintainer_headers):
    runs = {
        run["run_label"]: run
        for run in client.get("/api/v1/analysis-runs?search=PIPE-&page_size=100", headers=maintainer_headers).get_json()["data"]
    }
    assert runs["PIPE-PRJDB3559-fastq-qc"]["review_status"] == "approved"
    assert runs["PIPE-PRJDB3559-fastq-qc-lowq"]["review_status"] == "rejected"
    assert runs["PIPE-PRJDB3559-fastq-qc-pending"]["status"] == "created"
    assert runs["PIPE-PRJNA392312-count-summary"]["status"] == "succeeded"
    qc = client.get(
        f"/api/v1/analysis-runs/{runs['PIPE-PRJDB3559-fastq-qc-lowq']['analysis_run_id']}/qc", headers=maintainer_headers
    ).get_json()["data"]
    assert {item["metric_name"]: item["qc_status"] for item in qc}["q30_rate"] == "failed"


def test_preview_text_gzip_and_bam(client, maintainer_headers, outsider_headers, admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        ids = {
            row["file_name"]: row["file_id"]
            for row in conn.execute("SELECT file_id, file_name FROM data_file WHERE record_origin = 'local_upload'")
        }
    gz = client.get(f"/api/v1/files/{ids['SAMD00026864_R1.fastq.gz']}/preview", headers=maintainer_headers)
    assert gz.status_code == 200
    assert gz.get_json()["data"]["lines"][0].startswith("@")
    bam = client.get(f"/api/v1/files/{ids['SAMD00018702_aln.bam']}/preview", headers=maintainer_headers)
    assert bam.status_code == 200
    lines = bam.get_json()["data"]["lines"]
    assert lines[0].startswith("@HD") or lines[0].startswith("@SQ")
    assert any(not line.startswith("@") and len(line.split("\t")) >= 11 for line in lines)
    # zhaolei (viewer of PRJDB2980) can see the BAM but not the PRJDB3559 reads
    assert client.get(f"/api/v1/files/{ids['SAMD00018702_aln.bam']}/preview", headers=outsider_headers).status_code == 200
    assert client.get(f"/api/v1/files/{ids['SAMD00026864_R1.fastq.gz']}/preview", headers=outsider_headers).status_code == 403


def test_lab_members_are_scoped_to_shared_projects(client, outsider_headers, maintainer_headers):
    seen_by_outsider = client.get("/api/v1/members", headers=outsider_headers).get_json()["data"]
    names = {member["username"] for member in seen_by_outsider}
    assert names == {"wangjh", "chenxiao", "zhouting", "zhaolei"}
    for member in seen_by_outsider:
        assert {item["accession"] for item in member["memberships"]} == {"PRJDB2980"}
    everyone = client.get("/api/v1/members", headers=maintainer_headers).get_json()["data"]
    seeded = {"wangjh", "limin", "zhangyu", "chenxiao", "zhouting", "liuyang", "zhaolei"}
    assert seeded <= {member["username"] for member in everyone}  # other tests may add accounts
    pi = next(member for member in everyone if member["username"] == "wangjh")
    assert pi["lab_title"].startswith("PI")
    assert pi["research_focus"]


def test_upload_metadata_constraints_hold_in_database(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        file = conn.execute("SELECT file_id FROM data_file WHERE record_origin = 'local_upload' LIMIT 1").fetchone()
        with pytest.raises(CheckViolation):
            with conn.transaction():
                conn.execute("UPDATE data_file SET uploaded_by = NULL WHERE file_id = %s", (file["file_id"],))
        with pytest.raises(CheckViolation):
            with conn.transaction():
                conn.execute(
                    "UPDATE data_file SET uploaded_by = 1 WHERE record_origin = 'public_ena' AND file_id = "
                    "(SELECT min(file_id) FROM data_file WHERE record_origin = 'public_ena')"
                )


def test_run_origin_must_match_workflow_origin(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        run = conn.execute(
            "SELECT analysis_run_id FROM analysis_run WHERE record_origin = 'teaching_simulation' LIMIT 1"
        ).fetchone()
        with pytest.raises((RaiseException, CheckViolation)):
            with conn.transaction():
                conn.execute(
                    "UPDATE analysis_run SET record_origin = 'local_pipeline' WHERE analysis_run_id = %s",
                    (run["analysis_run_id"],),
                )


def test_same_content_under_another_name_is_duplicate(client, maintainer_headers, project_id, sample):
    payload = fastq()
    assert upload(client, maintainer_headers, project_id, sample["sample_id"], "first_name.fastq", payload).status_code == 201
    again = upload(client, maintainer_headers, project_id, sample["sample_id"], "other_name.fastq", payload)
    assert again.status_code == 409
    assert again.get_json()["error"]["code"] == "DUPLICATE_UPLOAD"
    assert "first_name.fastq" in again.get_json()["error"]["message"]
