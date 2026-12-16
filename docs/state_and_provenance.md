# 状态转换、运行来源与事务证据

本文对应 `001_initial.sql`、`002_add_review.sql`、`003_harden_history.sql` 及当前 Flask service。记录日期为 2026-11-28；演示业务库为 `seqtrack_p08`，行为测试只在专用 `seqtrack_p08_test` 中重建数据。

## 1. 状态不是孤立标签

`analysis_run.status` 表示一次分析尝试的当前状态，`status_event` 保存追加式历史，`review_status` 是另一条审核状态。审核通过或拒绝不会把运行状态改成 succeeded 以外的值，也不会伪造一条运行状态事件。

| 当前状态 | 操作 | 结果 | 同一业务事务中的关键写入 | 主要拒绝条件 |
|---|---|---|---|---|
| 不存在 | 登记运行 | 新运行 `created` | 运行行、`NULL→created` 事件、1–20 条输入关系；`row_version=1`、审核为 `pending` | 非维护者或负责人为 403；样本不属于项目、输入不属于样本或参数不合法为 400；项目内标签重复为 409 |
| `created` | 启动 | `running` | 锁定运行行，设置 `started_at`，`row_version` 加 1，追加 `created→running` 事件 | 非 created 状态为 409；不能重复启动 |
| `running` | 完成 | `succeeded` | 登记输出文件及样本关系、`run_output`，设置 `finished_at`，状态改成功并追加成功事件 | 缺文件、路径不安全或没有必需输出为 400；文件 URI 冲突及重复完成为 409 |
| `running` | 标记失败 | `failed` | 保存非空失败原因和 `finished_at`，追加 `running→failed` 事件 | 原因缺失或空白会被 API/数据库拒绝；非 running 状态为 409 |
| `failed` | 重试 | **新建**一个 `created` 子运行 | 新运行 ID、新 created 事件、复制的流程/参数/输入关系，`retry_of_run_id` 指向父运行 | running 父运行重试为 409；父行仍保持 failed，不能改回 running |
| `created`（内置流程） | 执行 | `succeeded` 或 `failed` | 锁定运行行改为 running 并提交；在工作目录计算；随后一个事务登记输出文件、样本关系、`run_output`、QC 指标和成功事件。计算出错则改为 failed 并写原因 | 教学模拟运行为 409/`NOT_EXECUTABLE`；非 created 为 409；内置流程不能用“启动/完成”接口（409/`USE_EXECUTE`） |
| `succeeded` 且 `pending` | 审核 | 运行状态不变；审核改为 `approved` 或 `rejected` | 审核人、审核时间和可选说明 | 只有项目负责人可以审核，viewer 和 maintainer 为 403；非 succeeded/pending 或覆盖已有结论为 409 |

created、running、succeeded、failed 以外的运行状态不被接受。created 不能直接完成，failed 不能直接完成，succeeded/failed 不能再次启动。数据库的状态组合 CHECK 还要求 failed 的失败原因非 NULL 且 trim 后非空。

## 2. 数据库的第二道保护

正常 API 在 service 中控制事务和权限；下列数据库对象防止部分绕过 API 的写入破坏历史：

| 对象 | 已实施的保护 |
|---|---|
| `analysis_run_valid_transition` | 只允许 created→running、running→succeeded/failed；成功前必须已有必需输出 |
| `analysis_run_state_valid` | 状态、开始/完成时间和失败原因必须配套；003 明确拒绝 failed+NULL/空白原因 |
| `run_output_history_immutable` | 003 起，终态运行的输出关系禁止直接 INSERT、UPDATE、DELETE；正常完成是在 running 阶段先登记输出，再改状态 |
| `status_event_append_only` | 状态事件禁止 UPDATE、DELETE；新事件仍可追加 |
| `analysis_retry_parent_valid` | 非空重试父指针必须指向 failed 运行，并禁止直接自引用 |
| `run_input_sample_valid` / `run_output_sample_valid` | 输入或输出文件必须通过 `file_sample` 关联到该运行的样本 |
| `workflow_version_immutable` | 已被运行使用的流程版本不能更新或删除 |

这些保护不意味着应用账户拥有 PostgreSQL RLS，也不意味着所有跨表业务规则都能由触发器替代。项目权限仍由后端权威执行，正常写入必须走受控 API。

