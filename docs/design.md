# SeqTrack P08 数据库设计

## 1. 范围、依据与规模

本设计对应课程 BIO3514 的 P08 测序样本与分析结果追踪系统。主库为 PostgreSQL 17，后端为 Flask REST，前端为 React。本文只描述已经由以下文件实现的结构与行为，不把计划能力写成既有能力：

- `database/migrations/001_initial.sql`、`002_add_review.sql`、`003_harden_history.sql`；
- `scripts/bootstrap.py`、`scripts/fetch_ena.py`；
- `backend/app/auth.py`、`backend/app/services/analysis_service.py` 及相关 API。

数据库现有 **17 张业务、权限及导入表**，另有 1 张迁移技术表 `schema_migrations`，合计 18 张表；另有 2 个普通视图。002 迁移向 `analysis_run` 增加审核字段。逐列定义见 [data_dictionary.md](data_dictionary.md)，状态与追踪见 [state_and_provenance.md](state_and_provenance.md)，真实/模拟边界见 [data_provenance.md](data_provenance.md)。

固定 ENA 子集包含 3 个研究、36 个样本、48 条测序运行记录。ENA 提供研究、样本、实验/文库、测序运行和远程 FASTQ 元数据；本地 QC、流程版本、分析运行及结果文件是 `teaching_simulation`。系统登记元数据和已有小文件，不执行 HPC 调度或真实组学分析，也不保存原始 FASTQ 内容。

### 1.1 核心对象及一行记录的含义

| 对象 | 一行代表什么 | 稳定身份与生命周期要点 |
|---|---|---|
| `project` | 一个研究项目 | accession 唯一；项目可暂时没有样本。 |
| `sample` | 一个外部命名空间下的生物样本 | `(external_namespace, external_accession)` 去重；ENA 身份与本地 QC 当前状态分列。 |
| `project_sample` | 样本被一个项目使用的关系 | 复合主键防止重复关联；模型允许样本跨项目共享，不据此断言快照中实际存在共享样本。 |
| `library_prep` | 一次文库制备/实验 | 必须属于一个样本；`experiment_accession` 唯一。 |
| `sequencing_run` | 一次测序运行 | 必须属于一个文库；`run_accession` 唯一；与分析运行是不同对象。 |
| `data_file` / `file_sample` | 一个文件元数据记录 / 文件与样本的关系 | 文件以 `storage_uri` 去重；多对多关系允许一个样本有多个文件，也允许文件关联多个样本。 |
| `workflow_version` | 一份不可混淆的流程定义版本 | `(workflow_name, version)` 和 `definition_checksum` 均唯一；被运行使用后禁止更新或删除。 |
| `analysis_run` | 一次分析尝试，而非一类分析 | 保存项目、样本、流程版本、参数、发起者、状态、时间和审核；重试新建记录。 |
| `run_input` / `run_output` | 某次尝试使用的一个输入 / 登记的一个输出 | 复合主键；输入输出数量可增长，API 对单次请求设上限。 |
| `qc_measurement` | 对样本、测序运行或分析运行的一项测量 | 三个目标外键恰好一个非空；指标值与单位同时保存。 |
| `status_event` | 一次分析状态事件 | 保存操作者、时间和说明；事件更新、删除被触发器拒绝。 |
| `import_batch` / `import_rejection` | 一次快照导入 / 一条拒绝记录 | 保存快照身份、统计和原始拒绝记录；业务实体没有反向批次外键。 |

## 2. 明确业务问题

下表中的排序、分页和筛选对应现有 Flask 查询。分页接口共同默认 `page=1`、`page_size=20`，页大小范围 1–100，页码上限 100000；未分页的接口单独注明。

