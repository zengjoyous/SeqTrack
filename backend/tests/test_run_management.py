import uuid

import psycopg
from psycopg.rows import dict_row


def create_payload(resources, label):
    return {
        "project_id": resources["project"]["project_id"],
        "sample_id": resources["samples"][0]["sample_id"],
        "workflow_version_id": resources["workflow"]["workflow_version_id"],
        "run_label": label,
        "parameters": {"reference": "test_reference", "min_mapping_quality": 20, "threads": 1},
        "input_file_ids": [resources["input_file_id"]],
    }


def test_create_run_and_duplicate_label(client, maintainer_headers, resources):
    label = f"CREATE-{uuid.uuid4().hex[:10]}"
    response = client.post(
        "/api/v1/analysis-runs", headers=maintainer_headers, json=create_payload(resources, label)
    )
    assert response.status_code == 201
    run = response.get_json()["data"]
    assert run["status"] == "created"
    assert run["input_count"] == 1
    duplicate = client.post(
        "/api/v1/analysis-runs", headers=maintainer_headers, json=create_payload(resources, label)
    )
    assert duplicate.status_code == 409


def test_invalid_parameters_create_nothing(client, maintainer_headers, resources, admin_test_url):
    label = f"BAD-PARAM-{uuid.uuid4().hex[:10]}"
    payload = create_payload(resources, label)
    payload["parameters"] = {"reference": "test", "threads": 99, "unknown": 1}
    response = client.post("/api/v1/analysis-runs", headers=maintainer_headers, json=payload)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "INVALID_PARAMETERS"
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        assert conn.execute("SELECT 1 FROM analysis_run WHERE run_label = %s", (label,)).fetchone() is None


def test_input_must_belong_to_sample(client, maintainer_headers, resources, admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        other_file = conn.execute(
            """
            SELECT df.file_id FROM data_file df
            WHERE NOT EXISTS (
                SELECT 1 FROM file_sample fs WHERE fs.file_id = df.file_id AND fs.sample_id = %s
            ) AND df.is_remote LIMIT 1
            """,
            (resources["samples"][0]["sample_id"],),
        ).fetchone()
    payload = create_payload(resources, f"BAD-INPUT-{uuid.uuid4().hex[:10]}")
    payload["input_file_ids"] = [other_file["file_id"]]
    response = client.post("/api/v1/analysis-runs", headers=maintainer_headers, json=payload)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "INVALID_RUN_INPUT"


def test_start_and_fail_transition_history(client, maintainer_headers, run_factory):
    run = run_factory()
    run_id = run["analysis_run_id"]
    started = client.post(f"/api/v1/analysis-runs/{run_id}/start", headers=maintainer_headers)
    assert started.status_code == 200
    assert started.get_json()["data"]["status"] == "running"
    duplicate = client.post(f"/api/v1/analysis-runs/{run_id}/start", headers=maintainer_headers)
    assert duplicate.status_code == 409
    failed = client.post(
        f"/api/v1/analysis-runs/{run_id}/fail",
        headers=maintainer_headers,
        json={"reason": "测试：参考文件校验失败"},
    )
    assert failed.status_code == 200
    assert failed.get_json()["data"]["failure_reason"] == "测试：参考文件校验失败"
    events = client.get(f"/api/v1/analysis-runs/{run_id}/events", headers=maintainer_headers).get_json()["data"]
    assert [item["to_status"] for item in events] == ["created", "running", "failed"]


def test_retry_preserves_failed_parent(client, maintainer_headers, run_factory):
    parent = run_factory("failed")
    response = client.post(
        f"/api/v1/analysis-runs/{parent['analysis_run_id']}/retry",
        headers=maintainer_headers,
        json={},
    )
    assert response.status_code == 201
    child = response.get_json()["data"]
    assert child["retry_of_run_id"] == parent["analysis_run_id"]
    assert child["status"] == "created"
    original = client.get(
        f"/api/v1/analysis-runs/{parent['analysis_run_id']}", headers=maintainer_headers
    ).get_json()["data"]
    assert original["status"] == "failed"
    provenance = client.get(
        f"/api/v1/analysis-runs/{child['analysis_run_id']}/provenance",
        headers=maintainer_headers,
    ).get_json()["data"]
    assert provenance["retry_ancestors"][0]["analysis_run_id"] == parent["analysis_run_id"]


def test_cannot_retry_running(client, maintainer_headers, run_factory):
    run = run_factory("running")
    response = client.post(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/retry",
        headers=maintainer_headers,
        json={},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "RETRY_REQUIRES_FAILURE"
