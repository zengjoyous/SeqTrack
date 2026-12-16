from datetime import date, datetime
from decimal import Decimal

from flask import Flask, request
from flask.json.provider import DefaultJSONProvider
from psycopg.errors import IntegrityError, UniqueViolation
from werkzeug.exceptions import HTTPException

from .config import Config
from .db import close_db, get_db
from .errors import ApiError


class ApiJSONProvider(DefaultJSONProvider):
    """Serialize values exactly as documented in docs/openapi.yaml.

    Flask's default emits RFC 1123 strings for dates ("Mon, 14 Dec 2026 ...")
    and strings for NUMERIC. The contract promises RFC 3339 date-time,
    ISO dates and JSON numbers; a DATE rendered as midnight GMT also shifts
    by one day in browsers west of UTC.
    """

    ensure_ascii = False
    sort_keys = False

    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        return DefaultJSONProvider.default(value)


def create_app(test_config=None):
    app = Flask(__name__)
    app.json = ApiJSONProvider(app)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.config.get("DATABASE_URL"):
        raise RuntimeError("DATABASE_URL is required")
    if not app.config.get("SECRET_KEY") or len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError("SECRET_KEY must contain at least 32 characters")
    app.teardown_appcontext(close_db)

    from .api import register_api

    register_api(app)

    @app.get("/api/v1/health")
    def health():
        get_db().execute("SELECT 1").fetchone()
        return {"data": {"status": "ok"}}

    @app.errorhandler(ApiError)
    def api_error(error):
        return error.as_response()

    @app.errorhandler(UniqueViolation)
    def unique_violation(_error):
        return {
            "error": {"code": "RESOURCE_CONFLICT", "message": "唯一标识或业务记录已存在"}
        }, 409

    @app.errorhandler(IntegrityError)
    def integrity_error(_error):
        return {
            "error": {"code": "INTEGRITY_REJECTED", "message": "操作违反数据库完整性约束"}
        }, 409

    @app.errorhandler(HTTPException)
    def http_error(error):
        codes = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE"}
        return {
            "error": {
                "code": codes.get(error.code, "HTTP_ERROR"),
                "message": error.description,
            }
        }, error.code

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.exception("Unhandled API error", exc_info=error)
        return {
            "error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误"}
        }, 500

    @app.after_request
    def response_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
