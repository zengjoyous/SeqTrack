from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ASSETS = DOCS / "assets"

TEAL = "#0F766E"
TEAL_DARK = "#123B3A"
TEAL_LIGHT = "#DDF0EB"
ORANGE = "#D97706"
ORANGE_LIGHT = "#FFF0D8"
INK = "#172A32"
MUTED = "#5D6D73"
LINE = "#B9C8C8"
PAPER = "#F7F9F7"
WHITE = "#FFFFFF"


def configure_fonts() -> None:
    candidates = [
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "DengXian",
        "SimHei",
    ]
    installed = {font.name for font in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in installed:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def canvas(width: float, height: float):
    fig, ax = plt.subplots(figsize=(width, height), dpi=180)
    fig.patch.set_facecolor(WHITE)
    ax.set_facecolor(WHITE)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, title, body="", *, fill=PAPER, edge=LINE,
        title_color=INK, body_color=MUTED, title_size=12, body_size=9,
        radius=0.018, align="center", title_frac=0.64, body_frac=0.32):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.012,rounding_size={radius * 100}",
        linewidth=1.2, edgecolor=edge, facecolor=fill,
        transform=ax.transData,
    )
    ax.add_patch(patch)
    tx = x + w / 2 if align == "center" else x + 2.2
    ha = "center" if align == "center" else "left"
    if body:
        ax.text(tx, y + h * title_frac, title, ha=ha, va="center", fontsize=title_size,
                color=title_color, fontweight="bold")
        ax.text(tx, y + h * body_frac, body, ha=ha, va="center", fontsize=body_size,
                color=body_color, linespacing=1.45)
    else:
        ax.text(tx, y + h / 2, title, ha=ha, va="center", fontsize=title_size,
                color=title_color, fontweight="bold")
    return patch


def arrow(ax, x1, y1, x2, y2, *, color=TEAL, text=None, rad=0.0, lw=1.7):
    ax.annotate(
        "", xy=(x2, y2), xytext=(x1, y1),
        arrowprops=dict(arrowstyle="-|>", color=color, lw=lw,
                        shrinkA=2, shrinkB=2,
                        connectionstyle=f"arc3,rad={rad}"),
    )
    if text:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 2.3, text,
                ha="center", va="bottom", fontsize=8.5, color=MUTED,
                bbox=dict(facecolor=WHITE, edgecolor="none", pad=0.8))


def save(fig, name: str) -> None:
    fig.savefig(ASSETS / name, bbox_inches="tight", pad_inches=0.12,
                facecolor=fig.get_facecolor())
    plt.close(fig)


def architecture() -> None:
    fig, ax = canvas(12.8, 4.5)
    ax.text(2, 94, "同源入口，前后端解耦；PostgreSQL 是唯一权威业务存储",
            fontsize=16, fontweight="bold", color=INK, va="top")
    ax.text(2, 85, "浏览器不连接数据库，也不提交任意 SQL；权限和业务规则由后端执行。",
            fontsize=10, color=MUTED, va="top")
    box(ax, 2, 43, 18, 25, "React 19 + Vite", "7类业务视图\n筛选 / 分页 / 表单 / 时间线", fill=TEAL_LIGHT, edge=TEAL)
    box(ax, 27, 43, 17, 25, "Nginx", "静态文件 + SPA 回退\n/api/v1 原路径反代", fill=PAPER)
    box(ax, 51, 43, 20, 25, "Flask RESTful", "JWT + 项目级角色\n参数校验 / 事务 / 文件边界", fill=PAPER)
    box(ax, 78, 43, 20, 25, "PostgreSQL 17", "17张业务与权限等表\n约束 / 触发器 / 索引 / 视图", fill=TEAL_LIGHT, edge=TEAL)
    arrow(ax, 20, 55.5, 27, 55.5, text="HTTP")
    arrow(ax, 44, 55.5, 51, 55.5, text="/api/v1")
    arrow(ax, 71, 55.5, 78, 55.5, text="psycopg 参数化 SQL")
    box(ax, 15, 10, 70, 17, "部署证据的边界",
        "Compose 已实测三服务健康、Nginx 路由、初始化重跑与重启持久化。\n前端生产构建通过，但登录后的浏览器业务流程尚未验收。",
        fill=ORANGE_LIGHT, edge=ORANGE, title_color=ORANGE, title_size=11, body_size=8.5,
        title_frac=0.76, body_frac=0.29)
    save(fig, "architecture.png")


