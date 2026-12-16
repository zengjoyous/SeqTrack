"""Built-in analysis pipelines that actually run on small files.

Each engine reads its inputs, writes its outputs into ``out_dir`` and returns
what should be registered: the output files with their roles, and QC
metrics. Engines are pure Python, deterministic and bounded by the upload
size limit, so they run synchronously inside the request.

A workflow version names its engine in ``definition_json.engine``; the
definition also lists accepted input formats, parameter rules, defaults and
the output roles that must be produced.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from .formats import FormatError, validate_file


class PipelineError(RuntimeError):
    """The pipeline could not produce its outputs; the message is user-facing."""


@dataclass
class Output:
    path: Path
    role: str
    required: bool = True


@dataclass
class Metric:
    name: str
    value: float
    unit: str
    status: str  # passed | failed | warning


@dataclass
class Result:
    outputs: list[Output] = field(default_factory=list)
    metrics: list[Metric] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def _open_text(path: Path, name: str):
    raw = gzip.open(path, "rb") if name.lower().endswith(".gz") else path.open("rb")
    return io.TextIOWrapper(raw, encoding="utf-8", newline="")


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _check_inputs(inputs: list[dict], formats: set[str]) -> None:
    for item in inputs:
        try:
            check = validate_file(item["path"], item["file_name"])
        except FormatError as error:
            raise PipelineError(f"输入 {item['file_name']} 格式不合法：{error}") from None
        if check["format"] not in formats:
            raise PipelineError(f"输入 {item['file_name']} 是 {check['format']}，本流程只接受 {'/'.join(sorted(formats))}")


# --------------------------------------------------------------------------- FASTQ

def fastq_qc(inputs: list[dict], params: dict, out_dir: Path) -> Result:
    """Read count, length, GC content, per-position quality and Q30 rate."""
    _check_inputs(inputs, {"FASTQ"})
    reads = bases = gc = q30 = 0
    quality_sum = 0
    per_position: list[list[int]] = []  # [sum of Q, bases, bases with Q>=30]
    per_file = []
    for item in inputs:
        file_reads = 0
        with _open_text(item["path"], item["file_name"]) as handle:
            while True:
                header = handle.readline()
                if not header:
                    break
                seq = handle.readline().strip()
                handle.readline()
                qual = handle.readline().strip()
                if not header.strip():
                    continue
                file_reads += 1
                reads += 1
                bases += len(seq)
                gc += sum(1 for base in seq.upper() if base in "GC")
                for position, char in enumerate(qual):
                    q = ord(char) - 33
                    quality_sum += q
                    if position >= len(per_position):
                        per_position.append([0, 0, 0])
                    slot = per_position[position]
                    slot[0] += q
                    slot[1] += 1
                    if q >= 30:
                        slot[2] += 1
                        q30 += 1
        per_file.append({"file_name": item["file_name"], "reads": file_reads})
    if not reads:
        raise PipelineError("输入中没有任何 read")

    q30_rate = round(100 * q30 / bases, 2)
    gc_content = round(100 * gc / bases, 2)
    mean_quality = round(quality_sum / bases, 2)
    min_q30 = params["min_q30_rate"]
    min_reads = params["min_reads"]

    table = out_dir / "per_base_quality.tsv"
    with table.open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["position", "mean_quality", "q30_fraction", "bases"])
        for position, (total, count, high) in enumerate(per_position, 1):
            writer.writerow([position, f"{total / count:.2f}", f"{high / count:.4f}", count])
    summary = {
        "pipeline": "fastq-qc",
        "inputs": per_file,
        "total_reads": reads,
        "total_bases": bases,
        "mean_read_length": round(bases / reads, 2),
        "gc_content_percent": gc_content,
        "mean_quality": mean_quality,
        "q30_rate_percent": q30_rate,
        "thresholds": {"min_q30_rate": min_q30, "min_reads": min_reads},
        "verdict": "passed" if q30_rate >= min_q30 and reads >= min_reads else "failed",
    }
    _write_json(out_dir / "fastq_qc_summary.json", summary)
    return Result(
        outputs=[Output(out_dir / "fastq_qc_summary.json", "qc_summary"), Output(table, "per_base_quality")],
        metrics=[
            Metric("total_reads", reads, "reads", "passed" if reads >= min_reads else "failed"),
            Metric("q30_rate", q30_rate, "%", "passed" if q30_rate >= min_q30 else "failed"),
            Metric("mean_quality", mean_quality, "Phred", "passed" if mean_quality >= 28 else "warning"),
            Metric("gc_content", gc_content, "%", "passed" if 30 <= gc_content <= 70 else "warning"),
        ],
        summary=summary,
    )


# --------------------------------------------------------------------------- VCF

TRANSITIONS = {("A", "G"), ("G", "A"), ("C", "T"), ("T", "C")}


def vcf_stats(inputs: list[dict], params: dict, out_dir: Path) -> Result:
    """Variant counts by type and contig, Ti/Tv, FILTER and QUAL summary."""
    _check_inputs(inputs, {"VCF"})
    min_qual = params["min_qual"]
    total = snv = indel = other = passed_filter = passed_qual = ti = tv = 0
    per_contig: dict[str, int] = {}
    quals = []
    for item in inputs:
        with _open_text(item["path"], item["file_name"]) as handle:
            for line in handle:
                if line.startswith("#") or not line.strip():
                    continue
                fields = line.rstrip("\n").split("\t")
                chrom, ref, alts, qual, flt = fields[0], fields[3].upper(), fields[4].upper(), fields[5], fields[6]
                total += 1
                per_contig[chrom] = per_contig.get(chrom, 0) + 1
                if flt in ("PASS", "."):
                    passed_filter += 1
                if qual != ".":
                    quals.append(float(qual))
                    if float(qual) >= min_qual:
                        passed_qual += 1
                for alt in alts.split(","):
                    if len(ref) == 1 and len(alt) == 1 and alt in "ACGT":
                        snv += 1
                        if (ref, alt) in TRANSITIONS:
                            ti += 1
                        else:
                            tv += 1
                    elif alt.isalpha() and len(ref) != len(alt):
                        indel += 1
                    else:
                        other += 1
    if not total:
        raise PipelineError("输入 VCF 中没有任何变异记录")
    ti_tv = round(ti / tv, 3) if tv else None
    table = out_dir / "variants_per_contig.tsv"
    table.write_text("contig\tvariants\n" + "".join(f"{name}\t{count}\n" for name, count in sorted(per_contig.items())))
    summary = {
        "pipeline": "vcf-stats",
        "inputs": [item["file_name"] for item in inputs],
        "records": total,
        "snv_alleles": snv,
        "indel_alleles": indel,
        "other_alleles": other,
        "transitions": ti,
        "transversions": tv,
        "ti_tv_ratio": ti_tv,
        "filter_pass": passed_filter,
        "qual_at_least_min": passed_qual,
        "median_qual": statistics.median(quals) if quals else None,
        "thresholds": {"min_qual": min_qual},
    }
    _write_json(out_dir / "vcf_summary.json", summary)
    pass_rate = round(100 * passed_qual / total, 2)
    metrics = [
        Metric("variant_records", total, "variants", "passed"),
        Metric("qual_pass_rate", pass_rate, "%", "passed" if pass_rate >= 70 else "warning"),
    ]
    if ti_tv is not None:
        metrics.append(Metric("ti_tv_ratio", ti_tv, "ratio", "passed" if 1.5 <= ti_tv <= 3.5 else "warning"))
    return Result(outputs=[Output(out_dir / "vcf_summary.json", "variant_summary"), Output(table, "variants_per_contig")],
                  metrics=metrics, summary=summary)


# --------------------------------------------------------------------------- counts

def count_summary(inputs: list[dict], params: dict, out_dir: Path) -> Result:
    """Library sizes, detected genes and a CPM-normalised matrix."""
    _check_inputs(inputs, {"TSV", "CSV"})
    if len(inputs) != 1:
        raise PipelineError("计数矩阵汇总一次只处理一个矩阵文件")
    item = inputs[0]
    delimiter = "," if item["file_name"].lower().removesuffix(".gz").endswith(".csv") else "\t"
    with _open_text(item["path"], item["file_name"]) as handle:
        rows = [row for row in csv.reader((line for line in handle if not line.startswith("#")), delimiter=delimiter) if row]
    header, body = rows[0], rows[1:]
    samples = header[1:]
    try:
        matrix = [(row[0], [float(value) for value in row[1:]]) for row in body]
    except ValueError:
        raise PipelineError("计数矩阵除第一列外必须全为数字") from None
    if any(value < 0 for _, values in matrix for value in values):
        raise PipelineError("计数不能为负数")
    min_count = params["min_count"]
    totals = [sum(values[index] for _, values in matrix) for index in range(len(samples))]
    if any(total == 0 for total in totals):
        raise PipelineError("存在总计数为 0 的样本，无法计算 CPM")
    detected = [sum(1 for _, values in matrix if values[index] >= min_count) for index in range(len(samples))]

    sizes = out_dir / "library_sizes.tsv"
    sizes.write_text("sample\ttotal_counts\tdetected_genes\n" + "".join(
        f"{name}\t{int(total)}\t{genes}\n" for name, total, genes in zip(samples, totals, detected)))
    cpm = out_dir / "cpm_matrix.tsv"
    with cpm.open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow([header[0], *samples])
        for gene, values in matrix:
            writer.writerow([gene, *[f"{1e6 * value / total:.2f}" for value, total in zip(values, totals)]])
    summary = {
        "pipeline": "count-summary",
        "input": item["file_name"],
        "genes": len(matrix),
        "samples": samples,
        "library_sizes": dict(zip(samples, [int(t) for t in totals])),
        "detected_genes": dict(zip(samples, detected)),
        "thresholds": {"min_count": min_count},
    }
    _write_json(out_dir / "count_summary.json", summary)
    smallest = min(totals)
    return Result(
        outputs=[Output(sizes, "library_sizes"), Output(cpm, "cpm_matrix"), Output(out_dir / "count_summary.json", "count_summary", False)],
        metrics=[
            Metric("min_library_size", smallest, "counts", "passed" if smallest >= 10000 else "warning"),
            Metric("median_detected_genes", statistics.median(detected), "genes", "passed"),
        ],
        summary=summary,
    )


ENGINES = {"fastq_qc": fastq_qc, "vcf_stats": vcf_stats, "count_summary": count_summary}


def resolve_parameters(definition: dict, parameters: dict) -> dict:
    """Stored parameters plus the workflow's declared defaults."""
    return {**definition.get("defaults", {}), **(parameters or {})}


def run_engine(definition: dict, inputs: list[dict], parameters: dict, out_dir: Path) -> Result:
    engine = ENGINES.get(definition.get("engine"))
    if engine is None:
        raise PipelineError("该流程版本没有可执行的内置引擎")
    result = engine(inputs, resolve_parameters(definition, parameters), out_dir)
    produced = {output.role for output in result.outputs if output.required}
    missing = [item["role"] for item in definition.get("outputs", []) if item.get("required") and item["role"] not in produced]
    if missing:
        raise PipelineError(f"流程没有产出必需输出：{', '.join(missing)}")
    return result
