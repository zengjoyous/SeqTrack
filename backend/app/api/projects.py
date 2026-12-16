from datetime import datetime, timezone

from flask import g, request
from flask_restful import Resource

from ..auth import is_admin, project_access, require_project_creator, require_user
from ..db import get_db
from ..errors import ApiError
from ..utils import body_json, enum_arg, page_meta, pagination, success, text

MAX_SHARED_SAMPLES = 500


def sample_ids_from(payload: dict, *, required: bool) -> list[int]:
    raw = payload.get("sample_ids", [] if not required else None)
    if not isinstance(raw, list) or (required and not raw) or len(raw) > MAX_SHARED_SAMPLES:
        raise ApiError(400, "INVALID_PARAMETER", f"sample_ids 必须是 {'1' if required else '0'}–{MAX_SHARED_SAMPLES} 个样本编号的数组")
    if any(isinstance(item, bool) or not isinstance(item, int) or item < 1 for item in raw):
        raise ApiError(400, "INVALID_PARAMETER", "sample_ids 只能包含正整数")
    return sorted(set(raw))


def require_shareable(sample_ids: list[int]) -> None:
    """A sample may be added to another project only by someone who controls its access:
    an owner of a project that already contains it, or an admin. Its files and QC become
    visible to the new project's members."""
    if not sample_ids:
        return
    if is_admin():
        found = get_db().execute(
            "SELECT sample_id FROM sample WHERE sample_id = ANY(%s)", (sample_ids,)
        ).fetchall()
    else:
        found = get_db().execute(
            """
            SELECT DISTINCT ps.sample_id FROM project_sample ps
            JOIN project_membership pm ON pm.project_id = ps.project_id
            WHERE ps.sample_id = ANY(%s) AND pm.user_id = %s AND pm.role = 'owner'
            """,
            (sample_ids, g.current_user["user_id"]),
        ).fetchall()
    missing = sorted(set(sample_ids) - {row["sample_id"] for row in found})
    if missing:
        raise ApiError(
            403, "SAMPLE_NOT_SHAREABLE",
            f"只能加入你负责的项目中的样本：{', '.join(map(str, missing[:10]))}{' 等' if len(missing) > 10 else ''}",
        )


def next_lab_accession(db) -> str:
    """LAB-<year>-<nnn>. Callers hold a transaction; the advisory lock serialises numbering."""
    year = datetime.now(timezone.utc).year
    db.execute("SELECT pg_advisory_xact_lock(3514006)")
    row = db.execute(
        """
        SELECT COALESCE(max(substring(accession FROM 10)::int), 0) + 1 AS n
        FROM project WHERE record_origin = 'lab_project' AND accession LIKE %s
        """,
        (f"LAB-{year}-%",),
    ).fetchone()
    if row["n"] > 999:
        raise ApiError(409, "ACCESSION_EXHAUSTED", f"{year} 年的实验室项目编号已用完")
    return f"LAB-{year}-{row['n']:03d}"


class ProjectList(Resource):
    method_decorators = [require_user]

    def get(self):
        rows = get_db().execute(
            """
            SELECT p.project_id, p.accession, p.title, p.description, p.record_origin,
                pm.role, COALESCE(v.sample_count, 0) AS sample_count,
                COALESCE(v.qc_passed_count, 0) AS qc_passed_count,
                COALESCE(v.qc_failed_count, 0) AS qc_failed_count,
                COALESCE(v.file_count, 0) AS file_count,
                COALESCE(v.analysis_run_count, 0) AS analysis_run_count
            FROM project p
            JOIN project_membership pm ON pm.project_id = p.project_id
            LEFT JOIN project_sample_summary v ON v.project_id = p.project_id
            WHERE pm.user_id = %s
            ORDER BY p.accession
            """,
            (g.current_user["user_id"],),
        ).fetchall()
        return success(rows)

    def post(self):
        """Open a lab project. The creator becomes its first owner in the same transaction."""
        require_project_creator()
        payload = body_json()
        title = text(payload.get("title"), "title", 1, 200)
        description = payload.get("description")
        if description is not None:
            if not isinstance(description, str) or len(description) > 2000:
                raise ApiError(400, "INVALID_PARAMETER", "description 最长 2000 个字符")
            description = description.strip() or None
        sample_ids = sample_ids_from(payload, required=False)
        require_shareable(sample_ids)
        user_id = g.current_user["user_id"]
        db = get_db()
        with db.transaction():
            accession = next_lab_accession(db)
            project = db.execute(
                """
                INSERT INTO project(accession, title, description, record_origin, created_by)
                VALUES (%s, %s, %s, 'lab_project', %s)
                RETURNING project_id, accession, title, description, record_origin, created_by, created_at
                """,
                (accession, title, description, user_id),
            ).fetchone()
            db.execute(
                """
                INSERT INTO project_membership(project_id, user_id, role, granted_by)
                VALUES (%s, %s, 'owner', %s)
                """,
                (project["project_id"], user_id, user_id),
            )
            if sample_ids:
                db.execute(
                    "INSERT INTO project_sample(project_id, sample_id) SELECT %s, unnest(%s::bigint[])",
                    (project["project_id"], sample_ids),
                )
        return success({**project, "role": "owner", "sample_count": len(sample_ids)}, status=201)


