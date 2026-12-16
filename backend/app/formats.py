"""Server-side validation of bioinformatics file formats.

The content of uploaded files may be synthetic, but the *format* must be real:
every record is parsed with the rules of its specification, so a file that
passes here can be read by standard tools. Each validator returns a small
summary that is stored in ``data_file.format_check``.

Files are read in a streaming way; ``.gz`` is accepted for text formats.
BAM is checked at the container level: BGZF blocks, the ``BAM\\1`` magic,
header text and reference dictionary, then each alignment record's length
and fixed fields.
"""
from __future__ import annotations

import gzip
import io
import re
import struct
import zlib
from pathlib import Path

EXTENSIONS = {
    ".fastq": "FASTQ", ".fq": "FASTQ",
    ".fasta": "FASTA", ".fa": "FASTA", ".fna": "FASTA",
    ".vcf": "VCF",
    ".sam": "SAM", ".bam": "BAM",
    ".bed": "BED",
    ".gtf": "GTF",
    ".tsv": "TSV", ".csv": "CSV",
}
GZIP_ALLOWED = {"FASTQ", "FASTA", "VCF", "SAM", "BED", "GTF", "TSV", "CSV"}

NUCLEOTIDES = re.compile(r"^[ACGTURYSWKMBDHVN.\-]+$", re.IGNORECASE)
VCF_ALLELE = re.compile(r"^([ACGTN]+|\*|\.|<[^<>]+>|[ACGTN]*[\[\]][^\[\]]+[\[\]][ACGTN]*)$", re.IGNORECASE)
CIGAR = re.compile(r"^(\*|([0-9]+[MIDNSHP=X])+)$")


class FormatError(ValueError):
    """The file does not follow its declared format."""


def detect_format(file_name: str) -> tuple[str, bool]:
    """Return (format, gzipped) from the file name, or raise FormatError."""
    suffixes = [suffix.lower() for suffix in Path(file_name).suffixes]
    gz = bool(suffixes) and suffixes[-1] == ".gz"
    core = suffixes[-2] if gz and len(suffixes) >= 2 else (suffixes[-1] if suffixes else "")
    fmt = EXTENSIONS.get(core)
    if not fmt:
        supported = "、".join(sorted({*EXTENSIONS}))
        raise FormatError(f"无法识别的扩展名；支持 {supported}（文本格式可加 .gz）")
    if gz and fmt not in GZIP_ALLOWED:
        raise FormatError(f"{fmt} 不能再用 .gz 压缩")
    return fmt, gz


def _text_lines(path: Path, gz: bool):
    raw = gzip.open(path, "rb") if gz else path.open("rb")
    try:
        with io.TextIOWrapper(raw, encoding="utf-8", newline="") as handle:
            for number, line in enumerate(handle, 1):
                yield number, line.rstrip("\r\n")
    except UnicodeDecodeError:
        raise FormatError("文件不是 UTF-8 / ASCII 文本") from None
    except (OSError, EOFError, zlib.error):
        raise FormatError("gzip 数据损坏或不完整") from None


def _fail(line: int | None, message: str):
    where = f"第 {line} 行：" if line else ""
    raise FormatError(where + message)


def validate_fastq(path: Path, gz: bool) -> dict:
    reads = bases = 0
    min_len = max_len = None
    block: list[tuple[int, str]] = []
    for number, line in _text_lines(path, gz):
        if not block and not line:
            continue
        block.append((number, line))
        if len(block) < 4:
            continue
        (n1, header), (n2, seq), (n3, plus), (n4, qual) = block
        if not header.startswith("@") or len(header) < 2:
            _fail(n1, "记录头必须以 @ 开头并带 read 名称")
        if not seq or not NUCLEOTIDES.match(seq):
            _fail(n2, "序列只能包含 IUPAC 核苷酸字符")
        if not plus.startswith("+"):
            _fail(n3, "第三行必须以 + 开头")
        if len(qual) != len(seq):
            _fail(n4, f"质量串长度 {len(qual)} 与序列长度 {len(seq)} 不一致")
        if any(not 33 <= ord(ch) <= 126 for ch in qual):
            _fail(n4, "质量字符超出 Phred+33 范围（! 到 ~）")
        reads += 1
        bases += len(seq)
        min_len = len(seq) if min_len is None else min(min_len, len(seq))
        max_len = len(seq) if max_len is None else max(max_len, len(seq))
        block = []
    if block:
        _fail(block[0][0], "最后一条记录不完整（FASTQ 每条记录 4 行）")
    if not reads:
        raise FormatError("没有任何 FASTQ 记录")
    return {"records": reads, "bases": bases, "min_length": min_len, "max_length": max_len}