## 3. 运行来源关系图

```mermaid
flowchart LR
    P[PROJECT] --> PS[PROJECT_SAMPLE]
    S[SAMPLE] --> PS
    PS -->|复合外键：项目内样本| AR[ANALYSIS_RUN]
    WV[WORKFLOW_VERSION] -->|流程定义版本| AR
    U[APP_USER] -->|created_by| AR
    AR -->|retry_of_run_id| AR
    AR --> RI[RUN_INPUT]
    RI --> IF[DATA_FILE：输入元数据]
    AR --> RO[RUN_OUTPUT]
    RO --> OF[DATA_FILE：输出元数据]
    IF --> FS[FILE_SAMPLE]
    OF --> FS
    FS --> S
    S --> LP[LIBRARY_PREP]
    LP --> SR[SEQUENCING_RUN]
    AR --> SE[STATUS_EVENT：追加式历史]
    AR --> QC[QC_MEASUREMENT：分析目标之一]
```

关键基数和语义：

- 一次分析运行恰好属于一个项目内样本关系、一个流程版本和一个创建者；输入、输出和事件可以有多条。
- `run_input` 与 `run_output` 都以 `(analysis_run_id,file_id)` 为复合主键；同一文件可被多次运行复用。
- 重试通过新子行的 `retry_of_run_id` 指向父行。一个父运行可有多个重试分支，API 的祖先/后代查询使用最多 50 层的有界递归。
- `data_file` 没有 `sequencing_run_id` 外键。远程 FASTQ 的 URI 文本即使包含 run accession，也不能把这种文本巧合说成数据库外键。
- 样本本体可以来自 ENA，而其当前 QC 由本地模拟维护；两者分别由 `record_origin` 和 `qc_record_origin` 判别。

## 4. Q06 实测来源链

固定演示库中的 Q06 返回 1 行，完整结果保存在 `docs/evidence/query_results.json`：

| 环节 | 实测值 | 来源含义 |
|---|---|---|
| 输出 | 文件 `#61`，`demo_variant_call.vcf`，240 B，SHA256 | `teaching_simulation`，本地已有小文件 |
| 分析尝试 | 运行 `#1`，`DEMO-PRJDB3559-succeeded`，succeeded | 教学模拟运行，不证明真实变异分析已执行 |
| 流程版本 | `variant-call 1.1.0` | 教学模拟定义；`definition_checksum` 唯一 |
| 参数 | `reference=simulated_reference_v1`、`min_mapping_quality=20`、`threads=2` | 教学模拟 JSONB 参数 |
| 样本 | `SAMD00026859`，Arabidopsis thaliana | `public_ena` |
| 输入 | 文件 `#37`，`DRR031036.fastq.gz`，远程引用，MD5 | `public_ena`；FASTQ 内容未下载到本地 |

这条链证明输出、运行、样本、流程、参数和输入元数据之间的**数据库关联可追溯**；它不把模拟 VCF 变成真实科研结论。

固定演示库的 Q07 对原失败父行只返回父记录 1 行。重试子运行的 201、父行仍 failed 和双向来源链来自独立测试库，不能混写成固定演示库已经存在某个重试子行。

## 5. 事务失败与回滚记录

以下不是预期清单，而是 `docs/evidence/backend_test_results.txt` 中已通过的测试；2026-12-16 结果为 **141 passed**（复查新增见 `test_review_fixes.py`、`test_demo_cases.py`；上传与内置流程见 `test_uploads_pipelines.py`；角色见 `test_roles_admin.py`）。相关测试不仅看 HTTP 响应，还直接查询 PostgreSQL 中的行和事件。

