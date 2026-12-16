from flask import g
from flask_restful import Resource

from ..auth import issue_token, require_user
from ..db import get_db
from ..errors import ApiError
from ..utils import body_json, success
from werkzeug.security import check_password_hash


class Login(Resource):
    def post(self):
        payload = body_json()
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ApiError(400, "INVALID_PARAMETER", "username 和 password 必须为字符串")
        user = get_db().execute(
            """
            SELECT user_id, username, display_name, lab_title, system_role, password_hash, is_active
            FROM app_user WHERE username = %s
            """,
            (username,),
        ).fetchone()
        if not user or not user["is_active"] or not check_password_hash(user["password_hash"], password):
            raise ApiError(401, "INVALID_CREDENTIALS", "用户名或密码错误")
        public_user = {
            "user_id": user["user_id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "lab_title": user["lab_title"],
            "system_role": user["system_role"],
        }
        return success({"token": issue_token(user), "user": public_user})


class Me(Resource):
    method_decorators = [require_user]

    def get(self):
        memberships = get_db().execute(
            """
            SELECT p.project_id, p.accession, pm.role
            FROM project_membership pm JOIN project p ON p.project_id = pm.project_id
            WHERE pm.user_id = %s ORDER BY p.accession
            """,
            (g.current_user["user_id"],),
        ).fetchall()
        user = {key: value for key, value in g.current_user.items() if key != "is_active"}
        return success({**user, "memberships": memberships})
