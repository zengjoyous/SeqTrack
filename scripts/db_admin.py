from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
DATABASE_NAME = re.compile(r"seqtrack_[a-z0-9_]+")
REQUIRED_TABLES = (
    "app_user",
    "project",
    "sample",
    "library_prep",
    "sequencing_run",
    "data_file",
    "workflow_version",
    "analysis_run",
    "qc_measurement",
    "import_batch",
    "schema_migrations",
)


class DbAdminError(RuntimeError):
    pass


def validate_database_name(name: str) -> str:
    """Allow only explicit, PostgreSQL-safe SeqTrack database identifiers."""
    if not DATABASE_NAME.fullmatch(name) or len(name.encode("ascii")) > 63:
        raise DbAdminError(
            "Database must match seqtrack_[a-z0-9_]+ and be at most 63 bytes; "
            "for example seqtrack_p08 or seqtrack_p08_test"
        )
    return name


def pg_port() -> int:
    try:
        port = int(os.environ.get("PGPORT", "5432"))
    except ValueError as exc:
        raise DbAdminError("PGPORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise DbAdminError("PGPORT must be between 1 and 65535")
    return port


def pg_user() -> str:
    user = os.environ.get("PGUSER")
    if not user:
        raise DbAdminError("PGUSER is required; passwords must come from PGPASSWORD or .pgpass")
    return user


def pg_host() -> str:
    return os.environ.get("PGHOST", "127.0.0.1")


def pg_password() -> str | None:
    value = os.environ.get("PGPASSWORD") or os.environ.get("POSTGRES_PASSWORD")
    return value if value else None


def maintenance_database() -> str:
    return os.environ.get("PGMAINTENANCEDB", "postgres")


def connection_kwargs(database: str) -> dict:
    kwargs = {
        "host": pg_host(),
        "port": pg_port(),
        "user": pg_user(),
        "dbname": database,
        "connect_timeout": int(os.environ.get("PGCONNECT_TIMEOUT", "10")),
        "autocommit": True,
        "options": "-c client_encoding=UTF8",
    }
    # Passing a psycopg kwarg keeps the password out of process arguments and URIs.
    password = pg_password()
    if password is not None:
        kwargs["password"] = password
    return kwargs


def connect(database: str):
    return psycopg.connect(**connection_kwargs(database))


def client_args(database: str) -> list[str]:
    return [
        "--host",
        pg_host(),
        "--port",
        str(pg_port()),
        "--username",
        pg_user(),
        "--no-password",
        "--dbname",
        validate_database_name(database),
    ]


def subprocess_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.update({"PGHOST": pg_host(), "PGPORT": str(pg_port()), "PGUSER": pg_user()})
    password = pg_password()
    if password is not None:
        env["PGPASSWORD"] = password
    else:
        env.pop("PGPASSWORD", None)
    # subprocess receives the password only through the inherited environment.
    return env


def execute_tool(argv: list[str], label: str, stdout=None) -> None:
    print(f"Executing {Path(argv[0]).name}: {label}")
    executable = shutil.which(argv[0])
    if not executable:
        raise DbAdminError(f"PostgreSQL client tool not found on PATH: {argv[0]}")
    subprocess.run(
        [executable, *argv[1:]],
        env=subprocess_environment(),
        check=True,
        stdout=stdout,
        text=False,
    )


def verify_archive(backup: Path, dry_run: bool = False) -> None:
    if dry_run:
        print(f"DRY-RUN: would list and validate archive {backup}")
        return
    execute_tool(
        ["pg_restore", "--list", os.fspath(backup)],
        f"read archive directory for {backup.name}",
        stdout=subprocess.DEVNULL,
    )


def database_exists(conn, name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        is not None
    )


def create_database(conn, name: str) -> None:
    validate_database_name(name)
    if database_exists(conn, name):
        raise DbAdminError(f"Refusing to overwrite unexpected existing database {name}")
    conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    print(f"Created isolated staging database {name}")


def drop_database(conn, name: str) -> None:
    validate_database_name(name)
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    print(f"Dropped database {name}")


def rename_database(conn, old_name: str, new_name: str) -> None:
    validate_database_name(old_name)
    validate_database_name(new_name)
    conn.execute(
        sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
            sql.Identifier(old_name), sql.Identifier(new_name)
        )
    )
    print(f"Renamed staged database {old_name} to {new_name}")


def temporary_name(target: str, purpose: str) -> str:
    suffix = f"_{purpose}_{secrets.token_hex(5)}"
    return validate_database_name(f"{target[: 63 - len(suffix)]}{suffix}")


def restore_into_staging(stage: str, backup: Path) -> None:
    execute_tool(
        [
            "pg_restore",
            *client_args(stage),
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            os.fspath(backup),
        ],
        f"restore {backup.name} into isolated database {stage}",
    )


