from __future__ import annotations

import json
import os
import platform
import re
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    load_dotenv(ROOT / ".env")
    url = os.environ.get("QUERY_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("QUERY_DATABASE_URL or DATABASE_URL is required")
    text = (ROOT / "database" / "queries" / "business_queries.sql").read_text(encoding="utf-8")
    blocks = [part.strip() for part in text.split(";") if part.strip()]
    results = []
    with psycopg.connect(url, row_factory=dict_row, autocommit=True, options="-c client_encoding=UTF8") as conn:
        environment = conn.execute(
            "SELECT version() AS database_version, current_database() AS database_name"
        ).fetchone()
        for block in blocks:
            match = re.search(r"-- ((?:Q|P)\d{2})\s+([^\r\n]+)", block)
            if not match:
                raise ValueError("Each query must begin with a Qnn/Pnn identifier")
            query = "\n".join(
                line for line in block.splitlines() if not line.lstrip().startswith("--")
            ).strip()
            expected = re.search(r"-- 预期：([^\r\n]+)", block)
            repetitions = 3 if match.group(1).startswith("P") else 1
            measurements = []
            for _ in range(repetitions):
                with conn.transaction():
                    conn.execute("SET TRANSACTION READ ONLY")
                    rows = conn.execute(query).fetchall()
                    measurements.append(rows)
            results.append({
                "id": match.group(1),
                "purpose": match.group(2).strip(),
                "expected": expected.group(1).strip() if expected else "执行计划应无错误；小数据不强制索引扫描。",
                "sql": query,
                "row_count": len(measurements[-1]),
                "rows": measurements[-1],
                "plan_repetitions": measurements if repetitions > 1 else None,
            })
        by_id = {result["id"]: result for result in results}
        if by_id["Q08"]["row_count"] != 0 or by_id["Q09"]["row_count"] != 0:
            raise AssertionError("A database consistency invariant returned unexpected rows")
        q12 = by_id["Q12"]["rows"]
        if len(q12) != 12 or any(
            row["accession"] != "PRJDB2980"
            or row["sequencing_run_count"] != 2
            or row["fastq_file_count"] != 3
            for row in q12
        ):
            raise AssertionError("Q12 must de-duplicate the fixed snapshot's 12 samples, two runs and three FASTQ records each")
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database_version": environment["database_version"],
        "database_name": environment["database_name"],
        "execution_environment": {
            "platform": platform.platform(),
            "architecture": platform.machine(),
            "logical_cpu_count": os.cpu_count(),
            "measurement": "Each EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) executed three times in one connection. No index scan is forced; shared buffers may be warm after the first run.",
        },
        "queries": results,
    }
    destination = ROOT / "docs" / "evidence" / "query_results.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(output, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"Executed {len(results)} read-only query/plan blocks; invariant checks passed.")
    print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
