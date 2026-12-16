"""Lab projects: a PI (or admin) opens a project, becomes its owner, and brings in samples."""

from __future__ import annotations

import re

import psycopg
import pytest
from psycopg.errors import CheckViolation


def samples_of(client, headers, accession):
    projects = client.get("/api/v1/projects", headers=headers).get_json()["data"]
    project_id = next(item["project_id"] for item in projects if item["accession"] == accession)
    rows = client.get(f"/api/v1/projects/{project_id}/samples?page_size=100", headers=headers).get_json()["data"]
    return project_id, [row["sample_id"] for row in rows]


def test_pi_creates_project_and_becomes_owner(client, owner_headers):
    _, samples = samples_of(client, owner_headers, "PRJDB3559")
    response = client.post(
        "/api/v1/projects", headers=owner_headers,
        json={"title": "拟南芥干旱胁迫转录组", "description": "干旱处理 0/3/6 天叶片", "sample_ids": samples[:3]},
    )
    assert response.status_code == 201, response.get_json()
    project = response.get_json()["data"]
    assert re.fullmatch(r"LAB-\d{4}-\d{3}", project["accession"])
    assert project["record_origin"] == "lab_project" and project["role"] == "owner"
    assert project["sample_count"] == 3

    me = client.get("/api/v1/auth/me", headers=owner_headers).get_json()["data"]
    assert {"project_id": project["project_id"], "accession": project["accession"], "role": "owner"} in me["memberships"]
    listed = client.get(f"/api/v1/projects/{project['project_id']}/samples", headers=owner_headers).get_json()
    assert listed["meta"]["total"] == 3
    members = client.get(f"/api/v1/projects/{project['project_id']}/members", headers=owner_headers).get_json()["data"]
    assert [(m["username"], m["role"]) for m in members] == [("wangjh", "owner")]


def test_accessions_are_sequential(client, owner_headers, maintainer_headers):
    first = client.post("/api/v1/projects", headers=owner_headers, json={"title": "编号一"}).get_json()["data"]
    second = client.post("/api/v1/projects", headers=maintainer_headers, json={"title": "编号二"}).get_json()["data"]
    assert int(second["accession"][-3:]) == int(first["accession"][-3:]) + 1


@pytest.mark.parametrize("fixture", ["technician_headers", "lead_headers", "viewer_headers"])
def test_members_without_pi_role_cannot_create(client, request, fixture):
    response = client.post("/api/v1/projects", headers=request.getfixturevalue(fixture), json={"title": "不允许"})
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "PI_REQUIRED"


@pytest.mark.parametrize(
    "payload",
    [{}, {"title": "   "}, {"title": "x" * 201}, {"title": "ok", "description": 5},
     {"title": "ok", "sample_ids": "1"}, {"title": "ok", "sample_ids": [0]}, {"title": "ok", "sample_ids": [True]}],
)
def test_create_validates_input(client, owner_headers, payload):
    response = client.post("/api/v1/projects", headers=owner_headers, json=payload)
    assert response.status_code == 400


def test_only_samples_the_creator_owns_can_be_shared(client, lead_headers, owner_headers, maintainer_headers):
    # limin owns PRJDB3559 only; samples of PRJDB2980 are not hers to share.
    _, foreign = samples_of(client, owner_headers, "PRJDB2980")
    pi_project = client.post("/api/v1/projects", headers=owner_headers, json={"title": "共享检查"}).get_json()["data"]
    client.put(f"/api/v1/projects/{pi_project['project_id']}/members/{lead_id(client, maintainer_headers)}",
               headers=owner_headers, json={"role": "owner"})
    denied = client.post(f"/api/v1/projects/{pi_project['project_id']}/samples", headers=lead_headers,
                         json={"sample_ids": foreign[:1]})
    assert denied.status_code == 403
    assert denied.get_json()["error"]["code"] == "SAMPLE_NOT_SHAREABLE"
    shareable = client.get("/api/v1/samples?page_size=100", headers=lead_headers).get_json()
    assert foreign[0] not in {row["sample_id"] for row in shareable["data"]}


def lead_id(client, admin_headers):
    users = client.get("/api/v1/admin/users", headers=admin_headers).get_json()["data"]
    return next(user["user_id"] for user in users if user["username"] == "limin")


def test_owner_adds_samples_later_and_repeats_are_ignored(client, owner_headers, viewer_headers):
    project = client.post("/api/v1/projects", headers=owner_headers, json={"title": "后续补样本"}).get_json()["data"]
    _, samples = samples_of(client, owner_headers, "PRJNA392312")
    url = f"/api/v1/projects/{project['project_id']}/samples"
    first = client.post(url, headers=owner_headers, json={"sample_ids": samples[:2]}).get_json()["data"]
    again = client.post(url, headers=owner_headers, json={"sample_ids": samples[:3]}).get_json()["data"]
    assert (first["added"], again["added"], again["already_present"]) == (2, 1, 2)
    assert client.post(url, headers=viewer_headers, json={"sample_ids": samples[:1]}).status_code == 403


def test_admin_can_grant_pi_role(client, maintainer_headers):
    created = client.post(
        "/api/v1/admin/users", headers=maintainer_headers,
        json={"username": "guoyan_pi", "display_name": "郭妍", "password": "testpass-123", "system_role": "pi"},
    )
    assert created.status_code == 201 and created.get_json()["data"]["system_role"] == "pi"
    bad = client.patch(f"/api/v1/admin/users/{created.get_json()['data']['user_id']}", headers=maintainer_headers,
                       json={"system_role": "owner"})
    assert bad.status_code == 400


def test_admin_cannot_demote_self_to_pi(client, maintainer_headers):
    me = client.get("/api/v1/auth/me", headers=maintainer_headers).get_json()["data"]
    response = client.patch(f"/api/v1/admin/users/{me['user_id']}", headers=maintainer_headers, json={"system_role": "pi"})
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "CANNOT_DEMOTE_SELF"


def test_database_rejects_inconsistent_lab_projects(admin_test_url):
    with psycopg.connect(admin_test_url) as conn:
        for sql in (
            "INSERT INTO project(accession, title, record_origin) VALUES ('LAB-2026-900', 'x', 'lab_project')",
            "INSERT INTO project(accession, title, record_origin, created_by) VALUES ('PRJDB99999', 'x', 'public_ena', 1)",
            "INSERT INTO project(accession, title, record_origin, created_by) VALUES ('LAB-26-1', 'x', 'lab_project', 1)",
        ):
            with pytest.raises(CheckViolation), conn.transaction():
                conn.execute(sql)
