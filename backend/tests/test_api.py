import os

import psycopg
from psycopg.rows import dict_row


def test_health_and_login(client, tokens):
    assert client.get("/api/v1/health").status_code == 200
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['viewer']}"}
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["username"] == "liuyang"


def test_invalid_login_and_missing_token(client):
    response = client.post(
        "/api/v1/auth/login", json={"username": "chenxiao", "password": "wrong"}
    )
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert client.get("/api/v1/projects").status_code == 401


def test_project_membership_scope(client, viewer_headers, outsider_headers):
    viewer_projects = client.get("/api/v1/projects", headers=viewer_headers).get_json()["data"]
    assert [item["accession"] for item in viewer_projects] == ["PRJDB3559"]
    outsider_projects = client.get("/api/v1/projects", headers=outsider_headers).get_json()["data"]
    assert [item["accession"] for item in outsider_projects] == ["PRJDB2980"]


def test_sample_filter_pagination_and_empty_result(client, maintainer_headers, resources):
    project_id = resources["project"]["project_id"]
    response = client.get(
        f"/api/v1/projects/{project_id}/samples?qc_status=passed&page=1&page_size=2",
        headers=maintainer_headers,
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert len(payload["data"]) == 2
    assert payload["meta"]["page_size"] == 2
    assert all(item["qc_status"] == "passed" for item in payload["data"])
    empty = client.get(
        f"/api/v1/projects/{project_id}/samples?search=NO_SUCH_SAMPLE",
        headers=maintainer_headers,
    ).get_json()
    assert empty["data"] == []
    assert empty["meta"]["total"] == 0


def test_invalid_page_and_qc_filter(client, maintainer_headers, resources):
    project_id = resources["project"]["project_id"]
    assert client.get(
        f"/api/v1/projects/{project_id}/samples?page_size=1000",
        headers=maintainer_headers,
    ).status_code == 400
    assert client.get(
        f"/api/v1/projects/{project_id}/samples?qc_status=unknown",
        headers=maintainer_headers,
    ).status_code == 400


def test_sample_detail_libraries_and_files(client, maintainer_headers, resources):
    sample_id = resources["samples"][0]["sample_id"]
    detail = client.get(f"/api/v1/samples/{sample_id}", headers=maintainer_headers)
    assert detail.status_code == 200
    payload = detail.get_json()["data"]
    assert payload["sample"]["record_origin"] == "public_ena"
    assert payload["libraries"]
    assert payload["libraries"][0]["sequencing_runs"]
    files = client.get(
        f"/api/v1/samples/{sample_id}/files?file_format=FASTQ&record_origin=public_ena",
        headers=maintainer_headers,
    ).get_json()["data"]
    assert files
    assert all(item["file_format"] == "FASTQ" for item in files)


def test_outsider_cannot_view_restricted_records(client, outsider_headers, resources, admin_test_url):
    project_id = resources["project"]["project_id"]
    assert client.get(
        f"/api/v1/projects/{project_id}/samples", headers=outsider_headers
    ).status_code == 403
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        run = conn.execute(
            "SELECT analysis_run_id FROM analysis_run WHERE project_id = %s LIMIT 1",
            (project_id,),
        ).fetchone()
    assert client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/provenance",
        headers=outsider_headers,
    ).status_code == 403


def test_viewer_cannot_write(client, viewer_headers, resources):
    response = client.post(
        "/api/v1/analysis-runs",
        headers=viewer_headers,
        json={
            "project_id": resources["project"]["project_id"],
            "sample_id": resources["samples"][0]["sample_id"],
            "workflow_version_id": resources["workflow"]["workflow_version_id"],
            "run_label": "VIEWER-DENIED",
            "parameters": {"reference": "test"},
            "input_file_ids": [resources["input_file_id"]],
        },
    )
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "MAINTAINER_REQUIRED"


def test_provenance_contains_sample_workflow_inputs_outputs(client, maintainer_headers, admin_test_url, resources):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        run = conn.execute(
            "SELECT analysis_run_id FROM analysis_run WHERE project_id = %s AND status = 'succeeded'"
            " AND record_origin = 'teaching_simulation' ORDER BY analysis_run_id LIMIT 1",
            (resources["project"]["project_id"],),
        ).fetchone()
    response = client.get(
        f"/api/v1/analysis-runs/{run['analysis_run_id']}/provenance",
        headers=maintainer_headers,
    )
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["run"]["sample_accession"]
    assert data["run"]["workflow_name"]
    assert data["run"]["parameters"]
    assert data["inputs"] and data["outputs"]
    assert data["outputs"][0]["record_origin"] == "teaching_simulation"
    assert data["inputs"][0]["record_origin"] == "public_ena"


def test_run_list_filters(client, maintainer_headers, resources):
    project_id = resources["project"]["project_id"]
    workflow_id = resources["workflow"]["workflow_version_id"]
    response = client.get(
        f"/api/v1/analysis-runs?project_id={project_id}&status=failed&workflow_version_id={workflow_id}",
        headers=maintainer_headers,
    )
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data
    assert all(item["status"] == "failed" and item["workflow_version_id"] == workflow_id for item in data)


def test_remote_download_rejected_and_local_download_controlled(client, maintainer_headers, admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        files = conn.execute(
            """
            (SELECT file_id, is_remote FROM data_file WHERE is_remote LIMIT 1)
            UNION ALL
            (SELECT file_id, is_remote FROM data_file WHERE NOT is_remote LIMIT 1)
            """
        ).fetchall()
    for item in files:
        response = client.get(
            f"/api/v1/files/{item['file_id']}/download", headers=maintainer_headers
        )
        if item["is_remote"]:
            assert response.status_code == 409
            assert response.get_json()["error"]["code"] == "REMOTE_FILE_NOT_STORED"
        else:
            assert response.status_code == 200
            assert response.data