| 编号与业务问题 | 输入、输出粒度与关联范围 | 排序、分页 | 缺失、重复证据与历史处理 |
|---|---|---|---|
| Q1. 我能访问哪些项目，各有多少样本、QC 通过/失败、文件和分析运行？ | 输入为当前用户；每项目一行；`project_membership` 控制范围，左连接 `project_sample_summary` 取得汇总。 | 按 `accession` 升序；项目列表不分页。 | 无视图行时 API 用 `COALESCE` 返回 0；QC 数字读取 `sample.qc_status` 当前值，不等于测量历史数。 |
| Q2. 某项目有哪些样本，哪些未评估、通过或失败，最新分析状态是什么？ | 输入项目、可选 `qc_status`、精确 `scientific_name`、对 accession/alias/title 的模糊 `search`；每项目—样本关系一行，并给出文库、测序、文件计数和该项目内最新分析状态。 | `external_accession, sample_id`；分页。 | `not_assessed` 是显式状态，不是 NULL；搜索中的 NULL alias/title 不匹配对应 `ILIKE`；历史测量不被最新状态覆盖。 |
| Q3. 一个样本经历哪些文库与测序运行，关联哪些文件？ | 样本详情返回当前用户可见项目、文库及每个文库下的测序运行；文件可按格式和 `record_origin` 筛选。 | 文库按 experiment accession，测序按 run accession，均不分页；文件按 `file_id`，分页。 | 远程 FASTQ 只表示元数据，未下载不是空文件；缺失仪器/日期保留 NULL。文件只直接关联样本，不能仅凭外键唯一判定其来自哪次测序运行。 |
| Q4. 可用哪些流程版本，各项目使用次数、成功率和待审核量如何？ | 已登录用户可读流程列表；项目成员读取固定四种运行状态、三种审核状态计数和 `workflow_run_summary`。 | 流程按名称、版本；项目统计中的流程摘要同名排序；均不分页。 | 流程×项目零运行组合仍出现，`run_count=0`，此时成功率为 NULL；不是 0%。 |
| Q5. 如何检索一次分析尝试及其当前状态？ | 可按项目、`status`、`review_status`、流程版本筛选，并搜索运行标签或样本 accession；每运行一行，附项目、样本、流程、创建者和输入/输出计数。 | `created_at DESC, analysis_run_id DESC`；分页。 | 同名标签只在项目内唯一；列表是当前行状态，完整变化另查 `status_event`。审核为 pending 不表示运行一定已成功。 |
| Q6. 一份结果来自哪个样本、哪些输入、哪个流程版本和参数，是否有重试祖先或后代？ | 运行详情与 provenance 返回运行、输入、输出及重试祖先/后代；事件接口按运行返回时间线。 | 输入/输出按文件 ID；事件按 `event_at, status_event_id`；祖先进代按深度，后代再按运行 ID；这些数组不分页。 | 重试创建新运行，原失败记录不变；递归最多扩展到 50 层。输出无校验和与输出不存在是不同情况；成功运行至少有必需输出。 |
| Q7. 样本当前 QC 是什么，依据哪些历史测量？ | 维护者在指定项目内为样本新增一项测量并更新当前 QC；查看者读取该样本测量历史。 | 历史按 `measured_at DESC, qc_measurement_id DESC`；不分页。 | `metric_value=0` 是有效测量；NULL 不允许。测量级可为 `warning`，样本当前状态只允许 `not_assessed/passed/failed`。当前值的派生风险见第 10 节。 |
| Q8. 某批公开元数据从哪里来，哪些记录被插入、判重或拒绝？ | 已登录用户可按状态和精确来源名筛选导入批次；每批含请求地址、访问时间、版本、两个 SHA256 和统计；拒绝明细存 `import_rejection`。 | `created_at DESC, import_batch_id DESC`；分页。 | `release_version=NULL` 表示本次没有取得官方发布版本；重复导入保留新批次审计行但不重复实体；`updated_count=0` 不表示“所有字段都与来源一致”。 |

## 3. 用户角色与权限边界

权限分两层（迁移 005，006 增加课题组长）：

- **系统角色** `app_user.system_role`：`admin`（系统管理员）可以创建、停用账号，重置密码，为任意项目分配成员，也可新建项目；`pi`（课题组长）可以新建实验室项目，新建者在同一事务中成为该项目的负责人；`member` 没有系统级特权。系统管理员**不会**因此自动读写项目数据，读写仍看项目角色。
- **项目角色** `project_membership.role`：`owner`（负责人）> `maintainer`（维护者）> `viewer`（查看者），是“用户 × 项目”的关系属性。演示实验室中，PI 王建华是三个项目的负责人，博士后李敏是 PRJDB3559 的负责人、PRJNA392312 的查看者；“PI”“博士后”等实验室身份保存在 `app_user.lab_title`，只用于展示，不参与鉴权。

| 能力 | viewer | maintainer | owner |
|---|---:|---:|---:|
| 查看有权项目、样本、文库、测序、文件、运行、QC、事件和来源链；预览、下载本地文件 | 是 | 是 | 是 |
| 上传文件、新增样本 QC | 否，403 | 是 | 是 |
| 登记运行、启动、执行内置流程、失败、完成、重试 | 否，403 | 是 | 是 |
| 审核成功运行 | 否，403 | 否，403 `OWNER_REQUIRED` | 是 |
| 添加成员、修改角色、移除成员 | 否 | 否 | 是（本项目）；管理员可管任意项目 |
| 创建/停用账号、重置密码 | 只有系统管理员 | | |
| 新建项目 | 只有课题组长（pi）和系统管理员，403 `PI_REQUIRED` | | |
| 把已有样本加入项目 | 否 | 否 | 是，且样本须来自自己负责的项目（否则 403 `SAMPLE_NOT_SHAREABLE`）；管理员不受限 |

实验室自建项目（`record_origin = 'lab_project'`）由服务器分配编号 `LAB-<年份>-<三位序号>`（事务内用咨询锁串行编号），`project.created_by` 记录新建者；数据库约束保证自建项目必须有新建者、ENA 项目必须没有，且两类项目的编号格式各自固定。把样本加入另一个项目，会让新项目成员看到该样本的文件和 QC，所以只允许能决定该样本访问范围的人（其所在项目的负责人或管理员）这样做。

两条不变式：每个已有负责人的项目至少保留一位负责人（触发器 `project_membership_keep_owner`）；系统至少保留一位启用的管理员，管理员不能停用或降级自己（API 检查）。

所有业务 API 先经 `require_user` 验证 Bearer Token、用户存在且 `is_active=true`。`project_access`、`sample_access`、`analysis_access` 按 `owner > maintainer > viewer` 的等级检查项目角色；账号管理再检查 `system_role`。无成员关系、越权和角色不足由后端拒绝，不能依赖 React 隐藏按钮。

