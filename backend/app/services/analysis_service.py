from __future__ import annotations

import re
from pathlib import Path

from flask import current_app, g
from psycopg.errors import IntegrityError, UniqueViolation
from psycopg.types.json import Jsonb

from ..api.files import format_for_name, sha256_file
from ..db import get_db
from ..errors import ApiError

RUN_FROM = """
    FROM analysis_run ar
    JOIN project p ON p.project_id = ar.project_id
    JOIN sample s ON s.sample_id = ar.sample_id
    JOIN workflow_version w ON w.workflow_version_id = ar.workflow_version_id
    JOIN app_user u ON u.user_id = ar.created_by
"""
RUN_COLUMNS = """
    SELECT ar.analysis_run_id, ar.project_id, p.accession AS project_accession,
        ar.sample_id, s.external_accession AS sample_accession,
        ar.run_label, ar.workflow_version_id, w.workflow_name, w.version,
        ar.parameters, ar.status, ar.review_status, ar.reviewed_by,
        ar.reviewed_at, ar.review_note, ar.created_by,
        u.display_name AS creator_name, ar.retry_of_run_id, ar.failure_reason,
        ar.created_at, ar.started_at, ar.finished_at, ar.row_version,
        ar.record_origin, w.record_origin AS workflow_origin,
        w.definition_json -> 'outputs' AS workflow_outputs,
        u.lab_title AS creator_title,
        (SELECT count(*) FROM run_input ri WHERE ri.analysis_run_id = ar.analysis_run_id) AS input_count,
        (SELECT count(*) FROM run_output ro WHERE ro.analysis_run_id = ar.analysis_run_id) AS output_count
"""


def get_run(run_id: int, db=None) -> dict:
    row = (db or get_db()).execute(
        RUN_COLUMNS + RUN_FROM + "WHERE ar.analysis_run_id = %s", (run_id,)
    ).fetchone()
    if not row:
        raise ApiError(404, "RUN_NOT_FOUND", "分析运行不存在")
    return row


def validate_parameters(definition: dict, parameters) -> None:
    if not isinstance(parameters, dict):
        raise ApiError(400, "INVALID_PARAMETERS", "parameters 必须是 JSON 对象")
    schema = definition.get("parameter_schema", {})
    required = definition.get("required", [])
    errors = []
    for key in required:
        if key not in parameters:
            errors.append(f"缺少参数 {key}")
    for key, value in parameters.items():
        if key not in schema:
            errors.append(f"未知参数 {key}")
            continue
        rule = schema[key]
        expected = rule.get("type")
        valid = True
        if expected == "string":
            valid = isinstance(value, str) and bool(value.strip())
        elif expected == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "number":
            valid = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not valid:
            errors.append(f"{key} 应为 {expected}")
            continue
        if "minimum" in rule and value < rule["minimum"]:
            errors.append(f"{key} 不能小于 {rule['minimum']}")
        if "maximum" in rule and value > rule["maximum"]:
            errors.append(f"{key} 不能大于 {rule['maximum']}")
        if "enum" in rule and value not in rule["enum"]:
            errors.append(f"{key} 必须为 {', '.join(rule['enum'])}")
    if errors:
        raise ApiError(400, "INVALID_PARAMETERS", "流程参数校验失败", errors)


