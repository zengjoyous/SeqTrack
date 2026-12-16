from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.types.json import Jsonb
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def admin_url() -> str:
    url = os.environ.get("ADMIN_DATABASE_URL")
    if not url:
        raise RuntimeError("ADMIN_DATABASE_URL is required")
    return url


def migrate(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    conn.commit()
    applied = {
        row["version"]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for path in sorted((ROOT / "database" / "migrations").glob("*.sql")):
        if path.name in applied:
            continue
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO schema_migrations(version) VALUES (%s)", (path.name,)
            )

    grant_app_privileges(conn, os.environ.get("APP_DB_USER", "seqtrack_app"))


# What the API actually writes. Everything else is read-only for the runtime account:
# history tables cannot be edited or deleted even with the application's own password.
APP_INSERT = (
    "analysis_run", "run_input", "run_output", "status_event", "data_file", "file_sample",
    "qc_measurement", "app_user", "project", "project_membership", "project_sample",
)
APP_UPDATE = {
    "analysis_run": ("status", "started_at", "finished_at", "failure_reason", "row_version",
                     "review_status", "reviewed_by", "reviewed_at", "review_note"),
    "sample": ("qc_status", "qc_record_origin", "updated_at"),
    "app_user": ("display_name", "lab_title", "research_focus", "system_role", "is_active",
                 "password_hash", "updated_at"),
    "project_membership": ("role", "granted_by", "updated_at"),
}
APP_DELETE = ("project_membership",)


def grant_app_privileges(conn, role_name: str) -> None:
    role = sql.Identifier(role_name)
    with conn.transaction():
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(role))
        for table in APP_INSERT:
            conn.execute(sql.SQL("GRANT INSERT ON {} TO {}").format(sql.Identifier(table), role))
        for table, columns in APP_UPDATE.items():
            conn.execute(
                sql.SQL("GRANT UPDATE ({}) ON {} TO {}").format(
                    sql.SQL(", ").join(map(sql.Identifier, columns)), sql.Identifier(table), role
                )
            )
        for table in APP_DELETE:
            conn.execute(sql.SQL("GRANT DELETE ON {} TO {}").format(sql.Identifier(table), role))
        conn.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(role))


def nonempty(value):
    return value if value not in (None, "") else None


def validate_ena_record(row: dict) -> dict:
    required = (
        "run_accession",
        "experiment_accession",
        "study_accession",
        "study_title",
        "sample_accession",
        "scientific_name",
        "tax_id",
        "library_strategy",
        "library_layout",
    )
    missing = [field for field in required if not row.get(field)]
    if missing:
        raise ValueError(f"missing required fields: {', '.join(missing)}")
    if row["library_layout"] not in ("SINGLE", "PAIRED"):
        raise ValueError(f"unsupported library_layout: {row['library_layout']}")

    paths = [item for item in row.get("fastq_ftp", "").split(";") if item]
    md5s = [item for item in row.get("fastq_md5", "").split(";") if item]
    sizes = [item for item in row.get("fastq_bytes", "").split(";") if item]
    if not paths:
        raise ValueError("FASTQ metadata is absent")
    if md5s and len(md5s) != len(paths):
        raise ValueError("fastq_md5 count differs from fastq_ftp count")
    if sizes and len(sizes) != len(paths):
        raise ValueError("fastq_bytes count differs from fastq_ftp count")

    first_public = row.get("first_public")
    return {
        **row,
        "tax_id": int(row["tax_id"]),
        "first_public": date.fromisoformat(first_public) if first_public else None,
        "paths": paths,
        "md5s": md5s,
        "sizes": sizes,
    }


