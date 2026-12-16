"""Generate testdata/: format-correct files that must be accepted and broken files that must be refused.

Every file is small and synthetic (fixed random seed, reproducible). testdata/manifest.csv
says, for each file, what the upload endpoint must answer and why; the expected outcomes
are checked against the real API by backend/tests/test_testdata_manifest.py and against a
running deployment by scripts/acceptance_test.py.

    pip install pysam   # only needed to regenerate the BAM files
    python scripts/make_testdata.py
"""
from __future__ import annotations

import csv
import gzip
import random
import shutil
from pathlib import Path

import pysam

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "testdata"
RNG = random.Random(3514)


def seq(length: int) -> str:
    return "".join(RNG.choice("ACGT") for _ in range(length))


def qual(length: int, phred: int) -> str:
    return "".join(chr(33 + max(2, min(41, phred + RNG.randint(-2, 2)))) for _ in range(length))


def fastq_text(prefix: str, reads: int, length: int, phred: int) -> str:
    return "".join(f"@{prefix}.{i + 1}\n{seq(length)}\n+\n{qual(length, phred)}\n" for i in range(reads))


def gz(text: str) -> bytes:
    return gzip.compress(text.encode(), mtime=0)


REFERENCE = "".join(seq(60) + "\n" for _ in range(40))  # 2,400 bp
VCF = (
    "##fileformat=VCFv4.2\n"
    "##contig=<ID=chr1,length=2400>\n"
    '##INFO=<ID=DP,Number=1,Type=Integer,Description="Depth">\n'
    "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
    + "".join(
        f"chr1\t{pos}\t.\t{ref}\t{alt}\t{q}\tPASS\tDP={dp}\n"
        for pos, ref, alt, q, dp in [
            (101, "A", "G", 60, 32), (240, "C", "T", 55, 28), (388, "G", "A", 12, 9),
            (512, "T", "C", 48, 30), (777, "A", "C", 70, 41), (930, "G", "T", 22, 14),
            (1203, "C", "G", 66, 35), (1500, "T", "A", 51, 27),
        ]
    )
)
BED = "chr1\t100\t400\ttarget_1\t0\t+\nchr1\t900\t1300\ttarget_2\t0\t-\nchr1\t1800\t2100\ttarget_3\t0\t.\n"
GTF = "".join(
    f'chr1\ttestdata\t{feature}\t{start}\t{end}\t.\t{strand}\t{frame}\tgene_id "G{g}"; transcript_id "G{g}.1";\n'
    for g, (start, end, strand) in enumerate([(100, 700, "+"), (900, 1600, "-"), (1800, 2300, "+")], 1)
    for feature, frame in (("gene", "."), ("exon", "."), ("CDS", "0"))
)
GENES = [f"G{n:03d}" for n in range(1, 41)]
SAMPLES = ["ctrl_1", "ctrl_2", "treat_1", "treat_2"]
COUNT_ROWS = [[gene, *(str(RNG.choice([0, 0, 3, 12, 40, 150, 900])) for _ in SAMPLES)] for gene in GENES]


def table(sep: str) -> str:
    return sep.join(["gene_id", *SAMPLES]) + "\n" + "".join(sep.join(row) + "\n" for row in COUNT_ROWS)


