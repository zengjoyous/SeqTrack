"""Render docs/report.qmd to docs/report.pdf without Quarto.

    python scripts/render_report.py            # figures + HTML + PDF
    python scripts/render_report.py --figures  # figures only

Figures are drawn as SVG from the evidence files (numbers are never typed in
by hand), rasterised to PNG so the same .qmd also renders with Quarto/LaTeX.
The PDF is produced by pandoc (markdown -> HTML) and headless Chromium.

Needs: pandoc >= 3, Python playwright with Chromium, Noto CJK fonts.
"""
from __future__ import annotations

import argparse
import html
import json
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FIG = DOCS / "assets" / "report"
EVIDENCE = DOCS / "evidence"

INK, INK2, MUTED = "#1f1e1d", "#4a4843", "#8a867c"
LINE, PAPER, RAIL = "#d6d1c4", "#faf9f5", "#f2f0e8"
ACCENT, ACCENT_SOFT = "#c96442", "#f6e8e0"
A, C, G, T = "#4c7d55", "#3c6c9e", "#b07c26", "#b4483a"
SANS = "Noto Sans CJK SC, sans-serif"
MONO = "Noto Sans Mono CJK SC, monospace"


def svg(width: int, height: int, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'font-family="{SANS}">'
        '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{INK2}"/></marker>'
        '<marker id="arrA" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{ACCENT}"/></marker></defs>'
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>{body}</svg>'
    )


def box(x, y, w, h, title, sub="", *, fill=RAIL, stroke=LINE, title_color=INK, mono=False, size=15):
    family = MONO if mono else SANS
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
    if sub:
        out += f'<text x="{x + w / 2}" y="{y + h / 2 - 4}" text-anchor="middle" font-size="{size}" font-weight="600" fill="{title_color}" font-family="{family}">{html.escape(title)}</text>'
        out += f'<text x="{x + w / 2}" y="{y + h / 2 + 16}" text-anchor="middle" font-size="12" fill="{MUTED}">{html.escape(sub)}</text>'
    else:
        out += f'<text x="{x + w / 2}" y="{y + h / 2 + 5}" text-anchor="middle" font-size="{size}" font-weight="600" fill="{title_color}" font-family="{family}">{html.escape(title)}</text>'
    return out


def line(x1, y1, x2, y2, *, color=INK2, arrow=True, dash=False, width=1.3):
    marker = ' marker-end="url(#arrA)"' if arrow and color == ACCENT else (' marker-end="url(#arr)"' if arrow else "")
    dashes = ' stroke-dasharray="5 4"' if dash else ""
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"{dashes}{marker}/>'


def path(d, *, color=INK2, arrow=True, dash=False):
    marker = ' marker-end="url(#arrA)"' if arrow and color == ACCENT else (' marker-end="url(#arr)"' if arrow else "")
    dashes = ' stroke-dasharray="5 4"' if dash else ""
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.3"{dashes}{marker}/>'


def label(x, y, text, *, size=12, color=MUTED, anchor="middle", weight="400", mono=False):
    family = f' font-family="{MONO}"' if mono else ""
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{color}" font-weight="{weight}"{family}>{html.escape(text)}</text>'


def card(x, y, text):
    """Cardinality tag on a relationship line."""
    w = 10 + 7 * len(text)
    return (f'<rect x="{x - w / 2}" y="{y - 10}" width="{w}" height="18" rx="9" fill="#fff" stroke="{LINE}"/>'
            + label(x, y + 3.5, text, size=11, color=INK2))


