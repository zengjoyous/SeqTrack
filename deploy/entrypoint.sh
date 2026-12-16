#!/bin/sh
set -eu

: "${SECRET_KEY:?SECRET_KEY is required}"

# Resolve split application credentials without exposing the resulting conninfo.
# The runtime container never receives the PostgreSQL administrator password.
python -c '
import os
from app.config import Config
from psycopg.conninfo import conninfo_to_dict

if not Config.DATABASE_URL:
    raise SystemExit("DATABASE_URL or APP_DB_HOST/APP_DB_PASSWORD is required")
user = conninfo_to_dict(Config.DATABASE_URL).get("user")
if user != "seqtrack_app":
    raise SystemExit("Container database connection must use seqtrack_app")
'

exec "$@"