def import_snapshot(conn) -> dict:
    manifest_path = ROOT / "data" / "raw" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_path = ROOT / manifest["raw_file"]
    subset_path = ROOT / manifest["subset_file"]
    if digest(raw_path) != manifest["raw_sha256"]:
        raise ValueError("ENA raw snapshot checksum mismatch")
    if digest(subset_path) != manifest["subset_sha256"]:
        raise ValueError("ENA subset checksum mismatch")
    records = json.loads(subset_path.read_text(encoding="utf-8"))

    batch_values = (
        manifest["source_name"],
        Jsonb(manifest["request_urls"]),
        manifest["accessed_at"],
        manifest.get("release_version"),
        manifest["raw_sha256"],
        manifest["subset_sha256"],
        len(records),
        "running",
    )
    try:
        with conn.transaction():
            batch = conn.execute(
                """
                INSERT INTO import_batch(
                    source_name, request_urls, accessed_at, release_version,
                    raw_sha256, subset_sha256, input_count, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING import_batch_id
                """,
                batch_values,
            ).fetchone()
            batch_id = batch["import_batch_id"]
            inserted = duplicates = rejected = 0

            for raw_record in records:
                identifier = raw_record.get("run_accession")
                try:
                    row = validate_ena_record(raw_record)
                except (ValueError, TypeError) as exc:
                    rejected += 1
                    conn.execute(
                        """
                        INSERT INTO import_rejection(import_batch_id, record_identifier, reason, raw_record)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (batch_id, identifier, str(exc), Jsonb(raw_record)),
                    )
                    continue

                project = conn.execute(
                    """
                    INSERT INTO project(accession, title, description, record_origin)
                    VALUES (%s, %s, %s, 'public_ena')
                    ON CONFLICT (accession) DO NOTHING
                    RETURNING project_id
                    """,
                    (
                        row["study_accession"],
                        row["study_title"],
                        "Public ENA study metadata. Local analysis overlays are separately marked as teaching simulations.",
                    ),
                ).fetchone()
                if project is None:
                    project = conn.execute(
                        "SELECT project_id FROM project WHERE accession = %s",
                        (row["study_accession"],),
                    ).fetchone()
                project_id = project["project_id"]

                sample = conn.execute(
                    """
                    INSERT INTO sample(
                        external_namespace, external_accession, sample_alias, sample_title,
                        scientific_name, tax_id, collection_date, country, record_origin
                    ) VALUES ('ENA', %s, %s, %s, %s, %s, %s, %s, 'public_ena')
                    ON CONFLICT (external_namespace, external_accession) DO NOTHING
                    RETURNING sample_id
                    """,
                    (
                        row["sample_accession"],
                        nonempty(row.get("sample_alias")),
                        nonempty(row.get("sample_title")),
                        row["scientific_name"],
                        row["tax_id"],
                        nonempty(row.get("collection_date")),
                        nonempty(row.get("country")),
                    ),
                ).fetchone()
                if sample is None:
                    sample = conn.execute(
                        """
                        SELECT sample_id FROM sample
                        WHERE external_namespace = 'ENA' AND external_accession = %s
                        """,
                        (row["sample_accession"],),
                    ).fetchone()
                sample_id = sample["sample_id"]
                conn.execute(
                    "INSERT INTO project_sample(project_id, sample_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (project_id, sample_id),
                )

                library = conn.execute(
                    """
                    INSERT INTO library_prep(
                        sample_id, experiment_accession, library_strategy,
                        library_layout, record_origin
                    ) VALUES (%s, %s, %s, %s, 'public_ena')
                    ON CONFLICT (experiment_accession) DO NOTHING
                    RETURNING library_id
                    """,
                    (
                        sample_id,
                        row["experiment_accession"],
                        row["library_strategy"],
                        row["library_layout"],
                    ),
                ).fetchone()
                if library is None:
                    library = conn.execute(
                        "SELECT library_id FROM library_prep WHERE experiment_accession = %s",
                        (row["experiment_accession"],),
                    ).fetchone()

                sequencing = conn.execute(
                    """
                    INSERT INTO sequencing_run(
                        library_id, run_accession, instrument_platform,
                        instrument_model, first_public, status, record_origin
                    ) VALUES (%s, %s, %s, %s, %s, 'completed', 'public_ena')
                    ON CONFLICT (run_accession) DO NOTHING
                    RETURNING sequencing_run_id
                    """,
                    (
                        library["library_id"],
                        row["run_accession"],
                        nonempty(row.get("instrument_platform")),
                        nonempty(row.get("instrument_model")),
                        row["first_public"],
                    ),
                ).fetchone()
                if sequencing is None:
                    duplicates += 1
                    sequencing = conn.execute(
                        "SELECT sequencing_run_id FROM sequencing_run WHERE run_accession = %s",
                        (row["run_accession"],),
                    ).fetchone()
                else:
                    inserted += 1

                for index, remote_path in enumerate(row["paths"]):
                    uri = f"https://{remote_path}"
                    file_name = remote_path.rsplit("/", 1)[-1]
                    md5 = row["md5s"][index].lower() if row["md5s"] else None
                    size = int(row["sizes"][index]) if row["sizes"] else None
                    data_file = conn.execute(
                        """
                        INSERT INTO data_file(
                            file_name, storage_uri, file_format, size_bytes,
                            checksum_algorithm, checksum_value, is_remote, record_origin,
                            sequencing_run_id
                        ) VALUES (%s, %s, 'FASTQ', %s, %s, %s, TRUE, 'public_ena', %s)
                        ON CONFLICT (storage_uri) DO NOTHING
                        RETURNING file_id
                        """,
                        (
                            file_name,
                            uri,
                            size,
                            "MD5" if md5 else None,
                            md5,
                            sequencing["sequencing_run_id"],
                        ),
                    ).fetchone()
                    if data_file is None:
                        data_file = conn.execute(
                            "SELECT file_id FROM data_file WHERE storage_uri = %s", (uri,)
                        ).fetchone()
                    conn.execute(
                        "INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (data_file["file_id"], sample_id),
                    )

            conn.execute(
                """
                UPDATE import_batch SET
                    inserted_count = %s, duplicate_count = %s, updated_count = 0,
                    rejected_count = %s, status = 'succeeded'
                WHERE import_batch_id = %s
                """,
                (inserted, duplicates, rejected, batch_id),
            )
        return {
            "import_batch_id": batch_id,
            "input": len(records),
            "inserted": inserted,
            "duplicates": duplicates,
            "updated": 0,
            "rejected": rejected,
        }
    except Exception as exc:
        with conn.transaction():
            failed = conn.execute(
                """
                INSERT INTO import_batch(
                    source_name, request_urls, accessed_at, release_version,
                    raw_sha256, subset_sha256, input_count, rejected_count, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 'failed')
                RETURNING import_batch_id
                """,
                (*batch_values[:-2], len(records)),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO import_rejection(import_batch_id, record_identifier, reason, raw_record)
                VALUES (%s, 'BATCH', %s, %s)
                """,
                (
                    failed["import_batch_id"],
                    str(exc),
                    Jsonb({"error_type": type(exc).__name__}),
                ),
            )
        raise


