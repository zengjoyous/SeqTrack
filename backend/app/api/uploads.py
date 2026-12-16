from flask import current_app, g, request
from flask_restful import Resource

from ..auth import project_access, require_user
from ..db import get_db
from ..errors import ApiError
from ..services.upload_service import check_name, register_upload, stream_to_incoming
from ..utils import integer, success


class ProjectUploads(Resource):
    """POST multipart/form-data: file, sample_id."""

    method_decorators = [require_user]

    def post(self, project_id):
        project = project_access(project_id, "maintainer")
        upload = request.files.get("file")
        if upload is None:
            raise ApiError(400, "FILE_REQUIRED", "请求中缺少 file 字段（multipart/form-data）")
        sample_id = integer(request.form.get("sample_id"), "sample_id")
        db = get_db()
        if not db.execute(
            "SELECT 1 FROM project_sample WHERE project_id = %s AND sample_id = %s", (project_id, sample_id)
        ).fetchone():
            raise ApiError(400, "SAMPLE_NOT_IN_PROJECT", "样本不属于该项目")
        file_name = check_name(upload.filename or "")
        data_root = current_app.config["DATA_ROOT"]
        temp, sha256, size = stream_to_incoming(upload.stream, data_root, current_app.config["UPLOAD_MAX_BYTES"])
        row = register_upload(
            db, data_root=data_root, temp=temp, sha256=sha256, size=size, file_name=file_name,
            project_accession=project["accession"], sample_id=sample_id, actor_id=g.current_user["user_id"],
        )
        row["uploaded_by_name"] = g.current_user["display_name"]
        return success(row, 201)


class LabMembers(Resource):
    """Members who share at least one project with the caller, with the roles the caller may see."""

    method_decorators = [require_user]

    def get(self):
        rows = get_db().execute(
            """
            WITH visible AS (
                SELECT project_id FROM project_membership WHERE user_id = %s
            )
            SELECT u.user_id, u.username, u.display_name, u.lab_title, u.research_focus, u.system_role,
                json_agg(json_build_object('project_id', p.project_id, 'accession', p.accession, 'role', pm.role)
                         ORDER BY p.accession) AS memberships,
                (SELECT count(*) FROM analysis_run ar WHERE ar.created_by = u.user_id
                    AND ar.project_id IN (SELECT project_id FROM visible)) AS runs_created,
                (SELECT count(DISTINCT df.file_id) FROM data_file df JOIN file_sample fs ON fs.file_id = df.file_id
                    JOIN project_sample ps ON ps.sample_id = fs.sample_id
                    WHERE df.uploaded_by = u.user_id AND ps.project_id IN (SELECT project_id FROM visible)) AS files_uploaded
            FROM app_user u
            JOIN project_membership pm ON pm.user_id = u.user_id
            JOIN project p ON p.project_id = pm.project_id
            WHERE u.is_active AND pm.project_id IN (SELECT project_id FROM visible)
            GROUP BY u.user_id
            ORDER BY u.user_id
            """,
            (g.current_user["user_id"],),
        ).fetchall()
        return success(rows)
