from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from bootstrap import ROOT, digest, import_snapshot, migrate, seed_demo

DATABASE_NAME = re.compile(r"seqtrack_[a-z0-9_]+")
RUNTIME_ROLE = "seqtrack_app"
SEED_VARIABLES = (
    "SEED_LAB_PASSWORD",
)


def required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def target_database() -> str:
    name = required_env("PGDATABASE")
    if not DATABASE_NAME.fullmatch(name) or len(name.encode("ascii")) > 63:
        raise RuntimeError("PGDATABASE must be a PostgreSQL-safe seqtrack_ database name")
    return name


def admin_connection(database: str):
    port = int(os.environ.get("PGPORT", "5432"))
    if not 1 <= port <= 65535:
        raise RuntimeError("PGPORT must be between 1 and 65535")
    password = os.environ.get("PGPASSWORD") or required_env("POSTGRES_PASSWORD")
    return psycopg.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=port,
        dbname=database,
        user=required_env("PGUSER"),
        password=password,
        connect_timeout=int(os.environ.get("PGCONNECT_TIMEOUT", "10")),
        row_factory=psycopg.rows.dict_row,
        options="-c client_encoding=UTF8",
    )


def ensure_runtime_role(conn, database: str, role: str, password: str) -> None:
    """Create or rotate the restricted login without interpolating SQL values."""
    if role != RUNTIME_ROLE:
        raise RuntimeError(f"APP_DB_USER must be {RUNTIME_ROLE}")
    if role == required_env("PGUSER"):
        raise RuntimeError("The application role must differ from the administrator role")

    with conn.transaction():
        exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
        ).fetchone()
        action = "ALTER" if exists else "CREATE"
        statement = sql.SQL(
            "{} ROLE {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN PASSWORD {}"
        ).format(sql.SQL(action), sql.Identifier(role), sql.Literal(password))
        # Do not log statement.as_string(): it intentionally contains a literal secret.
        conn.execute(statement)
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database), sql.Identifier(role)
            )
        )
    print(f"Runtime role {role} is ready; administrator credentials remain initialization-only")


def grant_default_privileges(conn, role: str) -> None:
    administrator = required_env("PGUSER")
    with conn.transaction():
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "GRANT SELECT ON TABLES TO {}"
            ).format(sql.Identifier(administrator), sql.Identifier(role))
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "GRANT USAGE, SELECT ON SEQUENCES TO {}"
            ).format(sql.Identifier(administrator), sql.Identifier(role))
        )


def snapshot_is_current(conn) -> bool:
    """Validate bundled files and suppress duplicate imports of a succeeded snapshot."""
    manifest = json.loads((ROOT / "data" / "raw" / "manifest.json").read_text(encoding="utf-8"))
    raw_path = ROOT / manifest["raw_file"]
    subset_path = ROOT / manifest["subset_file"]
    if digest(raw_path) != manifest["raw_sha256"]:
        raise ValueError("ENA raw snapshot checksum mismatch")
    if digest(subset_path) != manifest["subset_sha256"]:
        raise ValueError("ENA subset checksum mismatch")

    existing = conn.execute(
        """
        SELECT import_batch_id FROM import_batch
        WHERE source_name = %s AND raw_sha256 = %s AND subset_sha256 = %s
            AND status = 'succeeded'
        ORDER BY import_batch_id DESC LIMIT 1
        """,
        (manifest["source_name"], manifest["raw_sha256"], manifest["subset_sha256"]),
    ).fetchone()
    if existing:
        print(
            f"ENA snapshot already imported in batch {existing['import_batch_id']}; skipping"
        )
        return True
    return False


def run() -> None:
    database = target_database()
    role = os.environ.get("APP_DB_USER", RUNTIME_ROLE)
    app_password = required_env("APP_DB_PASSWORD")
    for variable in SEED_VARIABLES:
        required_env(variable)

    with admin_connection(database) as conn:
        ensure_runtime_role(conn, database, role, app_password)
        migrate(conn)
        print("Database migrations applied (already-applied versions are skipped)")
        if not snapshot_is_current(conn):
            summary = import_snapshot(conn)
            print("ENA snapshot imported: " + json.dumps(summary, ensure_ascii=False))
        seed_demo(conn)
        grant_default_privileges(conn, role)
        print("Idempotent demo users, memberships, workflows, QC and analyses are ready")


def main() -> None:
    try:
        run()
    except Exception as exc:
        # Avoid tracebacks that could expose connection details in aggregate logs.
        print(f"Initialization failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    print("SeqTrack initialization completed successfully")


if __name__ == "__main__":
    main()