class ShareableSamples(Resource):
    """Samples the caller may add to a project: those in projects they own (all, for admins)."""

    method_decorators = [require_user]

    def get(self):
        page, page_size, offset = pagination()
        search = request.args.get("search", "").strip()
        if len(search) > 100:
            raise ApiError(400, "INVALID_PARAMETER", "筛选文本过长")
        conditions, params = [], []
        if not is_admin():
            conditions.append(
                """EXISTS (SELECT 1 FROM project_sample ps JOIN project_membership pm ON pm.project_id = ps.project_id
                   WHERE ps.sample_id = s.sample_id AND pm.user_id = %s AND pm.role = 'owner')"""
            )
            params.append(g.current_user["user_id"])
        if search:
            conditions.append(
                "(s.external_accession ILIKE %s OR s.sample_alias ILIKE %s OR s.sample_title ILIKE %s OR s.scientific_name ILIKE %s)"
            )
            params.extend([f"%{search}%"] * 4)
        where = " AND ".join(conditions) or "TRUE"
        db = get_db()
        total = db.execute(f"SELECT count(*) AS total FROM sample s WHERE {where}", params).fetchone()["total"]
        rows = db.execute(
            f"""
            SELECT s.sample_id, s.external_accession, s.sample_alias, s.scientific_name, s.qc_status,
                COALESCE((SELECT array_agg(p.accession ORDER BY p.accession) FROM project_sample ps
                    JOIN project p ON p.project_id = ps.project_id WHERE ps.sample_id = s.sample_id), '{{}}') AS projects
            FROM sample s WHERE {where}
            ORDER BY s.external_accession, s.sample_id
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))


class ProjectDetail(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        access = project_access(project_id)
        row = get_db().execute(
            """
            SELECT p.*, %s AS role, v.sample_count, v.qc_passed_count,
                v.qc_failed_count, v.file_count, v.analysis_run_count
            FROM project p
            LEFT JOIN project_sample_summary v ON v.project_id = p.project_id
            WHERE p.project_id = %s
            """,
            (access["role"], project_id),
        ).fetchone()
        return success(row)


class ProjectSamples(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project_access(project_id)
        page, page_size, offset = pagination()
        qc_status = enum_arg("qc_status", {"not_assessed", "passed", "failed"})
        organism = request.args.get("scientific_name")
        search = request.args.get("search", "").strip()
        if len(search) > 100 or (organism and len(organism) > 150):
            raise ApiError(400, "INVALID_PARAMETER", "筛选文本过长")
        conditions = ["ps.project_id = %s"]
        params = [project_id]
        if qc_status:
            conditions.append("s.qc_status = %s")
            params.append(qc_status)
        if organism:
            conditions.append("s.scientific_name = %s")
            params.append(organism)
        if search:
            conditions.append(
                "(s.external_accession ILIKE %s OR s.sample_alias ILIKE %s OR s.sample_title ILIKE %s)"
            )
            params.extend([f"%{search}%"] * 3)
        where = " AND ".join(conditions)
        total = get_db().execute(
            f"SELECT count(*) AS total FROM project_sample ps JOIN sample s ON s.sample_id = ps.sample_id WHERE {where}",
            params,
        ).fetchone()["total"]
        rows = get_db().execute(
            f"""
            SELECT s.sample_id, s.external_accession, s.sample_alias, s.sample_title,
                s.scientific_name, s.tax_id, s.collection_date, s.country,
                s.qc_status, s.qc_record_origin, s.record_origin,
                (SELECT count(*) FROM library_prep l WHERE l.sample_id = s.sample_id) AS library_count,
                (SELECT count(*) FROM library_prep l JOIN sequencing_run sr ON sr.library_id = l.library_id
                    WHERE l.sample_id = s.sample_id) AS sequencing_run_count,
                (SELECT count(*) FROM file_sample fs WHERE fs.sample_id = s.sample_id) AS file_count,
                (SELECT ar.status FROM analysis_run ar
                    WHERE ar.project_id = ps.project_id AND ar.sample_id = s.sample_id
                    ORDER BY ar.created_at DESC, ar.analysis_run_id DESC LIMIT 1) AS latest_analysis_status
            FROM project_sample ps
            JOIN sample s ON s.sample_id = ps.sample_id
            WHERE {where}
            ORDER BY s.external_accession, s.sample_id
            LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))

    def post(self, project_id):
        """Add existing samples to a project (owner of the project, or admin)."""
        if is_admin():
            if not get_db().execute("SELECT 1 FROM project WHERE project_id = %s", (project_id,)).fetchone():
                raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
        else:
            project_access(project_id, "owner")
        sample_ids = sample_ids_from(body_json(), required=True)
        require_shareable(sample_ids)
        added = get_db().execute(
            """
            INSERT INTO project_sample(project_id, sample_id)
            SELECT %s, unnest(%s::bigint[]) ON CONFLICT DO NOTHING
            RETURNING sample_id
            """,
            (project_id, sample_ids),
        ).fetchall()
        return success({"project_id": project_id, "added": len(added), "already_present": len(sample_ids) - len(added)})


