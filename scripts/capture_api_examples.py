"""Fill docs/openapi.yaml with real request/response examples and a permission note.

Runs one short lab scenario against a running deployment (it WRITES: one lab project,
one upload, a few analysis runs, one account), records what each operation actually
returned, shortens long lists, redacts tokens and passwords, and writes the examples
into the OpenAPI document. Every operation also gets `x-permission`, the role the
backend requires.

    python scripts/capture_api_examples.py --base-url http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import copy
import gzip
import json
import random
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from acceptance_test import Client, fastq, lab_password  # noqa: E402

SPEC = ROOT / "docs" / "openapi.yaml"

PERMISSION = {
    "POST /auth/login": "公开",
    "GET /health": "公开",
    "GET /auth/me": "任何已登录用户",
    "GET /projects": "任何已登录用户（只返回自己所在的项目）",
    "POST /projects": "课题组长（pi）或系统管理员",
    "GET /samples": "任何已登录用户（只返回自己担任负责人的项目中的样本；管理员为全部）",
    "GET /projects/{projectId}": "项目成员（查看者及以上）",
    "GET /projects/{projectId}/samples": "项目成员（查看者及以上）",
    "POST /projects/{projectId}/samples": "项目负责人或系统管理员；样本须来自调用者负责的项目",
    "GET /projects/{projectId}/libraries": "项目成员（查看者及以上）",
    "GET /projects/{projectId}/sequencing-runs": "项目成员（查看者及以上）",
    "GET /projects/{projectId}/files": "项目成员（查看者及以上）",
    "GET /projects/{projectId}/staging-files": "项目维护者及以上",
    "GET /projects/{projectId}/stats": "项目成员（查看者及以上）",
    "GET /samples/{sampleId}": "包含该样本的任一项目的成员",
    "GET /samples/{sampleId}/files": "包含该样本的任一项目的成员",
    "GET /samples/{sampleId}/qc": "包含该样本的任一项目的成员",
    "POST /samples/{sampleId}/qc": "所选项目的维护者及以上",
    "GET /workflows": "任何已登录用户",
    "GET /analysis-runs": "任何已登录用户（只返回自己所在项目的运行）",
    "POST /analysis-runs": "项目维护者及以上",
    "GET /analysis-runs/{runId}": "运行所属项目的成员",
    "POST /analysis-runs/{runId}/start": "项目维护者及以上",
    "POST /analysis-runs/{runId}/execute": "项目维护者及以上",
    "GET /analysis-runs/{runId}/qc": "运行所属项目的成员",
    "POST /analysis-runs/{runId}/fail": "项目维护者及以上",
    "POST /analysis-runs/{runId}/completion": "项目维护者及以上",
    "POST /analysis-runs/{runId}/retry": "项目维护者及以上",
    "POST /analysis-runs/{runId}/review": "项目负责人",
    "GET /analysis-runs/{runId}/events": "运行所属项目的成员",
    "GET /analysis-runs/{runId}/provenance": "运行所属项目的成员",
    "GET /import-batches": "任何已登录用户",
    "GET /files/{fileId}/download": "文件所属样本的任一项目的成员；只提供本地文件",
    "GET /files/{fileId}/preview": "文件所属样本的任一项目的成员；只提供本地文件",
    "POST /projects/{projectId}/uploads": "项目维护者及以上",
    "GET /members": "任何已登录用户",
    "GET /projects/{projectId}/members": "项目成员（查看者及以上）",
    "PUT /projects/{projectId}/members/{userId}": "项目负责人或系统管理员",
    "DELETE /projects/{projectId}/members/{userId}": "项目负责人或系统管理员",
    "GET /users": "任一项目的负责人或系统管理员",
    "GET /admin/users": "系统管理员",
    "POST /admin/users": "系统管理员",
    "PATCH /admin/users/{userId}": "系统管理员",
    "POST /admin/users/{userId}/password": "系统管理员",
    "GET /admin/projects": "系统管理员",
}


def shorten(value, depth=0):
    """Keep examples readable: two list items, short strings, no secrets."""
    if isinstance(value, list):
        return [shorten(item, depth + 1) for item in value[:2]]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("token", "password", "password_hash"):
                out[key] = "<redacted>"
            elif key in ("content", "text") and isinstance(item, str) and len(item) > 240:
                out[key] = item[:240] + "…"
            else:
                out[key] = shorten(item, depth + 1)
        return out
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


class Recorder:
    def __init__(self, api: Client):
        self.api = api
        self.examples: dict[str, dict] = {}

    def __call__(self, method, template, path, user=None, body=None, files=None, keep=True):
        status, response = self.api.call(method, path, user, body, files)
        key = f"{method} {template}"
        if keep and key not in self.examples:
            request = None
            if files:
                request = {"multipart/form-data": {**(body or {}), "file": files["file"][0]}}
            elif body is not None:
                request = shorten(body)
            self.examples[key] = {"status": status, "request": request, "response": shorten(response)}
        return status, response


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    api = Client(args.base_url)
    password = lab_password()
    for user in ("chenxiao", "zhouting", "wangjh", "liuyang"):
        api.login(user, password)
    rec = Recorder(api)
    rec("POST", "/auth/login", "/auth/login", body={"username": "zhouting", "password": "<SEED_LAB_PASSWORD>"}, keep=False)
    rec.examples["POST /auth/login"] = {
        "status": 200,
        "request": {"username": "zhouting", "password": "<SEED_LAB_PASSWORD>"},
        "response": shorten(api.call("POST", "/auth/login", body={"username": "zhouting", "password": password})[1]),
    }
    rec("GET", "/health", "/health")
    rec("GET", "/auth/me", "/auth/me", "zhouting")
    _, projects = rec("GET", "/projects", "/projects", "zhouting")
    project = next(item for item in projects["data"] if item["accession"] == "PRJDB3559")
    pid = project["project_id"]
    rec("GET", "/projects/{projectId}", f"/projects/{pid}", "zhouting")
    _, samples = rec("GET", "/projects/{projectId}/samples", f"/projects/{pid}/samples?page_size=5&qc_status=passed", "zhouting")
    sample_id = samples["data"][0]["sample_id"]
    rec("GET", "/projects/{projectId}/libraries", f"/projects/{pid}/libraries?page_size=2", "zhouting")
    rec("GET", "/projects/{projectId}/sequencing-runs", f"/projects/{pid}/sequencing-runs?page_size=2", "zhouting")
    rec("GET", "/projects/{projectId}/files", f"/projects/{pid}/files?page_size=2", "zhouting")
    rec("GET", "/projects/{projectId}/staging-files", f"/projects/{pid}/staging-files", "zhouting")
    rec("GET", "/projects/{projectId}/stats", f"/projects/{pid}/stats", "zhouting")
    rec("GET", "/samples/{sampleId}", f"/samples/{sample_id}", "zhouting")
    _, files = rec("GET", "/samples/{sampleId}/files", f"/samples/{sample_id}/files", "zhouting")
    fastq_id = next(item["file_id"] for item in files["data"] if item["file_format"] == "FASTQ")
    rec("GET", "/samples/{sampleId}/qc", f"/samples/{sample_id}/qc", "zhouting")
    rec("POST", "/samples/{sampleId}/qc", f"/samples/{sample_id}/qc", "zhouting",
        {"project_id": pid, "metric_name": "concentration", "metric_value": 42.5, "unit": "ng/uL", "qc_status": "passed"})
    _, workflows = rec("GET", "/workflows", "/workflows", "zhouting")
    wf = {f"{w['workflow_name']} {w['version']}": w["workflow_version_id"] for w in workflows["data"]}
    rec("GET", "/analysis-runs", "/analysis-runs", "zhouting", keep=False)
    rec("GET", "/analysis-runs", f"/analysis-runs?project_id={pid}&status=failed&page_size=2", "zhouting")
    stamp = time.strftime("%m%d%H%M%S")

    # Simulated run: register, start, fail, retry, then complete the retry.
    _, created = rec("POST", "/analysis-runs", "/analysis-runs", "zhouting", {
        "project_id": pid, "sample_id": sample_id, "workflow_version_id": wf["variant-call 1.1.0"],
        "run_label": f"variant-call-{stamp}", "parameters": {"reference": "TAIR10", "min_mapping_quality": 20, "threads": 4},
        "input_file_ids": [fastq_id],
    })
    run_id = created["data"]["analysis_run_id"]
    rec("GET", "/analysis-runs/{runId}", f"/analysis-runs/{run_id}", "zhouting")
    rec("POST", "/analysis-runs/{runId}/start", f"/analysis-runs/{run_id}/start", "zhouting")
    rec("POST", "/analysis-runs/{runId}/fail", f"/analysis-runs/{run_id}/fail", "zhouting", {"reason": "比对内存不足，节点被系统终止"})
    _, retry = rec("POST", "/analysis-runs/{runId}/retry", f"/analysis-runs/{run_id}/retry", "zhouting", {})
    retry_id = retry["data"]["analysis_run_id"]
    api.call("POST", f"/analysis-runs/{retry_id}/start", "zhouting")
    staged = Path("/srv/seqtrack/data/staging/PRJDB3559") if Path("/srv/seqtrack/data").is_dir() else ROOT / "data" / "staging" / "PRJDB3559"
    name = f"variants_{stamp}.vcf"
    (staged / name).write_text(
        "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nChr1\t1042\t.\tA\tG\t88\tPASS\t.\n"
    )
    try:
        import shutil
        shutil.chown(staged / name, "seqtrack", "seqtrack")
    except (LookupError, PermissionError):
        pass
    rec("POST", "/analysis-runs/{runId}/completion", f"/analysis-runs/{retry_id}/completion", "zhouting",
        {"outputs": [{"file_name": name, "output_role": "variants"}]})
    rec("GET", "/analysis-runs/{runId}/events", f"/analysis-runs/{retry_id}/events", "zhouting")
    rec("GET", "/analysis-runs/{runId}/provenance", f"/analysis-runs/{retry_id}/provenance", "zhouting")
    rec("POST", "/analysis-runs/{runId}/review", f"/analysis-runs/{retry_id}/review", "wangjh",
        {"decision": "approved", "note": "输出与参考版本一致"})

    # Upload a real-format FASTQ and run the built-in QC on it.
    random.seed(stamp)
    content = fastq(200, 36, f"demo{stamp}")
    status, uploaded = rec("POST", "/projects/{projectId}/uploads", f"/projects/{pid}/uploads", "zhouting",
                           {"sample_id": sample_id}, {"file": (f"lib{stamp}_R1.fastq.gz", content)})
    assert status == 201, uploaded
    upload_id = uploaded["data"]["file_id"]
    rec("GET", "/files/{fileId}/preview", f"/files/{upload_id}/preview", "zhouting")
    _, qc_run = api.call("POST", "/analysis-runs", "zhouting", {
        "project_id": pid, "sample_id": sample_id, "workflow_version_id": wf["fastq-qc 1.0.0"],
        "run_label": f"fastq-qc-{stamp}", "parameters": {"min_reads": 100, "min_q30_rate": 80}, "input_file_ids": [upload_id],
    })
    qc_run_id = qc_run["data"]["analysis_run_id"]
    rec("POST", "/analysis-runs/{runId}/execute", f"/analysis-runs/{qc_run_id}/execute", "zhouting")
    rec("GET", "/analysis-runs/{runId}/qc", f"/analysis-runs/{qc_run_id}/qc", "zhouting")
    rec("GET", "/import-batches", "/import-batches", "zhouting")
    rec("GET", "/members", "/members", "zhouting")
    rec("GET", "/projects/{projectId}/members", f"/projects/{pid}/members", "zhouting")

    # PI opens a project, brings in samples and adds a member.
    rec("GET", "/samples", "/samples?search=Col-0&page_size=2", "wangjh")
    _, lab = rec("POST", "/projects", "/projects", "wangjh", {
        "title": "拟南芥干旱胁迫转录组", "description": "Col-0 幼苗干旱处理 0/3/6 天叶片", "sample_ids": [sample_id]})
    lab_id = lab["data"]["project_id"]
    other = samples["data"][1]["sample_id"]
    rec("POST", "/projects/{projectId}/samples", f"/projects/{lab_id}/samples", "wangjh", {"sample_ids": [other]})
    _, users = rec("GET", "/users", "/users", "wangjh")
    limin = next(item["user_id"] for item in users["data"] if item["username"] == "limin")
    rec("PUT", "/projects/{projectId}/members/{userId}", f"/projects/{lab_id}/members/{limin}", "wangjh", {"role": "viewer"})
    rec("DELETE", "/projects/{projectId}/members/{userId}", f"/projects/{lab_id}/members/{limin}", "wangjh")

    # Administrator manages an account.
    rec("GET", "/admin/users", "/admin/users", "chenxiao")
    account_body = {"username": f"linke{stamp[-4:]}", "display_name": "林可", "password": f"Lk-{random.random():.12f}",
                    "lab_title": "轮转学生", "system_role": "member"}
    status, account = api.call("POST", "/admin/users", "chenxiao", account_body)
    assert status == 201, account
    rec.examples["POST /admin/users"] = {"status": status, "request": {**account_body, "password": "<at least 8 characters>"},
                                         "response": shorten(account)}
    new_id = account["data"]["user_id"]
    rec("PATCH", "/admin/users/{userId}", f"/admin/users/{new_id}", "chenxiao", {"lab_title": "访问学生", "research_focus": "根系转录组"})
    status, reset = api.call("POST", f"/admin/users/{new_id}/password", "chenxiao", {"password": f"Rs-{random.random():.12f}"})
    rec.examples["POST /admin/users/{userId}/password"] = {"status": status, "request": {"password": "<at least 8 characters>"},
                                                           "response": shorten(reset)}
    rec("GET", "/admin/projects", "/admin/projects", "chenxiao")

    write_spec(rec.examples)


def write_spec(examples: dict) -> None:
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    spec["info"]["description"] = spec["info"]["description"].rstrip() + (
        "\n每个操作的 `x-permission` 写明后端要求的角色；示例取自 `scripts/capture_api_examples.py` "
        "在演示部署上的一次真实调用（列表只保留前两项，令牌和口令已隐去）。\n"
    )
    missing = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            key = f"{method.upper()} {path}"
            operation["x-permission"] = PERMISSION[key]
            sample = examples.get(key)
            if not sample:
                missing.append(key)
                continue
            status = str(sample["status"])
            response = operation.setdefault("responses", {}).setdefault(status, {"description": "示例响应"})
            if "$ref" in response:
                # A shared response component: inline a copy so this operation can carry its own example.
                name = response["$ref"].rsplit("/", 1)[-1]
                response = copy.deepcopy(spec["components"]["responses"][name])
                operation["responses"][status] = response
            content = response.setdefault("content", {}).setdefault("application/json", {})
            content["example"] = copy.deepcopy(sample["response"])
            if sample["request"] is not None and "requestBody" in operation:
                body = operation["requestBody"].setdefault("content", {})
                media = "multipart/form-data" if "multipart/form-data" in body else "application/json"
                value = sample["request"].get("multipart/form-data", sample["request"]) if isinstance(sample["request"], dict) else sample["request"]
                body.setdefault(media, {})["example"] = value
    SPEC.write_text(
        yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=110, default_flow_style=False),
        encoding="utf-8",
    )
    print(f"Examples written for {sum(1 for _ in examples)} operations; without a live example: {missing or 'none'}")


if __name__ == "__main__":
    main()