def create_run(actor: dict, payload: dict, ids: dict, label: str, file_ids: list[int]):
    db = get_db()
    with db.transaction():
        sample = db.execute(
            """
            SELECT 1 FROM project_sample WHERE project_id = %s AND sample_id = %s
            """,
            (ids["project_id"], ids["sample_id"]),
        ).fetchone()
        if not sample:
            raise ApiError(400, "SAMPLE_NOT_IN_PROJECT", "样本不属于指定项目")
        workflow = db.execute(
            "SELECT * FROM workflow_version WHERE workflow_version_id = %s",
            (ids["workflow_version_id"],),
        ).fetchone()
        if not workflow:
            raise ApiError(404, "WORKFLOW_NOT_FOUND", "流程版本不存在")
        validate_parameters(workflow["definition_json"], payload.get("parameters"))
        files = db.execute(
            """
            SELECT DISTINCT df.file_id, df.file_name, df.file_format, df.is_remote
            FROM data_file df JOIN file_sample fs ON fs.file_id = df.file_id
            WHERE fs.sample_id = %s AND df.file_id = ANY(%s)
            """,
            (ids["sample_id"], file_ids),
        ).fetchall()
        if len(files) != len(file_ids):
            raise ApiError(400, "INVALID_RUN_INPUT", "输入文件必须全部存在并关联所选样本")
        executable = workflow["record_origin"] == "builtin_pipeline"
        if executable:
            accepted = set(workflow["definition_json"].get("input_formats", []))
            wrong = [f["file_name"] for f in files if f["is_remote"] or f["file_format"] not in accepted]
            if wrong:
                raise ApiError(
                    400, "INVALID_RUN_INPUT",
                    f"{workflow['workflow_name']} 只接受本地 {'/'.join(sorted(accepted))} 文件；不符合：{', '.join(wrong)}",
                )
        run = db.execute(
            """
            INSERT INTO analysis_run(
                project_id, sample_id, run_label, workflow_version_id,
                parameters, created_by, record_origin
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING analysis_run_id
            """,
            (
                ids["project_id"],
                ids["sample_id"],
                label,
                ids["workflow_version_id"],
                Jsonb(payload.get("parameters")),
                actor["user_id"],
                "local_pipeline" if executable else "teaching_simulation",
            ),
        ).fetchone()
        run_id = run["analysis_run_id"]
        db.execute(
            """
            INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
            VALUES (%s, NULL, 'created', %s, '运行与输入已在同一事务中登记')
            """,
            (run_id, actor["user_id"]),
        )
        for file_id in file_ids:
            db.execute(
                "INSERT INTO run_input(analysis_run_id, file_id, input_role) VALUES (%s, %s, 'reads')",
                (run_id, file_id),
            )
    return get_run(run_id)


