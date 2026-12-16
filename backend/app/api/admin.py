"""Account administration (system admins) and project membership (project owners)."""

from __future__ import annotations

import re

from flask import g
from flask_restful import Resource
from psycopg.errors import CheckViolation, UniqueViolation
from werkzeug.security import generate_password_hash

from ..auth import is_admin, project_access, require_admin, require_user
from ..db import get_db
from ..errors import ApiError
from ..utils import body_json, success, text

USERNAME = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
PROJECT_ROLES = {"viewer", "maintainer", "owner"}

USER_COLUMNS = """
    u.user_id, u.username, u.display_name, u.lab_title, u.research_focus,
    u.system_role, u.is_active, u.created_at, u.updated_at,
    COALESCE((
        SELECT json_agg(json_build_object(
            'project_id', p.project_id, 'accession', p.accession, 'role', pm.role
        ) ORDER BY p.accession)
        FROM project_membership pm JOIN project p ON p.project_id = pm.project_id
        WHERE pm.user_id = u.user_id
    ), '[]'::json) AS memberships
"""


SYSTEM_ROLES = ("admin", "pi", "member")


def password(value) -> str:
    if not isinstance(value, str) or not 8 <= len(value) <= 128:
        raise ApiError(400, "INVALID_PASSWORD", "密码长度必须为 8–128 个字符")
    return value


def optional_text(payload: dict, field: str, maximum: int) -> str | None:
    value = payload.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return text(value, field, 1, maximum)


def load_user(user_id: int) -> dict:
    row = get_db().execute(f"SELECT {USER_COLUMNS} FROM app_user u WHERE u.user_id = %s", (user_id,)).fetchone()
    if not row:
        raise ApiError(404, "USER_NOT_FOUND", "用户不存在")
    return row


def active_admins_excluding(user_id: int) -> int:
    return get_db().execute(
        "SELECT count(*) AS n FROM app_user WHERE system_role = 'admin' AND is_active AND user_id <> %s",
        (user_id,),
    ).fetchone()["n"]


class AdminUsers(Resource):
    method_decorators = [require_user]

    def get(self):
        require_admin()
        rows = get_db().execute(
            f"SELECT {USER_COLUMNS} FROM app_user u ORDER BY u.is_active DESC, u.user_id"
        ).fetchall()
        return success(rows)

    def post(self):
        require_admin()
        payload = body_json()
        username = payload.get("username")
        if not isinstance(username, str) or not USERNAME.match(username):
            raise ApiError(400, "INVALID_USERNAME", "用户名须以小写字母开头，只含小写字母、数字和下划线，长度 3–32")
        display_name = text(payload.get("display_name"), "display_name", 1, 100)
        system_role = payload.get("system_role", "member")
        if system_role not in SYSTEM_ROLES:
            raise ApiError(400, "INVALID_PARAMETER", "system_role 仅支持 admin、pi 或 member")
        try:
            row = get_db().execute(
                """
                INSERT INTO app_user(username, display_name, lab_title, research_focus, system_role, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING user_id
                """,
                (
                    username,
                    display_name,
                    optional_text(payload, "lab_title", 100),
                    optional_text(payload, "research_focus", 300),
                    system_role,
                    generate_password_hash(password(payload.get("password"))),
                ),
            ).fetchone()
        except UniqueViolation:
            raise ApiError(409, "USERNAME_TAKEN", "该用户名已存在") from None
        return success(load_user(row["user_id"]), 201)


class AdminUserDetail(Resource):
    method_decorators = [require_user]

    def patch(self, user_id):
        require_admin()
        current = load_user(user_id)
        payload = body_json()
        updates: dict = {}
        if "display_name" in payload:
            updates["display_name"] = text(payload["display_name"], "display_name", 1, 100)
        for field, limit in (("lab_title", 100), ("research_focus", 300)):
            if field in payload:
                updates[field] = optional_text(payload, field, limit)
        if "system_role" in payload:
            if payload["system_role"] not in SYSTEM_ROLES:
                raise ApiError(400, "INVALID_PARAMETER", "system_role 仅支持 admin、pi 或 member")
            updates["system_role"] = payload["system_role"]
        if "is_active" in payload:
            if not isinstance(payload["is_active"], bool):
                raise ApiError(400, "INVALID_PARAMETER", "is_active 必须为布尔值")
            updates["is_active"] = payload["is_active"]
        if not updates:
            raise ApiError(400, "INVALID_PARAMETER", "没有可更新的字段")
        drops_admin = "system_role" in updates and updates["system_role"] != "admin"
        if user_id == g.current_user["user_id"] and (updates.get("is_active") is False or drops_admin):
            raise ApiError(409, "CANNOT_DEMOTE_SELF", "不能停用自己或取消自己的管理员身份")
        loses_admin = current["system_role"] == "admin" and (
            drops_admin or updates.get("is_active") is False
        )
        if loses_admin and active_admins_excluding(user_id) == 0:
            raise ApiError(409, "LAST_ADMIN", "系统至少需要一位启用的管理员")
        assignments = ", ".join(f"{column} = %s" for column in updates)
        get_db().execute(
            f"UPDATE app_user SET {assignments}, updated_at = now() WHERE user_id = %s",
            [*updates.values(), user_id],
        )
        return success(load_user(user_id))


