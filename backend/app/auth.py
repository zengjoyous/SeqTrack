from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import current_app, g, request
from werkzeug.security import check_password_hash

from .db import get_db
from .errors import ApiError


def issue_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["user_id"]),
        "username": user["username"],
        "iat": now,
        "exp": now + timedelta(hours=current_app.config["TOKEN_EXPIRES_HOURS"]),
    }
    return jwt.encode(payload, current_app.config["SECRET_KEY"], algorithm="HS256")


def require_user(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ApiError(401, "UNAUTHENTICATED", "请提供有效的 Bearer Token")
        token = header.removeprefix("Bearer ").strip()
        try:
            payload = jwt.decode(
                token,
                current_app.config["SECRET_KEY"],
                algorithms=["HS256"],
            )
            user_id = int(payload["sub"])
        except (jwt.PyJWTError, KeyError, ValueError):
            raise ApiError(401, "UNAUTHENTICATED", "登录凭证无效或已过期") from None
        user = get_db().execute(
            """
            SELECT user_id, username, display_name, lab_title, research_focus, system_role, is_active
            FROM app_user WHERE user_id = %s
            """,
            (user_id,),
        ).fetchone()
        if not user or not user["is_active"]:
            raise ApiError(401, "UNAUTHENTICATED", "用户不存在或已停用")
        g.current_user = user
        return view(*args, **kwargs)

    return wrapped


ROLE_RANK = {"viewer": 1, "maintainer": 2, "owner": 3}
ROLE_ERRORS = {
    "maintainer": ("MAINTAINER_REQUIRED", "此操作需要项目维护者或负责人权限"),
    "owner": ("OWNER_REQUIRED", "此操作需要项目负责人权限"),
}


def roles_at_least(required_role: str) -> list[str]:
    """Project roles that satisfy ``required_role`` (owner > maintainer > viewer)."""
    floor = ROLE_RANK[required_role]
    return [role for role, rank in ROLE_RANK.items() if rank >= floor]


def has_role(role: str | None, required_role: str) -> bool:
    return bool(role) and ROLE_RANK.get(role, 0) >= ROLE_RANK[required_role]


def deny(required_role: str):
    code, message = ROLE_ERRORS.get(required_role, ("PROJECT_ACCESS_DENIED", "你不是该项目成员"))
    raise ApiError(403, code, message)


def is_admin() -> bool:
    return g.current_user.get("system_role") == "admin"


def require_admin() -> None:
    if not is_admin():
        raise ApiError(403, "ADMIN_REQUIRED", "此操作需要系统管理员权限")


def can_create_projects() -> bool:
    """PIs and admins may open new lab projects."""
    return g.current_user.get("system_role") in ("admin", "pi")


def require_project_creator() -> None:
    if not can_create_projects():
        raise ApiError(403, "PI_REQUIRED", "只有课题组长（PI）或系统管理员可以新建项目")


def project_access(project_id: int, required_role="viewer") -> dict:
    project = get_db().execute(
        "SELECT project_id, accession, title FROM project WHERE project_id = %s",
        (project_id,),
    ).fetchone()
    if not project:
        raise ApiError(404, "PROJECT_NOT_FOUND", "项目不存在")
    membership = get_db().execute(
        """
        SELECT role FROM project_membership
        WHERE project_id = %s AND user_id = %s
        """,
        (project_id, g.current_user["user_id"]),
    ).fetchone()
    if not membership:
        raise ApiError(403, "PROJECT_ACCESS_DENIED", "你不是该项目成员")
    if not has_role(membership["role"], required_role):
        deny(required_role)
    return {**project, "role": membership["role"]}


def sample_access(sample_id: int, required_role="viewer") -> dict:
    exists = get_db().execute(
        "SELECT 1 FROM sample WHERE sample_id = %s", (sample_id,)
    ).fetchone()
    if not exists:
        raise ApiError(404, "SAMPLE_NOT_FOUND", "样本不存在")
    access = get_db().execute(
        """
        SELECT p.project_id, p.accession, p.title, pm.role
        FROM project_sample ps
        JOIN project p ON p.project_id = ps.project_id
        JOIN project_membership pm ON pm.project_id = p.project_id
        WHERE ps.sample_id = %s AND pm.user_id = %s AND pm.role = ANY(%s)
        ORDER BY CASE pm.role WHEN 'owner' THEN 0 WHEN 'maintainer' THEN 1 ELSE 2 END, p.accession
        LIMIT 1
        """,
        (sample_id, g.current_user["user_id"], roles_at_least(required_role)),
    ).fetchone()
    if not access:
        if required_role == "viewer":
            raise ApiError(403, "PROJECT_ACCESS_DENIED", "你无权查看该样本")
        deny(required_role)
    return access


def analysis_access(analysis_run_id: int, required_role="viewer") -> dict:
    access = get_db().execute(
        """
        SELECT ar.analysis_run_id, ar.project_id, p.accession AS project_accession,
            p.title AS project_title, pm.role
        FROM analysis_run ar
        JOIN project p ON p.project_id = ar.project_id
        LEFT JOIN project_membership pm
            ON pm.project_id = ar.project_id AND pm.user_id = %s
        WHERE ar.analysis_run_id = %s
        """,
        (g.current_user["user_id"], analysis_run_id),
    ).fetchone()
    if not access:
        raise ApiError(404, "RUN_NOT_FOUND", "分析运行不存在")
    if not access["role"]:
        raise ApiError(403, "PROJECT_ACCESS_DENIED", "你不是该运行所属项目的成员")
    if not has_role(access["role"], required_role):
        deny(required_role)
    return access