项目之间的行级隔离在后端执行。运行账户 `seqtrack_app` 按最小权限授权（`scripts/bootstrap.py` 的 `grant_app_privileges`）：所有表可读；只能向接口实际写入的 11 张表插入；只能更新运行的状态与审核列、样本的当前 QC 列、账号资料列和成员角色列；只能删除成员关系。状态事件、QC 测量、导入批次与拒绝、流程版本、文库与测序对它是只读的，即使拿到应用口令也无法改写这些历史。迁移/导入使用管理连接。口令、Token 和连接凭据均不属于本设计文档。

## 4. 三条以上完整业务流程

### 4.1 固定 ENA 快照导入

1. `fetch_ena.py` 从三个 Portal API 查询取得原始 run 记录，或用 `--reuse` 读取随交付快照并核对原始 SHA256。
2. 每研究按样本 accession 排序，保留至多 12 个样本及其全部 run；生成固定子集、manifest、访问时间和两个校验和。
3. `bootstrap.py import` 再次核对 raw/subset SHA256，创建 `import_batch(status='running')`。
4. 每条记录校验必需字段、布局、FASTQ 路径及 MD5/字节数列表数量；不合法记录写入 `import_rejection` 后继续。
5. 合法记录按项目→样本→项目样本关系→文库→测序运行→远程 FASTQ 文件→文件样本关系映射。各自然业务标识用 `ON CONFLICT DO NOTHING` 去重，已有记录不被来源值覆盖。
6. 同一事务更新统计并将批次置为 succeeded。若出现批次级异常，主事务全部回滚，再用新事务写 failed 批次和一条 `BATCH` 拒绝记录，然后重新抛出异常。

### 4.2 样本 QC 登记与当前状态维护

1. 维护者提交项目 ID、样本 ID、指标名、数值、单位和 `passed/failed`。
2. 后端确认项目维护者身份，并确认 `(project_id, sample_id)` 存在于 `project_sample`；数值不能是布尔值。
3. 一个事务内插入 `qc_measurement`，其 `sample_id` 为唯一目标，`measured_by` 为当前用户，来源固定为教学模拟。
4. 同事务更新 `sample.qc_status`、`qc_record_origin='teaching_simulation'` 和 `updated_at`；任一步失败则两者都回滚。
5. 查看时，样本列表读当前状态，QC 详情读完整测量历史；两种读法不能混为同一粒度。

### 4.3 登记、执行登记、完成与审核分析

1. 维护者提交项目、样本、流程版本、运行标签、参数和 1–20 个输入文件 ID。后端验证样本属于项目、流程存在、参数符合 `definition_json.parameter_schema`、文件全部关联该样本。
2. 一个事务插入 `analysis_run(created)`、`NULL→created` 事件和全部 `run_input`；`(project_id, run_label)` 防重。成功后返回 201。
3. 启动时锁定运行行，只允许 `created→running`，设置 `started_at`、增加 `row_version` 并追加事件。
4. 完成接口接收 1–20 个输出描述，至少一个 `is_required=true`。输出必须是受控 `staging/{project_accession}` 中已存在的安全文件名；逐文件计算大小、SHA256，并登记 `data_file`、`file_sample`、`run_output`。
5. 同一事务将运行改为 succeeded、设置 `finished_at`、追加成功事件。触发器再次检查转换和必需输出。成功后审核默认 pending。
6. 只有项目负责人能对 succeeded 且 pending 的运行作 approved/rejected 审核；记录审核人和时间，审核说明可选，已有结论不能通过 API 覆盖。

### 4.4 失败、重试与追踪

1. running 运行只能由维护者以非空原因标记 failed；同事务设置 `finished_at`、保存 `failure_reason` 并追加事件。
2. 重试时锁定父运行并确认 failed；新运行复制项目、样本、流程版本、参数和输入文件/角色，`created_by` 为重试操作者，`retry_of_run_id` 指向父运行。
3. 新运行从 created、pending、版本 1 开始，追加自己的 created 事件；不复制父输出、失败原因、时间或审核结论，父记录不更新。
4. 从任一运行读取输入、输出、事件和双向重试链。每次重试都是新的分析尝试，因而同一流程重跑不会覆盖旧证据。

## 5. 访问模式与 PostgreSQL 选型

以下频率是课程规模下的**设计估计，不是监控实测**；返回规模以当前固定快照和 API 上限为边界。所有查询读取 committed 数据；没有引入缓存或搜索副本，因此不存在额外的缓存失效延迟。

