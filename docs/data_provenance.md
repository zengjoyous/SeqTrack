# 数据来源与真实／模拟清单

本文区分公开 ENA 元数据、本地教学模拟记录和本地运行审计。计数对应当前固定演示库；空库重建与恢复结果分别见 `docs/evidence/rebuild_results.json`、`docs/evidence/recovery_results.json`。本文不包含账号口令、Token 或数据库连接秘密。

## 1. 公开来源与固定快照

来源为 European Nucleotide Archive（ENA）Portal API。`data/raw/manifest.json` 保存三个研究的实际请求 URL、访问时间、选择规则和校验和。

- 访问时间：`2026-11-28T07:26:00.636036+00:00`。
- 原始响应：`data/raw/ena_read_run.json`，共 331 条 run 记录。
- 选择规则：每个研究内按 `sample_accession` 排序，保留至多 12 个样本及这些样本的全部 run。
- 固定子集：`data/processed/ena_metadata_subset.json`，共 36 个样本、48 条 run 记录。
- 本次没有取得官方发布版本，`release_version=NULL`；快照身份由访问时间与原始文件 SHA-256 共同标识，不虚构版本号。
- 许可：ENA 属于 INSDC，公开记录不附加使用或再分发限制；EMBL-EBI 使用条款（https://www.ebi.ac.uk/about/terms-of-use）也不对其提供的数据增加额外限制。因此这份小型元数据快照随源码一起提交；FASTQ 内容不下载，只保留地址、大小和 MD5。

| 研究 accession | 固定子集样本数 | 固定子集 run 数 | 布局事实 |
|---|---:|---:|---|
| PRJDB3559 | 12 | 12 | 12 条 SINGLE |
| PRJNA392312 | 12 | 12 | 12 条 SINGLE |
| PRJDB2980 | 12 | 24 | 12 条 SINGLE、12 条 PAIRED |
| **合计** | **36** | **48** | **48 条测序记录** |

固定文件校验和：

| 文件 | SHA-256 |
|---|---|
| 原始 ENA 响应 | `2d664f576c0ce4eb688c467c9eae31a9733be2b1b37569b37f50a70cae13c72d` |
| 选取后的固定子集 | `ce1126bed5c8cf5c9271d8bd8ff9233785374200f2675cd60ab425e338889321` |

导入器再次核对 raw/subset 校验和，并按项目→样本→项目样本关系→文库→测序运行→远程 FASTQ 元数据→文件样本关系写入。独立空库首次导入的实测结果为 48 新增、0 判重、0 更新、0 拒绝；重复快照导入为 48 判重、0 新增、0 拒绝。

## 2. 真实公开记录清单

下列记录的科学研究元数据来自固定 ENA 快照，主要业务记录标为 `public_ena`：

| 对象 | 当前数量 | 本地保存的内容 | 明确没有做的事 |
|---|---:|---|---|
| `project` | 3 | 研究 accession、标题、说明和来源 | 不声称本地创建了这些真实研究 |
| `sample` | 36 | 样本 accession、别名、物种、分类和采集元数据 | 不把后续本地 QC 当作 ENA 原始结论 |
| `project_sample` | 36 | 由固定快照映射出的项目—样本关系 | 关系表本身不另造一个科学来源字段 |
| `library_prep` | 48 | experiment accession、文库策略和布局 | 不在本地执行文库制备 |
| `sequencing_run` | 48 | run accession、仪器、公开日期和状态 | 不执行测序，不把 run 当成分析运行 |
| 远程 FASTQ `data_file` | 60 | 远程 URI、文件名、MD5、声明字节数、remote 标志和来源 | **没有下载 FASTQ 内容**；下载请求返回 409 |
| 远程 FASTQ `file_sample` | 60 | 文件与对应 ENA 样本的关系 | 不仅凭 URI 文本虚构文件到测序 run 的外键 |

60 条远程 FASTQ 加上 13 条本地结果文件，共 73 条 `data_file` 和 73 条 `file_sample`。60 而不是 48，是因为 PAIRED run 可对应两个 FASTQ 引用。

ENA 字段缺失时保留 NULL；例如没有官方版本时不填造一个版本。重复导入按自然业务键去重，已有实体不被来源值静默覆盖；`updated_count=0` 不表示所有字段都与远端当前值一致。

## 3. 本地教学模拟清单

以下记录用于演示系统行为，不属于 ENA 公开科学事实：

| 对象 | 当前数量 | 来源判定 | 演示用途 |
|---|---:|---|---|
| `workflow_version` | 3 | `teaching_simulation` | `variant-call 1.0.0`、`variant-call 1.1.0`、`rna-quant 1.0.0`；保存步骤和参数 schema |
| `analysis_run` | 23 | `teaching_simulation` | 12 条基础演示 + 11 条案例库（`docs/demo_cases.md`）；演示四种状态、参数、失败原因、审核和重试链 |
| `run_input` | 30 | 由模拟运行与输入文件共同判定 | 把模拟分析尝试关联到真实 ENA 远程 FASTQ 元数据；关系本身是演示配置 |
| `run_output` | 13 | 由模拟运行与本地结果文件共同判定 | 成功演示运行的输出关系，含必需与可选输出 |
| `status_event` | 60 | 由所属模拟运行判定 | 追加式状态历史和失败说明 |
| `qc_measurement` | 96 | `teaching_simulation` | 每个已评估样本 3 项：`concentration`（ng/uL）、`q30_rate`（%）、`duplication_rate`（%），含 warning 判定 |
| 样本当前 QC | 32 个已评估，另 4 个 `not_assessed` | `qc_record_origin` 与样本本体来源分开 | 演示当前状态筛选；不覆盖 `sample.record_origin=public_ena` |
| 本地结果 `data_file` | 13 | `teaching_simulation` | 已有小文件的 URI、大小和 SHA-256 登记 |