def transition_run(run_id: int, actor: dict, target: str, reason=None, db=None):
    db = db or get_db()
    with db.transaction():
        run = db.execute(
            "SELECT status, record_origin FROM analysis_run WHERE analysis_run_id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if target == "running" and run["record_origin"] == "local_pipeline":
            raise ApiError(409, "USE_EXECUTE", "内置流程的运行请使用“执行流程”，由系统启动并登记输出")
        expected = "created" if target == "running" else "running"
        if run["status"] != expected:
            raise ApiError(
                409,
                "INVALID_STATE_TRANSITION",
                f"仅允许 {expected} → {target}，当前状态为 {run['status']}",
            )
        if target == "running":
            db.execute(
                "UPDATE analysis_run SET status = 'running', started_at = now() WHERE analysis_run_id = %s",
                (run_id,),
            )
            note = "运行已启动"
        else:
            db.execute(
                """
                UPDATE analysis_run SET status = 'failed', finished_at = now(),
                    failure_reason = %s WHERE analysis_run_id = %s
                """,
                (reason, run_id),
            )
            note = reason
        db.execute(
            """
            INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (run_id, expected, target, actor["user_id"], note),
        )
    return get_run(run_id, db)


def retry_run(run_id: int, actor: dict, new_label=None):
    db = get_db()
    with db.transaction():
        original = db.execute(
            "SELECT * FROM analysis_run WHERE analysis_run_id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if original["status"] != "failed":
            raise ApiError(409, "RETRY_REQUIRES_FAILURE", "只有失败运行可以重试")
        existing = db.execute(
            "SELECT analysis_run_id, run_label FROM analysis_run WHERE retry_of_run_id = %s",
            (run_id,),
        ).fetchone()
        if existing:
            raise ApiError(
                409, "RETRY_EXISTS",
                f"这次失败已经登记过重试：{existing['run_label']}（运行 #{existing['analysis_run_id']}），请在那条运行上继续",
            )
        if not new_label:
            # A chain reads label, label-R1, label-R2 …
            match = re.fullmatch(r"(.*)-R(\d+)", original["run_label"])
            new_label = f"{match.group(1)}-R{int(match.group(2)) + 1}" if match else f"{original['run_label']}-R1"
        retry = db.execute(
            """
            INSERT INTO analysis_run(
                project_id, sample_id, run_label, workflow_version_id,
                parameters, created_by, retry_of_run_id, record_origin
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING analysis_run_id
            """,
            (
                original["project_id"],
                original["sample_id"],
                new_label,
                original["workflow_version_id"],
                Jsonb(original["parameters"]),
                actor["user_id"],
                run_id,
                original["record_origin"],
            ),
        ).fetchone()
        new_id = retry["analysis_run_id"]
        db.execute(
            """
            INSERT INTO run_input(analysis_run_id, file_id, input_role)
            SELECT %s, file_id, input_role FROM run_input WHERE analysis_run_id = %s
            """,
            (new_id, run_id),
        )
        db.execute(
            """
            INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
            VALUES (%s, NULL, 'created', %s, %s)
            """,
            (new_id, actor["user_id"], f"重试失败运行 {run_id}；原记录保持不变"),
        )
    return get_run(new_id)


def apply_declared_outputs(outputs: list[dict], declared) -> list[dict]:
    """Output roles and their "required" flag come from the workflow definition."""
    if not declared:
        if not any(item.get("is_required", True) for item in outputs):
            raise ApiError(400, "REQUIRED_OUTPUT_MISSING", "至少需要一个必需输出")
        return outputs
    roles = {item["role"]: bool(item.get("required")) for item in declared}
    unknown = sorted({item["output_role"] for item in outputs} - roles.keys())
    if unknown:
        raise ApiError(
            400, "UNKNOWN_OUTPUT_ROLE",
            f"流程没有声明这些输出用途：{', '.join(unknown)}（可用：{', '.join(roles)}）",
        )
    missing = [role for role, required in roles.items() if required and role not in {o["output_role"] for o in outputs}]
    if missing:
        raise ApiError(400, "REQUIRED_OUTPUT_MISSING", f"缺少必需输出：{', '.join(missing)}")
    return [{**item, "is_required": roles[item["output_role"]]} for item in outputs]


def complete_run(run_id: int, actor: dict, outputs: list[dict]):
    db = get_db()
    try:
        with db.transaction():
            run = db.execute(
                """
                SELECT ar.*, p.accession AS project_accession,
                    wv.definition_json -> 'outputs' AS declared_outputs
                FROM analysis_run ar
                JOIN project p ON p.project_id = ar.project_id
                JOIN workflow_version wv ON wv.workflow_version_id = ar.workflow_version_id
                WHERE ar.analysis_run_id = %s FOR UPDATE OF ar
                """,
                (run_id,),
            ).fetchone()
            if run["record_origin"] == "local_pipeline":
                raise ApiError(409, "USE_EXECUTE", "内置流程的输出由系统在执行时登记，不能手工登记")
            if run["status"] != "running":
                raise ApiError(409, "INVALID_STATE_TRANSITION", "只有 running 状态可以完成")
            outputs = apply_declared_outputs(outputs, run["declared_outputs"])
            for output in outputs:
                file_name = output["file_name"]
                if Path(file_name).name != file_name or "/" in file_name or "\\" in file_name:
                    raise ApiError(400, "INVALID_OUTPUT_NAME", "输出文件名不能包含路径")
                directory = (
                    current_app.config["DATA_ROOT"] / "staging" / run["project_accession"]
                ).resolve()
                path = (directory / file_name).resolve()
                if path.parent != directory or not path.is_file():
                    raise ApiError(400, "OUTPUT_NOT_STAGED", f"受控暂存目录中不存在输出 {file_name}")
                uri = f"staging/{run['project_accession']}/{file_name}"
                result = db.execute(
                    """
                    INSERT INTO data_file(
                        file_name, storage_uri, file_format, size_bytes,
                        checksum_algorithm, checksum_value, is_remote, record_origin
                    ) VALUES (%s, %s, %s, %s, 'SHA256', %s, FALSE, 'teaching_simulation')
                    RETURNING file_id
                    """,
                    (
                        file_name,
                        uri,
                        format_for_name(file_name),
                        path.stat().st_size,
                        sha256_file(path),
                    ),
                ).fetchone()
                file_id = result["file_id"]
                db.execute(
                    "INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s)",
                    (file_id, run["sample_id"]),
                )
                db.execute(
                    """
                    INSERT INTO run_output(analysis_run_id, file_id, output_role, is_required)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (run_id, file_id, output["output_role"], output.get("is_required", True)),
                )
            db.execute(
                "UPDATE analysis_run SET status = 'succeeded', finished_at = now() WHERE analysis_run_id = %s",
                (run_id,),
            )
            db.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                VALUES (%s, 'running', 'succeeded', %s, '输出文件与成功状态已在同一事务中登记')
                """,
                (run_id, actor["user_id"]),
            )
    except UniqueViolation:
        raise ApiError(409, "OUTPUT_ALREADY_REGISTERED", "输出路径已登记；输出和状态修改已全部回滚") from None
    except IntegrityError:
        raise ApiError(409, "COMPLETION_REJECTED", "输出违反数据库约束；整个完成事务已回滚") from None
    return get_run(run_id)


def review_run(run_id: int, actor: dict, decision: str, note=None):
    db = get_db()
    with db.transaction():
        run = db.execute(
            "SELECT status, review_status FROM analysis_run WHERE analysis_run_id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if run["status"] != "succeeded":
            raise ApiError(409, "REVIEW_REQUIRES_SUCCESS", "只有成功运行可以审核")
        if run["review_status"] != "pending":
            raise ApiError(409, "RUN_ALREADY_REVIEWED", "该运行已经审核，不能覆盖审核结论")
        db.execute(
            """
            UPDATE analysis_run SET review_status = %s, reviewed_by = %s,
                reviewed_at = now(), review_note = %s WHERE analysis_run_id = %s
            """,
            (decision, actor["user_id"], note, run_id),
        )
    return get_run(run_id)


# --------------------------------------------------------------------------- execution

def execute_run(run_id: int, actor: dict, db=None, data_root=None):
    """Run a built-in pipeline for a created run and register its results.

    Three steps, each recoverable:
      1. lock the run, check it, mark it running (committed, so a concurrent
         execute sees "running" and gets 409);
      2. run the engine into a private temporary directory;
      3. move the directory into place and, in one transaction, register
         every output file, its sample link, run_output rows, QC metrics and
         the succeeded state. If that transaction fails the directory is
         deleted again and the run is marked failed.
    """
    import shutil
    import time

    import logging

    from ..pipelines import PipelineError, run_engine
    from ..api.files import safe_data_path

    db = db or get_db()
    data_root = Path(data_root) if data_root else current_app.config["DATA_ROOT"]
    with db.transaction():
        run = db.execute(
            """
            SELECT ar.*, p.accession AS project_accession, w.definition_json, w.record_origin AS workflow_origin,
                w.workflow_name, w.version
            FROM analysis_run ar
            JOIN project p ON p.project_id = ar.project_id
            JOIN workflow_version w ON w.workflow_version_id = ar.workflow_version_id
            WHERE ar.analysis_run_id = %s FOR UPDATE OF ar
            """,
            (run_id,),
        ).fetchone()
        if run["workflow_origin"] != "builtin_pipeline":
            raise ApiError(409, "NOT_EXECUTABLE", "该流程版本是教学模拟，只能登记，不能执行")
        if run["status"] != "created":
            raise ApiError(409, "INVALID_STATE_TRANSITION", f"只有 created 状态可以执行，当前为 {run['status']}")
        inputs = db.execute(
            """
            SELECT df.file_id, df.file_name, df.storage_uri, df.is_remote
            FROM run_input ri JOIN data_file df ON df.file_id = ri.file_id
            WHERE ri.analysis_run_id = %s ORDER BY df.file_id
            """,
            (run_id,),
        ).fetchall()
        db.execute(
            "UPDATE analysis_run SET status = 'running', started_at = now() WHERE analysis_run_id = %s",
            (run_id,),
        )
        db.execute(
            """
            INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
            VALUES (%s, 'created', 'running', %s, %s)
            """,
            (run_id, actor["user_id"], f"开始执行内置流程 {run['workflow_name']} {run['version']}"),
        )

    relative_dir = f"results/{run['project_accession']}/runs/{run_id}"
    final_dir = data_root / relative_dir
    work_dir = data_root / "results" / ".work" / f"run-{run_id}"
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True)
    started = time.monotonic()
    try:
        prepared = []
        for item in inputs:
            path = safe_data_path(item["storage_uri"], data_root) if not item["is_remote"] else None
            if path is None or not path.is_file():
                raise PipelineError(f"输入 {item['file_name']} 不在本地受控目录中")
            prepared.append({"path": path, "file_name": item["file_name"]})
        result = run_engine(run["definition_json"], prepared, run["parameters"], work_dir)
    except PipelineError as error:
        shutil.rmtree(work_dir, ignore_errors=True)
        return transition_run(run_id, actor, "failed", f"流程执行失败：{error}", db)
    except Exception as error:  # unexpected engine bug: keep the history honest
        shutil.rmtree(work_dir, ignore_errors=True)
        logging.getLogger("seqtrack.pipelines").exception("Pipeline crashed", exc_info=error)
        return transition_run(run_id, actor, "failed", f"流程执行异常终止：{type(error).__name__}", db)
    elapsed = time.monotonic() - started

    shutil.rmtree(final_dir, ignore_errors=True)
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    work_dir.rename(final_dir)
    try:
        with db.transaction():
            for output in result.outputs:
                path = final_dir / output.path.name
                stored = db.execute(
                    """
                    INSERT INTO data_file(
                        file_name, storage_uri, file_format, size_bytes,
                        checksum_algorithm, checksum_value, is_remote, record_origin
                    ) VALUES (%s, %s, %s, %s, 'SHA256', %s, FALSE, 'local_pipeline')
                    RETURNING file_id
                    """,
                    (path.name, f"{relative_dir}/{path.name}", format_for_name(path.name),
                     path.stat().st_size, sha256_file(path)),
                ).fetchone()
                db.execute("INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s)",
                           (stored["file_id"], run["sample_id"]))
                db.execute(
                    "INSERT INTO run_output(analysis_run_id, file_id, output_role, is_required) VALUES (%s, %s, %s, %s)",
                    (run_id, stored["file_id"], output.role, output.required),
                )
            for metric in result.metrics:
                db.execute(
                    """
                    INSERT INTO qc_measurement(analysis_run_id, metric_name, metric_value, unit,
                        qc_status, measured_by, record_origin)
                    VALUES (%s, %s, %s, %s, %s, %s, 'local_pipeline')
                    """,
                    (run_id, metric.name, metric.value, metric.unit, metric.status, actor["user_id"]),
                )
            db.execute(
                "UPDATE analysis_run SET status = 'succeeded', finished_at = now() WHERE analysis_run_id = %s",
                (run_id,),
            )
            db.execute(
                """
                INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, note)
                VALUES (%s, 'running', 'succeeded', %s, %s)
                """,
                (run_id, actor["user_id"],
                 f"内置流程完成，用时 {elapsed:.2f} 秒；{len(result.outputs)} 个输出与 {len(result.metrics)} 项指标在同一事务中登记"),
            )
    except Exception:
        shutil.rmtree(final_dir, ignore_errors=True)  # compensation
        return transition_run(run_id, actor, "failed", "结果登记失败，输出目录已删除；可登记重试", db)
    return get_run(run_id, db)
