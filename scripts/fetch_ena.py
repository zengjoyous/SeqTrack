from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from http.client import IncompleteRead
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = ROOT / "data" / "raw" / "ena_read_run.json"
SUBSET_PATH = ROOT / "data" / "processed" / "ena_metadata_subset.json"
MANIFEST_PATH = ROOT / "data" / "raw" / "manifest.json"
ENDPOINT = "https://www.ebi.ac.uk/ena/portal/api/search"
STUDY_SAMPLE_LIMITS = {
    "PRJDB3559": 12,
    "PRJNA392312": 12,
    "PRJDB2980": 12,
}
FIELDS = [
    "run_accession",
    "experiment_accession",
    "experiment_title",
    "study_accession",
    "study_title",
    "sample_accession",
    "sample_alias",
    "sample_title",
    "scientific_name",
    "tax_id",
    "library_strategy",
    "library_layout",
    "instrument_platform",
    "instrument_model",
    "fastq_ftp",
    "fastq_md5",
    "fastq_bytes",
    "first_public",
    "collection_date",
    "country",
]


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_request_url(study: str) -> str:
    params = {
        "result": "read_run",
        "query": f'study_accession="{study}"',
        "fields": ",".join(FIELDS),
        "format": "json",
        "limit": "200",
    }
    return f"{ENDPOINT}?{urlencode(params)}"


def download(url: str) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": "SeqTrack-P08-course-project/1.0",
            "Accept-Encoding": "identity",
        },
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=90) as response:
                return response.read()
        except IncompleteRead:
            if attempt == 2:
                raise
    raise RuntimeError("unreachable")


def select_subset(records: list[dict]) -> list[dict]:
    selected_samples: dict[str, set[str]] = defaultdict(set)
    for study, limit in STUDY_SAMPLE_LIMITS.items():
        accessions = sorted(
            record["sample_accession"]
            for record in records
            if record.get("study_accession") == study and record.get("sample_accession")
        )
        selected_samples[study] = set(list(dict.fromkeys(accessions))[:limit])

    subset = [
        record
        for record in records
        if record.get("sample_accession")
        in selected_samples[record.get("study_accession", "")]
    ]
    return sorted(
        subset,
        key=lambda row: (
            row.get("study_accession", ""),
            row.get("sample_accession", ""),
            row.get("run_accession", ""),
        ),
    )


def validate(records: list[dict]) -> None:
    if not records:
        raise ValueError("ENA returned no records")
    for row in records:
        missing = [
            field
            for field in (
                "run_accession",
                "experiment_accession",
                "study_accession",
                "sample_accession",
                "scientific_name",
            )
            if not row.get(field)
        ]
        if missing:
            raise ValueError(f"Missing required ENA fields {missing}: {row}")
    unknown_studies = {row["study_accession"] for row in records} - set(STUDY_SAMPLE_LIMITS)
    if unknown_studies:
        raise ValueError(f"Unexpected studies in snapshot: {sorted(unknown_studies)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and freeze the P08 ENA metadata subset")
    parser.add_argument("--reuse", action="store_true", help="Reuse the checked-in raw snapshot")
    args = parser.parse_args()

    request_urls = {study: build_request_url(study) for study in STUDY_SAMPLE_LIMITS}
    accessed_at = datetime.now(timezone.utc).isoformat()
    if args.reuse:
        raw_bytes = RAW_PATH.read_bytes()
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if sha256(raw_bytes) != manifest["raw_sha256"]:
            raise ValueError("Raw snapshot checksum does not match manifest")
        accessed_at = manifest["accessed_at"]
    else:
        records = []
        for request_url in request_urls.values():
            records.extend(json.loads(download(request_url)))
        raw_bytes = (json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        RAW_PATH.write_bytes(raw_bytes)

    records = json.loads(raw_bytes)
    validate(records)
    subset = select_subset(records)
    validate(subset)
    subset_bytes = (json.dumps(subset, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    SUBSET_PATH.write_bytes(subset_bytes)

    sample_counts = Counter(
        (row["study_accession"], row["sample_accession"]) for row in subset
    )
    per_study = {
        study: {
            "samples": len({sample for item_study, sample in sample_counts if item_study == study}),
            "runs": sum(row["study_accession"] == study for row in subset),
        }
        for study in STUDY_SAMPLE_LIMITS
    }
    manifest = {
        "source_name": "European Nucleotide Archive (ENA) Portal API",
        "source_documentation": "https://ena-docs.readthedocs.io/en/latest/retrieval/programmatic-access/advanced-search.html",
        "request_urls": request_urls,
        "accessed_at": accessed_at,
        "release_version": None,
        "snapshot_identity": "accessed_at + raw_sha256",
        "raw_file": RAW_PATH.relative_to(ROOT).as_posix(),
        "raw_sha256": sha256(raw_bytes),
        "subset_file": SUBSET_PATH.relative_to(ROOT).as_posix(),
        "subset_sha256": sha256(subset_bytes),
        "raw_run_records": len(records),
        "subset_run_records": len(subset),
        "subset_samples": len(sample_counts),
        "per_study": per_study,
        "selection_rule": "Sort sample_accession within each study; keep at most 12 samples and all their run records.",
        "simulation_boundary": "ENA study/sample/experiment/run/FASTQ metadata are public records. Local QC labels, workflow versions, analysis runs and result files are teaching simulations.",
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