基础演示的三个小型模拟结果文件如下；案例库另有 10 个（`data/results/*/case_*`），暂存区 `data/staging/` 另有 5 个可供现场登记的文件：

| 项目 | 文件 | 类型与用途 |
|---|---|---|
| PRJDB3559 | `data/results/PRJDB3559/demo_variant_call.vcf` | 模拟 VCF 输出 |
| PRJNA392312 | `data/results/PRJNA392312/demo_gene_counts.tsv` | 模拟基因计数 TSV 输出 |
| PRJDB2980 | `data/results/PRJDB2980/demo_variant_call.vcf` | 模拟 VCF 输出 |

这些文件不是 ENA 下载结果，也不证明 align、call、annotate、count 或 normalize 已在真实数据上执行。容器镜像名、流程步骤和参数都是演示元数据；系统不执行 HPC 调度或真实组学流程。

## 3a. 上传样例与内置流程（真实格式、合成内容）

| 对象 | 数量 | 性质 |
|---|---:|---|
| `data_file`（`local_upload`） | 12 | `data/upload_examples/` 中的 FASTQ.gz ×4、FASTA、SAM、BAM、VCF、BED、GTF、计数矩阵 TSV/CSV；由 `scripts/make_upload_examples.py` 以固定随机种子生成，格式经 `pysam` 和本系统校验器双重读取 |
| `workflow_version`（`builtin_pipeline`） | 3 | `fastq-qc`、`vcf-stats`、`count-summary` 1.0.0，由 `backend/app/pipelines.py` 真实执行 |
| `analysis_run`（`local_pipeline`） | 6 | 5 条已执行、1 条待现场执行 |
| `data_file`（`local_pipeline`） | 11 | 上述 5 次执行的输出（JSON 摘要、TSV 表） |
| `qc_measurement`（`local_pipeline`） | 17 | 流程从输入计算出的指标，挂在运行上 |

计算是真实发生的，但输入是合成的：读段名沿用 ENA 运行号，序列、质量值和变异是随机生成的，所以 Q30、Ti/Tv、文库大小等数值**没有生物学意义**，不得写成对 ENA 样本的分析结论。

## 4. 本地演示与审计数据

| 对象 | 当前数量 | 性质 |
|---|---:|---|
| `app_user` | 7 | 虚构实验室成员（PI、博士后、博士生、工程师、技术员、硕士生、合作者），含职称和研究方向；密码只从运行环境取得并以哈希保存 |
| `project_membership` | 15 | 本地项目级权限演示（负责人 / 维护者 / 查看者），不是 ENA 角色信息 |
| `import_batch` | 1 | 新建演示库首次导入为 1；Compose 初始化重跑等场景可能增加审计批次 |
| `import_rejection` | 0 | 当前固定快照没有拒绝记录；拒绝机制仍由导入代码和异常路径实现 |
| `schema_migrations` | 5 | 001–005 的本地技术迁移记录，不是科学数据 |

关联表没有独立 `record_origin` 时，必须沿父记录判断含义，不能声称“每张表都有同名字段”。判别规则为：

- 研究、样本、文库、测序和远程 FASTQ 元数据：`public_ena`。
- 本地流程、分析运行、QC 和小型结果：`teaching_simulation`。
- 实验室上传的文件：`local_upload`（同时记录 `uploaded_by` 与 `format_check`）。
- 内置流程版本：`builtin_pipeline`；它产生的运行、输出文件和 QC 指标：`local_pipeline`。
- 样本当前 QC：另看 `qc_record_origin`；`not_assessed` 不表示 ENA 缺失值。
- 输入/输出和文件样本关系：结合所属运行及两端文件的来源解释。
- 用户、成员关系、导入批次、迁移版本：本地演示或技术审计，不计入真实样本数量。

## 5. 可复核证据与边界

- 原始请求、访问时间、数量和 SHA-256：`data/raw/manifest.json`。
- 真实/模拟字段断言：`test_real_and_simulated_records_are_explicit`，包含在 40 项后端测试中。
- Q05 文件格式与来源分组、Q06 输出反查：`docs/evidence/query_results.json`。
- 空库重建：48 新增、0 拒绝，18 张表及受限角色读取通过，见 `docs/evidence/rebuild_results.json`。
- 异库恢复：18 张表计数一致；2026-12-14 恢复比较含 1 个导入批次，见 `docs/evidence/recovery_results.json`。
- Compose 初始化重跑只核对项目、样本、分析运行、状态事件和输出关系等关键计数，不声称全字段快照完全不变，见 `docs/evidence/compose_runtime_results.json`。

模拟记录不是“假 ENA 数据”，也不进入真实样本数量统计。真实元数据与模拟运行可以在来源链中相连，但这种相连只证明数据库关系可追溯，不证明真实科研分析已经执行。
