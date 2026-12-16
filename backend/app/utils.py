from __future__ import annotations

import math

from flask import request

from .errors import ApiError


def body_json() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError(400, "INVALID_JSON", "请求体必须是 JSON 对象")
    return payload


def integer(value, field: str, minimum=1, maximum=None) -> int:
    if isinstance(value, bool):
        raise ApiError(400, "INVALID_PARAMETER", f"{field} 必须是整数")
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "INVALID_PARAMETER", f"{field} 必须是整数") from None
    if result < minimum or (maximum is not None and result > maximum):
        limit = f"{minimum}–{maximum}" if maximum is not None else f">= {minimum}"
        raise ApiError(400, "INVALID_PARAMETER", f"{field} 必须在范围 {limit} 内")
    return result


def pagination() -> tuple[int, int, int]:
    page = integer(request.args.get("page", 1), "page", 1, 100000)
    page_size = integer(request.args.get("page_size", 20), "page_size", 1, 100)
    return page, page_size, (page - 1) * page_size


def page_meta(page: int, page_size: int, total: int) -> dict:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": math.ceil(total / page_size) if total else 0,
    }


def enum_arg(name: str, allowed: set[str]) -> str | None:
    value = request.args.get(name)
    if value and value not in allowed:
        raise ApiError(400, "INVALID_PARAMETER", f"{name} 仅支持：{', '.join(sorted(allowed))}")
    return value


def text(value, field: str, minimum=1, maximum=200) -> str:
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ApiError(400, "INVALID_PARAMETER", f"{field} 长度必须为 {minimum}–{maximum} 个字符")
    return value.strip()


def success(data, status=200, meta=None):
    payload = {"data": data}
    if meta is not None:
        payload["meta"] = meta
    return payload, status