WORKFLOWS = {
    ("variant-call", "1.0.0"): {
        "steps": ["align", "call", "filter"],
        "parameter_schema": {
            "reference": {"type": "string"},
            "min_mapping_quality": {"type": "integer", "minimum": 0, "maximum": 60},
            "threads": {"type": "integer", "minimum": 1, "maximum": 16},
        },
        "required": ["reference"],
        "outputs": [
            {"role": "variants", "required": True},
            {"role": "qc_summary", "required": False},
            {"role": "report", "required": False},
        ],
    },
    ("variant-call", "1.1.0"): {
        "steps": ["trim", "align", "call", "annotate"],
        "parameter_schema": {
            "reference": {"type": "string"},
            "min_mapping_quality": {"type": "integer", "minimum": 0, "maximum": 60},
            "threads": {"type": "integer", "minimum": 1, "maximum": 16},
        },
        "required": ["reference"],
        "outputs": [
            {"role": "variants", "required": True},
            {"role": "qc_summary", "required": False},
            {"role": "report", "required": False},
        ],
    },
    ("rna-quant", "1.0.0"): {
        "steps": ["align", "count", "normalize"],
        "parameter_schema": {
            "reference_annotation": {"type": "string"},
            "strandedness": {"type": "string", "enum": ["none", "forward", "reverse"]},
            "threads": {"type": "integer", "minimum": 1, "maximum": 16},
        },
        "required": ["reference_annotation", "strandedness"],
        "outputs": [
            {"role": "gene_counts", "required": True},
            {"role": "qc_summary", "required": False},
            {"role": "report", "required": False},
        ],
    },
}

# Built-in pipelines that really execute (backend/app/pipelines.py).
BUILTIN_WORKFLOWS = {
    ("fastq-qc", "1.0.0"): {
        "engine": "fastq_qc",
        "steps": ["parse FASTQ", "per-base quality", "GC and Q30", "summary"],
        "input_formats": ["FASTQ"],
        "parameter_schema": {
            "min_q30_rate": {"type": "integer", "minimum": 0, "maximum": 100},
            "min_reads": {"type": "integer", "minimum": 1, "maximum": 100000000},
        },
        "required": [],
        "defaults": {"min_q30_rate": 80, "min_reads": 100},
        "outputs": [
            {"role": "qc_summary", "file": "fastq_qc_summary.json", "required": True},
            {"role": "per_base_quality", "file": "per_base_quality.tsv", "required": True},
        ],
    },
    ("vcf-stats", "1.0.0"): {
        "engine": "vcf_stats",
        "steps": ["parse VCF", "classify alleles", "Ti/Tv", "per-contig counts"],
        "input_formats": ["VCF"],
        "parameter_schema": {"min_qual": {"type": "integer", "minimum": 0, "maximum": 10000}},
        "required": [],
        "defaults": {"min_qual": 30},
        "outputs": [
            {"role": "variant_summary", "file": "vcf_summary.json", "required": True},
            {"role": "variants_per_contig", "file": "variants_per_contig.tsv", "required": True},
        ],
    },
    ("count-summary", "1.0.0"): {
        "engine": "count_summary",
        "steps": ["parse matrix", "library size", "detected genes", "CPM"],
        "input_formats": ["TSV", "CSV"],
        "parameter_schema": {"min_count": {"type": "integer", "minimum": 0, "maximum": 1000000}},
        "required": [],
        "defaults": {"min_count": 10},
        "outputs": [
            {"role": "library_sizes", "file": "library_sizes.tsv", "required": True},
            {"role": "cpm_matrix", "file": "cpm_matrix.tsv", "required": True},
            {"role": "count_summary", "file": "count_summary.json", "required": False},
        ],
    },
}

# A small bioinformatics lab. Everyone signs in with SEED_LAB_PASSWORD.
# Project roles: maintainer can write, viewer can only read.
LAB_MEMBERS = [
    # (username, name, lab title, research focus, system role, project roles)
    # System role: admin creates accounts and may manage any project's members.
    # Project roles: owner reviews results and manages members > maintainer writes > viewer reads.
    ("wangjh", "王建华", "PI，教授", "植物免疫与表观调控；确定课题方向、新建课题项目，审核分析结果", "pi",
     {"PRJDB3559": "owner", "PRJNA392312": "owner", "PRJDB2980": "owner"}),
    ("limin", "李敏", "博士后", "拟南芥茉莉酸与水杨酸信号互作；PRJDB3559 课题负责人", "member",
     {"PRJDB3559": "owner", "PRJNA392312": "viewer"}),
    ("zhangyu", "张宇", "博士研究生（三年级）", "酵母 tRNA 修饰与翻译调控；PRJNA392312 课题负责人", "member",
     {"PRJNA392312": "owner", "PRJDB3559": "viewer"}),
    ("chenxiao", "陈晓", "生物信息工程师", "分析流程开发、数据管理与平台运维；系统管理员，负责 PRJDB2980 合作数据分析", "admin",
     {"PRJDB3559": "maintainer", "PRJNA392312": "maintainer", "PRJDB2980": "maintainer"}),
    ("zhouting", "周婷", "实验技术员", "样本接收、文库制备与上机前质控；登记 QC 和原始数据", "member",
     {"PRJDB3559": "maintainer", "PRJNA392312": "maintainer", "PRJDB2980": "maintainer"}),
    ("liuyang", "刘洋", "硕士研究生（一年级）", "正在学习转录组分析，只读参与 PRJDB3559", "member",
     {"PRJDB3559": "viewer"}),
    ("zhaolei", "赵磊", "合作单位研究员", "耐药大肠杆菌实验进化；外部合作者，只读查看 PRJDB2980", "member",
     {"PRJDB2980": "viewer"}),
]
PROJECT_LEAD = {"PRJDB3559": "limin", "PRJNA392312": "zhangyu", "PRJDB2980": "chenxiao"}
REVIEWER = "wangjh"
QC_TECHNICIAN = "zhouting"


# ---------------------------------------------------------------------------
# Demo case library. Each case is a teaching-simulation scenario that the
# acceptance checklist or the defense asks about; docs/demo_cases.md lists
# them. Cases are keyed by run_label and skipped if already present, so
# re-running the seed is idempotent.
# ---------------------------------------------------------------------------

VARIANT_PARAMS = {"reference": "simulated_reference_v1", "min_mapping_quality": 20, "threads": 2}
RNA_PARAMS = {"reference_annotation": "simulated_annotation_v1", "strandedness": "reverse", "threads": 2}

