import math

from flask import g, request
from flask_restful import Resource
from psycopg.types.json import Jsonb

from ..auth import project_access, require_user, sample_access
from ..db import get_db
from ..errors import ApiError
from ..utils import body_json, enum_arg, integer, page_meta, pagination, success, text


def file_filters(alias="df"):
    conditions = []
    params = []
    file_format = enum_arg("file_format", {"FASTQ", "FASTA", "SAM", "BAM", "CRAM", "VCF", "BED", "GTF", "TSV", "CSV", "HTML", "TXT", "JSON", "OTHER"})
    origin = enum_arg("record_origin", {"public_ena", "teaching_simulation", "local_upload", "local_pipeline"})
    if file_format:
        conditions.append(f"{alias}.file_format = %s")
        params.append(file_format)
    if origin:
        conditions.append(f"{alias}.record_origin = %s")
        params.append(origin)
    return conditions, params


class SampleDetail(Resource):
    method_decorators = [require_user]

    def get(self, sample_id):
        sample_access(sample_id)
        db = get_db()
        sample = db.execute(
            """
            SELECT sample_id, external_namespace, external_accession, sample_alias,
                sample_title, scientific_name, tax_id, collection_date, country,
                qc_status, qc_record_origin, record_origin, created_at, updated_at,
                (SELECT count(*) FROM library_prep l WHERE l.sample_id = s.sample_id) AS library_count,
                (SELECT count(*) FROM library_prep l JOIN sequencing_run sr ON sr.library_id = l.library_id
                    WHERE l.sample_id = s.sample_id) AS sequencing_run_count,
                (SELECT count(*) FROM file_sample fs WHERE fs.sample_id = s.sample_id) AS file_count,
                (SELECT ar.status FROM analysis_run ar
                    JOIN project_membership pm ON pm.project_id = ar.project_id AND pm.user_id = %s
                    WHERE ar.sample_id = s.sample_id
                    ORDER BY ar.created_at DESC, ar.analysis_run_id DESC LIMIT 1) AS latest_analysis_status
            FROM sample s WHERE s.sample_id = %s
            """,
            (g.current_user["user_id"], sample_id),
        ).fetchone()
        projects = db.execute(
            """
            SELECT p.project_id, p.accession, p.title, pm.role
            FROM project_sample ps
            JOIN project p ON p.project_id = ps.project_id
            JOIN project_membership pm ON pm.project_id = p.project_id AND pm.user_id = %s
            WHERE ps.sample_id = %s ORDER BY p.accession
            """,
            (g.current_user["user_id"], sample_id),
        ).fetchall()
        libraries = db.execute(
            "SELECT * FROM library_prep WHERE sample_id = %s ORDER BY experiment_accession",
            (sample_id,),
        ).fetchall()
        for library in libraries:
            library["sequencing_runs"] = db.execute(
                "SELECT * FROM sequencing_run WHERE library_id = %s ORDER BY run_accession",
                (library["library_id"],),
            ).fetchall()
        return success({"sample": sample, "projects": projects, "libraries": libraries})


class SampleFiles(Resource):
    method_decorators = [require_user]

    def get(self, sample_id):
        sample_access(sample_id)
        page, page_size, offset = pagination()
        conditions, filter_params = file_filters()
        params = [sample_id, *filter_params]
        where = "fs.sample_id = %s"
        if conditions:
            where += " AND " + " AND ".join(conditions)
        base = "FROM file_sample fs JOIN data_file df ON df.file_id = fs.file_id"
        total = get_db().execute(f"SELECT count(*) AS total {base} WHERE {where}", params).fetchone()["total"]
        rows = get_db().execute(
            f"SELECT df.*, up.display_name AS uploaded_by_name {base} LEFT JOIN app_user up ON up.user_id = df.uploaded_by WHERE {where} ORDER BY df.file_id LIMIT %s OFFSET %s",
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))


class ProjectFiles(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project_access(project_id)
        page, page_size, offset = pagination()
        conditions, filter_params = file_filters()
        params = [project_id, *filter_params]
        where = """
            EXISTS (
                SELECT 1 FROM file_sample fs
                JOIN project_sample ps ON ps.sample_id = fs.sample_id
                WHERE fs.file_id = df.file_id AND ps.project_id = %s
            )
        """
        if conditions:
            where += " AND " + " AND ".join(conditions)
        total = get_db().execute(
            f"SELECT count(*) AS total FROM data_file df WHERE {where}", params
        ).fetchone()["total"]
        rows = get_db().execute(
            f"""
            SELECT df.*, up.display_name AS uploaded_by_name FROM data_file df
            LEFT JOIN app_user up ON up.user_id = df.uploaded_by WHERE {where}
            ORDER BY df.file_id LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))


class SampleQC(Resource):
    method_decorators = [require_user]

    def get(self, sample_id):
        sample_access(sample_id)
        rows = get_db().execute(
            """
            SELECT q.*, u.display_name AS measured_by_name
            FROM qc_measurement q JOIN app_user u ON u.user_id = q.measured_by
            WHERE q.sample_id = %s ORDER BY q.measured_at DESC, q.qc_measurement_id DESC
            """,
            (sample_id,),
        ).fetchall()
        return success(rows)

    def post(self, sample_id):
        payload = body_json()
        project_id = integer(payload.get("project_id"), "project_id")
        project_access(project_id, "maintainer")
        db = get_db()
        membership = db.execute(
            "SELECT 1 FROM project_sample WHERE project_id = %s AND sample_id = %s",
            (project_id, sample_id),
        ).fetchone()
        if not membership:
            raise ApiError(400, "SAMPLE_NOT_IN_PROJECT", "样本不属于指定项目")
        metric_name = text(payload.get("metric_name"), "metric_name", 1, 100)
        unit = text(payload.get("unit"), "unit", 1, 30)
        qc_status = payload.get("qc_status")
        if qc_status not in ("passed", "failed"):
            raise ApiError(400, "INVALID_PARAMETER", "样本 QC 状态仅支持 passed 或 failed")
        value = payload.get("metric_value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ApiError(400, "INVALID_PARAMETER", "metric_value 必须为有限数值")
        with db.transaction():
            measurement = db.execute(
                """
                INSERT INTO qc_measurement(
                    sample_id, metric_name, metric_value, unit, qc_status,
                    measured_by, record_origin
                ) VALUES (%s, %s, %s, %s, %s, %s, 'teaching_simulation')
                RETURNING *
                """,
                (sample_id, metric_name, value, unit, qc_status, g.current_user["user_id"]),
            ).fetchone()
            db.execute(
                """
                UPDATE sample SET qc_status = %s, qc_record_origin = 'teaching_simulation',
                    updated_at = now() WHERE sample_id = %s
                """,
                (qc_status, sample_id),
            )
        measurement["measured_by_name"] = g.current_user["display_name"]
        return success(measurement, 201)
