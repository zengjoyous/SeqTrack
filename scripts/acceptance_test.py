"""SeqTrack acceptance test: run every role through the real HTTP API and print PASS/FAIL.

Usage (against a running deployment, e.g. after `docker compose up`):

    python scripts/acceptance_test.py                       # http://127.0.0.1:8080
    python scripts/acceptance_test.py --base-url http://127.0.0.1:5173
    python scripts/acceptance_test.py --evidence docs/evidence/acceptance_results.json

Only the Python standard library is used. The lab password is read from the
SEED_LAB_PASSWORD environment variable or from the project's .env file; it is never printed.

The role checks assume the seeded lab (scripts/bootstrap.py). The script writes to the
database: uploads (with unique content each time), a few pipeline runs, reviews and one
test account that it deactivates at the end. It can be run repeatedly.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import os
import random
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTDATA = ROOT / "testdata"

LAB = {
    # username: (system role, {project: role})
    "wangjh": ("pi", {"PRJDB3559": "owner", "PRJNA392312": "owner", "PRJDB2980": "owner"}),
    "limin": ("member", {"PRJDB3559": "owner", "PRJNA392312": "viewer"}),
    "zhangyu": ("member", {"PRJNA392312": "owner", "PRJDB3559": "viewer"}),
    "chenxiao": ("admin", {"PRJDB3559": "maintainer", "PRJNA392312": "maintainer", "PRJDB2980": "maintainer"}),
    "zhouting": ("member", {"PRJDB3559": "maintainer", "PRJNA392312": "maintainer", "PRJDB2980": "maintainer"}),
    "liuyang": ("member", {"PRJDB3559": "viewer"}),
    "zhaolei": ("member", {"PRJDB2980": "viewer"}),
}


def lab_password() -> str:
    if os.environ.get("SEED_LAB_PASSWORD"):
        return os.environ["SEED_LAB_PASSWORD"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("SEED_LAB_PASSWORD="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("SEED_LAB_PASSWORD is not set and .env has no SEED_LAB_PASSWORD line.")


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/") + "/api/v1"
        self.tokens: dict[str, str] = {}

    def call(self, method: str, path: str, user: str | None = None, body=None, files=None):
        headers = {"Accept": "application/json"}
        if user:
            headers["Authorization"] = f"Bearer {self.tokens[user]}"
        data = None
        if files is not None:
            boundary = uuid.uuid4().hex
            parts = []
            for name, value in (body or {}).items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            for name, (file_name, content) in files.items():
                parts.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{file_name}"\r\n'
                    "Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n"
                )
            parts.append(f"--{boundary}--\r\n".encode())
            data = b"".join(parts)
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, {"error": {"code": "NON_JSON", "message": raw[:120].decode(errors="replace")}}
        except (urllib.error.URLError, ConnectionError) as error:
            # A server may refuse an oversized body and close the connection before reading it all.
            return 0, {"error": {"code": "CONNECTION_CLOSED", "message": str(error)}}

    def login(self, user: str, password: str) -> int:
        status, body = self.call("POST", "/auth/login", body={"username": user, "password": password})
        if status == 200:
            self.tokens[user] = body["data"]["token"]
        return status


def code_of(body) -> str:
    return (body or {}).get("error", {}).get("code", "") if isinstance(body, dict) else ""


def fastq(reads: int, phred: int, tag: str) -> bytes:
    rng = random.Random(tag)
    lines = []
    for i in range(reads):
        bases = "".join(rng.choice("ACGT") for _ in range(100))
        quals = "".join(chr(33 + max(2, min(41, phred + rng.randint(-2, 2)))) for _ in range(100))
        lines.append(f"@{tag}.{i + 1}\n{bases}\n+\n{quals}\n")
    return gzip.compress("".join(lines).encode())


def main() -> None:
    parser = argparse.ArgumentParser(description="SeqTrack acceptance test")
    parser.add_argument("--base-url", default=os.environ.get("SEQTRACK_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--project", default="PRJDB3559")
    parser.add_argument("--skip-large", action="store_true", help="skip the >20 MiB upload check")
    parser.add_argument("--evidence", help="also write the results to this JSON file")
    args = parser.parse_args()
    password = lab_password()
    api = Client(args.base_url)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    results: list[dict] = []
    section = [""]

    def check(name: str, ok: bool, detail: str = "") -> bool:
        results.append({"section": section[0], "check": name, "passed": bool(ok), "detail": detail})
        mark = "PASS" if ok else "FAIL"
        print(f"  {mark}  {name}" + (f"  [{detail}]" if detail else ""))
        return ok

    def heading(title: str) -> None:
        section[0] = title
        print(f"\n== {title}")

    status, _ = api.call("GET", "/health")
    if status != 200:
        sys.exit(f"{args.base_url} is not reachable (GET /api/v1/health -> {status}). Start the deployment first.")

    # ------------------------------------------------------------------
    heading("1. 账号与角色")
    for user, (system_role, roles) in LAB.items():
        if not check(f"{user} 能登录", api.login(user, password) == 200):
            continue
        _, me = api.call("GET", "/auth/me", user)
        # Lab projects (LAB-…) opened by earlier runs are not part of the seeded plan.
        actual = {item["accession"]: item["role"] for item in me["data"]["memberships"] if item["accession"].startswith("PRJ")}
        check(f"{user} 的系统角色与项目角色符合规划", me["data"]["system_role"] == system_role and actual == roles,
              f"{me['data']['system_role']} {actual}")
    check("错误密码被拒绝（401）", Client(args.base_url).login("liuyang", password + "x") == 401)
    if len(api.tokens) < len(LAB):
        sys.exit("Some lab accounts could not sign in; check SEED_LAB_PASSWORD.")

    _, projects = api.call("GET", "/projects", "chenxiao")
    pid = {item["accession"]: item["project_id"] for item in projects["data"]}
    project_id = pid[args.project]
    _, samples = api.call("GET", f"/projects/{project_id}/samples?page_size=2", "chenxiao")
    sample_id = samples["data"][0]["sample_id"]
    _, workflows = api.call("GET", "/workflows", "chenxiao")
    workflow = {item["workflow_name"]: item["workflow_version_id"] for item in workflows["data"] if item["record_origin"] == "builtin_pipeline"}

    # ------------------------------------------------------------------
    heading("2. 按角色的访问权限")
    for user, (_, roles) in LAB.items():
        for accession, project in pid.items():
            status, _ = api.call("GET", f"/projects/{project}", user)
            expected = 200 if accession in roles else 403
            check(f"{user} 打开 {accession} → {expected}", status == expected, str(status))
    status, body = api.call("GET", "/admin/users", "zhouting")
    check("非管理员不能打开用户管理（403 ADMIN_REQUIRED）", status == 403 and code_of(body) == "ADMIN_REQUIRED")
    status, body = api.call("GET", "/users", "zhouting")
    check("非负责人不能查看账号目录（403 OWNER_REQUIRED）", status == 403 and code_of(body) == "OWNER_REQUIRED")
    status, body = api.call("POST", f"/projects/{project_id}/uploads", "liuyang", {"sample_id": sample_id},
                            {"file": ("viewer.fastq.gz", fastq(5, 37, f"viewer-{stamp}"))})
    check("查看者不能上传（403 MAINTAINER_REQUIRED）", status == 403 and code_of(body) == "MAINTAINER_REQUIRED")

    # ------------------------------------------------------------------
    heading("3. 文件上传与格式校验（testdata/manifest.csv）")
    for row in csv.DictReader((TESTDATA / "manifest.csv").open(encoding="utf-8")):
        path = TESTDATA / row["file"]
        status, body = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id},
                                {"file": (path.name, path.read_bytes())})
        if row["expect"] == "accept":
            again = status == 409 and code_of(body) == "DUPLICATE_UPLOAD"
            check(f"接受 {row['file']}", status == 201 or again, "此前已上传过同样内容" if again else str(status))
        else:
            check(f"拒绝 {row['file']}（{row['reason']}）", status == int(row["http_status"]) and code_of(body) == row["error_code"],
                  f"{status} {code_of(body)}")
    unique = fastq(20, 37, f"dup-{stamp}")
    first, _ = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id}, {"file": (f"dup_{stamp}.fastq.gz", unique)})
    second, body = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id}, {"file": (f"dup_again_{stamp}.fastq.gz", unique)})
    check("同一内容第二次上传被拒绝（409 DUPLICATE_UPLOAD，按 SHA-256 判重）", first == 201 and second == 409 and code_of(body) == "DUPLICATE_UPLOAD")
    status, body = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id}, {"file": ("bad name.fastq", unique)})
    check("文件名含空格被拒绝（400 INVALID_FILE_NAME）", status == 400 and code_of(body) == "INVALID_FILE_NAME")
    if not args.skip_large:
        big = b"@" + b"A" * (20 * 1024 * 1024 + 512 * 1024)
        status, body = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id}, {"file": (f"big_{stamp}.fastq", big)})
        check("超过 20 MiB 的文件被拒绝（413，或服务器在接收中途断开）", status == 413 or code_of(body) == "CONNECTION_CLOSED", f"{status} {code_of(body)}")

    # ------------------------------------------------------------------
    heading("4. 内置流程真实执行")

    def upload(name: str, content: bytes) -> int:
        status, body = api.call("POST", f"/projects/{project_id}/uploads", "zhouting", {"sample_id": sample_id}, {"file": (name, content)})
        assert status == 201, (status, body)
        return body["data"]["file_id"]

    def register(name: str, file_id: int, parameters: dict, user: str = "zhouting"):
        return api.call("POST", "/analysis-runs", user, {
            "project_id": project_id, "sample_id": sample_id, "workflow_version_id": workflow[name],
            "run_label": f"ACC-{stamp}-{name}-{uuid.uuid4().hex[:4]}", "parameters": parameters, "input_file_ids": [file_id],
        })

    def run_pipeline(name: str, file_id: int, parameters: dict) -> tuple[int, dict, dict]:
        status, body = register(name, file_id, parameters)
        assert status == 201, (status, body)
        run_id = body["data"]["analysis_run_id"]
        status, executed = api.call("POST", f"/analysis-runs/{run_id}/execute", "zhouting")
        _, qc = api.call("GET", f"/analysis-runs/{run_id}/qc", "zhouting")
        metrics = {item["metric_name"]: item for item in qc["data"]}
        return run_id, executed.get("data", {}), metrics

    good_id = upload(f"acc_{stamp}_good.fastq.gz", fastq(200, 37, f"good-{stamp}"))
    good_run, run, metrics = run_pipeline("fastq-qc", good_id, {"min_q30_rate": 80})
    check("fastq-qc 处理高质量读段：成功，Q30 判定通过", run.get("status") == "succeeded" and metrics["q30_rate"]["qc_status"] == "passed",
          f"Q30 {metrics.get('q30_rate', {}).get('metric_value')}%")
    _, provenance = api.call("GET", f"/analysis-runs/{good_run}/provenance", "zhouting")
    check("输出文件已登记并带 SHA-256", len(provenance["data"]["outputs"]) == 2 and all(item["checksum_algorithm"] == "SHA256" for item in provenance["data"]["outputs"]))
    lowq_id = upload(f"acc_{stamp}_lowq.fastq.gz", fastq(200, 14, f"lowq-{stamp}"))
    lowq_run, run, metrics = run_pipeline("fastq-qc", lowq_id, {"min_q30_rate": 80})
    check("fastq-qc 处理低质量读段：流程成功，但 Q30 判定未通过", run.get("status") == "succeeded" and metrics["q30_rate"]["qc_status"] == "failed",
          f"Q30 {metrics.get('q30_rate', {}).get('metric_value')}%")
    vcf = (TESTDATA / "valid" / "variants.vcf").read_text().replace("##fileformat=VCFv4.2\n", f"##fileformat=VCFv4.2\n##acceptance={stamp}\n")
    vcf_id = upload(f"acc_{stamp}.vcf", vcf.encode())
    _, run, metrics = run_pipeline("vcf-stats", vcf_id, {"min_qual": 30})
    check("vcf-stats：8 条变异，QUAL 达标比例 75%", run.get("status") == "succeeded" and metrics["variant_records"]["metric_value"] == 8
          and round(float(metrics["qual_pass_rate"]["metric_value"])) == 75, str({k: v["metric_value"] for k, v in metrics.items()}))
    counts = (TESTDATA / "valid" / "counts.tsv").read_text() + f"ACC_{stamp}\t1\t2\t3\t4\n"
    counts_id = upload(f"acc_{stamp}_counts.tsv", counts.encode())
    _, run, metrics = run_pipeline("count-summary", counts_id, {"min_count": 10})
    check("count-summary：成功并给出最小文库大小", run.get("status") == "succeeded" and float(metrics["min_library_size"]["metric_value"]) > 0)
    status, body = api.call("POST", f"/analysis-runs/{good_run}/execute", "zhouting")
    check("已执行的运行不能再执行（409）", status == 409, code_of(body))
    status, body = register("fastq-qc", vcf_id, {})
    check("fastq-qc 不接受 VCF 输入（400）", status == 400, code_of(body))
    pending_status, pending = register("fastq-qc", good_id, {})
    status, body = api.call("POST", f"/analysis-runs/{pending['data']['analysis_run_id']}/execute", "liuyang")
    check("查看者不能执行流程（403）", pending_status == 201 and status == 403, code_of(body))
    _, demo = api.call("GET", f"/analysis-runs?project_id={project_id}&search=DEMO-{args.project}-created", "zhouting")
    if demo["data"]:
        status, body = api.call("POST", f"/analysis-runs/{demo['data'][0]['analysis_run_id']}/execute", "zhouting")
        check("教学模拟运行不能执行（409 NOT_EXECUTABLE）", status == 409 and code_of(body) == "NOT_EXECUTABLE")

    # ------------------------------------------------------------------
    heading("5. 审核只能由项目负责人完成")
    status, body = api.call("POST", f"/analysis-runs/{good_run}/review", "zhouting", {"decision": "approved"})
    check("维护者审核被拒绝（403 OWNER_REQUIRED）", status == 403 and code_of(body) == "OWNER_REQUIRED")
    _, queue = api.call("GET", "/analysis-runs?review_queue=1&page_size=100", "limin")
    check("结果出现在负责人李敏的“待我审核”中", any(item["analysis_run_id"] == good_run for item in queue["data"]))
    status, body = api.call("POST", f"/analysis-runs/{good_run}/review", "limin", {"decision": "approved", "note": "验收：Q30 达标"})
    check("负责人审核通过", status == 200 and body["data"]["review_status"] == "approved")
    status, body = api.call("POST", f"/analysis-runs/{good_run}/review", "limin", {"decision": "rejected", "note": "覆盖"})
    check("审核结论不能覆盖（409）", status == 409, code_of(body))
    status, body = api.call("POST", f"/analysis-runs/{lowq_run}/review", "wangjh", {"decision": "rejected", "note": "验收：Q30 不达标"})
    check("PI 拒绝低质量结果并写明原因", status == 200 and body["data"]["review_status"] == "rejected")

    # ------------------------------------------------------------------
    heading("6. 账号与项目成员管理")
    username = f"heqing{stamp[-6:]}"
    new_password = uuid.uuid4().hex[:12]
    status, body = api.call("POST", "/admin/users", "wangjh", {"username": username, "display_name": "何晴", "password": new_password})
    check("PI 不是管理员，不能建账号（403）", status == 403 and code_of(body) == "ADMIN_REQUIRED")
    status, body = api.call("POST", "/admin/users", "chenxiao", {"username": username, "display_name": "何晴", "password": new_password, "lab_title": "访问学者"})
    check("管理员陈晓为访问学者何晴创建账号", status == 201)
    new_id = body["data"]["user_id"]
    check("新账号能登录", api.login(username, new_password) == 200)
    status, _ = api.call("GET", f"/projects/{project_id}", username)
    check("新账号尚未加入任何项目（403）", status == 403)
    status, _ = api.call("PUT", f"/projects/{project_id}/members/{new_id}", "limin", {"role": "viewer"})
    check(f"负责人李敏把新账号加入 {args.project}（查看者）", status == 201)
    status, _ = api.call("GET", f"/projects/{project_id}", username)
    check("加入后能打开项目", status == 200)
    status, _ = api.call("POST", f"/projects/{project_id}/uploads", username, {"sample_id": sample_id}, {"file": (f"acc_{stamp}_new.fastq.gz", fastq(5, 37, f"new-{stamp}"))})
    check("查看者仍不能上传（403）", status == 403)
    status, _ = api.call("PUT", f"/projects/{project_id}/members/{new_id}", "limin", {"role": "maintainer"})
    check("负责人把新账号升为维护者", status == 200)
    status, _ = api.call("POST", f"/projects/{project_id}/uploads", username, {"sample_id": sample_id}, {"file": (f"acc_{stamp}_new.fastq.gz", fastq(5, 37, f"new-{stamp}"))})
    check("升为维护者后可以上传", status == 201)
    status, body = api.call("PUT", f"/projects/{pid['PRJNA392312']}/members/{new_id}", "limin", {"role": "viewer"})
    check("李敏在 PRJNA392312 只是查看者，不能管理那里的成员（403）", status == 403 and code_of(body) == "OWNER_REQUIRED")
    _, members = api.call("GET", f"/projects/{pid['PRJDB2980']}/members", "chenxiao")
    owners = [item for item in members["data"] if item["role"] == "owner"]
    if len(owners) == 1:
        status, body = api.call("DELETE", f"/projects/{pid['PRJDB2980']}/members/{owners[0]['user_id']}", "chenxiao")
        check("项目唯一的负责人不能被移除（409 LAST_OWNER）", status == 409 and code_of(body) == "LAST_OWNER")
    status, body = api.call("PATCH", f"/admin/users/{new_id}", "chenxiao", {"is_active": False})
    check("管理员停用新账号", status == 200 and body["data"]["is_active"] is False)
    check("停用后不能登录（401）", Client(args.base_url).login(username, new_password) == 401)
    _, me = api.call("GET", "/auth/me", "chenxiao")
    status, body = api.call("PATCH", f"/admin/users/{me['data']['user_id']}", "chenxiao", {"is_active": False})
    check("管理员不能停用自己（409）", status == 409 and code_of(body) == "CANNOT_DEMOTE_SELF")

    # ------------------------------------------------------------------
    heading("6b. 课题组长新建项目")
    _, rows = api.call("GET", f"/projects/{project_id}/samples?page_size=5", "wangjh")
    own_samples = [row["sample_id"] for row in rows["data"][:3]]
    status, body = api.call("POST", "/projects", "wangjh", {
        "title": "拟南芥盐胁迫时间序列", "description": "NaCl 处理 0/6/24 小时根部转录组", "sample_ids": own_samples,
    })
    created_ok = status == 201 and re.fullmatch(r"LAB-\d{4}-\d{3}", body["data"]["accession"] or "") is not None
    check("PI 王建华新建项目，获得 LAB 编号", created_ok, body["data"]["accession"] if status == 201 else str(status))
    if created_ok:
        lab_id = body["data"]["project_id"]
        _, me = api.call("GET", "/auth/me", "wangjh")
        check("新建者自动成为项目负责人", {"project_id": lab_id, "accession": body["data"]["accession"], "role": "owner"} in me["data"]["memberships"])
        _, listed = api.call("GET", f"/projects/{lab_id}/samples", "wangjh")
        check("选中的 3 个样本已加入新项目", listed["meta"]["total"] == len(own_samples))
        status, _ = api.call("GET", f"/projects/{lab_id}", "limin")
        check("其他人在被加入前看不到新项目（403）", status == 403)
        _, users = api.call("GET", "/admin/users", "chenxiao")
        limin_id = next(user["user_id"] for user in users["data"] if user["username"] == "limin")
        status, _ = api.call("PUT", f"/projects/{lab_id}/members/{limin_id}", "wangjh", {"role": "owner"})
        check("王建华把李敏设为新项目的共同负责人", status == 201)
        _, foreign = api.call("GET", f"/projects/{pid['PRJDB2980']}/samples?page_size=1", "wangjh")
        status, body = api.call("POST", f"/projects/{lab_id}/samples", "limin", {"sample_ids": [foreign["data"][0]["sample_id"]]})
        check("李敏不负责 PRJDB2980，不能把那里的样本加进来（403）", status == 403 and code_of(body) == "SAMPLE_NOT_SHAREABLE")
    for user in ("zhouting", "limin", "liuyang"):
        status, body = api.call("POST", "/projects", user, {"title": "未授权的项目"})
        check(f"{user} 不是课题组长或管理员，不能新建项目（403）", status == 403 and code_of(body) == "PI_REQUIRED")

    # ------------------------------------------------------------------
    heading("7. 跨项目隔离")
    status, body = api.call("GET", f"/analysis-runs/{good_run}", "zhaolei")
    check("合作者赵磊看不到 PRJDB3559 的运行（403）", status == 403)
    status, _ = api.call("GET", f"/files/{good_id}/preview", "zhaolei")
    check("也不能预览该项目的文件（403）", status == 403)
    status, _ = api.call("GET", f"/files/{good_id}/preview", "liuyang")
    check("同项目的查看者可以预览（200）", status == 200)

    passed = sum(1 for item in results if item["passed"])
    failed = len(results) - passed
    print(f"\n{passed} passed, {failed} failed  ({args.base_url}, {datetime.now(timezone.utc).isoformat(timespec='seconds')})")
    if args.evidence:
        Path(args.evidence).write_text(json.dumps({
            "generated_at": datetime.now(timezone.utc).isoformat(), "base_url": args.base_url,
            "passed": passed, "failed": failed, "results": results,
            "note": "Passwords are read from the environment or generated and are not recorded.",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