| 代表性操作 | 读取对象 | 写入对象 | 预计频率 | 返回规模 | 一致性要求 |
|---|---|---|---|---|---|
| 项目看板 | membership、project、项目摘要视图 | 无 | 中 | 当前用户项目数 | 单条 SQL 的一致读；计数可随新写入在下次查询变化。 |
| 项目样本/文件分页 | project_sample、sample、library、sequencing、file_sample、data_file、analysis_run | 无 | 高 | 每页至多 100 | 总数和页面分别查询，并发写入可能使相邻请求页总数变化；排序键保证单次查询确定顺序。 |
| 运行组合检索 | analysis_run 及项目、样本、流程、用户、membership | 无 | 高 | 每页至多 100 | 当前状态一致读；历史另查事件。 |
| 运行详情与来源 | 运行、输入、输出、文件、流程、递归重试链 | 无 | 中 | 单次运行及其关联数组；递归限 50 层 | 多个 SQL 分别读取，并非一个显式事务快照；极高并发下不同数组可能对应不同已提交时点。 |
| 新增 QC | 项目权限、project_sample | qc_measurement、sample | 中 | 1 个测量及 1 个当前状态 | 必须同事务；历史与当前值不能半成功。 |
| 登记运行 | 项目权限、样本关系、流程、输入文件 | analysis_run、status_event、run_input | 中 | 1 个运行，单次 1–20 输入 | 必须原子；自然键防重复。 |
| 完成运行 | 行锁、暂存文件 | data_file、file_sample、run_output、analysis_run、status_event | 中 | 1 个运行，单次 1–20 输出 | 数据库修改必须原子；同运行并发完成只容许一个成功。 |
| 失败重试 | 父运行行锁、父输入 | 新 analysis_run、run_input、status_event | 低 | 新运行 1 个 | 父记录不动，新运行与输入复制原子完成。 |
| ENA 快照导入 | 本地 JSON、manifest | 导入批次、拒绝及公开元数据表 | 低/离线 | 当前 48 条输入 | 主批次单事务；记录级拒绝可继续，批次异常整批回滚。 |
| 项目/流程统计 | 两个普通视图及状态聚合 | 无 | 中 | 固定状态组；流程×项目组合 | 查询时计算，无预计算陈旧副本。 |

PostgreSQL 适合此访问模式：显式外键覆盖多跳关系，复合外键保证运行样本确属项目，单事务覆盖多表状态写入，行锁与唯一约束处理并发完成，递归 CTE 表达重试链。文件表、事件表和导入批次会持续增长，不能与一次运行的固定标量混作无界 JSON 数组。普通视图提供派生结果但不预存；需要接受下一次查询结果随权威表变化，而不是把它当作缓存。

## 6. ER 模型、基数与可选性

实体名在图中使用大写，对应同名小写表。下图列出全部 18 张表（含迁移技术表 `schema_migrations`）的全部列和 28 个外键关系，与报告中的完整 ER 图一致；列的默认值、约束和含义见数据字典。