CASES = [
    # Retry chain: two failures with different causes, third attempt succeeds.
    {
        "project": "PRJDB3559", "label": "CASE-PRJDB3559-retry", "sample_index": 4,
        "workflow": ("variant-call", "1.1.0"), "parameters": VARIANT_PARAMS,
        "attempts": [
            {"status": "failed", "reason": "教学模拟：参考基因组索引版本与流程版本不匹配"},
            {"status": "failed", "reason": "教学模拟：比对步骤内存不足（OOM），作业被调度器终止"},
            {"status": "succeeded", "review": ("approved", "教学模拟：重试后输出完整，审核通过"),
             "outputs": [("case_retry_variants.vcf", "variants", True), ("case_retry_qc.json", "qc_summary", False)]},
        ],
    },
    {
        "project": "PRJDB2980", "label": "CASE-PRJDB2980-retry", "sample_index": 4,
        "workflow": ("variant-call", "1.0.0"), "parameters": VARIANT_PARAMS,
        "attempts": [
            {"status": "failed", "reason": "教学模拟：输入 FASTQ 校验和与登记值不一致"},
            {"status": "succeeded", "review": ("approved", "教学模拟：重新获取输入后结果完整"),
             "outputs": [("case_retry_variants.vcf", "variants", True), ("case_retry_qc.json", "qc_summary", False)]},
        ],
    },
    # Succeeded and waiting for a reviewer: lets the demo exercise the review action.
    {
        "project": "PRJDB3559", "label": "CASE-PRJDB3559-review-pending", "sample_index": 5,
        "workflow": ("variant-call", "1.1.0"), "parameters": {**VARIANT_PARAMS, "threads": 4},
        "attempts": [{"status": "succeeded", "outputs": [
            ("case_review_pending.vcf", "variants", True),
            ("case_review_pending_report.html", "report", False),
        ]}],
    },
    {
        "project": "PRJDB2980", "label": "CASE-PRJDB2980-review-pending", "sample_index": 5,
        "workflow": ("variant-call", "1.0.0"), "parameters": VARIANT_PARAMS,
        "attempts": [{"status": "succeeded", "outputs": [("case_review_pending.vcf", "variants", True)]}],
    },
    {
        "project": "PRJNA392312", "label": "CASE-PRJNA392312-review-pending", "sample_index": 4,
        "workflow": ("rna-quant", "1.0.0"), "parameters": RNA_PARAMS,
        "attempts": [{"status": "succeeded", "outputs": [("case_review_pending_counts.tsv", "gene_counts", True)]}],
    },
    # Succeeded technically but rejected by the reviewer: success != accepted.
    {
        "project": "PRJDB3559", "label": "CASE-PRJDB3559-review-rejected", "sample_index": 6,
        "workflow": ("variant-call", "1.1.0"), "parameters": {**VARIANT_PARAMS, "min_mapping_quality": 0},
        "attempts": [{"status": "succeeded", "review": ("rejected", "教学模拟：min_mapping_quality=0 导致低质量变异过多，需调整参数后重新登记"),
                      "outputs": [("case_review_rejected.vcf", "variants", True)]}],
    },
    {
        "project": "PRJNA392312", "label": "CASE-PRJNA392312-review-rejected", "sample_index": 5,
        "workflow": ("rna-quant", "1.0.0"), "parameters": {**RNA_PARAMS, "strandedness": "forward"},
        "attempts": [{"status": "succeeded", "review": ("rejected", "教学模拟：链特异性设置与文库类型不符，计数整体偏低"),
                      "outputs": [("case_review_rejected_counts.tsv", "gene_counts", True)]}],
    },
    # Failed with no retry yet: the retry action is available in the demo.
    {
        "project": "PRJNA392312", "label": "CASE-PRJNA392312-awaiting-retry", "sample_index": 6,
        "workflow": ("rna-quant", "1.0.0"), "parameters": RNA_PARAMS,
        "attempts": [{"status": "failed", "reason": "教学模拟：注释文件 GTF 与参考版本不一致"}],
    },
]

# Extra sample-level QC metrics (teaching simulation). Thresholds are part
# of the case definition so the judged status is explainable.
EXTRA_QC = [
    ("q30_rate", "%", lambda i: round(78 + (i * 13) % 20 + 0.4, 1), lambda v: "passed" if v >= 85 else ("warning" if v >= 80 else "failed")),
    ("duplication_rate", "%", lambda i: round(4 + (i * 11) % 28 + 0.3, 1), lambda v: "passed" if v <= 20 else "warning"),
]