def grant_runtime_access(conn, stage: str) -> None:
    role = os.environ.get("APP_DB_USER", "seqtrack_app")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise DbAdminError("APP_DB_USER is not a safe PostgreSQL role identifier")
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
        print(f"Runtime role {role} does not exist; no application grants added")
        return
    conn.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(stage), sql.Identifier(role)
        )
    )
    from bootstrap import grant_app_privileges  # same least-privilege set as a fresh install

    grant_app_privileges(conn, role)


def verify_staged_schema(stage: str) -> None:
    checks = " OR ".join(
        f"to_regclass('public.{table}') IS NULL" for table in REQUIRED_TABLES
    )
    check_sql = f"""
DO $$
BEGIN
    IF {checks} THEN
        RAISE EXCEPTION 'SeqTrack schema verification failed: required tables are missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.schema_migrations) THEN
        RAISE EXCEPTION 'SeqTrack schema verification failed: no applied migrations';
    END IF;
END
$$;
"""
    execute_tool(
        [
            "psql",
            *client_args(stage),
            "--no-psqlrc",
            "--set=ON_ERROR_STOP=1",
            "--quiet",
            "--command",
            check_sql,
        ],
        f"verify required SeqTrack tables and migrations in {stage}",
        stdout=subprocess.DEVNULL,
    )
    with connect(stage) as conn:
        grant_runtime_access(conn, stage)


def resolve_backup(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise DbAdminError(f"Backup file does not exist: {path}")
    return path


def data_root() -> Path:
    return Path(os.environ.get("DATA_ROOT", ROOT / "data")).expanduser().resolve()


# Directories whose every file must be registered in data_file. Staging is the pool of
# files waiting to be registered, so unregistered files there are expected.
TRACKED_DIRECTORIES = ("uploads", "results")
SCRATCH_DIRECTORIES = ("uploads/.incoming", "results/.work")


def scan_files(database: str) -> tuple[list[Path], list[str], list[Path]]:
    """Return (unregistered files, registered URIs with no file, scratch leftovers)."""
    root = data_root()
    with connect(database) as conn:
        registered = {
            row[0] for row in conn.execute(
                "SELECT storage_uri FROM data_file WHERE NOT is_remote"
            ).fetchall()
        }
    scratch = [root / item for item in SCRATCH_DIRECTORIES]
    on_disk = set()
    leftovers = []
    for top in TRACKED_DIRECTORIES:
        for path in sorted((root / top).rglob("*")):
            if not path.is_file():
                continue
            if any(parent in scratch for parent in path.parents):
                leftovers.append(path)
                continue
            on_disk.add(path.relative_to(root).as_posix())
    unregistered = sorted(root / uri for uri in on_disk - registered)
    missing = sorted(
        uri for uri in registered
        if uri.split("/", 1)[0] in (*TRACKED_DIRECTORIES, "staging") and not (root / uri).is_file()
    )
    return unregistered, missing, leftovers


def check_files(args) -> None:
    target = validate_database_name(args.database)
    unregistered, missing, leftovers = scan_files(target)
    root = data_root()
    print(f"Data root: {root}")
    print(f"Unregistered files: {len(unregistered)}; scratch leftovers: {len(leftovers)}; registered but missing: {len(missing)}")
    for path in [*unregistered, *leftovers]:
        print(f"  extra    {path.relative_to(root)}")
    for uri in missing:
        print(f"  missing  {uri}")
    if args.remove and (unregistered or leftovers):
        if args.dry_run:
            print("DRY-RUN: would delete the extra files listed above")
        else:
            for path in [*unregistered, *leftovers]:
                path.unlink()
            print(f"Deleted {len(unregistered) + len(leftovers)} files that no record refers to")
    if missing:
        raise DbAdminError("Some registered files are missing on disk; restore the file backup")


def backup_files(output: Path) -> Path:
    """Archive the tracked and staging directories next to the database dump."""
    import tarfile

    root = data_root()
    archive = output.with_name(output.stem + ".files.tar.gz")
    partial = archive.with_name(archive.name + ".partial")
    with tarfile.open(partial, "w:gz") as tar:
        for top in (*TRACKED_DIRECTORIES, "staging"):
            directory = root / top
            if directory.is_dir():
                tar.add(
                    directory, arcname=top,
                    filter=lambda item: None if any(
                        item.name == scratch or item.name.startswith(scratch + "/")
                        for scratch in SCRATCH_DIRECTORIES
                    ) else item,
                )
    os.replace(partial, archive)
    return archive


def backup_database(args) -> None:
    target = validate_database_name(args.database)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else ROOT / "backups" / f"{target}_{timestamp}.dump"
    )
    if output.exists() and not args.force:
        raise DbAdminError(f"Backup already exists (use --force to replace it): {output}")
    partial = output.with_name(output.name + ".partial")

    if args.dry_run:
        print(f"DRY-RUN: would run pg_dump for {target} into {output}")
        print("DRY-RUN: would validate the archive with pg_restore --list")
        print("DRY-RUN: no command executed and no file created")
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        execute_tool(
            [
                "pg_dump",
                *client_args(target),
                "--format=custom",
                "--file",
                os.fspath(partial),
            ],
            f"back up explicit target {target} to {output}",
        )
        verify_archive(partial)
        os.replace(partial, output)
    finally:
        if partial.exists():
            partial.unlink()
    print(f"Backup completed and archive directory verified: {output}")
    if args.with_files:
        archive = backup_files(output)
        print(f"Files archived alongside the dump: {archive}")
    print("Run the verify command for a full isolated restore test before relying on this backup")