```mermaid
erDiagram
    APP_USER |o--o{ PROJECT : "created_by"
    PROJECT ||--o{ PROJECT_MEMBERSHIP : "project_id"
    APP_USER ||--o{ PROJECT_MEMBERSHIP : "user_id"
    APP_USER |o--o{ PROJECT_MEMBERSHIP : "granted_by"
    PROJECT ||--o{ PROJECT_SAMPLE : "project_id"
    SAMPLE ||--o{ PROJECT_SAMPLE : "sample_id"
    SAMPLE ||--o{ LIBRARY_PREP : "sample_id"
    LIBRARY_PREP ||--o{ SEQUENCING_RUN : "library_id"
    DATA_FILE ||--o{ FILE_SAMPLE : "file_id"
    SAMPLE ||--o{ FILE_SAMPLE : "sample_id"
    APP_USER |o--o{ DATA_FILE : "uploaded_by"
    PROJECT_SAMPLE ||--o{ ANALYSIS_RUN : "project_id, sample_id"
    WORKFLOW_VERSION ||--o{ ANALYSIS_RUN : "workflow_version_id"
    APP_USER ||--o{ ANALYSIS_RUN : "created_by"
    APP_USER |o--o{ ANALYSIS_RUN : "reviewed_by"
    ANALYSIS_RUN |o--o{ ANALYSIS_RUN : "retry_of_run_id"
    ANALYSIS_RUN ||--o{ RUN_INPUT : "analysis_run_id"
    DATA_FILE ||--o{ RUN_INPUT : "file_id"
    ANALYSIS_RUN ||--o{ RUN_OUTPUT : "analysis_run_id"
    DATA_FILE ||--o{ RUN_OUTPUT : "file_id"
    ANALYSIS_RUN ||--o{ STATUS_EVENT : "analysis_run_id"
    APP_USER ||--o{ STATUS_EVENT : "actor_id"
    SAMPLE |o--o{ QC_MEASUREMENT : "sample_id"
    SEQUENCING_RUN |o--o{ QC_MEASUREMENT : "sequencing_run_id"
    ANALYSIS_RUN |o--o{ QC_MEASUREMENT : "analysis_run_id"
    APP_USER ||--o{ QC_MEASUREMENT : "measured_by"
    IMPORT_BATCH ||--o{ IMPORT_REJECTION : "import_batch_id"
    SEQUENCING_RUN |o--o{ DATA_FILE : "sequencing_run_id"
    PROJECT {
        bigint project_id PK
        text accession UK
        text title
        text description "nullable"
        text record_origin
        bigint created_by FK "nullable"
        timestamptz created_at
    }
    PROJECT_SAMPLE {
        bigint project_id PK,FK
        bigint sample_id PK,FK
        timestamptz added_at
    }
    SAMPLE {
        bigint sample_id PK
        text external_namespace UK
        text external_accession UK
        text sample_alias "nullable"
        text sample_title "nullable"
        text scientific_name
        integer tax_id "nullable"
        text collection_date "nullable"
        text country "nullable"
        text qc_status
        text qc_record_origin
        text record_origin
        timestamptz created_at
        timestamptz updated_at
    }
    LIBRARY_PREP {
        bigint library_id PK
        bigint sample_id FK
        text experiment_accession UK
        text library_strategy
        text library_layout
        text record_origin
        timestamptz created_at
    }
    SEQUENCING_RUN {
        bigint sequencing_run_id PK
        bigint library_id FK
        text run_accession UK
        text instrument_platform "nullable"
        text instrument_model "nullable"
        date first_public "nullable"
        text status
        text record_origin
        timestamptz created_at
    }
    IMPORT_BATCH {
        bigint import_batch_id PK
        text source_name
        jsonb request_urls
        timestamptz accessed_at
        text release_version "nullable"
        text raw_sha256
        text subset_sha256
        integer input_count
        integer inserted_count
        integer duplicate_count
        integer updated_count
        integer rejected_count
        text status
        timestamptz created_at
    }
    IMPORT_REJECTION {
        bigint import_rejection_id PK
        bigint import_batch_id FK
        text record_identifier "nullable"
        text reason
        jsonb raw_record
        timestamptz created_at
    }
    PROJECT_MEMBERSHIP {
        bigint project_id PK,FK
        bigint user_id PK,FK
        text role
        bigint granted_by FK "nullable"
        timestamptz created_at
        timestamptz updated_at
    }
    APP_USER {
        bigint user_id PK
        text username UK
        text display_name
        text lab_title "nullable"
        text research_focus "nullable"
        text system_role
        text password_hash
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }
    STATUS_EVENT {
        bigint status_event_id PK
        bigint analysis_run_id FK
        text from_status "nullable"
        text to_status
        bigint actor_id FK
        timestamptz event_at
        text note "nullable"
    }
    ANALYSIS_RUN {
        bigint analysis_run_id PK
        bigint project_id FK,UK
        bigint sample_id FK
        text run_label UK
        bigint workflow_version_id FK
        jsonb parameters
        text status
        text record_origin
        bigint created_by FK
        bigint retry_of_run_id FK "nullable"
        text failure_reason "nullable"
        timestamptz created_at
        timestamptz started_at "nullable"
        timestamptz finished_at "nullable"
        integer row_version
        text review_status
        bigint reviewed_by FK "nullable"
        timestamptz reviewed_at "nullable"
        text review_note "nullable"
    }
    WORKFLOW_VERSION {
        bigint workflow_version_id PK
        text workflow_name UK
        text version UK
        text container_image
        text container_digest "nullable"
        jsonb definition_json
        text definition_checksum UK
        text record_origin
        timestamptz created_at
    }
    RUN_INPUT {
        bigint analysis_run_id PK,FK
        bigint file_id PK,FK
        text input_role
    }
    RUN_OUTPUT {
        bigint analysis_run_id PK,FK
        bigint file_id PK,FK
        text output_role
        boolean is_required
    }
    FILE_SAMPLE {
        bigint file_id PK,FK
        bigint sample_id PK,FK
    }
    DATA_FILE {
        bigint file_id PK
        text file_name
        text storage_uri UK
        text file_format
        bigint size_bytes "nullable"
        text checksum_algorithm "nullable"
        text checksum_value "nullable"
        boolean is_remote
        text record_origin
        bigint sequencing_run_id FK "nullable"
        bigint uploaded_by FK "nullable"
        jsonb format_check "nullable"
        timestamptz created_at
    }
    QC_MEASUREMENT {
        bigint qc_measurement_id PK
        bigint sample_id FK "nullable"
        bigint sequencing_run_id FK "nullable"
        bigint analysis_run_id FK "nullable"
        text metric_name
        numeric metric_value
        text unit
        text qc_status
        bigint measured_by FK
        timestamptz measured_at
        text record_origin
    }
    SCHEMA_MIGRATIONS {
        text version PK
        timestamptz applied_at
    }
```

基数和可选性的精确解释：

- `project` 与 `sample`、`data_file` 与 `sample` 都是多对多，由关联表拆解。关联行必须指向两端；父对象在数据库层可以暂时没有关联行。
- 一个 `library_prep` 恰好属于一个样本；一个样本可有 0..n 文库。一个 `sequencing_run` 恰好属于一个文库；一个文库可有 0..n 测序运行。样本、文库、测序运行不可合并为同一生命周期。
- 一个 `analysis_run` 恰好引用一个流程版本、一个创建者和一个 `(project_id,sample_id)` 项目样本关系。`reviewed_by` 可空；pending 时必须空。
- `retry_of_run_id` 可空，表示首次尝试；非空时每个子运行只有一个直接父运行，而父运行可有多个重试分支。DDL 只禁止直接自引用，服务通过“新行指向既有失败行”形成链。
- 运行输入和输出在数据库层均允许 0..n；应用登记运行要求至少 1 输入，成功转换要求至少 1 个必需输出。一个文件可在多次运行中复用。
- `status_event.from_status` 只对最初 created 事件可空；其他事件必须非空且前后状态不同。
- QC 三个目标外键各自可空，但 `num_nonnulls(...)=1` 要求恰好一个目标，故每个测量恰好落在样本、测序运行、分析运行之一。
- `data_file` 没有 `sequencing_run_id` 外键。FASTQ 与测序 run 的 URI 文本可含 accession，但这不是数据库关系，不能据此宣称已规范化表达“文件由某 run 产生”。

## 7. 关系模式、主键、候选键与外键

记号：`PK` 为主键，`AK` 为另一候选键/唯一约束，`FK` 为外键。所有列的类型、默认值和语义集中在数据字典，避免两套定义漂移。