def architecture() -> str:
    b = ""
    b += box(20, 60, 170, 76, "浏览器", "React 构建产物")
    b += box(250, 60, 190, 76, "Nginx", "静态文件 + /api/v1 反代")
    b += box(500, 60, 190, 76, "Gunicorn + Flask", "鉴权 · 业务规则 · 事务")
    b += box(750, 60, 190, 76, "PostgreSQL", "唯一权威存储", fill=ACCENT_SOFT, stroke=ACCENT)
    b += line(190, 98, 246, 98) + label(218, 88, "同源", size=11)
    b += line(440, 98, 496, 98) + label(468, 88, "保留前缀", size=11)
    b += line(690, 98, 746, 98) + label(718, 88, "参数化 SQL", size=11)
    b += box(500, 190, 190, 60, "app_data 卷", "results/ · staging/", fill="#fff")
    b += line(595, 136, 595, 186, arrow=False, dash=True)
    b += box(750, 190, 190, 60, "postgres_data 卷", "数据库持久化", fill="#fff")
    b += line(845, 136, 845, 186, arrow=False, dash=True)
    b += box(250, 190, 190, 60, "init（一次性）", "迁移 · 快照导入 · 演示数据", fill="#fff")
    b += path("M345,250 L345,272 L845,272 L845,254", color=MUTED, arrow=True) + label(600, 290, "写入迁移、ENA 快照与演示数据", size=11)
    b += label(20, 32, "docker compose：db、init、backend、frontend 四个服务；数据库和后端不向宿主机开放端口", size=12.5, anchor="start", color=INK2)
    b += label(20, 322, "后端容器使用受限账户 seqtrack_app 连接数据库，拿不到管理员口令；前端不直接访问数据库。", size=12, anchor="start")
    return svg(960, 340, b)


def er() -> str:
    b = ""
    W = 140
    # row 1: provenance spine
    b += box(20, 40, 130, 56, "project", "项目", mono=True)
    b += box(200, 40, 150, 56, "project_sample", "项目使用样本", mono=True)
    b += box(400, 40, 130, 56, "sample", "ENA 样本", mono=True)
    b += box(580, 40, 150, 56, "library_prep", "一次文库制备", mono=True)
    b += box(780, 40, 160, 56, "sequencing_run", "一次测序", mono=True)
    for x1, x2, l1, l2 in ((150, 200, "1", "N"), (350, 400, "N", "1"), (530, 580, "1", "N"), (730, 780, "1", "N")):
        b += line(x1, 68, x2, 68, arrow=False) + card(x1 + 12, 68, l1) + card(x2 - 12, 68, l2)
    # row 2
    b += box(20, 180, 150, 56, "project_membership", "角色 viewer / maintainer", mono=True, size=13)
    b += box(400, 180, 130, 56, "file_sample", "文件—样本", mono=True)
    b += box(580, 180, 150, 56, "data_file", "URI 唯一 · 校验和", mono=True)
    b += box(780, 180, 160, 56, "qc_measurement", "三目标恰一非空", mono=True)
    b += line(85, 96, 85, 180, arrow=False) + card(85, 112, "1") + card(85, 164, "N")
    b += line(465, 96, 465, 180, arrow=False) + card(465, 112, "1") + card(465, 164, "N")
    b += line(530, 208, 580, 208, arrow=False) + card(542, 208, "N") + card(568, 208, "1")
    b += line(860, 96, 860, 180, arrow=False, dash=True) + card(860, 138, "0..N")
    # row 3
    b += box(20, 330, 150, 56, "app_user", "登录账户", mono=True)
    b += box(200, 318, 190, 80, "analysis_run", "一次分析尝试 · 状态 · 参数", fill=ACCENT_SOFT, stroke=ACCENT, mono=True, size=16)
    b += box(580, 330, 150, 56, "run_input / output", "多输入 · 多输出", mono=True, size=14)
    b += line(95, 236, 95, 330, arrow=False) + card(95, 252, "N") + card(95, 314, "1")
    b += line(275, 96, 275, 318, arrow=False, color=ACCENT, width=1.8) + card(275, 112, "1") + card(275, 302, "N")
    b += label(286, 256, "复合外键 (project_id, sample_id)", size=11.5, color=ACCENT, anchor="start")
    b += label(286, 272, "保证运行样本属于该项目", size=11.5, color=ACCENT, anchor="start")
    b += line(170, 358, 200, 358, arrow=False)
    b += line(390, 358, 580, 358, arrow=False) + card(405, 358, "1") + card(566, 358, "N")
    b += line(655, 236, 655, 330, arrow=False) + card(655, 252, "1") + card(655, 314, "N")
    b += path("M300,398 C300,430 300,430 300,440", arrow=False)
    # row 4
    b += box(200, 440, 190, 56, "workflow_version", "被使用后不可修改", mono=True)
    b += box(420, 440, 160, 56, "status_event", "只追加的状态历史", mono=True)
    b += card(300, 410, "1:N")
    b += path("M390,388 C440,400 470,410 490,440", arrow=False) + card(470, 418, "1:N")
    b += path("M362,318 C362,284 432,292 393,336", dash=True)
    b += label(424, 304, "retry_of_run_id 自关联", size=11, color=MUTED, anchor="start")
    b += label(610, 462, "另有 import_batch、import_rejection（导入审计）", size=11.5, anchor="start")
    b += label(610, 480, "与 schema_migrations；共 18 张表、2 个普通视图。", size=11.5, anchor="start")
    return svg(960, 515, b)