def data_boundary() -> None:
    fig, ax = canvas(12.8, 6.1)
    ax.text(2, 95, "真实 ENA 元数据与教学模拟记录，分栏也分字段",
            fontsize=16, fontweight="bold", color=INK, va="top")
    box(ax, 2, 22, 46, 62, "公开来源：public_ena",
        "ENA Portal API 原始响应 331 条 run 记录\n按研究内 sample_accession 排序选取\n\n3 个研究 · 36 个样本 · 48 条测序记录\n48 次文库制备 · 60 条远程 FASTQ 元数据\n\n保存请求 URL、访问时间和双 SHA-256\n远程 FASTQ 内容没有下载到本地",
        fill=TEAL_LIGHT, edge=TEAL, title_color=TEAL_DARK,
        title_size=14, body_size=9.2, align="left", title_frac=0.80, body_frac=0.36)
    box(ax, 52, 22, 46, 62, "本地构造：teaching_simulation",
        "12 次演示分析运行 · 3 个流程版本\n32 条 QC 测量 · 27 条状态事件\n3 个本地小型结果文件\n\n运行参数、状态、失败原因与审核用于演示\n系统只登记元数据和已有小文件\n不执行 HPC 调度或真实组学分析\n\nsample 本体仍为 ENA；其本地 QC 单独标源",
        fill=ORANGE_LIGHT, edge=ORANGE, title_color=ORANGE,
        title_size=14, body_size=9.2, align="left", title_frac=0.80, body_frac=0.36)
    ax.text(50, 12, "统一判别字段：record_origin；样本当前 QC 另用 qc_record_origin。",
            ha="center", fontsize=10.5, color=INK, fontweight="bold")
    ax.text(50, 5, "模拟记录不是‘假 ENA 数据’，也不进入真实样本数量统计。",
            ha="center", fontsize=9.5, color=MUTED)
    save(fig, "data_boundary.png")


def er_core() -> None:
    fig, ax = canvas(13.2, 7.7)
    ax.text(2, 96, "核心 ER：按生命周期拆实体，用显式关系保留证据",
            fontsize=16, fontweight="bold", color=INK, va="top")
    box(ax, 2, 68, 15, 14, "PROJECT", "项目")
    box(ax, 23, 68, 18, 14, "PROJECT_SAMPLE", "项目—样本关系")
    box(ax, 47, 68, 14, 14, "SAMPLE", "生物样本")
    box(ax, 67, 68, 14, 14, "LIBRARY_PREP", "一次文库制备")
    box(ax, 86, 68, 12, 14, "SEQ_RUN", "一次测序运行")
    arrow(ax, 17, 75, 23, 75, text="1 : n")
    arrow(ax, 41, 75, 47, 75, text="n : 1")
    arrow(ax, 61, 75, 67, 75, text="1 : n")
    arrow(ax, 81, 75, 86, 75, text="1 : n")

    box(ax, 47, 43, 14, 13, "FILE_SAMPLE", "文件—样本关系")
    box(ax, 23, 43, 15, 13, "DATA_FILE", "文件元数据")
    arrow(ax, 47, 49.5, 38, 49.5, text="n : 1")
    arrow(ax, 54, 68, 54, 56, text="1 : n")

    box(ax, 47, 16, 19, 16, "ANALYSIS_RUN", "一次分析尝试\n含参数 / 状态 / 重试父指针", fill=TEAL_LIGHT, edge=TEAL)
    box(ax, 73, 17, 18, 14, "WORKFLOW_VERSION", "不可变流程定义版本", title_size=10)
    box(ax, 20, 16, 17, 15, "RUN_INPUT / OUTPUT", "多输入 · 多输出", title_size=10)
    box(ax, 73, 43, 18, 13, "STATUS_EVENT", "追加式状态历史")
    arrow(ax, 32, 75, 47, 29, text="复合 FK 限定项目内样本", rad=-0.06)
    arrow(ax, 73, 24, 66, 24, text="1 : n")
    arrow(ax, 47, 24, 37, 24, text="1 : n")
    arrow(ax, 28, 43, 28, 31, text="文件可复用")
    arrow(ax, 66, 28, 73, 46, text="1 : n", rad=0.1)
    ax.text(2, 5,
            "另含用户/成员、QC、导入批次与拒绝明细；共17张业务、权限及导入表，另有迁移表和2个普通视图。",
            fontsize=9.5, color=MUTED, va="bottom")
    save(fig, "er_core.png")


