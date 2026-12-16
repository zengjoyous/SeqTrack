from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import uuid

import psycopg
from psycopg.rows import dict_row


def stage(data_root, accession, name):
    path = data_root / "staging" / accession / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "##fileformat=VCFv4.2\n##source=SeqTrack-test-fixture\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
        f"test_chr\t1\t.\tA\tG\t99\tPASS\tID={uuid.uuid4().hex}\n",
        encoding="utf-8",
    )
    return name


def output(name, required=True):
    return {"file_name": name, "output_role": "variants", "is_required": required}


def complete(client, headers, run_id, outputs):
    return client.post(
        f"/api/v1/analysis-runs/{run_id}/completion",
        headers=headers,
        json={"outputs": outputs},
    )


def test_successful_completion_is_traceable(client, maintainer_headers, run_factory, data_root, resources, admin_test_url):
    run = run_factory("running")
    run_id = run["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"success-{uuid.uuid4().hex}.vcf")
    response = complete(client, maintainer_headers, run_id, [output(name)])
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["status"] == "succeeded"
    assert response.get_json()["data"]["review_status"] == "pending"
    provenance = client.get(
        f"/api/v1/analysis-runs/{run_id}/provenance", headers=maintainer_headers
    ).get_json()["data"]
    assert provenance["outputs"][0]["file_name"] == name
    assert provenance["outputs"][0]["checksum_algorithm"] == "SHA256"
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        events = conn.execute(
            "SELECT count(*) AS count FROM status_event WHERE analysis_run_id = %s AND to_status = 'succeeded'",
            (run_id,),
        ).fetchone()["count"]
    assert events == 1


def test_missing_staged_output_leaves_run_running(client, maintainer_headers, run_factory, admin_test_url):
    run_id = run_factory("running")["analysis_run_id"]
    response = complete(client, maintainer_headers, run_id, [output("not-present.vcf")])
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "OUTPUT_NOT_STAGED"
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        row = conn.execute(
            "SELECT status, (SELECT count(*) FROM run_output WHERE analysis_run_id = %s) AS outputs FROM analysis_run WHERE analysis_run_id = %s",
            (run_id, run_id),
        ).fetchone()
    assert row == {"status": "running", "outputs": 0}


def test_second_output_conflict_rolls_back_first_output(client, maintainer_headers, run_factory, data_root, admin_test_url):
    first_id = run_factory("running")["analysis_run_id"]
    second_id = run_factory("running")["analysis_run_id"]
    shared = stage(data_root, "PRJDB3559", f"shared-{uuid.uuid4().hex}.vcf")
    new_file = stage(data_root, "PRJDB3559", f"rolled-back-{uuid.uuid4().hex}.vcf")
    assert complete(client, maintainer_headers, first_id, [output(shared)]).status_code == 200
    conflict = complete(client, maintainer_headers, second_id, [output(new_file), output(shared)])
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "OUTPUT_ALREADY_REGISTERED"
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        run = conn.execute(
            "SELECT status FROM analysis_run WHERE analysis_run_id = %s", (second_id,)
        ).fetchone()
        outputs = conn.execute(
            "SELECT count(*) AS count FROM run_output WHERE analysis_run_id = %s", (second_id,)
        ).fetchone()["count"]
        file_row = conn.execute(
            "SELECT 1 FROM data_file WHERE file_name = %s", (new_file,)
        ).fetchone()
        success_events = conn.execute(
            "SELECT count(*) AS count FROM status_event WHERE analysis_run_id = %s AND to_status = 'succeeded'",
            (second_id,),
        ).fetchone()["count"]
    assert run["status"] == "running"
    assert outputs == 0
    assert file_row is None
    assert success_events == 0


def test_repeated_completion_conflict_does_not_duplicate(client, maintainer_headers, run_factory, data_root, admin_test_url):
    run_id = run_factory("running")["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"twice-{uuid.uuid4().hex}.vcf")
    assert complete(client, maintainer_headers, run_id, [output(name)]).status_code == 200
    second = complete(client, maintainer_headers, run_id, [output(name)])
    assert second.status_code == 409
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        counts = conn.execute(
            """
            SELECT
                (SELECT count(*) FROM run_output WHERE analysis_run_id = %s) AS outputs,
                (SELECT count(*) FROM status_event WHERE analysis_run_id = %s AND to_status = 'succeeded') AS events
            """,
            (run_id, run_id),
        ).fetchone()
    assert counts == {"outputs": 1, "events": 1}


def test_concurrent_completion_has_one_winner(app, tokens, run_factory, data_root, admin_test_url):
    run_id = run_factory("running")["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"concurrent-{uuid.uuid4().hex}.vcf")
    barrier = Barrier(2)
    headers = {"Authorization": f"Bearer {tokens['maintainer']}"}

    def attempt():
        with app.test_client() as client:
            barrier.wait(timeout=10)
            response = complete(client, headers, run_id, [output(name)])
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _item: attempt(), range(2)))
    assert sorted(statuses) == [200, 409]
    with psycopg.connect(admin_test_url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        counts = conn.execute(
            """
            SELECT
                (SELECT count(*) FROM run_output WHERE analysis_run_id = %s) AS outputs,
                (SELECT count(*) FROM status_event WHERE analysis_run_id = %s AND to_status = 'succeeded') AS events
            """,
            (run_id, run_id),
        ).fetchone()
    assert counts == {"outputs": 1, "events": 1}


def test_completion_follows_declared_output_roles_and_safe_name(client, maintainer_headers, run_factory, data_root):
    run_id = run_factory("running")["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"optional-{uuid.uuid4().hex}.vcf")
    # variant-call declares "variants" as required; an optional role alone is not enough.
    only_optional = complete(client, maintainer_headers, run_id, [{"file_name": name, "output_role": "qc_summary"}])
    assert only_optional.status_code == 400
    assert only_optional.get_json()["error"]["code"] == "REQUIRED_OUTPUT_MISSING"
    assert "variants" in only_optional.get_json()["error"]["message"]
    unknown = complete(client, maintainer_headers, run_id, [output(name), {"file_name": name, "output_role": "bam"}])
    assert unknown.get_json()["error"]["code"] == "UNKNOWN_OUTPUT_ROLE"
    traversal = complete(client, maintainer_headers, run_id, [output("../outside.vcf")])
    assert traversal.status_code == 400
    # The client cannot downgrade a required role: the definition decides.
    done = complete(client, maintainer_headers, run_id, [output(name, False)])
    assert done.status_code == 200
    outputs = client.get(f"/api/v1/analysis-runs/{run_id}/provenance", headers=maintainer_headers).get_json()["data"]["outputs"]
    assert [(item["output_role"], item["is_required"]) for item in outputs] == [("variants", True)]


def test_review_is_owner_only_and_not_overwritable(client, maintainer_headers, viewer_headers, owner_headers, run_factory, data_root):
    run_id = run_factory("running")["analysis_run_id"]
    name = stage(data_root, "PRJDB3559", f"review-{uuid.uuid4().hex}.vcf")
    assert complete(client, maintainer_headers, run_id, [output(name)]).status_code == 200
    for headers in (viewer_headers, maintainer_headers):
        denied = client.post(
            f"/api/v1/analysis-runs/{run_id}/review",
            headers=headers,
            json={"decision": "approved"},
        )
        assert denied.status_code == 403
    assert denied.get_json()["error"]["code"] == "OWNER_REQUIRED"
    reviewed = client.post(
        f"/api/v1/analysis-runs/{run_id}/review",
        headers=owner_headers,
        json={"decision": "approved", "note": "测试审核通过"},
    )
    assert reviewed.status_code == 200
    assert reviewed.get_json()["data"]["review_status"] == "approved"
    repeated = client.post(
        f"/api/v1/analysis-runs/{run_id}/review",
        headers=owner_headers,
        json={"decision": "rejected"},
    )
    assert repeated.status_code == 409