```text
app_user(user_id PK, username AK, display_name, password_hash, is_active, created_at)
project(project_id PK, accession AK, title, description, record_origin, created_at)
project_membership(project_id PK/FK, user_id PK/FK, role, created_at)
sample(sample_id PK, external_namespace AK1, external_accession AK1, sample_alias,
       sample_title, scientific_name, tax_id, collection_date, country, qc_status,
       qc_record_origin, record_origin, created_at, updated_at)
project_sample(project_id PK/FK, sample_id PK/FK, added_at)
library_prep(library_id PK, sample_id FK, experiment_accession AK, library_strategy,
             library_layout, record_origin, created_at)
sequencing_run(sequencing_run_id PK, library_id FK, run_accession AK,
               instrument_platform, instrument_model, first_public, status, record_origin, created_at)
data_file(file_id PK, file_name, storage_uri AK, file_format, size_bytes,
          checksum_algorithm, checksum_value, is_remote, record_origin, created_at)
file_sample(file_id PK/FK, sample_id PK/FK)
workflow_version(workflow_version_id PK, workflow_name AK1, version AK1, container_image,
                 container_digest, definition_json, definition_checksum AK2, record_origin, created_at)
analysis_run(analysis_run_id PK, project_id AK1/FK(composite), sample_id FK(composite),
             run_label AK1, workflow_version_id FK, record_origin, parameters, status,
             created_by FK, retry_of_run_id FK, failure_reason, created_at, started_at,
             finished_at, row_version, review_status, reviewed_by FK, reviewed_at, review_note)
run_input(analysis_run_id PK/FK, file_id PK/FK, input_role)
run_output(analysis_run_id PK/FK, file_id PK/FK, output_role, is_required)
status_event(status_event_id PK, analysis_run_id FK, from_status, to_status, actor_id FK, event_at, note)
qc_measurement(qc_measurement_id PK, sample_id FK, sequencing_run_id FK, analysis_run_id FK,
               metric_name, metric_value, unit, qc_status, measured_by FK, measured_at, record_origin)
import_batch(import_batch_id PK, source_name, request_urls, accessed_at, release_version,
             raw_sha256, subset_sha256, input_count, inserted_count, duplicate_count,
             updated_count, rejected_count, status, created_at)
import_rejection(import_rejection_id PK, import_batch_id FK, record_identifier, reason, raw_record, created_at)
schema_migrations(version PK, applied_at)
```

外键及删除动作如下；未单独列出的唯一性由上述 `PK/AK` 表达。

| 子表列 | 父表列 | ON DELETE | 业务含义 |
|---|---|---|---|
| project_membership.project_id / user_id | project / app_user | CASCADE / CASCADE | 删除父对象可清理成员关系；用户若被其他历史引用仍会被那些 RESTRICT 阻止。 |
| project_sample.project_id | project.project_id | CASCADE | 删除项目清理其样本关联。 |
| project_sample.sample_id | sample.sample_id | RESTRICT | 有关联时不能删除样本。 |
| library_prep.sample_id | sample.sample_id | RESTRICT | 保留文库及其样本。 |
| sequencing_run.library_id | library_prep.library_id | RESTRICT | 有测序运行时不能删除文库。 |
| file_sample.file_id / sample_id | data_file / sample | RESTRICT / RESTRICT | 有关联时不能删除文件或样本。 |
| analysis_run.workflow_version_id | workflow_version | RESTRICT | 运行保留流程版本。 |
| analysis_run.(project_id,sample_id) | project_sample.(project_id,sample_id) | RESTRICT | 保证运行样本属于该项目；`project_id` 没有单独外键。 |
| analysis_run.created_by / reviewed_by | app_user.user_id | RESTRICT | 创建者、审核者历史不可随用户删除而消失。 |
| analysis_run.retry_of_run_id | analysis_run.analysis_run_id | RESTRICT | 有重试子时不能删除父运行。 |
| run_input / run_output.analysis_run_id | analysis_run | RESTRICT | 有文件证据时不能删除运行。 |
| run_input / run_output.file_id | data_file.file_id | RESTRICT | 被运行使用的文件不可删除。 |
| status_event.analysis_run_id / actor_id | analysis_run / app_user | RESTRICT / RESTRICT | 事件保留运行和操作者。 |
| qc_measurement 三个目标列 | sample / sequencing_run / analysis_run | RESTRICT | 被 QC 引用的目标不可删除。 |
| qc_measurement.measured_by | app_user.user_id | RESTRICT | 保留测量人。 |
| import_rejection.import_batch_id | import_batch.import_batch_id | CASCADE | 删除批次会删除其拒绝明细。 |

## 8. 函数依赖与第三范式

以下只把 DDL 的唯一约束作为已声明的函数依赖依据，不从当前小数据集的碰巧唯一值推断依赖。`R(全部属性)` 包含 002 的审核列。

