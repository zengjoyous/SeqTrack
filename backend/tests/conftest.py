from __future__ import annotations

import os
import shutil
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / ".env")

from bootstrap import import_snapshot, migrate, seed_demo
from app import create_app


class RedactedUrl(str):
    def __repr__(self):
        return "<redacted database url>"


def at_database(url: str, database: str) -> str:
    parts = urlsplit(url)
    return RedactedUrl(urlunsplit(parts._replace(path=f"/{database}")))


@pytest.fixture(scope="session")
def test_database(data_root):
    # Seeded uploads and pipeline outputs are written under the test data root.
    os.environ["DATA_ROOT"] = str(data_root)
    admin_url = at_database(os.environ["ADMIN_DATABASE_URL"], "postgres")
    with psycopg.connect(admin_url, autocommit=True, options="-c client_encoding=UTF8") as conn:
        conn.execute("DROP DATABASE IF EXISTS seqtrack_p08_test WITH (FORCE)")
        conn.execute("CREATE DATABASE seqtrack_p08_test")
    url = at_database(os.environ["ADMIN_DATABASE_URL"], "seqtrack_p08_test")
    with psycopg.connect(url, row_factory=dict_row, options="-c client_encoding=UTF8") as conn:
        migrate(conn)
        import_snapshot(conn)
        seed_demo(conn)
    return RedactedUrl(url)


@pytest.fixture(scope="session")
def data_root(tmp_path_factory):
    target = tmp_path_factory.mktemp("seqtrack-data")
    shutil.copytree(ROOT / "data" / "results", target / "results")
    shutil.copytree(ROOT / "data" / "staging", target / "staging")
    return target.resolve()


@pytest.fixture(scope="session")
def app(test_database, data_root):
    return create_app({
        "TESTING": True,
        "DATABASE_URL": at_database(os.environ["DATABASE_URL"], "seqtrack_p08_test"),
        "SECRET_KEY": "test-only-secret-key-with-at-least-32-characters",
        "DATA_ROOT": data_root,
    })


@pytest.fixture(scope="session")
def tokens(app):
    result = {}
    with app.test_client() as client:
        # Role in the tests -> lab member with exactly that access pattern.
        for key, username in (
            ("maintainer", "chenxiao"),   # maintainer of all three projects
            ("viewer", "liuyang"),        # viewer of PRJDB3559 only
            ("outsider", "zhaolei"),      # viewer of PRJDB2980 only
            ("lead_3559", "limin"),       # owner of PRJDB3559, viewer of PRJNA392312
            ("owner", "wangjh"),          # PI: owner of all three projects
            ("technician", "zhouting"),   # maintainer of all three, not an admin
        ):
            response = client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": os.environ["SEED_LAB_PASSWORD"]},
            )
            assert response.status_code == 200
            result[key] = response.get_json()["data"]["token"]
    return result


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture(scope="session")
def resources(app, tokens):
    headers = {"Authorization": f"Bearer {tokens['maintainer']}"}
    with app.test_client() as client:
        projects = client.get("/api/v1/projects", headers=headers).get_json()["data"]
        project = next(item for item in projects if item["accession"] == "PRJDB3559")
        samples = client.get(
            f"/api/v1/projects/{project['project_id']}/samples?page_size=100",
            headers=headers,
        ).get_json()["data"]
        workflows = client.get("/api/v1/workflows", headers=headers).get_json()["data"]
        workflow = next(
            item for item in workflows
            if item["workflow_name"] == "variant-call" and item["version"] == "1.1.0"
        )
        files = client.get(
            f"/api/v1/samples/{samples[0]['sample_id']}/files",
            headers=headers,
        ).get_json()["data"]
        return {
            "project": project,
            "samples": samples,
            "workflow": workflow,
            "input_file_id": files[0]["file_id"],
        }


@pytest.fixture
def run_factory(client, tokens, resources):
    headers = {"Authorization": f"Bearer {tokens['maintainer']}"}

    def factory(status="created"):
        label = f"TEST-{uuid.uuid4().hex[:12]}"
        response = client.post(
            "/api/v1/analysis-runs",
            headers=headers,
            json={
                "project_id": resources["project"]["project_id"],
                "sample_id": resources["samples"][0]["sample_id"],
                "workflow_version_id": resources["workflow"]["workflow_version_id"],
                "run_label": label,
                "parameters": {
                    "reference": "test_reference",
                    "min_mapping_quality": 20,
                    "threads": 1,
                },
                "input_file_ids": [resources["input_file_id"]],
            },
        )
        assert response.status_code == 201, response.get_json()
        run = response.get_json()["data"]
        if status in ("running", "failed", "succeeded"):
            response = client.post(f"/api/v1/analysis-runs/{run['analysis_run_id']}/start", headers=headers)
            assert response.status_code == 200, response.get_json()
        if status == "failed":
            response = client.post(
                f"/api/v1/analysis-runs/{run['analysis_run_id']}/fail",
                headers=headers,
                json={"reason": "测试夹具：模拟失败"},
            )
            assert response.status_code == 200, response.get_json()
        return client.get(
            f"/api/v1/analysis-runs/{run['analysis_run_id']}", headers=headers
        ).get_json()["data"]

    return factory


@pytest.fixture
def maintainer_headers(tokens):
    return {"Authorization": f"Bearer {tokens['maintainer']}"}


@pytest.fixture
def owner_headers(tokens):
    return {"Authorization": f"Bearer {tokens['owner']}"}


@pytest.fixture
def lead_headers(tokens):
    return {"Authorization": f"Bearer {tokens['lead_3559']}"}


@pytest.fixture
def technician_headers(tokens):
    return {"Authorization": f"Bearer {tokens['technician']}"}


@pytest.fixture
def viewer_headers(tokens):
    return {"Authorization": f"Bearer {tokens['viewer']}"}


@pytest.fixture
def outsider_headers(tokens):
    return {"Authorization": f"Bearer {tokens['outsider']}"}


@pytest.fixture(scope="session")
def admin_test_url(test_database):
    return test_database


@pytest.fixture(scope="session")
def app_test_url(test_database):
    """The restricted runtime account, as the API itself connects."""
    return at_database(os.environ["DATABASE_URL"], "seqtrack_p08_test")