def verify_backup(args) -> None:
    target = validate_database_name(args.database)
    backup = resolve_backup(args.backup)
    if args.dry_run:
        print(f"DRY-RUN: would restore {backup} to a temporary {target}_verify_* database")
        print("DRY-RUN: would validate schema and drop only that temporary database")
        print("DRY-RUN: no command executed and no database created")
        return

    verify_archive(backup)
    stage = temporary_name(target, "verify")
    with connect(maintenance_database()) as admin:
        create_database(admin, stage)
        try:
            restore_into_staging(stage, backup)
            verify_staged_schema(stage)
        finally:
            if database_exists(admin, stage):
                drop_database(admin, stage)
    print(f"Full restore verification succeeded; explicit target {target} was not changed")


def restore_backup(args) -> None:
    target = validate_database_name(args.database)
    if args.confirm != target:
        raise DbAdminError("--confirm must exactly match --database for restore")
    backup = resolve_backup(args.backup)
    if args.dry_run:
        print(f"DRY-RUN: would restore {backup} into a temporary {target}_restore_* database")
        print("DRY-RUN: would validate the staged restore before touching the target")
        if args.replace:
            print(f"DRY-RUN: would replace only confirmed target {target} after verification")
        else:
            print(f"DRY-RUN: would require target {target} not to exist")
        print("DRY-RUN: no command executed and no database created, dropped, or renamed")
        return

    verify_archive(backup)
    stage = temporary_name(target, "restore")
    target_dropped = False
    stage_exists = False
    with connect(maintenance_database()) as admin:
        if database_exists(admin, target) and not args.replace:
            raise DbAdminError(
                f"Target {target} exists; use --replace and --confirm {target} after stopping the application"
            )
        create_database(admin, stage)
        stage_exists = True
        try:
            restore_into_staging(stage, backup)
            verify_staged_schema(stage)
            if database_exists(admin, target):
                if not args.replace:
                    raise DbAdminError(f"Target {target} appeared during restore; refusing to replace it")
                drop_database(admin, target)
                target_dropped = True
            rename_database(admin, stage, target)
            stage_exists = False
        finally:
            if stage_exists and not target_dropped and database_exists(admin, stage):
                drop_database(admin, stage)
            elif stage_exists and target_dropped:
                print(
                    f"WARNING: staged database {stage} was retained because replacement did not finish",
                    file=sys.stderr,
                )
    print(f"Restore completed for confirmed target {target}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Safe SeqTrack backup, isolated verification and staged restore"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show planned effects without executing tools or SQL"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup = subparsers.add_parser("backup", help="create a custom-format pg_dump backup")
    backup.add_argument("--database", required=True, help="explicit seqtrack_ target database")
    backup.add_argument("--output", help="backup path; defaults to backups/<db>_<UTC time>.dump")
    backup.add_argument("--force", action="store_true", help="replace an existing backup file")
    backup.add_argument(
        "--with-files", action="store_true",
        help="also archive uploads, results and staging to <backup>.files.tar.gz",
    )
    backup.set_defaults(handler=backup_database)

    files = subparsers.add_parser(
        "files", help="compare the data directory with data_file: unregistered, missing, leftovers"
    )
    files.add_argument("--database", required=True, help="explicit seqtrack_ target database")
    files.add_argument("--remove", action="store_true", help="delete files no record refers to")
    files.set_defaults(handler=check_files)

    verify = subparsers.add_parser("verify", help="test a full restore in a temporary database")
    verify.add_argument("--database", required=True, help="explicit seqtrack_ target namespace")
    verify.add_argument("--backup", required=True, help="custom-format backup file")
    verify.set_defaults(handler=verify_backup)

    restore = subparsers.add_parser("restore", help="verify a staged restore, then activate it")
    restore.add_argument("--database", required=True, help="explicit seqtrack_ target database")
    restore.add_argument("--backup", required=True, help="custom-format backup file")
    restore.add_argument("--confirm", required=True, help="must exactly repeat the target database")
    restore.add_argument(
        "--replace", action="store_true", help="replace the confirmed target only after staging succeeds"
    )
    restore.set_defaults(handler=restore_backup)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        args.handler(args)
    except (DbAdminError, psycopg.Error, OSError, subprocess.CalledProcessError) as exc:
        print(f"Database administration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
