"""Generate small, format-correct example files for the upload demo.

Content is synthetic (fixed random seed, reproducible); formats are real:
the BAM is written by pysam/htslib and every file is re-read with pysam where
it can parse that format. Output: data/upload_examples/<project>/...

    pip install pysam   # only needed to regenerate these files
    python scripts/make_upload_examples.py
"""
from __future__ import annotations

import gzip
import io
import random
from pathlib import Path

import pysam

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "upload_examples"
RNG = random.Random(20261214)
BASES = "ACGT"


def random_seq(length: int, gc: float = 0.42) -> str:
    weights = [(1 - gc) / 2, gc / 2, gc / 2, (1 - gc) / 2]
    return "".join(RNG.choices(BASES, weights=weights, k=length))


def quality_string(length: int, start: float = 37.0, decay: float = 0.09, noise: float = 3.0) -> str:
    """Phred+33 qualities that drift down along the read, like Illumina data."""
    chars = []
    for position in range(length):
        q = start - decay * position + RNG.gauss(0, noise)
        chars.append(chr(33 + int(max(2, min(41, q)))))
    return "".join(chars)


def write_fastq(path: Path, prefix: str, reads: int, length: int, gc: float, quality_start: float, mate: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # mtime=0 and no embedded file name keep the gzip bytes reproducible.
    with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            io.TextIOWrapper(gz, encoding="ascii", newline="\n") as handle:
        for index in range(1, reads + 1):
            seq = random_seq(length, gc)
            handle.write(f"@{prefix}.{index} {index}/{mate}\n{seq}\n+\n{quality_string(length, quality_start)}\n")


def write_reference(path: Path, name: str, length: int) -> str:
    seq = random_seq(length, 0.508)
    with path.open("w") as handle:
        handle.write(f">{name} synthetic fragment for SeqTrack upload demo\n")
        for offset in range(0, length, 70):
            handle.write(seq[offset:offset + 70] + "\n")
    return seq


def write_alignments(sam_path: Path, bam_path: Path, ref_name: str, reference: str, reads: int) -> None:
    header = {
        "HD": {"VN": "1.6", "SO": "coordinate"},
        "SQ": [{"SN": ref_name, "LN": len(reference)}],
        "RG": [{"ID": "rg1", "SM": "SAMD00018702", "PL": "ILLUMINA"}],
        "PG": [{"ID": "seqtrack-demo", "PN": "make_upload_examples.py", "VN": "1.0"}],
    }
    starts = sorted(RNG.randrange(0, len(reference) - 150) for _ in range(reads))
    records = []
    with pysam.AlignmentFile(str(sam_path), "w", header=header) as sam:
        for index, start in enumerate(starts, 1):
            seq = list(reference[start:start + 100])
            if RNG.random() < 0.3:
                pos = RNG.randrange(100)
                seq[pos] = RNG.choice([b for b in BASES if b != seq[pos]])
            segment = pysam.AlignedSegment(sam.header)
            segment.query_name = f"DRR021589.{index}"
            segment.query_sequence = "".join(seq)
            segment.flag = 0 if RNG.random() < 0.5 else 16
            segment.reference_id = 0
            segment.reference_start = start
            segment.mapping_quality = RNG.choice([60, 60, 60, 42, 23])
            segment.cigarstring = "100M"
            segment.query_qualities = pysam.qualitystring_to_array(quality_string(100))
            segment.set_tag("RG", "rg1")
            sam.write(segment)
            records.append(segment)
    pysam.view("-b", "--no-PG", "-o", str(bam_path), str(sam_path), catch_stdout=False)


def write_vcf(path: Path, ref_name: str, reference: str, sample: str, count: int) -> None:
    transitions = {"A": "G", "G": "A", "C": "T", "T": "C"}
    lines = [
        "##fileformat=VCFv4.2",
        "##source=SeqTrack-upload-example (synthetic content)",
        f"##contig=<ID={ref_name},length={len(reference)}>",
        '##INFO=<ID=DP,Number=1,Type=Integer,Description="Total depth">',
        '##FILTER=<ID=LowQual,Description="QUAL below 30">',
        '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">',
        '##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Read depth">',
        "\t".join(["#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO", "FORMAT", sample]),
    ]
    positions = sorted(RNG.sample(range(50, len(reference) - 50), count))
    for pos in positions:
        ref = reference[pos - 1]
        roll = RNG.random()
        if roll < 0.66:
            alt = transitions[ref]
        elif roll < 0.9:
            alt = RNG.choice([b for b in BASES if b not in (ref, transitions[ref])])
        else:
            alt = ref + random_seq(RNG.randint(1, 3))
        qual = round(RNG.uniform(12, 220), 1)
        depth = RNG.randint(8, 80)
        flt = "PASS" if qual >= 30 else "LowQual"
        gt = "1/1" if RNG.random() < 0.7 else "0/1"
        lines.append("\t".join([ref_name, str(pos), ".", ref, alt, str(qual), flt, f"DP={depth}", "GT:DP", f"{gt}:{depth}"]))
    path.write_text("\n".join(lines) + "\n")


def write_bed(path: Path, ref_name: str, length: int) -> None:
    rows = ["track name=resistance_targets description=\"synthetic target regions\""]
    start = 200
    for index in range(1, 13):
        end = start + RNG.randint(300, 900)
        rows.append(f"{ref_name}\t{start}\t{end}\ttarget_{index:02d}\t0\t{RNG.choice('+-')}")
        start = end + RNG.randint(400, 1500)
        if start > length - 1000:
            break
    path.write_text("\n".join(rows) + "\n")


def write_gtf(path: Path, genes: list[str]) -> None:
    rows = ["#!genome-build synthetic-yeast-fragment"]
    position = 1000
    for gene in genes:
        length = RNG.randint(600, 2400)
        strand = RNG.choice("+-")
        attrs = f'gene_id "{gene}"; transcript_id "{gene}_mRNA"; gene_biotype "protein_coding";'
        rows.append("\t".join(["chrIV", "SeqTrackDemo", "gene", str(position), str(position + length), ".", strand, ".", f'gene_id "{gene}"; gene_biotype "protein_coding";']))
        rows.append("\t".join(["chrIV", "SeqTrackDemo", "exon", str(position), str(position + length), ".", strand, ".", attrs]))
        rows.append("\t".join(["chrIV", "SeqTrackDemo", "CDS", str(position + 30), str(position + length - 3), ".", strand, "0", attrs]))
        position += length + RNG.randint(200, 900)
    path.write_text("\n".join(rows) + "\n")


def write_counts(tsv: Path, csv: Path, genes: list[str], samples: list[str]) -> None:
    header = ["gene_id", *samples]
    rows = []
    for gene in genes:
        base = RNG.choice([0, 3, 15, 60, 240, 900, 2500])
        rows.append([gene, *[str(max(0, int(RNG.gauss(base, base * 0.25 + 1)))) for _ in samples]])
    tsv.write_text("\n".join("\t".join(row) for row in [header, *rows]) + "\n")
    csv.write_text("\n".join(",".join(row) for row in [header, *rows]) + "\n")


def main() -> None:
    eco = OUT / "PRJDB2980"
    ath = OUT / "PRJDB3559"
    sce = OUT / "PRJNA392312"
    for folder in (eco, ath, sce):
        folder.mkdir(parents=True, exist_ok=True)

    # E. coli resequencing (PRJDB2980)
    reference = write_reference(eco / "ecoli_mds42_fragment.fa", "NC_020518.1", 20000)
    write_fastq(eco / "SAMD00018702_R1.fastq.gz", "DRR021589", 400, 100, 0.508, 37)
    write_fastq(eco / "SAMD00018702_R2.fastq.gz", "DRR021589", 400, 100, 0.508, 34, mate=2)
    write_alignments(eco / "SAMD00018702_aln.sam", eco / "SAMD00018702_aln.bam", "NC_020518.1", reference, 300)
    write_vcf(eco / "SAMD00018702_calls.vcf", "NC_020518.1", reference, "SAMD00018702", 48)
    write_bed(eco / "resistance_targets.bed", "NC_020518.1", len(reference))

    # Arabidopsis RNA-seq (PRJDB3559): one good and one low-quality library
    write_fastq(ath / "SAMD00026864_R1.fastq.gz", "DRR031041", 600, 100, 0.44, 37)
    write_fastq(ath / "SAMD00026865_R1_lowq.fastq.gz", "DRR031042", 600, 100, 0.44, 27)

    # Yeast tRNA modification RNA-seq (PRJNA392312)
    genes = [f"Y{RNG.choice('ABCDEFGHIJKLMNOP')}{RNG.choice('LR')}{RNG.randint(1, 450):03d}{RNG.choice('CW')}" for _ in range(160)]
    genes = list(dict.fromkeys(genes))
    write_gtf(sce / "sce_genes_subset.gtf", genes)
    write_counts(sce / "PRJNA392312_counts.tsv", sce / "PRJNA392312_counts.csv", genes,
                 ["SAMN07290960", "SAMN07290961", "SAMN07290969", "SAMN07290970"])

    # Re-read everything pysam can parse, as an independent format check.
    for path in sorted(OUT.rglob("*")):
        if path.suffix == ".bam" or path.suffix == ".sam":
            with pysam.AlignmentFile(str(path)) as handle:
                assert sum(1 for _ in handle) > 0
        elif path.name.endswith(".vcf"):
            with pysam.VariantFile(str(path)) as handle:
                assert sum(1 for _ in handle) > 0
        elif path.name.endswith((".fastq.gz", ".fa")):
            with pysam.FastxFile(str(path)) as handle:
                assert sum(1 for _ in handle) > 0
    total = sum(path.stat().st_size for path in OUT.rglob("*") if path.is_file())
    print(f"Wrote {sum(1 for p in OUT.rglob('*') if p.is_file())} files, {total / 1024:.0f} KiB, under {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