| 关系 | 候选键与非平凡函数依赖 | 3NF 论证与边界 |
|---|---|---|
| `analysis_run` | `analysis_run_id → R`；`(project_id, run_label) → R`。两者都是候选键。`retry_of_run_id`、`workflow_version_id`、单独 `run_label` 都不是键。 | 所有非主属性都由完整候选键决定。创建者姓名、流程名/版本、项目标题、样本名均留在父表，不形成非键传递依赖；审核人和审核时间描述该运行审核，而非描述用户。因此在这些声明依赖下满足 3NF。“重试复制相同参数”是一次创建行为，不是数据库声明的跨行函数依赖。 |
| `sample` | `sample_id → R`；`(external_namespace, external_accession) → R`。 | 两个外部身份列共同构成候选键，单独 accession 不保证跨命名空间唯一。物种、采集信息、QC 当前字段都是该样本快照属性；没有把项目标题或测量人姓名重复进来，满足 3NF。没有把生物分类学上可能的 `tax_id→scientific_name` 当作已实施 FD；这里保存来源快照且 DDL 未声明该依赖。 |
| `data_file` | `file_id → R`；`storage_uri → R`。 | 文件格式、大小、校验和、远程标志和来源均依赖整个文件身份。`file_name` 不唯一；校验和值也不唯一，因为不同 URI 可保存相同内容。未把样本字段嵌入文件表，满足 3NF。 |
| `file_sample` | 唯一候选键为 `(file_id,sample_id)`；没有非主属性，只有键自身的平凡依赖。 | 不存在非键属性对部分键或其他非键属性的依赖，满足 3NF（也满足 BCNF）。关系的多份证据由不同关联行表达，复合主键拒绝完全相同的重复关系。 |

`sample.qc_status` 与 `qc_measurement` 的重复是**跨关系派生副本**问题，而不是给 `sample` 内部凭空增加一条非键 FD；其维护与风险单列在第 10 节。

## 9. 约束、触发器、索引与层职责

### 9.1 各层职责

| 层 | 已实现的职责 | 不应误认为由该层保证的事项 |
|---|---|---|
| React | 表单与展示交互 | 不是身份、权限或业务一致性的权威层。 |
| Flask API/鉴权 | JSON 形状、字符串长度、枚举参数、分页上限；项目角色等级与系统管理员；失败原因、输入/输出数量、审核决策。 | 项目级权限在后端判断；“至少一位负责人”由触发器保证；运行账户只有最小写权限。 |
| service + psycopg | 参数 schema 校验；样本/文件关系预检；输出用途按流程定义；事务边界；`FOR UPDATE`；重试复制；审核不可覆盖。 | 文件写入遵循“临时文件 → 改名 → 提交，失败即删除”的顺序，`db_admin.py files` 可列出并清理未登记的文件。 |
| PostgreSQL 约束 | PK/AK/FK、类型、枚举、非空、JSON 对象、校验和格式、状态字段组合、QC 单目标等。 | CHECK 的 NULL 三值逻辑必须单独审视，见下文。 |
| PostgreSQL 触发器 | 已用流程版本不可变、分析状态转换、成功必需输出、终态输出新增/更新/删除保护、事件 append-only、运行文件样本校验、失败父运行校验。 | 触发器并未覆盖所有直接 SQL 写入路径，不能替代受控 service。 |

003 将状态字段组合约束命名为 `analysis_run_state_valid`，对 failed 显式要求 `failure_reason IS NOT NULL AND length(trim(failure_reason)) > 0`，消除了 CHECK 对 NULL/UNKNOWN 放行的缺口。`data_file_checksum_valid` 允许算法和值都为 NULL；一旦登记校验和，两者必须同时非空且满足格式。API 仍负责失败原因长度和完成事务，数据库约束提供直接 SQL 下的第二道保护；对应拒绝测试见 `test_failed_run_requires_nonblank_reason_at_database_level`。

### 9.2 跨对象规则与触发器清单

| 名称/对象 | 时机 | 实际动作 |
|---|---|---|
| `workflow_version_immutable` | BEFORE UPDATE OR DELETE | 只要存在使用该版本的 analysis_run，就拒绝更新或删除；未使用版本不受此触发器限制。 |
| `analysis_run_valid_transition` | BEFORE UPDATE OF status | 只允许 created→running、running→succeeded/failed；成功前检查必需输出；每次状态更新 `row_version=旧值+1`。审核更新不增加 row_version。 |
| `run_output_history_immutable` | BEFORE INSERT OR UPDATE OR DELETE ON run_output | 003 起，当前运行为 succeeded/failed 时拒绝新增、修改或删除输出关系；正常 API 仍只允许 running 运行完成。直接 SQL 追加输出的拒绝测试为 `test_terminal_run_output_cannot_be_added_by_direct_sql`。 |
| `status_event_append_only` | BEFORE UPDATE OR DELETE | 所有事件更新、删除均拒绝；仍允许新增事件。 |
| `run_input_sample_valid` | BEFORE INSERT ON run_input | 要求新文件通过 file_sample 关联到该运行的样本。 |
| `run_output_sample_valid` | BEFORE INSERT ON run_output | 同上；完成服务先建立 file_sample，再插入输出。 |
| `analysis_retry_parent_valid` | BEFORE INSERT OR UPDATE OF retry_of_run_id | 非空父 ID 必须引用 failed 运行；配合自引用 CHECK。 |

其他关键约束包括：QC 三目标恰好一个；`analysis_run` 项目样本复合外键；项目内运行标签唯一；运行参数与流程定义为 JSON object；工作流名称+版本及定义校验和唯一；远程文件必须为 `public_ena`，本地文件 `is_remote=false`；样本 QC 状态与其来源配套；导入计数非负。逐表 CHECK 和唯一约束在数据字典中列出。

