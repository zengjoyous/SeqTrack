from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def database_url():
    """Accept a local URL or safely encode split container credentials as conninfo."""
    configured = os.environ.get("DATABASE_URL")
    if configured:
        return configured
    host = os.environ.get("APP_DB_HOST")
    if not host:
        return None
    password = os.environ.get("APP_DB_PASSWORD")
    if password is None:
        raise RuntimeError("APP_DB_PASSWORD is required when APP_DB_HOST is set")
    return make_conninfo(
        host=host,
        port=os.environ.get("APP_DB_PORT", "5432"),
        dbname=os.environ.get("APP_DB_NAME", "seqtrack_p08"),
        user=os.environ.get("APP_DB_USER", "seqtrack_app"),
        password=password,
        connect_timeout=os.environ.get("APP_DB_CONNECT_TIMEOUT", "10"),
    )


class Config:
    DATABASE_URL = database_url()
    SECRET_KEY = os.environ.get("SECRET_KEY")
    TOKEN_EXPIRES_HOURS = int(os.environ.get("TOKEN_EXPIRES_HOURS", "8"))
    DATA_ROOT = Path(os.environ.get("DATA_ROOT", ROOT / "data")).resolve()
    JSON_SORT_KEYS = False
    # Uploaded sequencing files are small synthetic examples; keep the limit
    # explicit so Nginx (client_max_body_size) and Flask agree.
    UPLOAD_MAX_BYTES = int(os.environ.get("UPLOAD_MAX_BYTES", str(20 * 1024 * 1024)))
    MAX_CONTENT_LENGTH = UPLOAD_MAX_BYTES + 1024 * 1024
