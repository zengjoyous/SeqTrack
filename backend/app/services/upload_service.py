"""Store an uploaded file: stream to disk, validate the format, register it.

The file system and PostgreSQL are two stores that cannot share one ACID
transaction, so the order is chosen to make every failure recoverable:

1. stream into ``uploads/.incoming/<random>`` while hashing and counting bytes;
2. validate the complete file with the format parser (reject before anything
   becomes visible);
3. move it atomically (``os.replace`` on the same file system) to its final
   name ``uploads/<project>/<sha256[:12]>_<name>``;
4. insert ``data_file`` and ``file_sample`` in one database transaction;
5. if step 4 fails, delete the file moved in step 3 (compensation).

A crash between 3 and 4 can leave an unregistered file on disk but never a
database row pointing at a missing file; such orphans are overwritten by the
next upload of the same content and can be found by comparing the directory
with ``data_file.storage_uri``.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from ..errors import ApiError
from ..formats import FormatError, detect_format, validate_file

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")
CHUNK = 1024 * 1024


def check_name(file_name: str) -> str:
    if not file_name or Path(file_name).name != file_name or not SAFE_NAME.match(file_name):
        raise ApiError(400, "INVALID_FILE_NAME", "文件名只能包含字母、数字、点、下划线和连字符，且不能含路径")
    try:
        detect_format(file_name)
    except FormatError as error:
        raise ApiError(400, "INVALID_FILE_FORMAT", str(error)) from None
    return file_name


def stream_to_incoming(stream, data_root: Path, max_bytes: int) -> tuple[Path, str, int]:
    incoming = data_root / "uploads" / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    temp = incoming / uuid.uuid4().hex
    digest = hashlib.sha256()
    size = 0
    try:
        with temp.open("wb") as handle:
            while True:
                chunk = stream.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ApiError(413, "FILE_TOO_LARGE", f"文件超过上传上限 {max_bytes // (1024 * 1024)} MB")
                digest.update(chunk)
                handle.write(chunk)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    if size == 0:
        temp.unlink(missing_ok=True)
        raise ApiError(400, "EMPTY_FILE", "文件为空")
    return temp, digest.hexdigest(), size


def register_upload(db, *, data_root: Path, temp: Path, sha256: str, size: int, file_name: str,
                    project_accession: str, sample_id: int, actor_id: int) -> dict:
    """Validate, move into place and register; the caller already checked permissions."""
    try:
        check = validate_file(temp, file_name)
    except FormatError as error:
        temp.unlink(missing_ok=True)
        raise ApiError(400, "INVALID_FILE_FORMAT", f"{file_name} 不是合法的文件：{error}") from None

    relative = f"uploads/{project_accession}/{sha256[:12]}_{file_name}"
    # Same bytes already uploaded to this project, under any name: refuse, and say which file it is.
    existing = db.execute(
        """
        SELECT df.file_id, df.file_name FROM data_file df
        WHERE df.storage_uri = %s
           OR (df.record_origin = 'local_upload' AND df.checksum_value = %s AND df.storage_uri LIKE %s)
        ORDER BY df.file_id LIMIT 1
        """,
        (relative, sha256, f"uploads/{project_accession}/%"),
    ).fetchone()
    if existing:
        temp.unlink(missing_ok=True)
        raise ApiError(409, "DUPLICATE_UPLOAD", f"内容相同的文件已上传：{existing['file_name']}（文件 #{existing['file_id']}）")

    final = data_root / relative
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temp, final)
    try:
        with db.transaction():
            row = db.execute(
                """
                INSERT INTO data_file(
                    file_name, storage_uri, file_format, size_bytes, checksum_algorithm,
                    checksum_value, is_remote, record_origin, uploaded_by, format_check
                ) VALUES (%s, %s, %s, %s, 'SHA256', %s, FALSE, 'local_upload', %s, %s)
                RETURNING *
                """,
                (file_name, relative, check["format"], size, sha256, actor_id, Jsonb(check)),
            ).fetchone()
            db.execute("INSERT INTO file_sample(file_id, sample_id) VALUES (%s, %s)", (row["file_id"], sample_id))
    except UniqueViolation:
        # A concurrent upload of the same content won the insert. The path
        # embeds the SHA-256, so the file on disk is byte-identical to the
        # winner's and must be kept.
        raise ApiError(409, "DUPLICATE_UPLOAD", f"相同内容的 {file_name} 已上传") from None
    except BaseException:
        # Compensation: remove the moved file unless another request has
        # registered the same path in the meantime.
        if not db.execute("SELECT 1 FROM data_file WHERE storage_uri = %s", (relative,)).fetchone():
            final.unlink(missing_ok=True)
        raise
    return row