def state_machine() -> str:
    b = ""
    def node(x, y, w, text, color, sub=""):
        out = f'<rect x="{x}" y="{y}" width="{w}" height="48" rx="24" fill="#fff" stroke="{color}" stroke-width="1.8"/>'
        out += f'<circle cx="{x + 22}" cy="{y + 24}" r="5" fill="{color}"/>'
        out += label(x + w / 2 + 8, y + 22 if sub else y + 29, text, size=14.5, color=INK, weight="600")
        if sub:
            out += label(x + w / 2 + 8, y + 38, sub, size=11)
        return out
    b += node(20, 90, 140, "created", MUTED, "已登记")
    b += node(250, 90, 140, "running", C, "运行中")
    b += node(540, 30, 160, "succeeded", A, "已成功")
    b += node(540, 150, 160, "failed", T, "失败")
    b += node(790, 0, 160, "approved", A, "审核通过")
    b += node(790, 74, 160, "rejected", T, "审核拒绝")
    b += line(160, 114, 246, 114) + label(203, 104, "启动", size=12, color=INK2)
    b += path("M390,106 C470,106 470,54 536,54") + label(462, 44, "登记必需输出（同一事务）", size=12, color=INK2)
    b += path("M390,122 C470,122 470,174 536,174") + label(462, 206, "记录非空原因", size=12, color=INK2)
    b += path("M700,48 C740,48 750,24 786,24") + path("M700,60 C740,60 750,98 786,98")
    b += label(745, 140, "审核结论只能给一次", size=12, color=INK2)
    b += path("M620,198 C600,280 120,280 90,142", color=ACCENT, dash=True)
    b += label(360, 290, "重试：新建一条 created 记录，retry_of_run_id 指向失败记录；原记录保持不变", size=12.5, color=ACCENT)
    b += label(20, 40, "数据库触发器只允许这些转换，其余请求返回 409", size=12.5, color=INK2, anchor="start")
    return svg(960, 305, b)


def provenance() -> str:
    q = json.loads((EVIDENCE / "query_results.json").read_text(encoding="utf-8"))
    row = next(item for item in q["queries"] if item["id"] == "Q06")["rows"][0]
    params = ", ".join(f"{k}={v}" for k, v in row["parameters"].items())
    b = ""
    nodes = [
        ("输出文件", row["output_name"], f"文件 #{row['output_file_id']} · 教学模拟"),
        ("分析运行", f"运行 #{row['analysis_run_id']}", row["run_label"]),
        ("流程与参数", f"{row['workflow_name']} {row['version']}", f"{len(row['parameters'])} 个参数，JSONB 原样保存"),
        ("输入文件", row["input_name"], f"文件 #{row['input_file_id']} · {row['input_checksum_algorithm']} · ENA"),
        ("样本", row["sample_accession"], "ENA 公开元数据"),
    ]
    x = 20
    w = 172
    for index, (kind, main, sub) in enumerate(nodes):
        fill = ACCENT_SOFT if index == 1 else RAIL
        stroke = ACCENT if index == 1 else LINE
        b += f'<rect x="{x}" y="40" width="{w}" height="92" rx="10" fill="{fill}" stroke="{stroke}"/>'
        b += label(x + 14, 64, kind, size=12, anchor="start")
        b += label(x + 14, 90, main if len(main) < 24 else main[:23] + "…", size=13.5, color=INK, anchor="start", weight="600", mono=True)
        b += label(x + 14, 114, sub, size=11, anchor="start")
        if index < len(nodes) - 1:
            b += line(x + w + 2, 86, x + w + 14, 86)
        x += w + 16
    b += label(20, 24, "Q06：从一份输出反查到样本（箭头方向即查询方向，每一步都是外键连接）", size=12.5, color=INK2, anchor="start")
    b += label(20, 158, f"definition_checksum {row['definition_checksum'][:24]}…  记录在 workflow_version，流程被使用后不可再修改", size=11.5, anchor="start", mono=False)
    return svg(960, 172, b)


