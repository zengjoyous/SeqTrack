"""Two-level roles: system admin manages accounts; project owners manage members and review."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg.errors import CheckViolation
from psycopg.rows import dict_row


def new_username():
    return f"t_{uuid.uuid4().hex[:10]}"


def create_user(client, headers, **extra):
    payload = {"username": new_username(), "display_name": "测试成员", "password": "testpass-123", **extra}
    return client.post("/api/v1/admin/users", headers=headers, json=payload)


def login(client, username, password="testpass-123"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def bearer(response):
    return {"Authorization": f"Bearer {response.get_json()['data']['token']}"}


def test_me_reports_system_role_and_memberships(client, maintainer_headers, owner_headers, viewer_headers):
    me = client.get("/api/v1/auth/me", headers=maintainer_headers).get_json()["data"]
    assert me["system_role"] == "admin"
    seeded = lambda items: [item for item in items if item["accession"].startswith("PRJ")]  # lab projects come from other tests
    assert {item["role"] for item in seeded(me["memberships"])} == {"maintainer"}
    pi = client.get("/api/v1/auth/me", headers=owner_headers).get_json()["data"]
    assert pi["system_role"] == "pi"
    assert {item["role"] for item in pi["memberships"]} == {"owner"}  # every project wangjh is in, lab ones included
    viewer = client.get("/api/v1/auth/me", headers=viewer_headers).get_json()["data"]
    assert [(item["accession"], item["role"]) for item in viewer["memberships"]] == [("PRJDB3559", "viewer")]


def test_only_admin_can_list_and_create_users(client, maintainer_headers, owner_headers, viewer_headers):
    assert client.get("/api/v1/admin/users", headers=owner_headers).status_code == 403
    denied = create_user(client, owner_headers)
    assert denied.status_code == 403
    assert denied.get_json()["error"]["code"] == "ADMIN_REQUIRED"
    users = client.get("/api/v1/admin/users", headers=maintainer_headers).get_json()["data"]
    assert {"wangjh", "chenxiao", "zhaolei"} <= {user["username"] for user in users}
    created = create_user(client, maintainer_headers, lab_title="访问学生")
    assert created.status_code == 201
    body = created.get_json()["data"]
    assert body["system_role"] == "member" and body["memberships"] == []
    assert "password_hash" not in body
    assert login(client, body["username"]).status_code == 200


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"username": "Bad Name"}, "INVALID_USERNAME"),
        ({"password": "short"}, "INVALID_PASSWORD"),
        ({"system_role": "root"}, "INVALID_PARAMETER"),
    ],
)
def test_create_user_validation(client, maintainer_headers, payload, code):
    response = create_user(client, maintainer_headers, **payload)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == code


def test_duplicate_username_is_conflict(client, maintainer_headers):
    response = create_user(client, maintainer_headers, username="zhaolei")
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "USERNAME_TAKEN"


def test_deactivate_and_reset_password(client, maintainer_headers):
    user = create_user(client, maintainer_headers).get_json()["data"]
    token = bearer(login(client, user["username"]))
    off = client.patch(f"/api/v1/admin/users/{user['user_id']}", headers=maintainer_headers, json={"is_active": False})
    assert off.status_code == 200 and off.get_json()["data"]["is_active"] is False
    assert login(client, user["username"]).status_code == 401
    assert client.get("/api/v1/auth/me", headers=token).status_code == 401
    client.patch(f"/api/v1/admin/users/{user['user_id']}", headers=maintainer_headers, json={"is_active": True})
    reset = client.post(
        f"/api/v1/admin/users/{user['user_id']}/password", headers=maintainer_headers, json={"password": "another-pass-9"}
    )
    assert reset.status_code == 200
    assert login(client, user["username"]).status_code == 401
    assert login(client, user["username"], "another-pass-9").status_code == 200


def test_admin_cannot_lock_out_the_system(client, maintainer_headers):
    me = client.get("/api/v1/auth/me", headers=maintainer_headers).get_json()["data"]
    response = client.patch(f"/api/v1/admin/users/{me['user_id']}", headers=maintainer_headers, json={"is_active": False})
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "CANNOT_DEMOTE_SELF"


def test_admin_assigns_project_roles_and_access_follows(client, maintainer_headers, resources):
    user = create_user(client, maintainer_headers).get_json()["data"]
    headers = bearer(login(client, user["username"]))
    project_id = resources["project"]["project_id"]
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).status_code == 403
    added = client.put(
        f"/api/v1/projects/{project_id}/members/{user['user_id']}", headers=maintainer_headers, json={"role": "viewer"}
    )
    assert added.status_code == 201
    assert added.get_json()["data"]["granted_by_name"] == "陈晓"
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).status_code == 200
    upload = client.post(
        f"/api/v1/projects/{project_id}/uploads", headers=headers,
        data={"sample_id": "1", "file": (__import__("io").BytesIO(b"@r\nA\n+\nI\n"), "x.fastq")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 403
    changed = client.put(
        f"/api/v1/projects/{project_id}/members/{user['user_id']}", headers=maintainer_headers, json={"role": "maintainer"}
    )
    assert changed.status_code == 200 and changed.get_json()["data"]["role"] == "maintainer"
    removed = client.delete(f"/api/v1/projects/{project_id}/members/{user['user_id']}", headers=maintainer_headers)
    assert removed.status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).status_code == 403


def test_owner_manages_only_own_project(client, maintainer_headers, lead_headers, technician_headers, resources, admin_test_url):
    user = create_user(client, maintainer_headers).get_json()["data"]
    project_id = resources["project"]["project_id"]  # PRJDB3559, owned by limin
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        other = conn.execute("SELECT project_id FROM project WHERE accession = 'PRJNA392312'").fetchone()["project_id"]
    ok = client.put(f"/api/v1/projects/{project_id}/members/{user['user_id']}", headers=lead_headers, json={"role": "maintainer"})
    assert ok.status_code == 201
    # limin is only a viewer of PRJNA392312
    refused = client.put(f"/api/v1/projects/{other}/members/{user['user_id']}", headers=lead_headers, json={"role": "viewer"})
    assert refused.status_code == 403
    assert refused.get_json()["error"]["code"] == "OWNER_REQUIRED"
    # a maintainer cannot manage members
    assert client.delete(
        f"/api/v1/projects/{project_id}/members/{user['user_id']}", headers=technician_headers
    ).status_code == 403
    assert client.get("/api/v1/users", headers=lead_headers).status_code == 200
    assert client.get("/api/v1/users", headers=technician_headers).status_code == 403


def test_project_keeps_at_least_one_owner(client, maintainer_headers, owner_headers, lead_headers, resources):
    project_id = resources["project"]["project_id"]
    members = client.get(f"/api/v1/projects/{project_id}/members", headers=lead_headers).get_json()["data"]
    owners = [member for member in members if member["role"] == "owner"]
    assert {member["username"] for member in owners} == {"wangjh", "limin"}
    # Remove one owner: allowed, one is left.
    limin = next(member for member in owners if member["username"] == "limin")
    pi = next(member for member in owners if member["username"] == "wangjh")
    assert client.put(
        f"/api/v1/projects/{project_id}/members/{limin['user_id']}", headers=owner_headers, json={"role": "maintainer"}
    ).status_code == 200
    # Now the PI is the only owner and cannot be demoted or removed.
    last = client.delete(f"/api/v1/projects/{project_id}/members/{pi['user_id']}", headers=maintainer_headers)
    assert last.status_code == 409
    assert last.get_json()["error"]["code"] == "LAST_OWNER"
    # Restore.
    assert client.put(
        f"/api/v1/projects/{project_id}/members/{limin['user_id']}", headers=owner_headers, json={"role": "owner"}
    ).status_code == 200


def test_last_owner_trigger_holds_in_database(admin_test_url):
    with psycopg.connect(admin_test_url, row_factory=dict_row) as conn:
        project = conn.execute("SELECT project_id FROM project WHERE accession = 'PRJDB2980'").fetchone()["project_id"]
        owners = conn.execute(
            "SELECT user_id FROM project_membership WHERE project_id = %s AND role = 'owner'", (project,)
        ).fetchall()
        assert len(owners) == 1
        with pytest.raises(CheckViolation):
            with conn.transaction():
                conn.execute(
                    "UPDATE project_membership SET role = 'viewer' WHERE project_id = %s AND user_id = %s",
                    (project, owners[0]["user_id"]),
                )


def test_review_queue_lists_only_owned_pending_results(client, owner_headers, maintainer_headers, viewer_headers):
    queue = client.get("/api/v1/analysis-runs?review_queue=1&page_size=100", headers=owner_headers).get_json()["data"]
    assert queue
    assert all(run["status"] == "succeeded" and run["review_status"] == "pending" for run in queue)
    assert {run["project_accession"] for run in queue} == {"PRJDB3559", "PRJNA392312", "PRJDB2980"}
    assert client.get("/api/v1/analysis-runs?review_queue=1", headers=maintainer_headers).get_json()["data"] == []
    assert client.get("/api/v1/analysis-runs?review_queue=1", headers=viewer_headers).get_json()["data"] == []