| 场景与测试 | 实际断言 |
|---|---|
| `test_invalid_parameters_create_nothing` | 非法/未知参数返回 400；数据库没有这次运行 |
| `test_input_must_belong_to_sample` | 输入文件不属于样本时返回 400/`INVALID_RUN_INPUT` |
| `test_create_run_and_duplicate_label` | 合法登记为 201；同项目重复标签为 409 |
| `test_start_and_fail_transition_history` | 启动后 running；重复启动 409；失败后原因保留，事件顺序为 created/running/failed |
| `test_failed_run_requires_nonblank_reason_at_database_level` | 直接 SQL 不写失败原因就改成 failed 被拒绝，原状态仍 running |
| `test_terminal_run_output_cannot_be_added_by_direct_sql` | 绕过 API 向已成功运行追加输出被 003 触发器拒绝 |
| `test_missing_staged_output_leaves_run_running` | 不存在的暂存文件返回 400；运行仍 running，输出数为 0 |
| `test_second_output_conflict_rolls_back_first_output` | 第二输出 URI 冲突返回 409；第一输出的新文件行、文件样本关系、输出关系、成功事件及状态修改均无残留 |
| `test_completion_requires_one_required_output_and_safe_name` | 只有可选输出为 400；`../` 路径穿越文件名为 400 |
| `test_repeated_completion_conflict_does_not_duplicate` | 首次完成后再次完成为 409；输出和成功事件仍各 1 条 |
| `test_retry_preserves_failed_parent` | 重试为 201，子运行 created；父运行仍 failed，来源链含父记录 |
| `test_cannot_retry_running` | running 父运行重试为 409/`RETRY_REQUIRES_FAILURE` |
| `test_review_is_owner_only_and_not_overwritable` | 查看者和维护者审核均为 403（`OWNER_REQUIRED`）；负责人首次审核成功；覆盖已有结论为 409 |

数据库回滚不等于删除事务开始前已经存在的暂存文件。文件系统不参与 PostgreSQL ACID，所以凡是本系统**自己写文件**的地方都用“先落盘到临时位置、再登记、失败时补偿删除”的顺序：

- **上传**：请求体边读边写到 `uploads/.incoming/<随机名>` 并计算 SHA-256；超过上限立即停止（413）。按内容校验格式，失败就删除临时文件（400）。通过后 `os.replace` 原子移动到 `uploads/<项目>/<哈希前缀>_<文件名>`，再在一个事务里插入 `data_file` 与 `file_sample`。事务失败时删除刚移动的文件；但若失败原因是同一路径已被另一个并发请求登记（唯一约束），文件内容与获胜者相同，保留不删。
- **内置流程**：先把运行改为 running 并提交（行锁保证只有一个请求能从 created 进入），在 `results/.work/run-<id>` 中计算，再整体改名到 `results/<项目>/runs/<id>`，最后在一个事务里登记输出、指标和成功状态。登记失败就删除该目录并把运行记为失败。若进程在计算途中退出，运行停在 running；维护者可以记为失败后重试，系统不会留下“成功但没有输出”的记录。

相关测试：`test_invalid_files_are_rejected_and_leave_nothing_behind`、`test_duplicate_upload_is_conflict`、`test_concurrent_execute_runs_once`（两个并发执行恰为 `[200,409]`，事件只有一次 running/succeeded）、`test_pipeline_failure_is_recorded_as_failed_run`（输入在磁盘上被破坏后，运行为 failed、无输出、无残留目录）。

## 6. 并发完成的实际记录

`test_concurrent_completion_has_one_winner` 使用两个线程和 `Barrier(2)`，同时请求完成同一个 running 运行：

1. 两个请求都执行 `SELECT ... FOR UPDATE`，一个先获得运行行锁。
2. 获胜事务确认 running，校验并登记输出，把状态改为 succeeded，追加唯一成功事件后提交。
3. 另一事务在锁释放后继续，重新看到已提交的 succeeded，状态检查返回 409。
4. 实测状态码排序后为 `[200,409]`；数据库最终恰有 1 条输出关系、1 条成功事件，运行状态为 succeeded。

顺序重复完成是另一项独立测试，不能把两种场景合并成一次证据。按钮禁用可改善交互，但权威保证来自行锁、提交后的状态复查和数据库约束。

## 7. 证据入口与范围

- 测试明细：`docs/evidence/backend_test_results.txt`；测试源码：`backend/tests/`。
- 原生 SQL、Q06/Q07 与执行计划：`database/queries/business_queries.sql`、`docs/evidence/query_results.json`。
- 独立空库重建：`docs/evidence/rebuild_results.json`。
- 异库恢复及代表性失败/成功行：`docs/evidence/recovery_results.json`。
- 完整验收边界：`docs/verification.md`。

上述证据来自 API、真实 PostgreSQL、独立重建、恢复演练和真实浏览器流程（`docs/evidence/browser_flow_results.json`）。真人备用录屏尚未取得，不能由本文替代。
