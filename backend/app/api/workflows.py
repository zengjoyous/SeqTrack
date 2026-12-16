from flask_restful import Resource

from ..auth import require_user
from ..db import get_db
from ..utils import success


class WorkflowList(Resource):
    method_decorators = [require_user]

    def get(self):
        rows = get_db().execute(
            """
            SELECT workflow_version_id, workflow_name, version, container_image,
                container_digest, definition_json, definition_checksum,
                record_origin, created_at
            FROM workflow_version ORDER BY workflow_name, version
            """
        ).fetchall()
        return success(rows)
