"""Browser end-to-end check of SeqTrack with the lab's different roles.

Drives a real Chromium against a running deployment (Compose on :8080 by
default, or any URL given with --base-url) and records what happened:

  1. chenxiao (maintainer of every project, system admin; Chinese UI) registers a
     simulated run, starts it and completes it with a staged output; as a maintainer
     he cannot review it;
  2. chenxiao uploads a broken FASTQ (refused, nothing stored) and a valid one, then
     registers and executes the built-in fastq-qc pipeline on it;
  3. chenxiao, as admin, creates a new account and makes it a viewer of the project;
  4. wangjh (PI, owner; English UI) finds the run in "My reviews" and approves it,
     promotes the new account to maintainer on the Members page, then opens a new
     lab project with samples picked from a project he owns;
  5. the new account signs in and can now register runs; liuyang (viewer) sees no
     write controls and is refused another project's run;
  6. key pages (the new-project form included) have no horizontal overflow at a
     390 px phone width.

This WRITES to the target database (one simulated run, one upload, one pipeline
run, one account, one lab project). Credentials come from SEED_LAB_PASSWORD in the environment or
.env and are never printed or written to the evidence file.

Requirements (not needed by the app itself):
    pip install playwright && python -m playwright install chromium
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import re
import secrets
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "assets" / "ui"
EVIDENCE = ROOT / "docs" / "evidence" / "browser_flow_results.json"
load_dotenv(ROOT / ".env")


def login(page: Page, base: str, username: str, password: str, lang: str = "zh") -> None:
    page.goto(f"{base}/login")
    page.evaluate("lang => localStorage.setItem('seqtrack_lang', lang)", lang)
    page.reload()
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", password)
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r".*/projects/\d+.*"))


def api_get(page: Page, path: str):
    return page.evaluate(
        """async (path) => {
            const r = await fetch('/api/v1' + path, {headers: {Authorization: 'Bearer ' + localStorage.getItem('seqtrack_token')}});
            return {status: r.status, body: await r.json()};
        }""",
        path,
    )


def overflow(page: Page) -> int:
    return page.evaluate("document.documentElement.scrollWidth")


NEWCOMERS = [("sunyue", "孙悦"), ("heqing", "何晴"), ("maxiao", "马骁"), ("gaoning", "高宁"), ("xunuo", "许诺"), ("lufan", "陆帆")]


def fastq_gz(reads: int, seed: str) -> bytes:
    rng = random.Random(seed)
    text = "".join(
        f"@lib{seed[-6:]}.{i + 1}\n{''.join(rng.choice('ACGT') for _ in range(80))}\n+\n{'I' * 70}{'5' * 10}\n" for i in range(reads)
    )
    return gzip.compress(text.encode())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=os.environ.get("SEQTRACK_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--project", default="PRJDB3559")
    parser.add_argument("--other-project", default="PRJDB2980", help="a project the viewer is not a member of")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    password = os.environ["SEED_LAB_PASSWORD"]
    SHOTS.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}"
    label = f"variant-call-{stamp[-6:]}"
    # A new lab member joins: an ordinary-looking person, not a test fixture.
    pinyin, display_name = NEWCOMERS[int(stamp[-2:]) % len(NEWCOMERS)]
    new_user, new_password = f"{pinyin}{stamp[-4:]}", secrets.token_hex(8)
    steps: list[dict] = []
    errors: list[str] = []

    def step(name: str, ok: bool, detail: str = "") -> None:
        steps.append({"step": name, "passed": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" - {detail}" if detail else ""))
        if not ok:
            raise SystemExit(f"Browser flow failed at: {name}")

    def watch(page: Page) -> Page:
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        return page

    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ---- 1. maintainer + admin, Chinese UI ----
        desktop = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = watch(desktop.new_page())
        page.goto(f"{base}/login")
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "login.png"))
        login(page, base, "chenxiao", password, "zh")
        projects = api_get(page, "/projects")["body"]["data"]
        project = next(item for item in projects if item["accession"] == args.project)
        other = next(item for item in projects if item["accession"] == args.other_project)
        pid = project["project_id"]
        page.goto(f"{base}/projects/{pid}")
        page.locator(".stats").wait_for()
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "overview.png"), full_page=True)
        step("maintainer signs in; overview shows stats and to-dos",
             page.locator(".todo-item").count() > 0 and page.get_by_role("link", name="用户管理").count() == 1)

        page.goto(f"{base}/projects/{pid}/runs/new")
        form = page.locator("form.register")
        form.wait_for()
        page.wait_for_timeout(500)
        form.locator("select").nth(1).select_option(index=1)
        page.wait_for_timeout(600)
        form.locator("select").nth(2).select_option(label="variant-call 1.1.0")
        form.locator("input[type=text]").first.fill("TAIR10")
        form.locator("input[maxlength='150']").fill(label)
        page.screenshot(path=str(SHOTS / "register.png"), full_page=True)
        form.locator("button[type=submit]").click()
        page.wait_for_url(re.compile(r".*/runs/\d+$"))
        run_id = int(page.url.rsplit("/", 1)[1])
        step("register a simulated run through the form", True, f"run #{run_id}")

        page.get_by_role("button", name="开始运行").click()
        page.locator(".badge", has_text="运行中").first.wait_for()
        # variant-call requires a "variants" output, so only staged VCF files can complete it.
        staged = page.locator("form.action-card table tbody tr").filter(has_text=".vcf").locator("td:first-child input[type=checkbox]")
        page.locator("form.action-card").first.wait_for()
        page.wait_for_timeout(600)
        completed, rejected = False, 0
        for index in range(staged.count()):
            box = staged.nth(index)
            box.check()
            page.get_by_role("button", name=re.compile(r"登记 1 个输出并完成")).click()
            page.wait_for_timeout(900)
            if page.locator(".notice-ok", has_text="输出已登记").count():
                completed = True
                break
            rejected += 1
            box.uncheck()
        if completed:
            step("start, then record a staged output and succeed in one transaction", True,
                 f"{rejected} already-registered file(s) rejected and rolled back first" if rejected else "")
        else:
            # Every staged file was registered by earlier runs: exercise the failure path instead.
            page.locator("textarea[required]").fill("暂存区没有未登记的输出文件，先记为失败")
            page.get_by_role("button", name="记录失败").click()
            page.locator(".outcome.tone-t").wait_for()
            page.get_by_role("button", name="登记重试并打开").click()
            page.wait_for_url(re.compile(r".*/runs/(?!%d$)\d+$" % run_id))
            parent = api_get(page, f"/analysis-runs/{run_id}")["body"]["data"]
            step("start; staged files all used, so record a failure and retry instead",
                 parent["status"] == "failed" and parent["failure_reason"].startswith("暂存区"),
                 f"{rejected} staged file(s) rejected and rolled back; retry #{page.url.rsplit('/', 1)[1]}")

        # ---- 2. upload and built-in pipeline ----
        page.goto(f"{base}/projects/{pid}/files")
        page.get_by_role("button", name="上传文件").click()
        page.locator(".upload select").select_option(index=1)
        sample_id = int(page.locator(".upload select").input_value())
        before = api_get(page, f"/samples/{sample_id}/files?page_size=100")["body"]["meta"]["total"]
        scratch = Path(tempfile.mkdtemp(prefix="seqtrack-e2e-"))
        broken = scratch / "broken_reads.fastq"
        broken.write_text("@r1\nACGT\n+\nII\n")
        page.set_input_files(".dropzone input[type=file]", str(broken))
        page.get_by_role("button", name="上传并校验").click()
        page.locator(".upload [role=alert]").wait_for()
        after = api_get(page, f"/samples/{sample_id}/files?page_size=100")["body"]["meta"]["total"]
        step("a broken FASTQ is refused with a reason and nothing is stored", before == after)
        good = scratch / f"lib{stamp[-6:]}_R1.fastq.gz"
        good.write_bytes(fastq_gz(300, label))
        page.set_input_files(".dropzone input[type=file]", str(good))
        page.get_by_role("button", name="上传并校验").click()
        page.locator(".upload-result").wait_for()
        page.screenshot(path=str(SHOTS / "upload.png"))
        uploaded = next(item for item in api_get(page, f"/samples/{sample_id}/files?page_size=100")["body"]["data"] if item["file_name"] == good.name)
        step("a valid FASTQ is format-checked, hashed and registered",
             uploaded["record_origin"] == "local_upload" and uploaded["format_check"]["records"] == 300, f"file #{uploaded['file_id']}")
        shutil.rmtree(scratch, ignore_errors=True)

        page.goto(f"{base}/projects/{pid}/runs/new")
        form = page.locator("form.register")
        form.wait_for()
        page.wait_for_timeout(500)
        form.locator("select").nth(1).select_option(str(sample_id))
        page.wait_for_timeout(600)
        options = form.locator("select").nth(2).locator("option").all_inner_texts()
        form.locator("select").nth(2).select_option(label=next(option for option in options if option.startswith("fastq-qc")))
        page.wait_for_timeout(400)
        form.locator(".checklist label").first.wait_for()
        checked = form.locator(".checklist input[type=checkbox]:checked:not(:disabled)")
        while checked.count():
            checked.first.uncheck()
        form.locator(".checklist label", has_text=good.name).locator("input").check()
        form.locator("input[maxlength='150']").fill(f"fastq-qc-{stamp[-6:]}")
        form.locator("button[type=submit]").click()
        page.wait_for_url(re.compile(r".*/runs/\d+$"))
        pipeline_run = int(page.url.rsplit("/", 1)[1])
        page.get_by_role("button", name="执行", exact=True).click()
        page.locator(".metric-list").wait_for()
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS / "pipeline_run.png"), full_page=True)
        metrics = {item["metric_name"]: item for item in api_get(page, f"/analysis-runs/{pipeline_run}/qc")["body"]["data"]}
        outputs = api_get(page, f"/analysis-runs/{pipeline_run}/provenance")["body"]["data"]["outputs"]
        step("execute fastq-qc: outputs and metrics recorded with success",
             metrics.get("total_reads", {}).get("metric_value") == 300 and len(outputs) == 2,
             f"run #{pipeline_run}, Q30 {metrics.get('q30_rate', {}).get('metric_value')}%")
        page.locator(".next-step .hint", has_text="负责人").wait_for()
        step("a maintainer cannot review: the page says it waits for an owner",
             page.get_by_role("button", name="通过").count() == 0)

        # ---- 3. admin creates an account and gives it a project role ----
        page.goto(f"{base}/admin/users")
        page.get_by_role("button", name="新建账号").click()
        create = page.locator("section.card form")
        fields = create.locator("input")
        fields.nth(0).fill(new_user)
        fields.nth(1).fill(display_name)
        fields.nth(2).fill(new_password)
        fields.nth(3).fill("轮转学生")
        create.locator("button[type=submit]").click()
        page.locator(".editor").wait_for()
        page.locator(".role-grid label", has_text=args.project).locator("select").select_option("viewer")
        page.wait_for_timeout(800)
        page.screenshot(path=str(SHOTS / "admin_users.png"), full_page=True)
        created = next(user for user in api_get(page, "/admin/users")["body"]["data"] if user["username"] == new_user)
        step("admin creates an account and makes it a viewer of the project",
             [(item["accession"], item["role"]) for item in created["memberships"]] == [(args.project, "viewer")], new_user)
        desktop.close()

        # ---- 4. owner, English UI: review and manage members ----
        owner_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-GB")
        owner = watch(owner_ctx.new_page())
        login(owner, base, "wangjh", password, "en")
        owner.get_by_role("link", name=re.compile("My reviews")).click()
        row = owner.locator("tr").filter(has=owner.get_by_role("link", name=f"fastq-qc-{stamp[-6:]}", exact=True))
        row.wait_for()
        owner.screenshot(path=str(SHOTS / "reviews.png"), full_page=True)
        row.get_by_role("link", name="Review").click()
        owner.get_by_role("button", name="Approve").click()
        owner.locator(".outcome", has_text="Approved").wait_for()
        owner.screenshot(path=str(SHOTS / "run_detail.png"), full_page=True)
        reviewed = api_get(owner, f"/analysis-runs/{pipeline_run}")["body"]["data"]
        step("owner (English UI) approves the pipeline result from My reviews",
             reviewed["review_status"] == "approved" and reviewed["reviewed_by"] is not None)

        owner.goto(f"{base}/projects/{pid}/members")
        owner.locator("tr", has_text=new_user).locator("select").select_option("maintainer")
        owner.locator(".notice-ok").wait_for()
        owner.screenshot(path=str(SHOTS / "members.png"), full_page=True)
        roles = {item["username"]: item["role"] for item in api_get(owner, f"/projects/{pid}/members")["body"]["data"]}
        step("owner promotes the new account to maintainer", roles.get(new_user) == "maintainer")

        owner.get_by_role("link", name="New project").click()
        owner.get_by_label("Project name").fill("拟南芥干旱胁迫转录组")
        owner.get_by_label("Description (optional)").fill("Col-0 幼苗干旱处理 0/3/6 天，叶片 RNA-seq；先用 PRJDB3559 的对照样本搭建分析流程")
        owner.get_by_role("searchbox").fill("Col-0")
        owner.get_by_role("searchbox").press("Enter")
        owner.locator(".picker-list label").nth(1).wait_for()
        owner.locator(".picker-all input").check()
        picked = owner.locator(".picker-list label.on").count()
        owner.screenshot(path=str(SHOTS / "project_new.png"), full_page=True)
        owner.get_by_role("button", name="Create project").click()
        owner.locator(".notice-ok", has_text="is ready").wait_for()
        new_pid = int(re.search(r"/projects/(\d+)", owner.url).group(1))
        created = api_get(owner, f"/projects/{new_pid}")["body"]["data"]
        owner.wait_for_function(f"document.querySelector('#global-project')?.value === '{new_pid}'", timeout=10000)
        owner.wait_for_timeout(500)
        owner.screenshot(path=str(SHOTS / "project_created.png"), full_page=True)
        step("PI opens a lab project with samples he owns and becomes its owner",
             created["record_origin"] == "lab_project" and created["role"] == "owner"
             and created["sample_count"] == picked > 0
             and owner.locator("#global-project").input_value() == str(new_pid),
             f"{created['accession']}, {picked} samples")
        owner_ctx.close()

        # ---- 5. the new account and the viewer ----
        fresh_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        fresh = watch(fresh_ctx.new_page())
        login(fresh, base, new_user, new_password, "zh")
        fresh.goto(f"{base}/projects/{pid}/runs")
        fresh.get_by_role("link", name="新建运行").wait_for(timeout=10000)
        step("the new account signs in and may register runs",
             fresh.get_by_role("link", name="新建运行").count() == 1 and fresh.get_by_role("link", name="用户管理").count() == 0
             and fresh.get_by_role("link", name="新建项目").count() == 0)
        fresh_ctx.close()

        viewer_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        viewer = watch(viewer_ctx.new_page())
        login(viewer, base, "liuyang", password, "zh")
        viewer.goto(f"{base}/runs/{pipeline_run}")
        viewer.locator(".state-track").wait_for()
        viewer.locator(".tabs").wait_for()
        viewer.wait_for_timeout(500)
        step("viewer sees the run but no write controls",
             viewer.locator(".action-card").count() == 0 and viewer.get_by_role("link", name="新建运行").count() == 0)
        other_runs_ctx = browser.new_context()
        helper = other_runs_ctx.new_page()
        login(helper, base, "chenxiao", password)
        other_run = api_get(helper, f"/analysis-runs?project_id={other['project_id']}&page_size=1")["body"]["data"][0]["analysis_run_id"]
        other_runs_ctx.close()
        viewer.goto(f"{base}/runs/{other_run}")
        viewer.locator(".state-error").wait_for()
        status = api_get(viewer, f"/analysis-runs/{other_run}")["status"]
        step("viewer is refused a run of another project", status == 403, f"HTTP {status}")
        viewer_ctx.close()

        # ---- 6. phone width ----
        phone_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        phone = watch(phone_ctx.new_page())
        login(phone, base, "chenxiao", password, "zh")
        widths = {}
        for name, path in (
            ("overview", f"/projects/{pid}"),
            ("samples", f"/projects/{pid}/samples"),
            ("files", f"/projects/{pid}/files"),
            ("runs", f"/projects/{pid}/runs"),
            ("run_detail", f"/runs/{pipeline_run}"),
            ("members", f"/projects/{pid}/members"),
            ("users", "/admin/users"),
            ("new_project", "/projects/new"),
        ):
            phone.goto(base + path)
            phone.wait_for_timeout(800)
            widths[name] = overflow(phone)
        phone.goto(f"{base}/runs/{pipeline_run}")
        phone.wait_for_timeout(800)
        phone.screenshot(path=str(SHOTS / "phone_run_detail.png"), full_page=True)
        phone.click(".menu-toggle")
        phone.wait_for_timeout(300)
        phone.screenshot(path=str(SHOTS / "phone_menu.png"))
        step("no horizontal overflow at 390 px", all(width <= 390 for width in widths.values()), json.dumps(widths))
        phone_ctx.close()
        browser.close()

    step("no uncaught page errors", not errors, "; ".join(errors[:3]))
    EVIDENCE.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base,
        "run_label": label,
        "run_id": run_id,
        "pipeline_run_id": pipeline_run,
        "created_account": new_user,
        "steps": steps,
        "screenshots": sorted(path.relative_to(ROOT).as_posix() for path in SHOTS.glob("*.png")),
        "note": "Writes one simulated run, one uploaded synthetic FASTQ, one executed fastq-qc run and one account. Passwords come from the environment or are random and are not recorded.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Browser flow passed; evidence: {EVIDENCE.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
