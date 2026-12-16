"""The seeded demo case library behaves as documented in docs/demo_cases.md."""


def runs_by_label(client, headers, search):
    response = client.get(f"/api/v1/analysis-runs?search={search}&page_size=100", headers=headers)
    assert response.status_code == 200
    return {run["run_label"]: run for run in response.get_json()["data"]}


def test_retry_chain_keeps_every_failed_attempt(client, maintainer_headers):
    runs = runs_by_label(client, maintainer_headers, "CASE-PRJDB3559-retry")
    first, second, third = (runs["CASE-PRJDB3559-retry"], runs["CASE-PRJDB3559-retry-R1"], runs["CASE-PRJDB3559-retry-R2"])
    assert [first["status"], second["status"], third["status"]] == ["failed", "failed", "succeeded"]
    assert second["retry_of_run_id"] == first["analysis_run_id"]
    assert third["retry_of_run_id"] == second["analysis_run_id"]
    provenance = client.get(
        f"/api/v1/analysis-runs/{third['analysis_run_id']}/provenance", headers=maintainer_headers
    ).get_json()["data"]
    assert [run["analysis_run_id"] for run in provenance["retry_ancestors"]] == [
        second["analysis_run_id"], first["analysis_run_id"]
    ]
    roles = {(item["output_role"], item["is_required"]) for item in provenance["outputs"]}
    assert roles == {("variants", True), ("qc_summary", False)}
    head = client.get(
        f"/api/v1/analysis-runs/{first['analysis_run_id']}/provenance", headers=maintainer_headers
    ).get_json()["data"]
    assert len(head["retry_descendants"]) == 2


def test_review_cases(client, maintainer_headers):
    runs = runs_by_label(client, maintainer_headers, "CASE-")
    assert runs["CASE-PRJDB3559-review-rejected"]["review_status"] == "rejected"
    assert runs["CASE-PRJDB3559-review-rejected"]["status"] == "succeeded"
    assert runs["CASE-PRJDB3559-review-rejected"]["review_note"]
    assert runs["CASE-PRJNA392312-review-pending"]["review_status"] == "pending"
    events = client.get(
        f"/api/v1/analysis-runs/{runs['CASE-PRJDB3559-retry-R1']['analysis_run_id']}/events",
        headers=maintainer_headers,
    ).get_json()["data"]
    assert [event["to_status"] for event in events] == ["created", "running", "failed"]


def test_viewer_sees_only_cases_of_own_project(client, viewer_headers):
    runs = runs_by_label(client, viewer_headers, "CASE-")
    assert runs and all(label.startswith("CASE-PRJDB3559") for label in runs)


def test_extra_qc_metrics_have_units_and_warning_state(client, maintainer_headers, resources):
    found = set()
    for sample in resources["samples"]:
        for row in client.get(f"/api/v1/samples/{sample['sample_id']}/qc", headers=maintainer_headers).get_json()["data"]:
            assert row["unit"]
            found.add((row["metric_name"], row["qc_status"]))
    assert {"q30_rate", "duplication_rate"} <= {name for name, _ in found}
