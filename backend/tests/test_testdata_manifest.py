"""Every file in testdata/ gets exactly the answer testdata/manifest.csv promises."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

TESTDATA = Path(__file__).resolve().parents[2] / "testdata"
ROWS = list(csv.DictReader((TESTDATA / "manifest.csv").open(encoding="utf-8")))


def test_manifest_lists_every_file():
    on_disk = {path.relative_to(TESTDATA).as_posix() for path in TESTDATA.rglob("*") if path.is_file() and path.name != "manifest.csv"}
    assert on_disk == {row["file"] for row in ROWS}
    assert {row["expect"] for row in ROWS} == {"accept", "reject"}


@pytest.mark.parametrize("row", ROWS, ids=[row["file"] for row in ROWS])
def test_upload_outcome_matches_manifest(client, technician_headers, resources, row):
    path = TESTDATA / row["file"]
    project_id = resources["project"]["project_id"]
    sample_id = resources["samples"][0]["sample_id"]
    with path.open("rb") as handle:
        response = client.post(
            f"/api/v1/projects/{project_id}/uploads",
            headers=technician_headers,
            data={"sample_id": str(sample_id), "file": (handle, path.name)},
            content_type="multipart/form-data",
        )
    body = response.get_json()
    assert response.status_code == int(row["http_status"]), body
    if row["expect"] == "accept":
        assert body["data"]["record_origin"] == "local_upload"
        assert body["data"]["format_check"]["format"]
    else:
        assert body["error"]["code"] == row["error_code"]
        line = re.match(r"第 (\d+) 行", row["reason"])
        if line:
            assert f"第 {line.group(1)} 行" in body["error"]["message"], body["error"]["message"]