def validate_fasta(path: Path, gz: bool) -> dict:
    sequences = bases = 0
    current = None
    for number, line in _text_lines(path, gz):
        if not line:
            continue
        if line.startswith(">"):
            if current == 0:
                _fail(number - 1, "上一条序列没有任何碱基")
            if len(line) < 2:
                _fail(number, "序列头 > 后必须有名称")
            sequences += 1
            current = 0
        else:
            if current is None:
                _fail(number, "FASTA 必须以 > 序列头开始")
            if not NUCLEOTIDES.match(line) and not re.match(r"^[A-Z*\-]+$", line, re.IGNORECASE):
                _fail(number, "序列行含有非法字符")
            current += len(line)
            bases += len(line)
    if not sequences:
        raise FormatError("没有任何 FASTA 序列")
    if current == 0:
        raise FormatError("最后一条序列没有任何碱基")
    return {"records": sequences, "bases": bases}


def validate_vcf(path: Path, gz: bool) -> dict:
    header_seen = False
    variants = 0
    samples = 0
    contigs = set()
    for number, line in _text_lines(path, gz):
        if number == 1:
            if not re.match(r"^##fileformat=VCFv4\.[0-9]$", line):
                _fail(1, "第一行必须是 ##fileformat=VCFv4.x")
            continue
        if line.startswith("##"):
            if header_seen:
                _fail(number, "元信息行必须在 #CHROM 表头之前")
            continue
        if line.startswith("#"):
            columns = line[1:].split("\t")
            if columns[:8] != ["CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO"]:
                _fail(number, "#CHROM 表头的前 8 列必须是 CHROM POS ID REF ALT QUAL FILTER INFO（制表符分隔）")
            if len(columns) > 8 and columns[8] != "FORMAT":
                _fail(number, "第 9 列必须是 FORMAT")
            samples = max(len(columns) - 9, 0)
            expected_columns = len(columns)
            header_seen = True
            continue
        if not header_seen:
            _fail(number, "数据行之前缺少 #CHROM 表头")
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != expected_columns:
            _fail(number, f"列数 {len(fields)} 与表头的 {expected_columns} 列不一致")
        chrom, pos, _id, ref, alt, qual = fields[:6]
        if not chrom:
            _fail(number, "CHROM 不能为空")
        if not pos.isdigit() or int(pos) < 1:
            _fail(number, "POS 必须是正整数")
        if not re.match(r"^[ACGTN]+$", ref, re.IGNORECASE):
            _fail(number, "REF 只能包含 A/C/G/T/N")
        if any(not VCF_ALLELE.match(allele) for allele in alt.split(",")):
            _fail(number, "ALT 等位基因格式不合法")
        if qual != ".":
            try:
                float(qual)
            except ValueError:
                _fail(number, "QUAL 必须是数字或 .")
        contigs.add(chrom)
        variants += 1
    if not header_seen:
        raise FormatError("缺少 #CHROM 表头")
    return {"records": variants, "samples": samples, "contigs": len(contigs)}


def _check_sam_alignment(number: int, fields: list[str]) -> None:
    if len(fields) < 11:
        _fail(number, "比对行至少需要 11 个制表符分隔的字段")
    if not fields[1].isdigit() or int(fields[1]) > 65535:
        _fail(number, "FLAG 必须是 0–65535 的整数")
    if not fields[3].isdigit():
        _fail(number, "POS 必须是非负整数")
    if not fields[4].isdigit() or int(fields[4]) > 255:
        _fail(number, "MAPQ 必须是 0–255 的整数")
    if not CIGAR.match(fields[5]):
        _fail(number, "CIGAR 格式不合法")
    if fields[9] != "*" and fields[10] != "*" and len(fields[9]) != len(fields[10]):
        _fail(number, "SEQ 与 QUAL 长度不一致")


