from flask import g, request
from flask_restful import Resource

from ..auth import analysis_access, project_access, require_user
from ..db import get_db
from ..errors import ApiError
from ..services.analysis_service import (
    RUN_COLUMNS,
    RUN_FROM,
    complete_run,
    create_run,
    execute_run,
    get_run,
    retry_run,
    review_run,
    transition_run,
)
from ..utils import (
    body_json,
    enum_arg,
    integer,
    page_meta,
    pagination,
    success,
    text,
)


class AnalysisRunList(Resource):
    method_decorators = [require_user]

    def get(self):
        page, page_size, offset = pagination()
        project_id = request.args.get("project_id")
        conditions = ["pm.user_id = %s"]
        params = [g.current_user["user_id"]]
        if project_id:
            project_id = integer(project_id, "project_id")
            project_access(project_id)
            conditions.append("ar.project_id = %s")
            params.append(project_id)
        status = enum_arg("status", {"created", "running", "succeeded", "failed"})
        if status:
            conditions.append("ar.status = %s")
            params.append(status)
        review_status = enum_arg("review_status", {"pending", "approved", "rejected"})
        if review_status:
            conditions.append("ar.review_status = %s")
            params.append(review_status)
        workflow_id = request.args.get("workflow_version_id")
        if workflow_id:
            conditions.append("ar.workflow_version_id = %s")
            params.append(integer(workflow_id, "workflow_version_id"))
        if request.args.get("review_queue") in ("1", "true"):
            # Results waiting for a decision in projects where the caller is an owner.
            conditions.append("ar.status = 'succeeded' AND ar.review_status = 'pending' AND pm.role = 'owner'")
        search = request.args.get("search", "").strip()
        if len(search) > 100:
            raise ApiError(400, "INVALID_PARAMETER", "search 过长")
        if search:
            conditions.append("(ar.run_label ILIKE %s OR s.external_accession ILIKE %s)")
            params.extend([f"%{search}%"] * 2)
        where = " AND ".join(conditions)
        db = get_db()
        total = db.execute(
            f"""
            SELECT count(*) AS total FROM analysis_run ar
            JOIN sample s ON s.sample_id = ar.sample_id
            JOIN project_membership pm ON pm.project_id = ar.project_id
            WHERE {where}
            """,
            params,
        ).fetchone()["total"]
        run_conditions = conditions[1:]
        run_where = "WHERE " + " AND ".join(run_conditions) if run_conditions else ""
        rows = db.execute(
            RUN_COLUMNS + RUN_FROM + f"""
            JOIN project_membership pm
                ON pm.project_id = ar.project_id AND pm.user_id = %s
            {run_where}
            ORDER BY ar.created_at DESC, ar.analysis_run_id DESC
            LIMIT %s OFFSET %s
            """,
            [g.current_user["user_id"], *params[1:], page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))

    def post(self):
        payload = body_json()
        ids = {
            "project_id": integer(payload.get("project_id"), "project_id"),
            "sample_id": integer(payload.get("sample_id"), "sample_id"),
            "workflow_version_id": integer(payload.get("workflow_version_id"), "workflow_version_id"),
        }
        project_access(ids["project_id"], "maintainer")
        label = text(payload.get("run_label"), "run_label", 1, 150)
        raw_file_ids = payload.get("input_file_ids")
        if not isinstance(raw_file_ids, list) or not 1 <= len(raw_file_ids) <= 20:
            raise ApiError(400, "INVALID_RUN_INPUT", "input_file_ids 必须包含 1–20 个文件 ID")
        file_ids = list(dict.fromkeys(integer(value, "input_file_ids") for value in raw_file_ids))
        row = create_run(g.current_user, payload, ids, label, file_ids)
        return success(row, 201)


class AnalysisRunDetail(Resource):
    method_decorators = [require_user]

    def get(self, run_id):
        analysis_access(run_id)
        return success(get_run(run_id))


class AnalysisRunStart(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "maintainer")
        return success(transition_run(run_id, g.current_user, "running"))


class AnalysisRunFail(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "maintainer")
        reason = text(body_json().get("reason"), "reason", 1, 1000)
        return success(transition_run(run_id, g.current_user, "failed", reason))


class AnalysisRunRetry(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "maintainer")
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ApiError(400, "INVALID_JSON", "请求体必须是 JSON 对象")
        label = payload.get("run_label")
        if label is not None:
            label = text(label, "run_label", 1, 150)
        row = retry_run(run_id, g.current_user, label)
        return success(row, 201)