class AdminUserPassword(Resource):
    method_decorators = [require_user]

    def post(self, user_id):
        require_admin()
        load_user(user_id)
        new_password = password(body_json().get("password"))
        get_db().execute(
            "UPDATE app_user SET password_hash = %s, updated_at = now() WHERE user_id = %s",
            (generate_password_hash(new_password), user_id),
        )
        return success({"user_id": user_id, "password_reset": True})


class AdminProjects(Resource):
    """All projects, so an admin can assign people to projects they are not a member of."""

    method_decorators = [require_user]

    def get(self):
        require_admin()
        return success(get_db().execute(
            "SELECT project_id, accession, title FROM project ORDER BY accession"
        ).fetchall())


class UserDirectory(Resource):
    """Active accounts an owner can add to a project (names only, no memberships)."""

    method_decorators = [require_user]

    def get(self):
        if not is_admin():
            owns = get_db().execute(
                "SELECT 1 FROM project_membership WHERE user_id = %s AND role = 'owner' LIMIT 1",
                (g.current_user["user_id"],),
            ).fetchone()
            if not owns:
                raise ApiError(403, "OWNER_REQUIRED", "只有项目负责人或管理员可以查看账号目录")
        return success(get_db().execute(
            """
            SELECT user_id, username, display_name, lab_title FROM app_user
            WHERE is_active ORDER BY display_name, username
            """
        ).fetchall())


def manage_access(project_id: int) -> dict:
    """Owners manage their project's members; admins manage every project's."""
    if is_admin():
        project = get_db().execute(
            "SELECT project_id, accession, title FROM project WHERE project_id = %s", (project_id,)
        ).fetchone()
        if not project:
            raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
        return project
    return project_access(project_id, "owner")


MEMBER_QUERY = """
    SELECT u.user_id, u.username, u.display_name, u.lab_title, u.is_active,
        pm.role, pm.created_at, pm.updated_at,
        gb.display_name AS granted_by_name
    FROM project_membership pm
    JOIN app_user u ON u.user_id = pm.user_id
    LEFT JOIN app_user gb ON gb.user_id = pm.granted_by
    WHERE pm.project_id = %s
"""


class ProjectMembers(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        if not is_admin():
            project_access(project_id)
        else:
            manage_access(project_id)
        rows = get_db().execute(
            MEMBER_QUERY + """
            ORDER BY CASE pm.role WHEN 'owner' THEN 0 WHEN 'maintainer' THEN 1 ELSE 2 END, u.display_name
            """,
            (project_id,),
        ).fetchall()
        return success(rows)


class ProjectMemberDetail(Resource):
    method_decorators = [require_user]

    def put(self, project_id, user_id):
        """Add a user to the project or change their role."""
        manage_access(project_id)
        role = body_json().get("role")
        if role not in PROJECT_ROLES:
            raise ApiError(400, "INVALID_PARAMETER", "role 仅支持 viewer、maintainer、owner")
        target = get_db().execute(
            "SELECT is_active FROM app_user WHERE user_id = %s", (user_id,)
        ).fetchone()
        if not target:
            raise ApiError(404, "USER_NOT_FOUND", "用户不存在")
        if not target["is_active"]:
            raise ApiError(409, "USER_INACTIVE", "已停用的账号不能加入项目")
        try:
            row = get_db().execute(
                """
                INSERT INTO project_membership(project_id, user_id, role, granted_by)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (project_id, user_id) DO UPDATE
                    SET role = EXCLUDED.role, granted_by = EXCLUDED.granted_by, updated_at = now()
                RETURNING (xmax = 0) AS inserted
                """,
                (project_id, user_id, role, g.current_user["user_id"]),
            ).fetchone()
        except CheckViolation:
            raise ApiError(409, "LAST_OWNER", "项目至少需要一位负责人") from None
        member = get_db().execute(MEMBER_QUERY + " AND pm.user_id = %s", (project_id, user_id)).fetchone()
        return success(member, 201 if row["inserted"] else 200)

    def delete(self, project_id, user_id):
        manage_access(project_id)
        try:
            row = get_db().execute(
                "DELETE FROM project_membership WHERE project_id = %s AND user_id = %s RETURNING user_id",
                (project_id, user_id),
            ).fetchone()
        except CheckViolation:
            raise ApiError(409, "LAST_OWNER", "项目至少需要一位负责人") from None
        if not row:
            raise ApiError(404, "MEMBER_NOT_FOUND", "该用户不是项目成员")
        return success({"project_id": project_id, "user_id": user_id, "removed": True})