def provenance() -> None:
    fig, ax = canvas(12.8, 5.4)
    ax.text(2, 95, "Q06 实测：从演示输出反查样本、流程、参数和真实输入元数据",
            fontsize=15.5, fontweight="bold", color=INK, va="top")
    box(ax, 2, 47, 19, 25, "输出文件 #61", "demo_variant_call.vcf\nSHA256 · 240 B\nteaching_simulation", fill=ORANGE_LIGHT, edge=ORANGE, title_color=ORANGE)
    box(ax, 27, 47, 20, 25, "分析运行 #1", "DEMO-PRJDB3559-succeeded\nvariant-call · succeeded", fill=PAPER)
    box(ax, 53, 66, 22, 20, "流程版本", "variant-call 1.1.0\ndefinition_checksum 唯一", fill=PAPER)
    box(ax, 53, 13, 22, 20, "ENA 样本", "SAMD00026859\nArabidopsis thaliana", fill=TEAL_LIGHT, edge=TEAL)
    box(ax, 81, 47, 17, 25, "输入文件 #37", "DRR031036.fastq.gz\nMD5 · 远程引用\npublic_ena", fill=TEAL_LIGHT, edge=TEAL)
    arrow(ax, 21, 59.5, 27, 59.5, color=ORANGE)
    arrow(ax, 47, 62, 53, 75)
    arrow(ax, 47, 50, 53, 25)
    arrow(ax, 47, 59.5, 81, 59.5, text="run_input")
    ax.text(25, 23, "parameters = { reference: simulated_reference_v1,\nmin_mapping_quality: 20, threads: 2 }",
            ha="center", va="center", fontsize=8.2, color=INK, family="monospace",
            bbox=dict(boxstyle="round,pad=0.55", facecolor=PAPER, edgecolor=LINE))
    ax.text(50, 4, "这条链证明元数据关联可追溯；它不证明真实变异分析已经执行。",
            ha="center", fontsize=10.5, color=ORANGE, fontweight="bold")
    save(fig, "provenance.png")


def execution_plans() -> None:
    p01 = [0.036, 0.029, 0.028]
    p02 = [0.018, 0.013, 0.013]
    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.4), dpi=180)
    fig.patch.set_facecolor(WHITE)
    for ax, values, title, subtitle, color in [
        (axes[0], p01, "P01 · 项目样本筛选", "9行；28个 shared hit blocks", TEAL),
        (axes[1], p02, "P02 · 项目失败运行列表", "1行；实际选择 idx_analysis_review", ORANGE),
    ]:
        bars = ax.bar([1, 2, 3], values, color=color, width=0.58)
        ax.set_xticks([1, 2, 3], ["第1次", "第2次", "第3次"])
        ax.set_ylim(0, max(values) * 1.35)
        ax.set_ylabel("根节点 Actual Total Time（ms）", fontsize=9)
        ax.set_title(title, loc="left", fontsize=13, fontweight="bold", color=INK, pad=22)
        ax.text(0, 1.03, subtitle, transform=ax.transAxes, fontsize=9, color=MUTED)
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.tick_params(axis="y", labelsize=8, length=0)
        ax.tick_params(axis="x", labelsize=9, length=0)
        for bar, value in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, value + max(values) * 0.035,
                    f"{value:.3f}", ha="center", fontsize=9, color=INK)
    fig.text(0.06, 0.01,
             "PostgreSQL 17.11 / Windows / 20逻辑CPU；同一连接三次只读执行，未强制索引，后续共享缓冲区可能已预热。小数据微秒级结果不是基准测试。",
             fontsize=8.5, color=MUTED)
    fig.tight_layout(rect=[0.03, 0.08, 0.98, 0.96], w_pad=3)
    save(fig, "execution_plans.png")