class ProjectLibraries(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project_access(project_id)
        page, page_size, offset = pagination()
        layout = enum_arg("library_layout", {"SINGLE", "PAIRED"})
        conditions = ["ps.project_id = %s"]
        params = [project_id]
        if layout:
            conditions.append("l.library_layout = %s")
            params.append(layout)
        where = " AND ".join(conditions)
        base = "FROM project_sample ps JOIN sample s ON s.sample_id = ps.sample_id JOIN library_prep l ON l.sample_id = s.sample_id"
        total = get_db().execute(f"SELECT count(*) AS total {base} WHERE {where}", params).fetchone()["total"]
        rows = get_db().execute(
            f"""
            SELECT l.*, s.external_accession AS sample_accession {base}
            WHERE {where} ORDER BY l.experiment_accession LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))


class ProjectSequencingRuns(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project_access(project_id)
        page, page_size, offset = pagination()
        status = enum_arg("status", {"planned", "running", "completed", "failed"})
        platform = request.args.get("instrument_platform")
        conditions = ["ps.project_id = %s"]
        params = [project_id]
        if status:
            conditions.append("sr.status = %s")
            params.append(status)
        if platform:
            conditions.append("sr.instrument_platform = %s")
            params.append(platform)
        where = " AND ".join(conditions)
        base = """
            FROM project_sample ps
            JOIN library_prep l ON l.sample_id = ps.sample_id
            JOIN sequencing_run sr ON sr.library_id = l.library_id
        """
        total = get_db().execute(f"SELECT count(*) AS total {base} WHERE {where}", params).fetchone()["total"]
        rows = get_db().execute(
            f"""
            SELECT sr.*, l.experiment_accession, l.sample_id {base}
            WHERE {where} ORDER BY sr.run_accession LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))


class ProjectStats(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project_access(project_id)
        db = get_db()
        status_counts = db.execute(
            """
            SELECT v.status, count(ar.analysis_run_id) AS count
            FROM (VALUES ('created'), ('running'), ('succeeded'), ('failed')) AS v(status)
            LEFT JOIN analysis_run ar ON ar.project_id = %s AND ar.status = v.status
            GROUP BY v.status ORDER BY v.status
            """,
            (project_id,),
        ).fetchall()
        review_counts = db.execute(
            """
            SELECT v.review_status, count(ar.analysis_run_id) AS count
            FROM (VALUES ('pending'), ('approved'), ('rejected')) AS v(review_status)
            LEFT JOIN analysis_run ar ON ar.project_id = %s AND ar.review_status = v.review_status
            GROUP BY v.review_status ORDER BY v.review_status
            """,
            (project_id,),
        ).fetchall()
        workflow_summary = db.execute(
            "SELECT * FROM workflow_run_summary WHERE project_id = %s ORDER BY workflow_name, version",
            (project_id,),
        ).fetchall()
        awaiting_review = db.execute(
            """
            SELECT count(*) AS count FROM analysis_run
            WHERE project_id = %s AND status = 'succeeded' AND review_status = 'pending'
            """,
            (project_id,),
        ).fetchone()["count"]
        return success({
            "awaiting_review_count": awaiting_review,
            "status_counts": status_counts,
            "review_counts": review_counts,
            "workflow_summary": workflow_summary,
        })