class AnalysisRunCompletion(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "maintainer")
        outputs = body_json().get("outputs")
        if not isinstance(outputs, list) or not 1 <= len(outputs) <= 20:
            raise ApiError(400, "INVALID_OUTPUTS", "outputs 必须包含 1–20 项")
        normalized = []
        for item in outputs:
            if not isinstance(item, dict):
                raise ApiError(400, "INVALID_OUTPUTS", "每个输出必须是对象")
            required = item.get("is_required", True)
            if not isinstance(required, bool):
                raise ApiError(400, "INVALID_OUTPUTS", "is_required 必须为布尔值")
            normalized.append({
                "file_name": text(item.get("file_name"), "file_name", 1, 255),
                "output_role": text(item.get("output_role"), "output_role", 1, 100),
                "is_required": required,
            })
        return success(complete_run(run_id, g.current_user, normalized))


class AnalysisRunReview(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "owner")
        payload = body_json()
        decision = payload.get("decision")
        if decision not in ("approved", "rejected"):
            raise ApiError(400, "INVALID_PARAMETER", "decision 仅支持 approved 或 rejected")
        note = payload.get("note")
        if note is not None:
            note = text(note, "note", 1, 1000)
        return success(review_run(run_id, g.current_user, decision, note))


class AnalysisRunEvents(Resource):
    method_decorators = [require_user]

    def get(self, run_id):
        analysis_access(run_id)
        rows = get_db().execute(
            """
            SELECT e.*, u.display_name AS actor_name
            FROM status_event e JOIN app_user u ON u.user_id = e.actor_id
            WHERE e.analysis_run_id = %s
            ORDER BY e.event_at, e.status_event_id
            """,
            (run_id,),
        ).fetchall()
        return success(rows)


class AnalysisRunProvenance(Resource):
    method_decorators = [require_user]

    def get(self, run_id):
        analysis_access(run_id)
        db = get_db()
        # One consistent snapshot: inputs, outputs and both retry chains are read as of
        # the same moment even if another request completes or retries the run meanwhile.
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            inputs = db.execute(
                """
                SELECT df.*, ri.input_role FROM run_input ri
                JOIN data_file df ON df.file_id = ri.file_id
                WHERE ri.analysis_run_id = %s ORDER BY df.file_id
                """,
                (run_id,),
            ).fetchall()
            outputs = db.execute(
                """
                SELECT df.*, ro.output_role, ro.is_required FROM run_output ro
                JOIN data_file df ON df.file_id = ro.file_id
                WHERE ro.analysis_run_id = %s ORDER BY df.file_id
                """,
                (run_id,),
            ).fetchall()
            ancestors = db.execute(
                """
                WITH RECURSIVE chain AS (
                    SELECT ar.*, 0::int AS depth FROM analysis_run ar WHERE ar.analysis_run_id = %s
                    UNION ALL
                    SELECT parent.*, chain.depth + 1 FROM analysis_run parent
                    JOIN chain ON chain.retry_of_run_id = parent.analysis_run_id
                    WHERE chain.depth < 50 AND parent.analysis_run_id <> chain.analysis_run_id
                )
                """ + RUN_COLUMNS + RUN_FROM + """
                JOIN chain c ON c.analysis_run_id = ar.analysis_run_id
                WHERE c.depth > 0 ORDER BY c.depth
                """,
                (run_id,),
            ).fetchall()
            descendants = db.execute(
                """
                WITH RECURSIVE chain AS (
                    SELECT ar.*, 0::int AS depth FROM analysis_run ar WHERE ar.analysis_run_id = %s
                    UNION ALL
                    SELECT child.*, chain.depth + 1 FROM analysis_run child
                    JOIN chain ON child.retry_of_run_id = chain.analysis_run_id
                    WHERE chain.depth < 50 AND child.analysis_run_id <> chain.analysis_run_id
                )
                """ + RUN_COLUMNS + RUN_FROM + """
                JOIN chain c ON c.analysis_run_id = ar.analysis_run_id
                WHERE c.depth > 0 ORDER BY c.depth, ar.analysis_run_id
                """,
                (run_id,),
            ).fetchall()
            result = {
                "run": get_run(run_id),
                "inputs": inputs,
                "outputs": outputs,
                "retry_ancestors": ancestors,
                "retry_descendants": descendants,
            }
        return success(result)


class AnalysisRunExecute(Resource):
    method_decorators = [require_user]

    def post(self, run_id):
        analysis_access(run_id, "maintainer")
        return success(execute_run(run_id, g.current_user))


class AnalysisRunQC(Resource):
    method_decorators = [require_user]

    def get(self, run_id):
        analysis_access(run_id)
        rows = get_db().execute(
            """
            SELECT q.*, u.display_name AS measured_by_name
            FROM qc_measurement q JOIN app_user u ON u.user_id = q.measured_by
            WHERE q.analysis_run_id = %s ORDER BY q.qc_measurement_id
            """,
            (run_id,),
        ).fetchall()
        return success(rows)