def write_sam_and_bam(directory: Path) -> tuple[Path, Path]:
    header = {"HD": {"VN": "1.6", "SO": "coordinate"}, "SQ": [{"SN": "chr1", "LN": 2400}], "RG": [{"ID": "rg1", "SM": "testdata"}]}
    reference = REFERENCE.replace("\n", "")
    sam = directory / "alignments.sam"
    bam = directory / "alignments.bam"
    records = []
    for i, start in enumerate(sorted(RNG.randint(0, 2300) for _ in range(60))):
        record = pysam.AlignedSegment()
        record.query_name = f"read.{i + 1}"
        record.flag = 16 if i % 2 else 0
        record.reference_id = 0
        record.reference_start = start
        record.mapping_quality = 60
        record.cigarstring = "100M"
        record.query_sequence = reference[start:start + 100]
        record.query_qualities = pysam.qualitystring_to_array(qual(100, 36))
        records.append(record)
    for path, mode in ((sam, "w"), (bam, "wb")):
        with pysam.AlignmentFile(str(path), mode, header=header) as handle:
            for record in records:
                handle.write(record)
    return sam, bam


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    valid = OUT / "valid"
    invalid = OUT / "invalid"
    valid.mkdir(parents=True)
    invalid.mkdir(parents=True)
    rows: list[dict] = []

    def add(directory: Path, name: str, content, expect: str, code: str, why: str, pipeline: str = "") -> Path:
        path = directory / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        rows.append({"file": f"{directory.name}/{name}", "expect": expect, "http_status": "201" if expect == "accept" else ("400" if code != "FILE_TOO_LARGE" else "413"),
                     "error_code": code, "reason": why, "pipeline": pipeline})
        return path

    good = fastq_text("TEST_good", 200, 100, 37)
    add(valid, "reads_good.fastq", good, "accept", "", "200 条读段，质量高", "fastq-qc: Q30 达标")
    add(valid, "reads_good.fastq.gz", gz(fastq_text("TEST_gz", 200, 100, 37)), "accept", "", "同样的 FASTQ 结构，gzip 压缩", "fastq-qc: Q30 达标")
    add(valid, "reads_lowq.fastq.gz", gz(fastq_text("TEST_lowq", 200, 100, 14)), "accept", "", "格式正确但质量值很低", "fastq-qc: Q30 不达标（指标判定 failed）")
    add(valid, "reference.fa", ">chr1 synthetic test reference\n" + REFERENCE, "accept", "", "一条 2,400 bp 参考序列")
    add(valid, "reference.fa.gz", gz(">chr1 synthetic test reference\n" + REFERENCE), "accept", "", "同上，gzip 压缩")
    add(valid, "variants.vcf", VCF, "accept", "", "8 个 SNV，其中 2 个 QUAL < 30", "vcf-stats: 统计变异数、QUAL 达标比例、Ti/Tv")
    plain = OUT / "variants_bgzip_source.vcf"
    plain.write_text(VCF.replace("##contig", "##source=testdata\n##contig"))
    pysam.tabix_compress(str(plain), str(valid / "variants.vcf.gz"), force=True)  # BGZF, as bgzip would write
    plain.unlink()
    rows.append({"file": "valid/variants.vcf.gz", "expect": "accept", "http_status": "201", "error_code": "", "reason": "同样的 VCF，bgzip（BGZF）压缩", "pipeline": ""})
    sam, bam = write_sam_and_bam(valid)
    rows.append({"file": "valid/alignments.sam", "expect": "accept", "http_status": "201", "error_code": "", "reason": "60 条比对记录，pysam 写出", "pipeline": ""})
    rows.append({"file": "valid/alignments.bam", "expect": "accept", "http_status": "201", "error_code": "", "reason": "同样的比对，BGZF 压缩的 BAM", "pipeline": ""})
    add(valid, "targets.bed", BED, "accept", "", "3 个目标区间")
    add(valid, "genes.gtf", GTF, "accept", "", "3 个基因，每个 gene/exon/CDS 三行")
    add(valid, "counts.tsv", table("\t"), "accept", "", "40 个基因 × 4 个样本的整数计数矩阵", "count-summary: 文库大小、CPM")
    add(valid, "counts.csv", table(","), "accept", "", "同样的计数矩阵，逗号分隔", "count-summary")

    bad = "INVALID_FILE_FORMAT"
    two = fastq_text("TEST_bad", 2, 20, 30).splitlines()
    add(invalid, "fastq_no_at.fastq", "\n".join(["TEST_bad.1", *two[1:]]) + "\n", "reject", bad, "第 1 行：记录头没有以 @ 开头")
    add(invalid, "fastq_bad_base.fastq", "\n".join([two[0], "ACGTXXZZACGTACGTACGT", *two[2:]]) + "\n", "reject", bad, "第 2 行：序列含非核苷酸字符 X、Z")
    add(invalid, "fastq_no_plus.fastq", "\n".join([two[0], two[1], "TEST_bad.1", *two[3:]]) + "\n", "reject", bad, "第 3 行：分隔行没有以 + 开头")
    add(invalid, "fastq_qual_length.fastq", "\n".join([*two[:3], two[3][:-5], *two[4:]]) + "\n", "reject", bad, "第 4 行：质量串比序列短 5 个字符")
    add(invalid, "fastq_truncated_record.fastq", "\n".join(two[:7]) + "\n", "reject", bad, "最后一条记录只有 3 行")
    add(invalid, "fastq_broken_gzip.fastq.gz", gz(good)[:600], "reject", bad, "gzip 数据被截断")
    add(invalid, "fastq_not_gzip.fastq.gz", good, "reject", bad, "扩展名是 .gz，内容却是普通文本")
    add(invalid, "fasta_no_header.fa", REFERENCE, "reject", bad, "第 1 行：FASTA 没有 > 序列头")
    add(invalid, "vcf_no_fileformat.vcf", VCF.split("\n", 1)[1], "reject", bad, "第 1 行：缺少 ##fileformat")
    add(invalid, "vcf_column_count.vcf", VCF.replace("\tPASS\tDP=32\n", "\tPASS\n", 1), "reject", bad, "第 5 行：列数 7 与表头 8 列不一致")
    add(invalid, "vcf_bad_pos.vcf", VCF.replace("chr1\t101\t", "chr1\tabc\t", 1), "reject", bad, "第 5 行：POS 不是正整数")
    add(invalid, "sam_bad_cigar.sam", sam.read_text().replace("\t100M\t", "\t100Q\t", 1), "reject", bad, "第一条比对：CIGAR 含非法操作符 Q")
    add(invalid, "bam_plain_text.bam", sam.read_text(), "reject", bad, "扩展名是 .bam，内容是 SAM 文本，不是 BGZF")
    add(invalid, "bam_truncated.bam", bam.read_bytes()[: len(bam.read_bytes()) // 2], "reject", bad, "BAM 只保留前一半字节")
    add(invalid, "bed_start_after_end.bed", BED.replace("\t100\t400\t", "\t400\t100\t", 1), "reject", bad, "第 1 行：start 大于 end")
    add(invalid, "gtf_eight_columns.gtf", GTF.replace("\t.\t+\t.\tgene_id", "\t+\t.\tgene_id", 1), "reject", bad, "第 1 行：只有 8 列")
    ragged = table("\t").splitlines()
    ragged[2] += "\textra"
    add(invalid, "counts_ragged.tsv", "\n".join(ragged) + "\n", "reject", bad, "第 3 行：列数 6 与表头 5 列不一致")
    add(invalid, "notes.docx", b"PK\x03\x04 not a sequencing file", "reject", bad, "不支持的扩展名 .docx")
    add(invalid, "alignments.bam.gz", gzip.compress(bam.read_bytes(), mtime=0), "reject", bad, "BAM 本身已压缩，不能再加 .gz")
    add(invalid, "empty.fastq", b"", "reject", "EMPTY_FILE", "空文件")

    # Re-read every valid file with pysam where it understands the format.
    for path in valid.iterdir():
        name = path.name
        if name.endswith((".fastq", ".fastq.gz", ".fa", ".fa.gz")):
            assert sum(1 for _ in pysam.FastxFile(str(path))) > 0, name
        elif name.endswith((".vcf", ".vcf.gz")):
            with pysam.VariantFile(str(path)) as handle:
                assert sum(1 for _ in handle) == 8, name
        elif name.endswith((".sam", ".bam")):
            with pysam.AlignmentFile(str(path)) as handle:
                assert sum(1 for _ in handle) == 60, name

    with (OUT / "manifest.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["file", "expect", "http_status", "error_code", "reason", "pipeline"])
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: (row["expect"], row["file"])))
    print(f"Wrote {len(rows)} files to {OUT.relative_to(ROOT)}/ and manifest.csv")


if __name__ == "__main__":
    main()