def plans() -> str:
    q = json.loads((EVIDENCE / "query_results.json").read_text(encoding="utf-8"))
    data = {}
    for item in q["queries"]:
        if item["id"] in ("P01", "P02"):
            data[item["id"]] = [rep[0]["QUERY PLAN"][0]["Plan"]["Actual Total Time"] for rep in item["plan_repetitions"]]
    top = max(max(values) for values in data.values()) * 1.25
    b = ""
    for panel, (key, title, color) in enumerate((("P01", "P01 项目内样本筛选", A), ("P02", "P02 项目失败运行列表", C))):
        ox = 40 + panel * 470
        b += label(ox, 30, title, size=14, color=INK, anchor="start", weight="600")
        base_y, height = 210, 150
        b += line(ox, base_y, ox + 400, base_y, arrow=False, color=LINE)
        for index, value in enumerate(data[key]):
            h = value / top * height
            x = ox + 30 + index * 125
            b += f'<rect x="{x}" y="{base_y - h}" width="80" height="{h}" rx="4" fill="{color}"/>'
            b += label(x + 40, base_y - h - 8, f"{value:.3f} ms", size=12, color=INK)
            b += label(x + 40, base_y + 20, f"第 {index + 1} 次", size=12)
    env = q.get("database_version", "").split(" on ")[0]
    b += label(40, 262, f"{env}；根节点 Actual Total Time；同一连接三次执行，未强制索引，缓存可能已预热。小数据下的毫秒级差异不作性能结论。", size=11.5, anchor="start")
    return svg(960, 280, b)


# ---------------------------------------------------------------------------
# Full ER: every table, every column, every foreign key (matches migrations 001–007).
# ---------------------------------------------------------------------------

TYPES = {"bigint": "bigint", "text": "text", "jsonb": "jsonb", "tz": "timestamptz", "bool": "boolean",
         "int": "integer", "num": "numeric", "date": "date"}

