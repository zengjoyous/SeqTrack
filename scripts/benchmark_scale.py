"""Index behaviour at lab scale, in a throwaway database.

Builds seqtrack_p08_scale from the real migrations, fills it with synthetic rows
(40 projects, 40 000 samples, 400 000 analysis runs, 400 000 status events), then
times four frequent queries with the current indexes and, where it matters, with an
alternative index design applied inside a rolled-back transaction. Writes
docs/evidence/scale_benchmark.json and drops the database again.

The synthetic rows exist only in that database and are never mixed with real data.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bootstrap import migrate  # noqa: E402

DATABASE = "seqtrack_p08_scale"
PROJECTS, SAMPLES_PER_PROJECT, RUNS_PER_SAMPLE = 40, 1000, 10
REPEATS = 5

FILL = f"""
INSERT INTO app_user(username, display_name, password_hash, system_role)
VALUES ('scale_bot', '规模测试', 'not-a-login', 'member');

INSERT INTO workflow_version(workflow_name, version, container_image, definition_json, definition_checksum, record_origin)
SELECT 'scale-flow', n || '.0.0', 'example/scale:' || n, jsonb_build_object('steps', jsonb_build_array('run')),
       md5('scale' || n) || md5('flow' || n), 'teaching_simulation'
FROM generate_series(1, 3) AS n;

INSERT INTO project(accession, title, record_origin)
SELECT 'PRJSC' || lpad(n::text, 4, '0'), '规模测试项目 ' || n, 'teaching_simulation'
FROM generate_series(1, {PROJECTS}) AS n;

INSERT INTO sample(external_namespace, external_accession, scientific_name, tax_id, qc_status, qc_record_origin, record_origin)
SELECT 'LOCAL', 'SCALE' || lpad(n::text, 7, '0'),
       (ARRAY['Arabidopsis thaliana', 'Saccharomyces cerevisiae', 'Escherichia coli', 'Homo sapiens'])[1 + n % 4],
       (ARRAY[3702, 4932, 562, 9606])[1 + n % 4],
       (ARRAY['passed', 'passed', 'passed', 'failed', 'not_assessed'])[1 + n % 5],
       CASE WHEN n % 5 = 4 THEN 'not_assessed' ELSE 'teaching_simulation' END,
       'teaching_simulation'
FROM generate_series(1, {PROJECTS * SAMPLES_PER_PROJECT}) AS n;

INSERT INTO project_sample(project_id, sample_id)
SELECT p.project_id, s.sample_id
FROM sample s
JOIN project p ON p.accession = 'PRJSC' || lpad((1 + (s.sample_id - 1) / {SAMPLES_PER_PROJECT})::text, 4, '0');

INSERT INTO analysis_run(project_id, sample_id, run_label, workflow_version_id, parameters, status,
    created_by, created_at, started_at, finished_at, failure_reason, record_origin)
SELECT ps.project_id, ps.sample_id, 'scale-' || ps.sample_id || '-' || k,
       (SELECT min(workflow_version_id) FROM workflow_version) + k % 3, '{{}}'::jsonb,
       st.status, (SELECT user_id FROM app_user WHERE username = 'scale_bot'),
       created, CASE WHEN st.status <> 'created' THEN created + interval '1 minute' END,
       CASE WHEN st.status IN ('succeeded', 'failed') THEN created + interval '1 hour' END,
       CASE WHEN st.status = 'failed' THEN '规模测试：模拟失败' END,
       'teaching_simulation'
FROM project_sample ps
CROSS JOIN generate_series(1, {RUNS_PER_SAMPLE}) AS k
CROSS JOIN LATERAL (SELECT timestamptz '2025-01-01' + (ps.sample_id * 13 + k * 7919) % 500 * interval '1 day' AS created) t
CROSS JOIN LATERAL (SELECT (ARRAY['succeeded','succeeded','succeeded','succeeded','succeeded','succeeded','succeeded',
                                  'failed','failed','created'])[1 + (ps.sample_id + k) % 10] AS status) st;