def make_assets() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    configure_fonts()
    architecture()
    data_boundary()
    er_core()
    provenance()
    execution_plans()
    for name in ["architecture.png", "data_boundary.png", "er_core.png", "provenance.png", "execution_plans.png"]:
        print(f"asset: {(ASSETS / name).relative_to(ROOT).as_posix()}")


def render() -> None:
    env = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="seqtrack-render-") as cache:
        env["QUARTO_CACHE_DIR"] = str(Path(cache) / "quarto")
        env["MPLCONFIGDIR"] = str(Path(cache) / "matplotlib")
        for script in ["render_report.py", "render_slides.py"]:
            subprocess.run([sys.executable, str(ROOT / "scripts" / script)], cwd=ROOT, env=env, check=True)


def check() -> None:
    import fitz

    expectations = {
        DOCS / "report.pdf": ["郑诗霏", "524031910063", "idx_analysis_project_recent", "141", "恢复", "局限", "seqtrack_app"],
        DOCS / "slides.pdf": ["郑诗霏", "524031910063", "200", "409", "141", "115", "Compose"],
    }
    for path, needles in expectations.items():
        doc = fitz.open(path)
        text = "\n".join(page.get_text() for page in doc)
        missing = [needle for needle in needles if needle not in text]
        if missing:
            raise AssertionError(f"{path.name}: missing PDF text {missing}")
        if path.name == "slides.pdf" and not 10 <= len(doc) <= 14:
            raise AssertionError(f"slides.pdf has {len(doc)} pages, expected 10–14")
        if not text.strip():
            raise AssertionError(f"{path.name}: no text layer")
        print(f"pdf: {path.relative_to(ROOT).as_posix()} | pages={len(doc)} | text_chars={len(text)}")

    pptx_path = DOCS / "slides.pptx"
    if pptx_path.exists():
        from pptx import Presentation

        presentation = Presentation(pptx_path)
        if not 10 <= len(presentation.slides) <= 14:
            raise AssertionError(f"slides.pptx has {len(presentation.slides)} slides")
        text_shapes = 0
        all_text = []
        for slide in presentation.slides:
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    text = shape.text.strip()
                    if text:
                        text_shapes += 1
                        all_text.append(text)
                if getattr(shape, "has_table", False):
                    all_text.extend(cell.text for row in shape.table.rows for cell in row.cells)
        joined = "\n".join(all_text)
        for needle in ["郑诗霏", "524031910063", "200", "409", "141", "115", "Compose", "007", "105,418", "0.013"]:
            if needle not in joined:
                raise AssertionError(f"slides.pptx missing editable text: {needle}")
        if text_shapes < 40:
            raise AssertionError("slides.pptx does not contain enough native editable text shapes")
        print(f"pptx: {pptx_path.relative_to(ROOT).as_posix()} | slides={len(presentation.slides)} | editable_text_shapes={text_shapes}")
    else:
        print("pptx: not present; skipped editable-PPTX check")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render and verify SeqTrack report and slides")
    parser.add_argument("--assets-only", action="store_true", help="Generate diagrams without rendering PDFs")
    parser.add_argument("--check-only", action="store_true", help="Check existing PDF/PPTX deliverables")
    args = parser.parse_args()
    if args.check_only:
        check()
        return
    make_assets()
    if not args.assets_only:
        render()
        check()


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