def validate_sam(path: Path, gz: bool) -> dict:
    alignments = header_lines = 0
    for number, line in _text_lines(path, gz):
        if not line:
            continue
        if line.startswith("@"):
            if alignments:
                _fail(number, "@ 头部行必须在比对记录之前")
            if not re.match(r"^@(HD|SQ|RG|PG|CO)(\t|$)", line):
                _fail(number, "头部行类型必须是 @HD/@SQ/@RG/@PG/@CO")
            header_lines += 1
            continue
        _check_sam_alignment(number, line.split("\t"))
        alignments += 1
    if not alignments and not header_lines:
        raise FormatError("文件为空")
    return {"records": alignments, "header_lines": header_lines}


def _bgzf_decompress(path: Path, limit: int) -> bytes:
    """Decompress concatenated BGZF members, checking each block header."""
    data = path.read_bytes()
    out = bytearray()
    offset = 0
    blocks = 0
    while offset < len(data):
        if data[offset:offset + 4] != b"\x1f\x8b\x08\x04":
            raise FormatError("不是 BGZF 压缩块（BAM 必须用 BGZF 压缩）")
        xlen = struct.unpack_from("<H", data, offset + 10)[0]
        extra = data[offset + 12: offset + 12 + xlen]
        if extra[:2] != b"BC":
            raise FormatError("BGZF 块缺少 BC 扩展字段")
        block_size = struct.unpack_from("<H", extra, 4)[0] + 1
        member = data[offset: offset + block_size]
        try:
            out += zlib.decompress(member, 31)
        except zlib.error:
            raise FormatError("BGZF 块数据损坏") from None
        if len(out) > limit:
            raise FormatError("解压后数据超出上限")
        offset += block_size
        blocks += 1
    return bytes(out)


def validate_bam(path: Path, gz: bool, limit: int = 200 * 1024 * 1024) -> dict:
    data = _bgzf_decompress(path, limit)
    if data[:4] != b"BAM\x01":
        raise FormatError("缺少 BAM\\1 魔数")
    pos = 4
    try:
        (l_text,) = struct.unpack_from("<i", data, pos)
        pos += 4 + l_text
        (n_ref,) = struct.unpack_from("<i", data, pos)
        pos += 4
        for _ in range(n_ref):
            (l_name,) = struct.unpack_from("<i", data, pos)
            pos += 4 + l_name + 4
        records = 0
        while pos < len(data):
            (block_size,) = struct.unpack_from("<i", data, pos)
            if block_size < 32 or pos + 4 + block_size > len(data):
                raise FormatError(f"第 {records + 1} 条比对记录长度不合法")
            ref_id, _p, l_read_name = struct.unpack_from("<iiB", data, pos + 4)
            if not -1 <= ref_id < n_ref:
                raise FormatError(f"第 {records + 1} 条比对记录引用了不存在的参考序列")
            if l_read_name < 1:
                raise FormatError(f"第 {records + 1} 条比对记录缺少 read 名称")
            pos += 4 + block_size
            records += 1
    except struct.error:
        raise FormatError("BAM 数据被截断") from None
    return {"records": records, "references": n_ref, "header_bytes": l_text}


def validate_bed(path: Path, gz: bool) -> dict:
    intervals = 0
    for number, line in _text_lines(path, gz):
        if not line or line.startswith(("#", "track", "browser")):
            continue
        fields = line.split("\t")
        if len(fields) < 3:
            _fail(number, "BED 至少需要 chrom、start、end 三列（制表符分隔）")
        if not fields[1].isdigit() or not fields[2].isdigit():
            _fail(number, "start 和 end 必须是非负整数")
        if int(fields[1]) > int(fields[2]):
            _fail(number, "start 不能大于 end（BED 使用 0 起始、半开区间）")
        if len(fields) >= 6 and fields[5] not in ("+", "-", "."):
            _fail(number, "第 6 列 strand 必须是 +、- 或 .")
        intervals += 1
    if not intervals:
        raise FormatError("没有任何区间")
    return {"records": intervals}


def validate_gtf(path: Path, gz: bool) -> dict:
    features = 0
    genes = set()
    for number, line in _text_lines(path, gz):
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 9:
            _fail(number, "GTF 每行必须有 9 个制表符分隔的字段")
        if not fields[3].isdigit() or not fields[4].isdigit() or int(fields[3]) < 1 or int(fields[3]) > int(fields[4]):
            _fail(number, "start/end 必须是 1 起始的整数且 start ≤ end")
        if fields[6] not in ("+", "-", "."):
            _fail(number, "strand 必须是 +、- 或 .")
        if fields[7] not in ("0", "1", "2", "."):
            _fail(number, "frame 必须是 0、1、2 或 .")
        match = re.search(r'gene_id "([^"]+)"', fields[8])
        if not match:
            _fail(number, '属性列必须包含 gene_id "…"')
        genes.add(match.group(1))
        features += 1
    if not features:
        raise FormatError("没有任何特征行")
    return {"records": features, "genes": len(genes)}