# table: (zh label, [(column, type, tags)]) — tags: P primary key, F foreign key, U unique, N nullable
TABLES = {
    "project": ("研究项目", [("project_id", "bigint", "P"), ("accession", "text", "U"), ("title", "text", ""), ("description", "text", "N"), ("record_origin", "text", ""), ("created_by", "bigint", "FN"), ("created_at", "tz", "")]),
    "project_sample": ("项目使用样本", [("project_id", "bigint", "PF"), ("sample_id", "bigint", "PF"), ("added_at", "tz", "")]),
    "sample": ("生物样本", [("sample_id", "bigint", "P"), ("external_namespace", "text", "U"), ("external_accession", "text", "U"), ("sample_alias", "text", "N"), ("sample_title", "text", "N"), ("scientific_name", "text", ""), ("tax_id", "int", "N"), ("collection_date", "text", "N"), ("country", "text", "N"), ("qc_status", "text", ""), ("qc_record_origin", "text", ""), ("record_origin", "text", ""), ("created_at", "tz", ""), ("updated_at", "tz", "")]),
    "library_prep": ("文库制备", [("library_id", "bigint", "P"), ("sample_id", "bigint", "F"), ("experiment_accession", "text", "U"), ("library_strategy", "text", ""), ("library_layout", "text", ""), ("record_origin", "text", ""), ("created_at", "tz", "")]),
    "sequencing_run": ("一次测序", [("sequencing_run_id", "bigint", "P"), ("library_id", "bigint", "F"), ("run_accession", "text", "U"), ("instrument_platform", "text", "N"), ("instrument_model", "text", "N"), ("first_public", "date", "N"), ("status", "text", ""), ("record_origin", "text", ""), ("created_at", "tz", "")]),
    "import_batch": ("导入批次", [("import_batch_id", "bigint", "P"), ("source_name", "text", ""), ("request_urls", "jsonb", ""), ("accessed_at", "tz", ""), ("release_version", "text", "N"), ("raw_sha256", "text", ""), ("subset_sha256", "text", ""), ("input_count", "int", ""), ("inserted_count", "int", ""), ("duplicate_count", "int", ""), ("updated_count", "int", ""), ("rejected_count", "int", ""), ("status", "text", ""), ("created_at", "tz", "")]),
    "import_rejection": ("导入拒绝", [("import_rejection_id", "bigint", "P"), ("import_batch_id", "bigint", "F"), ("record_identifier", "text", "N"), ("reason", "text", ""), ("raw_record", "jsonb", ""), ("created_at", "tz", "")]),
    "project_membership": ("项目成员与角色", [("project_id", "bigint", "PF"), ("user_id", "bigint", "PF"), ("role", "text", ""), ("granted_by", "bigint", "FN"), ("created_at", "tz", ""), ("updated_at", "tz", "")]),
    "app_user": ("账号", [("user_id", "bigint", "P"), ("username", "text", "U"), ("display_name", "text", ""), ("lab_title", "text", "N"), ("research_focus", "text", "N"), ("system_role", "text", ""), ("password_hash", "text", ""), ("is_active", "bool", ""), ("created_at", "tz", ""), ("updated_at", "tz", "")]),
    "status_event": ("状态事件（只追加）", [("status_event_id", "bigint", "P"), ("analysis_run_id", "bigint", "F"), ("from_status", "text", "N"), ("to_status", "text", ""), ("actor_id", "bigint", "F"), ("event_at", "tz", ""), ("note", "text", "N")]),
    "analysis_run": ("一次分析尝试", [("analysis_run_id", "bigint", "P"), ("project_id", "bigint", "FU"), ("sample_id", "bigint", "F"), ("run_label", "text", "U"), ("workflow_version_id", "bigint", "F"), ("parameters", "jsonb", ""), ("status", "text", ""), ("record_origin", "text", ""), ("created_by", "bigint", "F"), ("retry_of_run_id", "bigint", "FN"), ("failure_reason", "text", "N"), ("created_at", "tz", ""), ("started_at", "tz", "N"), ("finished_at", "tz", "N"), ("row_version", "int", ""), ("review_status", "text", ""), ("reviewed_by", "bigint", "FN"), ("reviewed_at", "tz", "N"), ("review_note", "text", "N")]),
    "workflow_version": ("流程定义版本", [("workflow_version_id", "bigint", "P"), ("workflow_name", "text", "U"), ("version", "text", "U"), ("container_image", "text", ""), ("container_digest", "text", "N"), ("definition_json", "jsonb", ""), ("definition_checksum", "text", "U"), ("record_origin", "text", ""), ("created_at", "tz", "")]),
    "run_input": ("运行输入", [("analysis_run_id", "bigint", "PF"), ("file_id", "bigint", "PF"), ("input_role", "text", "")]),
    "run_output": ("运行输出", [("analysis_run_id", "bigint", "PF"), ("file_id", "bigint", "PF"), ("output_role", "text", ""), ("is_required", "bool", "")]),
    "file_sample": ("文件—样本", [("file_id", "bigint", "PF"), ("sample_id", "bigint", "PF")]),
    "data_file": ("文件元数据", [("file_id", "bigint", "P"), ("file_name", "text", ""), ("storage_uri", "text", "U"), ("file_format", "text", ""), ("size_bytes", "bigint", "N"), ("checksum_algorithm", "text", "N"), ("checksum_value", "text", "N"), ("is_remote", "bool", ""), ("record_origin", "text", ""), ("sequencing_run_id", "bigint", "FN"), ("uploaded_by", "bigint", "FN"), ("format_check", "jsonb", "N"), ("created_at", "tz", "")]),
    "qc_measurement": ("QC 测量（三目标恰一）", [("qc_measurement_id", "bigint", "P"), ("sample_id", "bigint", "FN"), ("sequencing_run_id", "bigint", "FN"), ("analysis_run_id", "bigint", "FN"), ("metric_name", "text", ""), ("metric_value", "num", ""), ("unit", "text", ""), ("qc_status", "text", ""), ("measured_by", "bigint", "F"), ("measured_at", "tz", ""), ("record_origin", "text", "")]),
    "schema_migrations": ("已应用迁移", [("version", "text", "P"), ("applied_at", "tz", "")]),
}
VIEWS = {
    "project_sample_summary": ("视图", ["project_id", "accession", "sample_count", "qc_passed_count", "qc_failed_count", "file_count", "analysis_run_count"]),
    "workflow_run_summary": ("视图", ["project_id", "project_accession", "workflow_version_id", "workflow_name", "version", "run_count", "succeeded_count", "failed_count", "success_rate_percent"]),
}