def seed_cases(conn, lead: dict, reviewer_id: int, qc_id: int, workflow_ids: dict, register_result) -> None:
    for case in CASES:
        project = conn.execute(
            "SELECT project_id FROM project WHERE accession = %s", (case["project"],)
        ).fetchone()
        if project is None:
            continue
        if conn.execute(
            "SELECT 1 FROM analysis_run WHERE project_id = %s AND run_label = %s",
            (project["project_id"], case["label"]),
        ).fetchone():
            continue
        sample = conn.execute(
            """
            SELECT s.sample_id FROM sample s
            JOIN project_sample ps ON ps.sample_id = s.sample_id
            WHERE ps.project_id = %s
            ORDER BY s.external_accession OFFSET %s LIMIT 1
            """,
            (project["project_id"], case["sample_index"]),
        ).fetchone()
        inputs = conn.execute(
            """
            SELECT df.file_id FROM data_file df
            JOIN file_sample fs ON fs.file_id = df.file_id
            WHERE fs.sample_id = %s AND df.file_format = 'FASTQ'
            ORDER BY df.file_id LIMIT 2
            """,
            (sample["sample_id"],),
        ).fetchall()
        if not inputs:
            raise RuntimeError(f"case {case['label']}: sample has no FASTQ metadata")

        parent_id = None
        actor_id = lead[case["project"]]
        attempts = case["attempts"]
        # Space attempts out in time so the timeline reads like real history.
        hours_ago = 6 * len(attempts) + 2
        for number, attempt in enumerate(attempts):
            label = case["label"] if number == 0 else f"{case['label']}-R{number}"
            created = f"{hours_ago} hours"
            started = f"{hours_ago - 1} hours"
            finished = f"{hours_ago - 3} hours"
            run_id = conn.execute(
                """
                INSERT INTO analysis_run(
                    project_id, sample_id, run_label, workflow_version_id,
                    parameters, created_by, retry_of_run_id, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, now() - %s::interval)
                RETURNING analysis_run_id
                """,
                (
                    project["project_id"], sample["sample_id"], label,
                    workflow_ids[case["workflow"]], Jsonb(case["parameters"]),
                    actor_id, parent_id, created,
                ),
            ).fetchone()["analysis_run_id"]
            note = f"教学模拟：重试失败运行 {parent_id}；原记录保持不变" if parent_id else "教学模拟案例运行已登记"
            conn.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note, event_at)
                VALUES (%s, NULL, 'created', %s, %s, now() - %s::interval)
                """,
                (run_id, actor_id, note, created),
            )
            for item in inputs:
                conn.execute(
                    "INSERT INTO run_input(analysis_run_id, file_id, input_role) VALUES (%s, %s, 'reads')",
                    (run_id, item["file_id"]),
                )
            conn.execute(
                "UPDATE analysis_run SET status = 'running', started_at = now() - %s::interval WHERE analysis_run_id = %s",
                (started, run_id),
            )
            conn.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note, event_at)
                VALUES (%s, 'created', 'running', %s, '教学模拟运行已启动', now() - %s::interval)
                """,
                (run_id, actor_id, started),
            )
            if attempt["status"] == "failed":
                conn.execute(
                    """
                    UPDATE analysis_run SET status = 'failed', finished_at = now() - %s::interval,
                        failure_reason = %s WHERE analysis_run_id = %s
                    """,
                    (finished, attempt["reason"], run_id),
                )
                conn.execute(
                    """
                    INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note, event_at)
                    VALUES (%s, 'running', 'failed', %s, %s, now() - %s::interval)
                    """,
                    (run_id, actor_id, attempt["reason"], finished),
                )
            else:
                for file_name, role, required in attempt["outputs"]:
                    file_id = register_result(case["project"], file_name, sample["sample_id"])
                    conn.execute(
                        """
                        INSERT INTO run_output(analysis_run_id, file_id, output_role, is_required)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (run_id, file_id, role, required),
                    )
                conn.execute(
                    "UPDATE analysis_run SET status = 'succeeded', finished_at = now() - %s::interval WHERE analysis_run_id = %s",
                    (finished, run_id),
                )
                conn.execute(
                    """
                    INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note, event_at)
                    VALUES (%s, 'running', 'succeeded', %s, '教学模拟：输出文件与成功状态同一事务登记', now() - %s::interval)
                    """,
                    (run_id, actor_id, finished),
                )
                if attempt.get("review"):
                    decision, review_note = attempt["review"]
                    conn.execute(
                        """
                        UPDATE analysis_run SET review_status = %s, reviewed_by = %s,
                            reviewed_at = now() - %s::interval, review_note = %s
                        WHERE analysis_run_id = %s
                        """,
                        (decision, reviewer_id, f"{max(hours_ago - 4, 0)} hours", review_note, run_id),
                    )
            parent_id = run_id
            hours_ago -= 6

    samples = conn.execute(
        """
        SELECT DISTINCT s.sample_id, s.external_accession FROM sample s
        JOIN project_sample ps ON ps.sample_id = s.sample_id
        WHERE s.qc_status <> 'not_assessed'
        ORDER BY s.external_accession
        """
    ).fetchall()
    for index, sample in enumerate(samples):
        for metric, unit, value_of, judge in EXTRA_QC:
            value = value_of(index)
            conn.execute(
                """
                INSERT INTO qc_measurement(sample_id, metric_name, metric_value, unit,
                    qc_status, measured_by, record_origin)
                SELECT %s, %s, %s, %s, %s, %s, 'teaching_simulation'
                WHERE NOT EXISTS (
                    SELECT 1 FROM qc_measurement WHERE sample_id = %s AND metric_name = %s
                        AND record_origin = 'teaching_simulation'
                )
                """,
                (sample["sample_id"], metric, value, unit, judge(value), qc_id, sample["sample_id"], metric),
            )


# ---------------------------------------------------------------------------
# Uploaded example files and pipeline runs that are really executed.
# Files come from data/upload_examples (format-correct, synthetic content) and
# go through the same validation, storage and execution code as the API.
# ---------------------------------------------------------------------------

UPLOADS = [
    # (project, sample accession, uploader, file, extra samples linked to the same file)
    ("PRJDB3559", "SAMD00026864", "zhouting", "SAMD00026864_R1.fastq.gz", []),
    ("PRJDB3559", "SAMD00026865", "zhouting", "SAMD00026865_R1_lowq.fastq.gz", []),
    ("PRJDB2980", "SAMD00018702", "zhouting", "SAMD00018702_R1.fastq.gz", []),
    ("PRJDB2980", "SAMD00018702", "zhouting", "SAMD00018702_R2.fastq.gz", []),
    ("PRJDB2980", "SAMD00018702", "chenxiao", "SAMD00018702_aln.sam", []),
    ("PRJDB2980", "SAMD00018702", "chenxiao", "SAMD00018702_aln.bam", []),
    ("PRJDB2980", "SAMD00018702", "chenxiao", "SAMD00018702_calls.vcf", []),
    ("PRJDB2980", "SAMD00018702", "chenxiao", "resistance_targets.bed", []),
    ("PRJDB2980", "SAMD00018702", "chenxiao", "ecoli_mds42_fragment.fa", []),
    ("PRJNA392312", "SAMN07290960", "zhangyu", "PRJNA392312_counts.tsv", ["SAMN07290961", "SAMN07290969", "SAMN07290970"]),
    ("PRJNA392312", "SAMN07290960", "zhangyu", "PRJNA392312_counts.csv", ["SAMN07290961", "SAMN07290969", "SAMN07290970"]),
    ("PRJNA392312", "SAMN07290960", "zhangyu", "sce_genes_subset.gtf", []),
]

PIPELINE_RUNS = [
    # (label, project, sample, actor, workflow, parameters, inputs, execute, review)
    ("PIPE-PRJDB3559-fastq-qc", "PRJDB3559", "SAMD00026864", "limin", ("fastq-qc", "1.0.0"),
     {"min_q30_rate": 70}, ["SAMD00026864_R1.fastq.gz"], True, ("approved", "Q30 与 GC 均正常，可进入定量分析")),
    ("PIPE-PRJDB3559-fastq-qc-lowq", "PRJDB3559", "SAMD00026865", "limin", ("fastq-qc", "1.0.0"),
     {"min_q30_rate": 80}, ["SAMD00026865_R1_lowq.fastq.gz"], True, ("rejected", "Q30 仅约 3%，远低于 80% 阈值，建议该样本重新上机测序")),
    ("PIPE-PRJDB2980-fastq-qc", "PRJDB2980", "SAMD00018702", "chenxiao", ("fastq-qc", "1.0.0"),
     {"min_q30_rate": 55, "min_reads": 500}, ["SAMD00018702_R1.fastq.gz", "SAMD00018702_R2.fastq.gz"], True, None),
    ("PIPE-PRJDB2980-vcf-stats", "PRJDB2980", "SAMD00018702", "chenxiao", ("vcf-stats", "1.0.0"),
     {"min_qual": 30}, ["SAMD00018702_calls.vcf"], True, ("approved", "Ti/Tv 合理，低质量位点已标记")),
    ("PIPE-PRJNA392312-count-summary", "PRJNA392312", "SAMN07290960", "zhangyu", ("count-summary", "1.0.0"),
     {"min_count": 10}, ["PRJNA392312_counts.tsv"], True, None),
    ("PIPE-PRJDB3559-fastq-qc-pending", "PRJDB3559", "SAMD00026864", "limin", ("fastq-qc", "1.0.0"),
     {"min_q30_rate": 70}, ["SAMD00026864_R1.fastq.gz"], False, None),
]


def seed_pipeline_runs(conn, people: dict, workflow_ids: dict) -> None:
    import sys

    sys.path.insert(0, str(ROOT / "backend"))
    from app import api as _api  # noqa: F401  (import order avoids a circular import)
    from app.errors import ApiError
    from app.services.analysis_service import execute_run
    from app.services.upload_service import register_upload, stream_to_incoming

    data_root = Path(os.environ.get("DATA_ROOT") or ROOT / "data").resolve()
    examples = ROOT / "data" / "upload_examples"

    def sample_id(accession: str) -> int:
        return conn.execute("SELECT sample_id FROM sample WHERE external_accession = %s", (accession,)).fetchone()["sample_id"]

    files = {}
    for project, sample, uploader, name, extra in UPLOADS:
        with (examples / project / name).open("rb") as stream:
            temp, sha, size = stream_to_incoming(stream, data_root, 50 * 1024 * 1024)
        uri = f"uploads/{project}/{sha[:12]}_{name}"
        try:
            row = register_upload(conn, data_root=data_root, temp=temp, sha256=sha, size=size, file_name=name,
                                  project_accession=project, sample_id=sample_id(sample), actor_id=people[uploader])
            file_id = row["file_id"]
        except ApiError as error:
            if error.code != "DUPLICATE_UPLOAD":
                raise
            file_id = conn.execute("SELECT file_id FROM data_file WHERE storage_uri = %s", (uri,)).fetchone()["file_id"]
        for other in extra:
            conn.execute("INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (file_id, sample_id(other)))
        files[name] = file_id

    for label, project, sample, actor, workflow, params, inputs, execute, review in PIPELINE_RUNS:
        project_id = conn.execute("SELECT project_id FROM project WHERE accession = %s", (project,)).fetchone()["project_id"]
        if conn.execute("SELECT 1 FROM analysis_run WHERE project_id = %s AND run_label = %s", (project_id, label)).fetchone():
            continue
        run_id = conn.execute(
            """
            INSERT INTO analysis_run(project_id, sample_id, run_label, workflow_version_id, parameters,
                created_by, record_origin)
            VALUES (%s, %s, %s, %s, %s, %s, 'local_pipeline') RETURNING analysis_run_id
            """,
            (project_id, sample_id(sample), label, workflow_ids[workflow], Jsonb(params), people[actor]),
        ).fetchone()["analysis_run_id"]
        conn.execute(
            "INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note) VALUES (%s, NULL, 'created', %s, %s)",
            (run_id, people[actor], "登记内置流程运行"),
        )
        for name in inputs:
            conn.execute("INSERT INTO run_input(analysis_run_id, file_id, input_role) VALUES (%s, %s, %s)",
                         (run_id, files[name], "reads" if "fastq" in name else "input"))
        if not execute:
            continue
        actor_row = {"user_id": people[actor], "display_name": actor}
        run = execute_run(run_id, actor_row, db=conn, data_root=data_root)
        if run["status"] != "succeeded":
            raise RuntimeError(f"seed pipeline {label} did not succeed: {run['failure_reason']}")
        if review:
            conn.execute(
                """
                UPDATE analysis_run SET review_status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s
                WHERE analysis_run_id = %s
                """,
                (review[0], people[REVIEWER], review[1], run_id),
            )



def seed_demo(conn) -> None:
    with conn.transaction():
        password = os.environ.get("SEED_LAB_PASSWORD")
        if not password:
            raise RuntimeError("SEED_LAB_PASSWORD is required for demo seeding")
        password_hash = generate_password_hash(password)
        people = {}
        for username, display_name, title, focus, system_role, roles in LAB_MEMBERS:
            # Accounts and memberships are created once. Re-running init (every
            # "docker compose up") must not undo what admins and owners changed in the app,
            # such as a reset password, a deactivated account or a removed member.
            created = conn.execute(
                """
                INSERT INTO app_user(username, display_name, lab_title, research_focus, system_role, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (username) DO NOTHING
                RETURNING user_id
                """,
                (username, display_name, title, focus, system_role, password_hash),
            ).fetchone()
            people[username] = conn.execute(
                "SELECT user_id FROM app_user WHERE username = %s", (username,)
            ).fetchone()["user_id"]
            if not created:
                continue
            for accession, role in roles.items():
                conn.execute(
                    """
                    INSERT INTO project_membership(project_id, user_id, role)
                    SELECT project_id, %s, %s FROM project WHERE accession = %s
                    ON CONFLICT (project_id, user_id) DO NOTHING
                    """,
                    (people[username], role, accession),
                )
        lead = {accession: people[username] for accession, username in PROJECT_LEAD.items()}
        reviewer_id = people[REVIEWER]
        qc_id = people[QC_TECHNICIAN]

        workflow_ids = {}
        all_workflows = [(key, value, "teaching_simulation") for key, value in WORKFLOWS.items()]
        all_workflows += [(key, value, "builtin_pipeline") for key, value in BUILTIN_WORKFLOWS.items()]
        for (name, version), definition, workflow_origin in all_workflows:
            canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"))
            checksum = hashlib.sha256(canonical.encode()).hexdigest()
            workflow = conn.execute(
                """
                INSERT INTO workflow_version(
                    workflow_name, version, container_image, container_digest,
                    definition_json, definition_checksum, record_origin
                ) VALUES (%s, %s, %s, NULL, %s, %s, %s)
                ON CONFLICT (workflow_name, version) DO NOTHING
                RETURNING workflow_version_id
                """,
                (
                    name,
                    version,
                    f"builtin:seqtrack/{definition['engine']}" if workflow_origin == "builtin_pipeline"
                    else f"local/seqtrack-{name}:{version}",
                    Jsonb(definition),
                    checksum,
                    workflow_origin,
                ),
            ).fetchone()
            if workflow is None:
                workflow = conn.execute(
                    """
                    SELECT workflow_version_id FROM workflow_version
                    WHERE workflow_name = %s AND version = %s
                    """,
                    (name, version),
                ).fetchone()
            workflow_ids[(name, version)] = workflow["workflow_version_id"]

        samples = conn.execute(
            """
            SELECT s.sample_id, s.external_accession, p.accession AS project_accession
            FROM sample s
            JOIN project_sample ps ON ps.sample_id = s.sample_id
            JOIN project p ON p.project_id = ps.project_id
            ORDER BY p.accession, s.external_accession
            """
        ).fetchall()
        for index, sample in enumerate(samples):
            if index % 9 == 0:
                conn.execute(
                    """
                    UPDATE sample SET qc_status = 'not_assessed', qc_record_origin = 'not_assessed',
                        updated_at = now() WHERE sample_id = %s
                    """,
                    (sample["sample_id"],),
                )
                continue
            value = 14 + (index * 7) % 35
            qc_status = "failed" if value < 20 else "passed"
            conn.execute(
                """
                INSERT INTO qc_measurement(
                    sample_id, metric_name, metric_value, unit,
                    qc_status, measured_by, record_origin
                )
                SELECT %s, 'concentration', %s, 'ng/uL', %s, %s, 'teaching_simulation'
                WHERE NOT EXISTS (
                    SELECT 1 FROM qc_measurement
                    WHERE sample_id = %s AND metric_name = 'concentration'
                        AND record_origin = 'teaching_simulation'
                )
                """,
                (
                    sample["sample_id"],
                    value,
                    qc_status,
                    qc_id,
                    sample["sample_id"],
                ),
            )
            conn.execute(
                """
                UPDATE sample SET qc_status = %s, qc_record_origin = 'teaching_simulation',
                    updated_at = now() WHERE sample_id = %s
                """,
                (qc_status, sample["sample_id"]),
            )

        def register_result(project_accession: str, file_name: str, sample_id: int) -> int:
            path = ROOT / "data" / "results" / project_accession / file_name
            if not path.is_file():
                raise RuntimeError(f"missing bundled result file: {path}")
            uri = path.relative_to(ROOT / "data").as_posix()
            suffix = path.suffix.lower().lstrip(".")
            file_format = {"vcf": "VCF", "tsv": "TSV", "json": "JSON", "html": "HTML", "txt": "TXT"}.get(suffix, "OTHER")
            result = conn.execute(
                """
                INSERT INTO data_file(
                    file_name, storage_uri, file_format, size_bytes,
                    checksum_algorithm, checksum_value, is_remote, record_origin
                ) VALUES (%s, %s, %s, %s, 'SHA256', %s, FALSE, 'teaching_simulation')
                ON CONFLICT (storage_uri) DO NOTHING
                RETURNING file_id
                """,
                (path.name, uri, file_format, path.stat().st_size, digest(path)),
            ).fetchone()
            if result is None:
                result = conn.execute(
                    "SELECT file_id FROM data_file WHERE storage_uri = %s", (uri,)
                ).fetchone()
            file_id = result["file_id"]
            conn.execute(
                "INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (file_id, sample_id),
            )
            return file_id

        def create_analysis(project_accession: str, target_status: str, sample_index: int) -> None:
            label = f"DEMO-{project_accession}-{target_status}"
            existing = conn.execute(
                "SELECT analysis_run_id FROM analysis_run WHERE project_id = (SELECT project_id FROM project WHERE accession = %s) AND run_label = %s",
                (project_accession, label),
            ).fetchone()
            if existing:
                return
            project = conn.execute(
                "SELECT project_id FROM project WHERE accession = %s", (project_accession,)
            ).fetchone()
            actor_id = lead[project_accession]
            sample = conn.execute(
                """
                SELECT s.sample_id FROM sample s
                JOIN project_sample ps ON ps.sample_id = s.sample_id
                WHERE ps.project_id = %s
                ORDER BY s.external_accession OFFSET %s LIMIT 1
                """,
                (project["project_id"], sample_index),
            ).fetchone()
            if project_accession == "PRJNA392312":
                workflow_key = ("rna-quant", "1.0.0")
                parameters = {
                    "reference_annotation": "simulated_annotation_v1",
                    "strandedness": "reverse",
                    "threads": 2,
                }
                result_name = "demo_gene_counts.tsv"
                output_role = "gene_counts"
            else:
                workflow_key = (
                    ("variant-call", "1.0.0")
                    if project_accession == "PRJDB2980"
                    else ("variant-call", "1.1.0")
                )
                parameters = {
                    "reference": "simulated_reference_v1",
                    "min_mapping_quality": 20,
                    "threads": 2,
                }
                result_name = "demo_variant_call.vcf"
                output_role = "variants"

            run = conn.execute(
                """
                INSERT INTO analysis_run(
                    project_id, sample_id, run_label, workflow_version_id,
                    parameters, created_by
                ) VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING analysis_run_id
                """,
                (
                    project["project_id"],
                    sample["sample_id"],
                    label,
                    workflow_ids[workflow_key],
                    Jsonb(parameters),
                    actor_id,
                ),
            ).fetchone()
            run_id = run["analysis_run_id"]
            conn.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                VALUES (%s, NULL, 'created', %s, '教学模拟运行已登记')
                """,
                (run_id, actor_id),
            )
            inputs = conn.execute(
                """
                SELECT df.file_id FROM data_file df
                JOIN file_sample fs ON fs.file_id = df.file_id
                WHERE fs.sample_id = %s AND df.file_format = 'FASTQ'
                ORDER BY df.file_id LIMIT 2
                """,
                (sample["sample_id"],),
            ).fetchall()
            if not inputs:
                raise RuntimeError(f"no imported FASTQ metadata for sample {sample['sample_id']}")
            for input_file in inputs:
                conn.execute(
                    "INSERT INTO run_input(analysis_run_id, file_id, input_role) VALUES (%s, %s, 'reads')",
                    (run_id, input_file["file_id"]),
                )
            if target_status == "created":
                return

            conn.execute(
                "UPDATE analysis_run SET status = 'running', started_at = now() WHERE analysis_run_id = %s",
                (run_id,),
            )
            conn.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                VALUES (%s, 'created', 'running', %s, '教学模拟运行已启动')
                """,
                (run_id, actor_id),
            )
            if target_status == "running":
                return
            if target_status == "failed":
                conn.execute(
                    """
                    UPDATE analysis_run SET status = 'failed', finished_at = now(),
                        failure_reason = '教学模拟：输入质量未达到流程阈值'
                    WHERE analysis_run_id = %s
                    """,
                    (run_id,),
                )
                conn.execute(
                    """
                    INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                    VALUES (%s, 'running', 'failed', %s, '教学模拟：输入质量未达到流程阈值')
                    """,
                    (run_id, actor_id),
                )
                return

            file_id = register_result(project_accession, result_name, sample["sample_id"])
            conn.execute(
                """
                INSERT INTO run_output(analysis_run_id, file_id, output_role, is_required)
                VALUES (%s, %s, %s, TRUE)
                """,
                (run_id, file_id, output_role),
            )
            conn.execute(
                "UPDATE analysis_run SET status = 'succeeded', finished_at = now() WHERE analysis_run_id = %s",
                (run_id,),
            )
            conn.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                VALUES (%s, 'running', 'succeeded', %s, '教学模拟结果已登记并审核待处理')
                """,
                (run_id, actor_id),
            )
            conn.execute(
                """
                UPDATE analysis_run SET review_status = 'approved', reviewed_by = %s,
                    reviewed_at = now(), review_note = '教学模拟元数据完整，审核通过'
                WHERE analysis_run_id = %s
                """,
                (reviewer_id, run_id),
            )

        for accession in ("PRJDB3559", "PRJNA392312", "PRJDB2980"):
            for index, status in enumerate(("succeeded", "failed", "running", "created")):
                create_analysis(accession, status, index)

        seed_cases(conn, lead, reviewer_id, qc_id, workflow_ids, register_result)
        seed_pipeline_runs(conn, people, workflow_ids)


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate and populate the SeqTrack P08 database")
    parser.add_argument("command", choices=("all", "migrate", "import", "seed"))
    args = parser.parse_args()
    with psycopg.connect(admin_url(), row_factory=psycopg.rows.dict_row, options="-c client_encoding=UTF8") as conn:
        if args.command in ("all", "migrate"):
            migrate(conn)
        if args.command in ("all", "import"):
            print(json.dumps(import_snapshot(conn), ensure_ascii=False))
        if args.command in ("all", "seed"):
            seed_demo(conn)
            print("Demo users, workflows, QC and analysis runs seeded")


if __name__ == "__main__":
    main()