def _validate_table(path: Path, gz: bool, sep: str) -> dict:
    header = None
    rows = 0
    numeric_columns = None
    for number, line in _text_lines(path, gz):
        if not line or line.startswith("#"):
            continue
        fields = line.split(sep)
        if header is None:
            if len(fields) < 2:
                _fail(number, "表头至少需要两列")
            if len(set(fields)) != len(fields):
                _fail(number, "表头列名重复")
            header = fields
            numeric_columns = [True] * (len(fields) - 1)
            continue
        if len(fields) != len(header):
            _fail(number, f"列数 {len(fields)} 与表头 {len(header)} 不一致")
        for index, value in enumerate(fields[1:]):
            try:
                float(value)
            except ValueError:
                numeric_columns[index] = False
        rows += 1
    if header is None or not rows:
        raise FormatError("没有表头或数据行")
    return {"records": rows, "columns": len(header), "numeric_columns": sum(numeric_columns),
            "is_count_matrix": all(numeric_columns)}


VALIDATORS = {
    "FASTQ": validate_fastq,
    "FASTA": validate_fasta,
    "VCF": validate_vcf,
    "SAM": validate_sam,
    "BAM": validate_bam,
    "BED": validate_bed,
    "GTF": validate_gtf,
    "TSV": lambda path, gz: _validate_table(path, gz, "\t"),
    "CSV": lambda path, gz: _validate_table(path, gz, ","),
}


def validate_file(path: Path, file_name: str) -> dict:
    """Detect the format from the name, then parse the whole file."""
    fmt, gz = detect_format(file_name)
    if gz:
        with path.open("rb") as handle:
            if handle.read(2) != b"\x1f\x8b":
                raise FormatError("扩展名为 .gz，但内容不是 gzip")
    summary = VALIDATORS[fmt](path, gz)
    return {"format": fmt, "compressed": gz, **summary}


def bam_preview(path: Path, limit: int) -> tuple[list[str], bool]:
    """Render a BAM header and its first records as SAM-like text lines."""
    data = _bgzf_decompress(path, 64 * 1024 * 1024)
    (l_text,) = struct.unpack_from("<i", data, 4)
    lines = [line for line in data[8:8 + l_text].decode("utf-8", "replace").splitlines() if line]
    pos = 8 + l_text
    (n_ref,) = struct.unpack_from("<i", data, pos)
    pos += 4
    names = []
    for _ in range(n_ref):
        (l_name,) = struct.unpack_from("<i", data, pos)
        names.append(data[pos + 4:pos + 4 + l_name - 1].decode())
        pos += 4 + l_name + 4
    ops = "MIDNSHP=X"
    while pos < len(data) and len(lines) < limit:
        (block_size,) = struct.unpack_from("<i", data, pos)
        ref_id, ref_pos, l_name, mapq, _bin, n_cigar, flag, l_seq = struct.unpack_from("<iiBBHHHi", data, pos + 4)
        cursor = pos + 4 + 32
        name = data[cursor:cursor + l_name - 1].decode()
        cursor += l_name
        cigar = "".join(f"{value >> 4}{ops[value & 15]}" for value in struct.unpack_from(f"<{n_cigar}I", data, cursor)) or "*"
        cursor += 4 * n_cigar
        packed = data[cursor:cursor + (l_seq + 1) // 2]
        seq = "".join("=ACMGRSVTWYHKDBN"[(byte >> shift) & 15] for byte in packed for shift in (4, 0))[:l_seq]
        cursor += (l_seq + 1) // 2
        qual = "".join(chr(q + 33) for q in data[cursor:cursor + l_seq]) if l_seq and data[cursor] != 255 else "*"
        rname = names[ref_id] if ref_id >= 0 else "*"
        lines.append("\t".join([name, str(flag), rname, str(ref_pos + 1), str(mapq), cigar, "*", "0", "0", seq or "*", qual]))
        pos += 4 + block_size
    return lines[:limit], pos < len(data) or len(lines) >= limit
