-- Q01 项目样本筛选：拟南芥项目中 QC 通过的样本。
-- 预期：只含 PRJDB3559、Arabidopsis thaliana、passed；按登录号稳定排序。
SELECT p.accession, s.external_accession, s.sample_title, s.scientific_name,
       s.qc_status, s.qc_record_origin
FROM project_sample ps
JOIN project p ON p.project_id = ps.project_id
JOIN sample s ON s.sample_id = ps.sample_id
WHERE p.accession = 'PRJDB3559'
  AND s.scientific_name = 'Arabidopsis thaliana'
  AND s.qc_status = 'passed'
ORDER BY s.external_accession, s.sample_id;

-- Q02 样本—文库—测序—文件链：每条测序记录连到它产生的 FASTQ（data_file.sequencing_run_id）。
-- 预期：SAMD00018702 有 2 次测序，单端 1 个文件、双端 2 个文件；不把登录号当内部主键。
SELECT s.external_accession AS sample_accession,
       l.experiment_accession, l.library_strategy, l.library_layout,
       sr.run_accession, sr.instrument_platform, sr.instrument_model,
       df.file_name, df.file_format, df.size_bytes,
       df.checksum_algorithm, df.checksum_value, df.is_remote
FROM sample s
JOIN library_prep l ON l.sample_id = s.sample_id
JOIN sequencing_run sr ON sr.library_id = l.library_id
LEFT JOIN data_file df ON df.sequencing_run_id = sr.sequencing_run_id
WHERE s.external_namespace = 'ENA' AND s.external_accession = 'SAMD00018702'
ORDER BY l.experiment_accession, sr.run_accession, df.file_name;

-- Q03 派生结果一：项目级样本、QC、文件、分析计数。
-- 预期：三项目各12样本；DISTINCT 防止文件与分析连接造成笛卡尔倍增。
SELECT accession, sample_count, qc_passed_count, qc_failed_count,
       file_count, analysis_run_count
FROM project_sample_summary
ORDER BY accession;

-- Q04 派生结果二：按流程版本和项目统计运行与成功率。
-- 预期：没有运行的组合 run_count=0，成功率为 NULL 而非伪造的0%。
SELECT project_accession, workflow_name, version, run_count,
       succeeded_count, failed_count, success_rate_percent
FROM workflow_run_summary
ORDER BY project_accession, workflow_name, version;

-- Q05 文件来源与格式：区分真实ENA远程引用和本地教学模拟输出。
-- 预期：公开文件来源为 public_ena，本地结果来源为 teaching_simulation。
SELECT p.accession, df.file_format, df.record_origin, df.is_remote,
       count(DISTINCT df.file_id) AS file_count,
       sum(df.size_bytes) AS declared_bytes
FROM project p
JOIN project_sample ps ON ps.project_id = p.project_id
JOIN file_sample fs ON fs.sample_id = ps.sample_id
JOIN data_file df ON df.file_id = fs.file_id
GROUP BY p.accession, df.file_format, df.record_origin, df.is_remote
ORDER BY p.accession, df.file_format, df.record_origin;

-- Q06 从输出反查一次运行、样本、流程版本、参数与全部输入。
-- 预期：输出为教学模拟，输入为真实ENA元数据；流程与参数属于同一尝试。
SELECT ro.file_id AS output_file_id, df.file_name AS output_name,
       ar.analysis_run_id, ar.run_label, ar.parameters,
       s.external_accession AS sample_accession,
       w.workflow_name, w.version, w.definition_checksum,
       in_df.file_id AS input_file_id, in_df.file_name AS input_name,
       in_df.checksum_algorithm AS input_checksum_algorithm
FROM run_output ro
JOIN data_file df ON df.file_id = ro.file_id
JOIN analysis_run ar ON ar.analysis_run_id = ro.analysis_run_id
JOIN sample s ON s.sample_id = ar.sample_id
JOIN workflow_version w ON w.workflow_version_id = ar.workflow_version_id
JOIN run_input ri ON ri.analysis_run_id = ar.analysis_run_id
JOIN data_file in_df ON in_df.file_id = ri.file_id
WHERE ar.run_label = 'DEMO-PRJDB3559-succeeded'
ORDER BY ro.file_id, in_df.file_id;

-- Q07 有界递归重试链：包含原失败父记录，不覆盖历史。
-- 预期：案例库 CASE-PRJDB3559-retry 返回 3 行，depth 0/1/2 依次为 failed、failed、succeeded。
WITH RECURSIVE retry_chain AS (
    SELECT ar.analysis_run_id, ar.run_label, ar.status, ar.retry_of_run_id,
           ar.failure_reason, ar.created_at, 0 AS depth
    FROM analysis_run ar
    WHERE ar.run_label = 'CASE-PRJDB3559-retry'
    UNION ALL
    SELECT child.analysis_run_id, child.run_label, child.status,
           child.retry_of_run_id, child.failure_reason, child.created_at,
           parent.depth + 1
    FROM analysis_run child
    JOIN retry_chain parent ON child.retry_of_run_id = parent.analysis_run_id
    WHERE parent.depth < 50 AND child.analysis_run_id <> parent.analysis_run_id
)
SELECT analysis_run_id, run_label, status, retry_of_run_id,
       failure_reason, created_at, depth
