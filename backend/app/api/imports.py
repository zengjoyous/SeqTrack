from flask import request
from flask_restful import Resource

from ..auth import require_user
from ..db import get_db
from ..utils import enum_arg, page_meta, pagination, success


class ImportBatchList(Resource):
    method_decorators = [require_user]

    def get(self):
        page, page_size, offset = pagination()
        status = enum_arg("status", {"running", "succeeded", "failed"})
        conditions = []
        params = []
        if status:
            conditions.append("status = %s")
            params.append(status)
        source = request.args.get("source_name", "").strip()
        if source:
            if len(source) > 150:
                from ..errors import ApiError
                raise ApiError(400, "INVALID_PARAMETER", "source_name 过长")
            conditions.append("source_name = %s")
            params.append(source)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        total = get_db().execute(
            f"SELECT count(*) AS total FROM import_batch {where}", params
        ).fetchone()["total"]
        rows = get_db().execute(
            f"""
            SELECT import_batch_id, source_name, request_urls, accessed_at,
                release_version, raw_sha256, subset_sha256, input_count,
                inserted_count, duplicate_count, updated_count, rejected_count,
                status, created_at
            FROM import_batch {where}
            ORDER BY created_at DESC, import_batch_id DESC LIMIT %s OFFSET %s
            """,
            [*params, page_size, offset],
        ).fetchall()
        return success(rows, meta=page_meta(page, page_size, total))
