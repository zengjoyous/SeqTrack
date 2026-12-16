from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

from flask import current_app, g, send_file
from flask_restful import Resource

from ..auth import project_access, require_user
from ..db import get_db
from ..errors import ApiError
from ..utils import success

FORMATS = {
    ".fastq": "FASTQ",
    ".fq": "FASTQ",
    ".fasta": "FASTA",
    ".fa": "FASTA",
    ".fna": "FASTA",
    ".sam": "SAM",
    ".bam": "BAM",
    ".cram": "CRAM",
    ".vcf": "VCF",
    ".bed": "BED",
    ".gtf": "GTF",
    ".tsv": "TSV",
    ".csv": "CSV",
    ".html": "HTML",
    ".txt": "TXT",
    ".json": "JSON",
}
PREVIEW_LINES = 40
PREVIEW_WIDTH = 240
TEXT_FORMATS = {"FASTQ", "FASTA", "SAM", "VCF", "BED", "GTF", "TSV", "CSV", "TXT", "JSON", "HTML"}


def format_for_name(file_name: str) -> str:
    suffixes = Path(file_name).suffixes
    suffix = suffixes[-2].lower() if len(suffixes) >= 2 and suffixes[-1].lower() == ".gz" else Path(file_name).suffix.lower()
    return FORMATS.get(suffix, "OTHER")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_data_path(storage_uri: str, data_root: Path | None = None) -> Path:
    relative = Path(storage_uri)
    base = Path(data_root or current_app.config["DATA_ROOT"]).resolve()
    if relative.is_absolute() or ".." in relative.parts or relative.parts[0] not in {"results", "staging", "uploads"}:
        raise ApiError(403, "INVALID_STORAGE_PATH", "文件路径不在受控结果目录内")
    candidate = (base / relative).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        raise ApiError(403, "INVALID_STORAGE_PATH", "文件路径越界") from None
    return candidate


class ProjectStagingFiles(Resource):
    method_decorators = [require_user]

    def get(self, project_id):
        project = project_access(project_id)
        directory = current_app.config["DATA_ROOT"] / "staging" / project["accession"]
        if not directory.exists():
            return success([])
        rows = []
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if not path.is_file():
                continue
            rows.append({
                "file_name": path.name,
                "size_bytes": path.stat().st_size,
                "checksum_algorithm": "SHA256",
                "checksum_value": sha256_file(path),
                "file_format": format_for_name(path.name),
                "record_origin": "teaching_simulation",
            })
            if len(rows) == 50:
                break
        return success(rows)


def authorized_local_file(file_id: int) -> tuple[dict, Path]:
    row = get_db().execute(
        """
        SELECT df.*,
            EXISTS (
                SELECT 1 FROM file_sample fs
                JOIN project_sample ps ON ps.sample_id = fs.sample_id
                JOIN project_membership pm ON pm.project_id = ps.project_id
                WHERE fs.file_id = df.file_id AND pm.user_id = %s
            ) AS authorized
        FROM data_file df WHERE df.file_id = %s
        """,
        (g.current_user["user_id"], file_id),
    ).fetchone()
    if not row:
        raise ApiError(404, "FILE_NOT_FOUND", "文件不存在")
    if not row["authorized"]:
        raise ApiError(403, "PROJECT_ACCESS_DENIED", "你无权访问该文件")
    if row["is_remote"]:
        raise ApiError(409, "REMOTE_FILE_NOT_STORED", "ENA 远程文件未下载，本系统仅保存其公开元数据")
    path = safe_data_path(row["storage_uri"])
    if not path.is_file():
        raise ApiError(404, "FILE_NOT_ON_DISK", "文件元数据存在，但受控目录中没有对应文件")
    return row, path


class FilePreview(Resource):
    method_decorators = [require_user]

    def get(self, file_id):
        row, path = authorized_local_file(file_id)
        fmt = row["file_format"]
        if fmt == "BAM":
            from ..formats import bam_preview
            lines, truncated = bam_preview(path, PREVIEW_LINES)
        elif fmt in TEXT_FORMATS:
            opener = gzip.open if row["file_name"].lower().endswith(".gz") else open
            lines = []
            truncated = False
            with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if len(lines) == PREVIEW_LINES:
                        truncated = True
                        break
                    text = line.rstrip("\r\n")
                    lines.append(text if len(text) <= PREVIEW_WIDTH else text[:PREVIEW_WIDTH] + "…")
        else:
            raise ApiError(409, "PREVIEW_UNSUPPORTED", f"{fmt} 文件不支持在线预览")
        return success({"file_id": row["file_id"], "file_name": row["file_name"], "file_format": fmt,
                        "lines": lines, "truncated": truncated, "format_check": row.get("format_check")})


class FileDownload(Resource):
    method_decorators = [require_user]

    def get(self, file_id):
        row, path = authorized_local_file(file_id)
        return send_file(path, as_attachment=True, download_name=row["file_name"])