COLS = [30, 320, 610, 900, 1190, 1480]
BW, HEAD, ROW = 220, 28, 16
PLACE = {
    "project": (0, 70), "project_sample": (1, 70), "sample": (2, 70), "library_prep": (3, 70), "sequencing_run": (4, 70), "import_batch": (5, 70),
    "project_membership": (0, 262), "app_user": (0, 440), "status_event": (0, 700),
    "analysis_run": (1, 220), "workflow_version": (1, 680),
    "run_input": (2, 400), "run_output": (2, 520),
    "file_sample": (3, 260), "data_file": (3, 400),
    "qc_measurement": (4, 320),
    "import_rejection": (5, 380), "schema_migrations": (5, 580),
}
VIEW_PLACE = {"project_sample_summary": (2, 680), "workflow_run_summary": (3, 680)}


def table_box(name: str, x: int, y: int, zh: str, columns, *, view=False) -> str:
    h = HEAD + ROW * len(columns) + 8
    dash = ' stroke-dasharray="5 4"' if view else ""
    fill_head = "#ffffff" if view else (ACCENT_SOFT if name == "analysis_run" else RAIL)
    stroke = ACCENT if name == "analysis_run" else LINE
    out = f'<rect x="{x}" y="{y}" width="{BW}" height="{h}" rx="6" fill="#fff" stroke="{stroke}" stroke-width="1.2"{dash}/>'
    out += f'<path d="M{x},{y + 6} a6,6 0 0 1 6,-6 h{BW - 12} a6,6 0 0 1 6,6 v{HEAD - 6} h-{BW} z" fill="{fill_head}"/>'
    out += f'<line x1="{x}" y1="{y + HEAD}" x2="{x + BW}" y2="{y + HEAD}" stroke="{stroke}" stroke-width="1"{dash}/>'
    out += label(x + 8, y + 19, name, size=12.5, color=INK, anchor="start", weight="700", mono=True)
    out += label(x + BW - 8, y + 19, zh, size=10, color=MUTED, anchor="end")
    for index, column in enumerate(columns):
        cy = y + HEAD + 13 + index * ROW
        if view:
            out += label(x + 10, cy, column, size=11, color=INK2, anchor="start", mono=True)
            continue
        col, kind, tags = column
        tag = "".join(t for t in ("P", "F", "U") if t in tags)
        tag_text = {"P": "PK", "F": "FK", "U": "UK", "PF": "PK FK", "FU": "FK UK"}.get(tag, "")
        tag_color = ACCENT if "P" in tags else (C if "F" in tags else A)
        if tag_text:
            out += label(x + 8, cy, tag_text, size=8.5, color=tag_color, anchor="start", weight="700")
        out += label(x + 46, cy, col, size=11, color=INK if "P" in tags else INK2, anchor="start",
                     weight="700" if "P" in tags else "400", mono=True)
        out += label(x + BW - 8, cy, TYPES[kind] + ("?" if "N" in tags else ""), size=9.5, color=MUTED, anchor="end")
    return out


def anchor(name: str, column: str) -> float:
    """y of a column row inside its table box."""
    names = [c[0] for c in TABLES[name][1]]
    _, y = PLACE[name]
    return y + HEAD + 9 + names.index(column) * ROW


