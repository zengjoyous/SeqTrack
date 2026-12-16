"""Regression tests for issues found in the December review."""
from datetime import datetime


def test_missing_parameters_is_400_not_500(client, maintainer_headers, resources):
    response = client.post(
        "/api/v1/analysis-runs",
        headers=maintainer_headers,
        json={
            "project_id": resources["project"]["project_id"],
            "sample_id": resources["samples"][0]["sample_id"],
            "workflow_version_id": resources["workflow"]["workflow_version_id"],
            "run_label": "missing-parameters",
            "input_file_ids": [resources["input_file_id"]],
        },
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "INVALID_PARAMETERS"


def test_qc_rejects_non_finite_value(client, maintainer_headers, resources):
    sample_id = resources["samples"][0]["sample_id"]
    response = client.post(
        f"/api/v1/samples/{sample_id}/qc",
        headers={**maintainer_headers, "Content-Type": "application/json"},
        data='{"project_id": %d, "metric_name": "Q30", "metric_value": NaN, "unit": "%%", "qc_status": "passed"}'
        % resources["project"]["project_id"],
    )
    assert response.status_code == 400


def test_dates_are_rfc3339_and_numbers_are_numbers(client, maintainer_headers, resources):
    sample_id = resources["samples"][0]["sample_id"]
    qc = client.get(f"/api/v1/samples/{sample_id}/qc", headers=maintainer_headers).get_json()["data"]
    assert qc, "seeded QC expected"
    datetime.fromisoformat(qc[0]["measured_at"])
    assert isinstance(qc[0]["metric_value"], (int, float))
    detail = client.get(f"/api/v1/samples/{sample_id}", headers=maintainer_headers).get_json()["data"]
    for library in detail["libraries"]:
        for run in library["sequencing_runs"]:
            if run["first_public"]:
                assert len(run["first_public"]) == 10  # YYYY-MM-DD, no timezone shift


def test_sample_detail_includes_relation_counts(client, maintainer_headers, resources):
    sample_id = resources["samples"][0]["sample_id"]
    sample = client.get(f"/api/v1/samples/{sample_id}", headers=maintainer_headers).get_json()["data"]["sample"]
    assert sample["library_count"] >= 1
    assert sample["sequencing_run_count"] >= 1
    assert sample["file_count"] >= 1
    assert "latest_analysis_status" in sample