FROM retry_chain
ORDER BY depth, analysis_run_id;

-- Q08 缺失判断：成功运行是否存在缺失必需输出的异常。
-- 预期：0行。EXISTS 用于业务不变量核对，不能仅依赖页面显示。
SELECT ar.analysis_run_id, ar.run_label, ar.status
FROM analysis_run ar
WHERE ar.status = 'succeeded'
  AND NOT EXISTS (
      SELECT 1 FROM run_output ro
      WHERE ro.analysis_run_id = ar.analysis_run_id AND ro.is_required
  )
ORDER BY ar.analysis_run_id;

-- Q09 追加式事件与当前状态核对：事件序列最后一条应等于运行当前状态。
-- 预期：0行；若出现记录，说明状态与事件失去同步。
WITH last_event AS (
    SELECT DISTINCT ON (analysis_run_id)
           analysis_run_id, to_status, status_event_id, event_at
    FROM status_event
    ORDER BY analysis_run_id, event_at DESC, status_event_id DESC
)
SELECT ar.analysis_run_id, ar.run_label, ar.status,
       le.to_status AS last_event_status, le.status_event_id
FROM analysis_run ar
LEFT JOIN last_event le ON le.analysis_run_id = ar.analysis_run_id
WHERE le.analysis_run_id IS NULL OR le.to_status <> ar.status
ORDER BY ar.analysis_run_id;

-- Q10 集合比较：两个研究共享哪些ENA样本。
-- 预期：本固定子集没有跨研究共享样本，允许空集合；关系仍支持共享。
SELECT s.external_accession, s.scientific_name
FROM project p
JOIN project_sample ps ON ps.project_id = p.project_id
JOIN sample s ON s.sample_id = ps.sample_id
WHERE p.accession = 'PRJDB3559'
INTERSECT
SELECT s.external_accession, s.scientific_name
FROM project p
JOIN project_sample ps ON ps.project_id = p.project_id
JOIN sample s ON s.sample_id = ps.sample_id
WHERE p.accession = 'PRJNA392312'
ORDER BY external_accession;

-- Q11 按项目访问范围筛选失败运行，包括失败原因和最近事件。
-- 预期：每个失败运行均有非空原因，保留历史而不改写成新运行。
SELECT p.accession, ar.analysis_run_id, ar.run_label, ar.failure_reason,
       ar.finished_at, se.event_at, se.note
FROM project p
JOIN analysis_run ar ON ar.project_id = p.project_id
LEFT JOIN LATERAL (
    SELECT event_at, note FROM status_event e
    WHERE e.analysis_run_id = ar.analysis_run_id
    ORDER BY e.event_at DESC, e.status_event_id DESC LIMIT 1
) se ON TRUE
WHERE p.accession = 'PRJDB3559' AND ar.status = 'failed'
ORDER BY ar.finished_at DESC, ar.analysis_run_id DESC;

-- Q12 同一ENA样本存在多个测序运行的关联/聚合查询。
-- 预期：PRJDB2980 的12个样本各2条测序运行，其余两研究各1条。
-- FASTQ 按 data_file.sequencing_run_id 计数，只含测序产生的文件。
SELECT p.accession, s.external_accession,
       count(DISTINCT sr.sequencing_run_id) AS sequencing_run_count,
       count(DISTINCT df.file_id) AS fastq_file_count
FROM project p
JOIN project_sample ps ON ps.project_id = p.project_id
JOIN sample s ON s.sample_id = ps.sample_id
JOIN library_prep l ON l.sample_id = s.sample_id
JOIN sequencing_run sr ON sr.library_id = l.library_id
LEFT JOIN data_file df ON df.sequencing_run_id = sr.sequencing_run_id
GROUP BY p.accession, s.external_accession
HAVING count(DISTINCT sr.sequencing_run_id) > 1
ORDER BY p.accession, s.external_accession;

-- P01 执行计划：项目、QC、物种组合筛选与稳定排序。
-- 示例参数使用PRJDB3559；小数据可能选择顺序扫描，不宣称索引必然更快。
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT s.sample_id, s.external_accession, s.scientific_name, s.qc_status
FROM project_sample ps
JOIN sample s ON s.sample_id = ps.sample_id
JOIN project p ON p.project_id = ps.project_id
WHERE p.accession = 'PRJDB3559'
  AND s.scientific_name = 'Arabidopsis thaliana'
  AND s.qc_status = 'passed'
ORDER BY s.external_accession, s.sample_id;

-- P02 执行计划：项目运行列表的状态/时间筛选。
-- 索引设计关注 project_id + status + created_at；结果按运行ID稳定打破同时间平局。
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT ar.analysis_run_id, ar.run_label, ar.status, ar.created_at,
       ar.workflow_version_id, ar.retry_of_run_id
FROM analysis_run ar
JOIN project p ON p.project_id = ar.project_id
WHERE p.accession = 'PRJDB3559' AND ar.status = 'failed'
ORDER BY ar.created_at DESC, ar.analysis_run_id DESC
LIMIT 20;