def er_full() -> str:
    b = label(30, 30, "SeqTrack 完整 ER 图：18 张表（含迁移记录表）、28 个外键与 2 个视图，全部列", size=15, color=INK, anchor="start", weight="700")
    b += label(30, 50, "PK 主键 · FK 外键 · UK 唯一（含组合唯一）· 类型后带 ? 表示可空 · 实线为必填外键，虚线为可空外键或自关联 · 连线两端标注基数（1、0..1、N）· 虚线框为视图（查询时计算）",
               size=11, anchor="start")
    lines = ""

    def link(points, near_child, near_parent, *, optional=False, child_label="N", parent_label=None):
        nonlocal lines
        d = "M" + " L".join(f"{px},{py}" for px, py in points)
        dashes = ' stroke-dasharray="5 4"' if optional else ""
        lines += f'<path d="{d}" fill="none" stroke="{INK2}" stroke-width="1.2"{dashes}/>'
        lines += card(*near_child, child_label) + card(*near_parent, parent_label or ("0..1" if optional else "1"))

    X = {name: COLS[col] for name, (col, _) in PLACE.items()}
    R = {name: COLS[col] + BW for name, (col, _) in PLACE.items()}
    # Provenance spine along the top row.
    link([(R["project"], 112), (X["project_sample"], 112)], (X["project_sample"] - 14, 112), (R["project"] + 12, 112))
    link([(X["sample"], 112), (R["project_sample"], 112)], (R["project_sample"] + 14, 112), (X["sample"] - 12, 112))
    link([(X["library_prep"], 112), (R["sample"], 112)], (X["library_prep"] - 14, 112), (R["sample"] + 12, 112))
    link([(X["sequencing_run"], 112), (R["library_prep"], 112)], (X["sequencing_run"] - 14, 112), (R["library_prep"] + 12, 112))
    # Membership.
    link([(140, 262), (140, 218)], (140, 252), (140, 228))
    # Lab projects record who opened them (ENA projects have no creator).
    py = anchor("project", "created_by")
    link([(30, py), (8, py), (8, 600), (30, 600)], (8, py + 22), (8, 578), optional=True, child_label="N")
    link([(100, 394), (100, 440)], (100, 404), (100, 430))
    link([(200, 394), (200, 440)], (200, 404), (200, 430), optional=True, child_label="N")
    lines += label(206, 420, "granted_by", size=9.5, anchor="start", mono=True)
    lines += label(106, 420, "user_id", size=9.5, anchor="start", mono=True)
    # analysis_run.
    link([(430, 220), (430, 154)], (430, 208), (430, 166))
    lines += label(436, 190, "(project_id, sample_id)", size=9.5, anchor="start", color=ACCENT, mono=True)
    link([(430, 560), (430, 680)], (430, 572), (430, 668))
    link([(320, 470), (250, 470)], (306, 470), (262, 470))
    lines += label(285, 456, "created_by", size=9, mono=True)
    link([(320, 520), (250, 520)], (306, 520), (262, 520), optional=True)
    lines += label(285, 506, "reviewed_by", size=9, mono=True)
    lines += f'<path d="M540,{anchor("analysis_run", "retry_of_run_id")} h28 v-40 h-28" fill="none" stroke="{INK2}" stroke-width="1.2" stroke-dasharray="5 4"/>'
    lines += label(572, anchor("analysis_run", "retry_of_run_id") - 44, "重试自关联", size=9.5, anchor="start")
    # status_event.
    link([(250, 730), (300, 730), (300, 545), (320, 545)], (262, 730), (308, 545))
    link([(140, 700), (140, 636)], (140, 688), (140, 648))
    # run_input / run_output.
    link([(610, 440), (540, 440)], (596, 440), (552, 440))
    link([(830, 440), (900, 440)], (842, 440), (888, 440))
    link([(610, 540), (540, 540)], (596, 540), (552, 540))
    link([(830, 570), (900, 570)], (842, 570), (888, 570))
    # file_sample.
    link([(1010, 328), (1010, 400)], (1010, 340), (1010, 388))
    link([(900, 294), (830, 294)], (888, 294), (842, 294))
    # qc_measurement: exactly one of three targets.
    link([(1300, 320), (1300, 250)], (1300, 308), (1300, 262), optional=True, child_label="N")
    link([(1190, 350), (1155, 350), (1155, 240), (830, 240)], (1176, 350), (844, 240), optional=True, child_label="N")
    # ENA FASTQ files point at the sequencing run that produced them (migration 007).
    link([(1095, 400), (1095, 340), (1168, 340), (1168, 196), (1190, 196)], (1095, 386), (1168, 212),
         optional=True, child_label="N")
    lines += label(1101, 372, "sequencing_run_id", size=9, anchor="start", mono=True)
    link([(1190, 510), (1140, 510), (1140, 645), (500, 645), (500, 560)], (1176, 510), (500, 574), optional=True, child_label="N")
    # Uploads and QC measurements point back to the person who made them.
    link([(900, 610), (865, 610), (865, 895), (270, 895), (270, 600), (250, 600)], (886, 610), (262, 600), optional=True, child_label="N")
    lines += f'<path d="M1300,532 L1300,895 L865,895" fill="none" stroke="{INK2}" stroke-width="1.2"/>'
    lines += card(1300, 548, "N")
    lines += label(858, 885, "uploaded_by", size=9, anchor="end", mono=True)
    lines += label(1306, 572, "measured_by", size=9, anchor="start", mono=True)
    lines += label(560, 911, "data_file.uploaded_by（可空）与 qc_measurement.measured_by（必填）都指向 app_user", size=10, color=MUTED)
    # Import audit.
    link([(1590, 380), (1590, 330)], (1590, 368), (1590, 342))

    boxes = "".join(table_box(name, COLS[col], y, *TABLES[name]) for name, (col, y) in PLACE.items())
    boxes += "".join(table_box(name, COLS[col], y, VIEWS[name][0], VIEWS[name][1], view=True) for name, (col, y) in VIEW_PLACE.items())
    return svg(1752, 930, f'<g transform="translate(22,0)">{b + lines + boxes}</g>')


