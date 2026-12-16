"""Record a short captioned walkthrough of a running SeqTrack deployment as docs/demo.mp4.

Usage: SEED_LAB_PASSWORD=... python scripts/record_demo.py --base http://127.0.0.1:8080
The walkthrough registers one run and records a failure plus a retry, so use a demo database.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from playwright.sync_api import Page, sync_playwright

from verify_browser_flow import api_get, login

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo.mp4"

CAPTION_JS = """text => {
  let bar = document.getElementById('demo-caption');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'demo-caption';
    bar.style.cssText = 'position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:99999;' +
      'max-width:84%;padding:10px 20px;border-radius:10px;background:rgba(18,59,58,.92);color:#fff;' +
      'font:500 19px/1.45 "Noto Sans CJK SC",sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.18);pointer-events:none';
    document.body.appendChild(bar);
  }
  bar.textContent = text;
}"""


def caption(page: Page, text: str, hold: float) -> None:
    page.evaluate(CAPTION_JS, text)
    page.wait_for_timeout(int(hold * 1400))


def visit(page: Page, url: str, text: str, hold: float = 6) -> None:
    page.goto(url)
    page.wait_for_load_state("networkidle")
    caption(page, text, hold)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8080")
    parser.add_argument("--project", default="PRJDB3559")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    password = os.environ["SEED_LAB_PASSWORD"]
    stamp = time.strftime("%H%M%S")

    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 720}, locale="zh-CN",
                                      record_video_dir=tmp, record_video_size={"width": 1280, "height": 720})
        page = context.new_page()
        page.goto(f"{base}/login")
        page.wait_for_load_state("networkidle")
        caption(page, "SeqTrack：测序样本与分析结果追踪系统。先以维护者陈晓的身份登录。", 5)
        login(page, base, "chenxiao", password, "zh")
        projects = api_get(page, "/projects")["body"]["data"]
        pid = next(p["project_id"] for p in projects if p["accession"] == args.project)

        visit(page, f"{base}/projects/{pid}", "项目概览：样本、质控、文件和运行的汇总来自视图 project_sample_summary，右侧是待办。", 7)
        visit(page, f"{base}/projects/{pid}/samples", "样本来自 ENA 固定快照（public_ena），质控判定与最新一次测量保持一致。", 6)
        first_sample = page.locator("a[href^='/samples/']").first
        first_sample.click()
        page.wait_for_url(re.compile(r".*/samples/\d+$"))
        page.get_by_text("正在加载").wait_for(state="detached")
        page.wait_for_timeout(800)
        caption(page, "样本详情：文库、测序记录、FASTQ 元数据和质控历史。FASTQ 通过 sequencing_run_id 指回测序。", 7)

        visit(page, f"{base}/projects/{pid}/runs", "运行列表：每条运行标明来源，教学模拟和内置流程分开显示。", 5)
        runs = api_get(page, f"/analysis-runs?project_id={pid}&status=succeeded&page_size=50")["body"]["data"]
        succeeded = next((r for r in runs if r.get("origin") == "teaching_simulation"), runs[0])
        visit(page, f"{base}/runs/{succeeded['analysis_run_id']}",
              "成功运行的来源链：输出 → 运行 → 流程版本与参数 → 输入文件 → 样本，每一步都是外键。", 6)
        page.mouse.wheel(0, 700)
        caption(page, "状态事件只增不改，记录谁在什么时候做了什么。", 5)

        page.goto(f"{base}/projects/{pid}/runs/new")
        form = page.locator("form.register")
        form.wait_for()
        caption(page, "登记一次新的分析：选择样本、流程版本，参数按流程定义校验。", 3)
        form.locator("select").nth(1).select_option(index=1)
        page.wait_for_timeout(700)
        form.locator("select").nth(2).select_option(label="variant-call 1.1.0")
        form.locator("input[type=text]").first.fill("TAIR10")
        form.locator("input[maxlength='150']").fill(f"demo-video-{stamp}")
        page.wait_for_timeout(1500)
        form.locator("button[type=submit]").click()
        page.wait_for_url(re.compile(r".*/runs/\d+$"))
        caption(page, "运行已登记（created），输入文件和第一条状态事件在同一个事务里写入。", 4)
        page.get_by_role("button", name="开始运行").click()
        page.locator(".badge", has_text="运行中").first.wait_for()
        caption(page, "开始运行后状态变为 running。完成时必须登记流程定义里的必需输出，否则整体回滚。", 6)
        page.locator("textarea[required]").fill("参考基因组索引缺失，比对中断")
        caption(page, "这次模拟一次失败：写明失败原因。", 3)
        page.get_by_role("button", name="记录失败").click()
        page.locator(".outcome.tone-t").wait_for()
        caption(page, "运行变为 failed，原因和事件被保留。", 4)
        page.get_by_role("button", name="登记重试并打开").click()
        page.wait_for_url(re.compile(r".*/runs/\d+$"))
        page.wait_for_load_state("networkidle")
        caption(page, "重试是一次新的运行（名称自动加 -R1），复制样本、流程、参数和输入；原失败记录不变，同一次失败不能重试两次。", 8)

        visit(page, f"{base}/projects/{pid}/files", "文件页：上传的测序文件先在服务器检查格式、计算 SHA-256，同一项目内容相同的文件不会重复保存。", 7)
        visit(page, f"{base}/admin/users", "陈晓同时是系统管理员：只有管理员能创建账号、停用账号和重置密码。", 6)
        page.locator("button.lang-toggle").first.click()
        caption(page, "界面可以在中文和英文之间切换。", 4)
        page.locator("button.lang-toggle").first.click()

        first_video = page.video
        page.close()
        viewer_context = browser.new_context(viewport={"width": 1280, "height": 720}, locale="zh-CN",
                                             record_video_dir=tmp, record_video_size={"width": 1280, "height": 720})
        viewer_page = viewer_context.new_page()
        login(viewer_page, base, "liuyang", password, "zh")
        viewer_page.wait_for_load_state("networkidle")
        caption(viewer_page, "换成查看者刘洋（一年级硕士生）：没有登记、审核和管理入口，越权请求由后端返回 403。", 7)
        viewer_page.goto(f"{base}/projects/{pid}/runs")
        viewer_page.wait_for_load_state("networkidle")
        caption(viewer_page, "数据库层面，后端只用受限账户 seqtrack_app，状态事件和质控测量无法被改写。演示结束。", 7)

        videos = [first_video, viewer_page.video]
        context.close()
        viewer_context.close()
        browser.close()
        parts = [Path(v.path()) for v in videos]
        listing = Path(tmp) / "parts.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(OUT)], check=True)
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