INSERT INTO status_event(analysis_run_id, from_status, to_status, actor_id, event_at)
SELECT analysis_run_id, NULL, 'created', created_by, created_at FROM analysis_run;
"""

QUERIES = {
    "samples_in_project": {
        "label": "项目内按物种和质控筛选样本（P01）",
        "sql": """
            SELECT s.sample_id, s.external_accession, s.scientific_name, s.qc_status
            FROM project_sample ps
            JOIN sample s ON s.sample_id = ps.sample_id
            JOIN project p ON p.project_id = ps.project_id
            WHERE p.accession = 'PRJSC0020' AND s.scientific_name = 'Arabidopsis thaliana' AND s.qc_status = 'passed'
            ORDER BY s.external_accession, s.sample_id
        """,
    },
    "recent_runs_in_project": {
        "label": "项目运行列表第一页（不筛选状态）",
        "sql": """
            SELECT ar.analysis_run_id, ar.run_label, ar.status, ar.created_at
            FROM analysis_run ar WHERE ar.project_id = 20
            ORDER BY ar.created_at DESC, ar.analysis_run_id DESC
            LIMIT 20
        """,
        "compare": "old_run_index",
    },
    "failed_runs_in_project": {
        "label": "项目内最近 20 条失败运行（P02）",
        "sql": """
            SELECT ar.analysis_run_id, ar.run_label, ar.status, ar.created_at
            FROM analysis_run ar WHERE ar.project_id = 20 AND ar.status = 'failed'
            ORDER BY ar.created_at DESC, ar.analysis_run_id DESC
            LIMIT 20
        """,
        "compare": "old_run_index",
    },
    "run_timeline": {
        "label": "一次运行的状态时间线",
        "sql": """
            SELECT status_event_id, from_status, to_status, event_at
            FROM status_event WHERE analysis_run_id = 200000
            ORDER BY event_at, status_event_id
        """,
        "compare": "no_timeline_index",
    },
}

# Each comparison is applied inside a transaction that is rolled back afterwards.
COMPARISONS = {
    "old_run_index": {
        "label": "迁移 007 之前的索引 (project_id, status, created_at DESC)",
        "sql": [
            "DROP INDEX idx_analysis_project_recent",
            "CREATE INDEX idx_analysis_project_status ON analysis_run(project_id, status, created_at DESC)",
        ],
    },
    "no_timeline_index": {
        "label": "去掉 idx_status_event_run",
        "sql": ["DROP INDEX idx_status_event_run"],
    },
}


def admin_url(database: str) -> str:
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(os.environ["ADMIN_DATABASE_URL"])
    return urlunsplit(parts._replace(path=f"/{database}"))


def plan_summary(plan: dict) -> dict:
    nodes = []

    def walk(node):
        entry = node["Node Type"]
        if node.get("Index Name"):
            entry += f" ({node['Index Name']})"
        nodes.append(entry)
        for child in node.get("Plans", []):
            walk(child)

    walk(plan["Plan"])
    return {
        "nodes": nodes,
        "rows": plan["Plan"]["Actual Rows"],
        "shared_hit": plan["Plan"].get("Shared Hit Blocks", 0),
        "shared_read": plan["Plan"].get("Shared Read Blocks", 0),
    }


def measure(conn, sql: str) -> dict:
    conn.execute(sql)  # warm the cache once so every variant starts from the same state
    times, last = [], None
    for _ in range(REPEATS):
        row = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql).fetchone()
        plan = row["QUERY PLAN"][0]
        times.append(plan["Execution Time"])
        last = plan
    return {"median_ms": round(statistics.median(times), 3), "runs_ms": [round(t, 3) for t in times], **plan_summary(last)}


def main() -> None:
    with psycopg.connect(admin_url("postgres"), autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {DATABASE}")
    try:
        with psycopg.connect(admin_url(DATABASE), row_factory=dict_row) as conn:
            os.environ.setdefault("APP_DB_USER", "seqtrack_app")
            migrate(conn)
            with conn.transaction():
                conn.execute(FILL)
            conn.execute("ANALYZE")
            conn.commit()
            counts = {
                table: conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
                for table in ("project", "sample", "project_sample", "analysis_run", "status_event")
            }
            results = {}
            for key, query in QUERIES.items():
                current = measure(conn, query["sql"])
                compared = None
                comparison = COMPARISONS.get(query.get("compare"))
                if comparison:
                    with conn.transaction():
                        for statement in comparison["sql"]:
                            conn.execute(statement)
                        conn.execute("ANALYZE analysis_run")
                        compared = {"label": comparison["label"], **measure(conn, query["sql"])}
                        raise psycopg.Rollback()
                results[key] = {
                    "label": query["label"],
                    "current_indexes": current,
                    "comparison": compared,
                    "ratio": round(compared["median_ms"] / current["median_ms"], 1) if compared else None,
                }
            version = conn.execute("SHOW server_version").fetchone()["server_version"]
        evidence = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "database": DATABASE,
            "postgresql": version,
            "note": "Synthetic rows in a throwaway database; each timing is the median of "
                    f"{REPEATS} EXPLAIN ANALYZE runs after one warm-up. Alternative index designs "
                    "are applied inside a transaction that is rolled back.",
            "row_counts": counts,
            "queries": results,
        }
        destination = ROOT / "docs" / "evidence" / "scale_benchmark.json"
        destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        for key, item in results.items():
            other = item["comparison"]
            print(f"{key}: {item['current_indexes']['median_ms']} ms  [{' > '.join(item['current_indexes']['nodes'])}]")
            if other:
                print(f"    {other['label']}: {other['median_ms']} ms  [{' > '.join(other['nodes'])}]")
        print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")
    finally:
        if not os.environ.get("KEEP_SCALE_DB"):
            with psycopg.connect(admin_url("postgres"), autocommit=True) as conn:
                conn.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")


if __name__ == "__main__":
    main()