### 9.3 显式索引清单

主键和 UNIQUE 会自动建立索引，下表只列迁移中额外显式创建的 17 个索引。

| 索引 | 列 | 服务的访问模式 |
|---|---|---|
| `idx_membership_user` | project_membership(user_id,project_id) | 反查用户项目与权限。 |
| `idx_project_sample_sample` | project_sample(sample_id,project_id) | 样本反查项目。 |
| `idx_sample_qc` | sample(qc_status,scientific_name) | QC/物种组合筛选；实际选择度需执行计划验证。 |
| `idx_library_sample` | library_prep(sample_id) | 样本到文库。 |
| `idx_sequencing_library` | sequencing_run(library_id) | 文库到测序运行。 |
| `idx_file_sample_sample` | file_sample(sample_id,file_id) | 样本到文件。 |
| `idx_analysis_project_recent` | analysis_run(project_id,created_at DESC,analysis_run_id DESC) | 项目运行列表按时间倒序分页，筛选状态与否都能只读第一页（007 替换原 `idx_analysis_project_status`，见规模实验）。 |
| `idx_analysis_sample_status` | analysis_run(sample_id,status,created_at DESC) | 样本最新/状态运行。 |
| `idx_analysis_workflow` | analysis_run(workflow_version_id,project_id) | 流程版本与项目汇总。 |
| `analysis_run_single_retry` | analysis_run(retry_of_run_id) 唯一，部分索引 | 每次失败只能重试一次；同时用于查找重试后代（007 替换原 `idx_analysis_retry`）。 |
| `idx_data_file_sequencing_run` | data_file(sequencing_run_id) 部分索引 | 由测序记录查它产生的 FASTQ。 |
| `idx_run_input_file` | run_input(file_id,analysis_run_id) | 文件反查输入运行。 |
| `idx_run_output_file` | run_output(file_id,analysis_run_id) | 文件反查输出运行。 |
| `idx_status_event_run` | status_event(analysis_run_id,event_at,status_event_id) | 运行时间线。 |
| `idx_qc_sample` | qc_measurement(sample_id,measured_at DESC) | 样本 QC 历史。 |
| `idx_qc_analysis` | qc_measurement(analysis_run_id,measured_at DESC) | 分析 QC 历史。 |
| `idx_import_batch_created` | import_batch(created_at DESC) | 最近导入批次。 |
| `idx_analysis_review` | analysis_run(project_id,review_status,status) | 002 新增的项目审核/运行状态筛选。 |

索引意图不等于性能结论。`verify_queries.py` 已对两组查询执行三次 `EXPLAIN (ANALYZE, BUFFERS)`，结果保存在 `docs/evidence/query_results.json`；P01/P02 根节点总耗时分别约 0.028–0.036 ms 和 0.013–0.018 ms。P02 实际选择 `idx_analysis_review`，不能声称使用项目/状态索引；小快照也不能据此证明大数据量下的索引收益。

### 9.4 两个派生视图

- `project_sample_summary`：查询时计算，不是物化视图。`project→project_sample→sample` 使用 INNER JOIN，所以无样本项目不出现在视图中，项目 API 左连接后补 0。文件和分析运行用 LEFT JOIN，计数用 `COUNT(DISTINCT ...)` 避免连接扇出。`file_count` 是项目样本关联文件数，不仅是运行输出；`analysis_run_count` 只计同项目且同样本的运行。
- `workflow_run_summary`：先 CROSS JOIN 全部流程版本与项目，再 LEFT JOIN 匹配运行，因此零运行组合保留。成功率按 `100*succeeded/run_count` 四舍五入到 1 位小数，单位为 %；零运行时由 `NULLIF` 得到 NULL。普通视图没有独立刷新任务或物化陈旧期。

## 10. QC 当前状态的反规范化维护与风险

权威历史是一行一项的 `qc_measurement`；为列表筛选和汇总，在 `sample` 冗余保存 `qc_status`、`qc_record_origin` 和 `updated_at`。现有维护路径只有受控写入：

1. `SampleQC.post` 在同一事务插入测量并更新样本当前字段；
2. `seed_demo` 也以同事务插入模拟浓度测量并更新样本，且每 9 个样本保留一个 `not_assessed`；
3. 项目列表视图和样本筛选直接读取冗余当前状态，避免每次扫描全部测量。

风险与语义必须明确：

- 没有触发器从 `qc_measurement` 自动重算样本状态。绕过 service 的直接 SQL 可插入测量而不更新样本，二者会分歧；应用账户又有较宽表权限，因此必须遵守受控写入边界。
- 当前状态表示“最近一次受控样本 QC 写入所设置的状态”，不是按任意 `metric_name` 聚合，也没有保证等于全表 `measured_at` 最大行的状态。
- 测量表允许 `warning`，但样本当前状态没有 warning；样本 QC API 只接收 passed/failed。不能把 warning 自动当作 failed 或 not_assessed。
- `not_assessed` 表示没有本地评估结论，且要求 `qc_record_origin=not_assessed`；passed/failed 要求教学模拟来源。NULL 不用于表达未评估。
- 同事务保证正常 API 路径不会只留下测量或只更新摘要，但不能修复已经由特权直接 SQL 造成的历史分歧；如要引入自动汇总，需要另行定义指标优先级、时间顺序和并发规则，本文不虚构该机制。