FIGURES = {
    "architecture": architecture,
    "er_core": er,
    "er_full": er_full,
    "state_machine": state_machine,
    "provenance": provenance,
    "execution_plans": plans,
}


def make_figures(browser) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    page = browser.new_page(device_scale_factor=2.5)
    for name, fn in FIGURES.items():
        markup = fn()
        (FIG / f"{name}.svg").write_text(markup, encoding="utf-8")
        page.set_content(f'<html><body style="margin:0">{markup}</body></html>')
        page.locator("svg").screenshot(path=str(FIG / f"{name}.png"))
    page.close()
    print(f"Figures: {len(FIGURES)} SVG + PNG in {FIG.relative_to(ROOT).as_posix()}")


def render_pdf(browser) -> None:
    css = DOCS / "report.css"
    out_html = DOCS / "report.html"
    subprocess.run([
        "pandoc", str(DOCS / "report.qmd"), "-f", "markdown", "-t", "html5", "--standalone",
        "--toc", "--toc-depth=2", "--columns=10000", "--number-sections", "--embed-resources",
        "--resource-path", str(DOCS), "--css", str(css), "--metadata", "toc-title=目录",
        "--metadata", "lang=zh-CN", "-o", str(out_html),
    ], check=True, cwd=DOCS)
    page = browser.new_page()
    page.goto(out_html.as_uri())
    page.wait_for_timeout(500)
    footer = ('<div style="width:100%;font-size:8px;color:#8a867c;font-family:Noto Sans CJK SC;'
              'padding:0 18mm;display:flex;justify-content:space-between">'
              '<span>SeqTrack · BIO3514 P08 结项报告</span>'
              '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    page.pdf(path=str(DOCS / "report.pdf"), format="A4", print_background=True,
             display_header_footer=True, header_template="<span></span>", footer_template=footer,
             margin={"top": "18mm", "bottom": "18mm", "left": "18mm", "right": "18mm"})
    page.close()
    print("Rendered docs/report.html and docs/report.pdf")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--figures", action="store_true", help="only regenerate figures")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        make_figures(browser)
        if not args.figures:
            render_pdf(browser)
        browser.close()


if __name__ == "__main__":
    main()
