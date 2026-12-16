# SeqTrack P08 数据字典

## 1. 口径与通用语义

本字典逐项对应 `001_initial.sql`、`002_add_review.sql`、`003_harden_history.sql` 和 `bootstrap.py`。001 的 17 张业务、权限及导入表均在下文；`schema_migrations` 是 bootstrap 创建的第 18 张技术表；最后列出 2 个普通视图。002 的 `review_status`、`reviewed_by`、`reviewed_at`、`review_note` 已并入 `analysis_run`，不是另一张审核表。003 补强失败原因、校验和成对约束以及终态输出的 INSERT/UPDATE/DELETE 保护，不新增业务表。

- “必需”首先指数据库 `NOT NULL` 或主键要求；API 更严格的输入要求另行说明。带默认值的非空列可由 INSERT 省略。
- `IDENTITY` 均为 `BIGINT GENERATED ALWAYS AS IDENTITY`，是数据库内部代理键，不能代替外部业务唯一键。
- `now()` 是数据库事务时间戳，类型 `TIMESTAMPTZ`；它不是 ENA 的采样时间或首次公开时间。
- **NULL** 按列分别表示未提供、尚未发生或不适用，绝不等同于数值 0、空字符串或 `not_assessed`。
- **0** 是有效数值：文件大小可为 0 字节，QC 测量可为 0，导入计数 0 表示该类别没有记录。它不是“未知”。
- **空字符串**：bootstrap 的 `nonempty` 只把 ENA 的 `None` 和 `""` 转为 SQL NULL，用于 alias、title、采集日期、国家、仪器字段；不会把字面值 `"missing"` 转为 NULL。具有非空 CHECK 的本地字段会拒绝空串或全空白串，但并非所有 TEXT 列都有该 CHECK。
- **未评估**：`sample.qc_status='not_assessed'` 是明确的非空状态；测量表的 `warning` 也不等于未评估。
- ENA 的 `collection_date` 在数据库中保留为 TEXT，未伪装成已校验日期；字面值 `"missing"` 会原样导入。`sequencing_run.first_public` 才是 DATE。
- 普通视图在查询时计算，不保存另一份数据，也没有物化刷新时间。

## 2. 表 1：`app_user` — 应用用户

一行是一个可登录账号。系统角色在本表；项目角色在 `project_membership`。

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `user_id` | BIGINT，必需，IDENTITY | 用户代理主键，由数据库生成。 |
| `username` | TEXT，必需，UNIQUE | 登录名；必须匹配 `^[a-z][a-z0-9_]{2,31}$`。本地账号来源。 |
| `display_name` | TEXT，必需 | 展示名称；`trim` 后长度须大于 0。 |
| `lab_title` | TEXT，可空 | 004 新增；实验室身份，如“PI，教授”“博士后”“合作单位研究员”。若填写，trim 后非空。 |
| `research_focus` | TEXT，可空 | 004 新增；研究方向或职责说明，供“成员”页展示。 |
| `password_hash` | TEXT，必需 | Werkzeug 生成的口令散列；不保存明文，本字典不记录任何实际散列或口令。 |
| `system_role` | TEXT，必需，默认 `member` | 005 新增，006 扩展；`admin`、`pi` 或 `member`。admin 可管理账号和任意项目的成员；admin 与 pi 可新建项目。 |
| `is_active` | BOOLEAN，必需，默认 TRUE | 是否允许认证；false 时即使 Token 有效也被拒绝。账号不删除，只停用。 |
| `updated_at` | TIMESTAMPTZ，必需，默认 now() | 005 新增；管理员最后一次修改资料、角色、状态或密码的时间。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地账号创建时间。 |

**键/约束：** 主键 `user_id`；候选键 `username`。被成员关系、运行、事件、QC 或审核引用时适用各外键的删除动作。

## 3. 表 2：`project` — 研究项目

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `project_id` | BIGINT，必需，IDENTITY | 项目内部主键。 |
| `accession` | TEXT，必需，UNIQUE | ENA 项目为 study accession，匹配 `^PRJ[A-Z]{2}[0-9]+$`；实验室自建项目（006）由服务器分配，匹配 `^LAB-[0-9]{4}-[0-9]{3}$`。业务去重键。 |
| `title` | TEXT，必需 | 研究标题，导入自 `study_title`；trim 后非空。 |
| `description` | TEXT，可空 | 项目说明。导入器写固定说明，区分公开元数据和本地模拟覆盖层；NULL 表示没有说明。 |
| `record_origin` | TEXT，必需，默认 `public_ena` | `public_ena`、`teaching_simulation` 或 `lab_project`（006，课题组长或管理员在系统中新建）；ENA 导入显式写 public_ena。 |
| `created_by` | BIGINT，可空，FK → `app_user`，ON DELETE RESTRICT | 006 新增；新建该实验室项目的账号。约束：`lab_project` 必须有值，其余来源必须为空。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地项目行创建时间，不是研究首次公开时间。 |

**键/约束：** 主键 `project_id`；候选键 `accession`；`project_accession_check` 按来源限定编号格式，`project_creator_matches_origin` 保证来源与新建者一致；部分索引 `idx_project_created_by`。项目被删除时，成员关系和项目样本关系级联删除；已有分析运行等 RESTRICT 引用会阻止删除。

## 4. 表 3：`project_membership` — 项目成员及角色

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `project_id` | BIGINT，必需，PK/FK | 所属项目；引用 project，ON DELETE CASCADE。 |
| `user_id` | BIGINT，必需，PK/FK | 用户；引用 app_user，ON DELETE CASCADE。 |
| `role` | TEXT，必需 | `viewer`、`maintainer` 或 `owner`（005 新增）；是该项目内的角色。 |
| `granted_by` | BIGINT，可空，FK | 005 新增；最后一次授予或修改此角色的人，引用 app_user，ON DELETE SET NULL。种子数据为 NULL。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 成员关系创建时间；角色后续更新不会改写它。 |
| `updated_at` | TIMESTAMPTZ，必需，默认 now() | 005 新增；角色最后修改时间。 |

**键/约束：** 复合主键 `(project_id,user_id)` 防止同一用户在同一项目出现多个角色行；无单独代理键。触发器 `project_membership_keep_owner` 拒绝让一个仍存在的项目失去最后一位负责人的 UPDATE 或 DELETE（项目本身被删除时的级联除外）。索引 `idx_membership_project_role(project_id, role)` 服务成员列表与“待我审核”。

## 5. 表 4：`sample` — 生物样本及当前 QC 摘要

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `sample_id` | BIGINT，必需，IDENTITY | 样本内部主键。 |
| `external_namespace` | TEXT，必需，默认 `ENA` | 外部身份命名空间，仅 `ENA` 或 `LOCAL`；与 accession 共同去重。 |
| `external_accession` | TEXT，必需 | 外部样本 accession，导入自 `sample_accession`；trim 后非空。 |
| `sample_alias` | TEXT，可空 | ENA `sample_alias`；空串转 NULL，NULL 表示未提供别名。 |
| `sample_title` | TEXT，可空 | ENA `sample_title`；空串转 NULL，不是样本业务唯一键。 |
| `scientific_name` | TEXT，必需 | ENA 物种学名快照；DB 要求非 NULL，导入器还要求源值非空。 |
| `tax_id` | INTEGER，必需 | NCBI taxonomy ID；由源字符串转整数，必须大于 0。无计量单位。 |
| `collection_date` | TEXT，可空 | ENA 原样采集日期文本；`""`→NULL，但 `"missing"` 保留。NULL/“missing”均不能解释为已知日期。 |
| `country` | TEXT，可空 | ENA 国家/地区文本；`""`→NULL，`"missing"` 保留；未强制 ISO 国家代码。 |
| `qc_status` | TEXT，必需，默认 `not_assessed` | 当前摘要：`not_assessed/passed/failed`；不是单条测量历史。 |
| `qc_record_origin` | TEXT，必需，默认 `not_assessed` | 当前 QC 来源：`not_assessed` 或 `teaching_simulation`。 |
| `record_origin` | TEXT，必需，无默认 | 样本主体来源：public_ena 或 teaching_simulation；当前固定导入为 public_ena。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地样本行创建时间。 |
| `updated_at` | TIMESTAMPTZ，必需，默认 now() | 当前实现中 QC 写入时显式更新；没有通用自动更新时间触发器。 |

**键/约束：** 主键 `sample_id`；候选键 `(external_namespace,external_accession)`。`qc_status=not_assessed` 必须搭配 `qc_record_origin=not_assessed`；其他 QC 状态必须搭配 teaching_simulation。该 CHECK 不包含 warning。007 的触发器 `sample_qc_verdict_matches_measurement` 要求把当前判定改为 passed 或 failed 时，它必须与该样本最新一条测量的结论一致。

## 6. 表 5：`project_sample` — 项目使用样本的关系

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `project_id` | BIGINT，必需，PK/FK | 项目；引用 project，ON DELETE CASCADE。 |
| `sample_id` | BIGINT，必需，PK/FK | 样本；引用 sample，ON DELETE RESTRICT。 |
| `added_at` | TIMESTAMPTZ，必需，默认 now() | 本地关联创建时间，不是生物采样时间。 |

**键/约束：** 复合主键 `(project_id,sample_id)`；被 `analysis_run` 的同列复合外键引用，删除动作 RESTRICT。模型允许共享样本，但是否实际共享须查数据，不能由模型推断。

## 7. 表 6：`library_prep` — 文库制备/实验

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `library_id` | BIGINT，必需，IDENTITY | 文库内部主键。 |
| `sample_id` | BIGINT，必需，FK | 所属样本；ON DELETE RESTRICT。 |
| `experiment_accession` | TEXT，必需，UNIQUE | ENA experiment accession，业务去重键；导入器要求非空。 |
| `library_strategy` | TEXT，必需 | ENA 策略原值，如 RNA-Seq、WGS、OTHER；DB 无枚举或 trim CHECK，导入器要求非空。 |
| `library_layout` | TEXT，必需 | 仅 `SINGLE` 或 `PAIRED`；其他值在导入校验和 DB 均被拒绝。 |
| `record_origin` | TEXT，必需，无默认 | public_ena 或 teaching_simulation；当前导入为 public_ena。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地文库行创建时间。 |

**键/约束：** 主键 `library_id`；候选键 `experiment_accession`。ENA 请求中的 `experiment_title` 没有对应列，未被持久化到本表。

## 8. 表 7：`sequencing_run` — 测序运行

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `sequencing_run_id` | BIGINT，必需，IDENTITY | 测序运行内部主键，不同于 analysis_run_id。 |
| `library_id` | BIGINT，必需，FK | 所属文库；ON DELETE RESTRICT。 |
| `run_accession` | TEXT，必需，UNIQUE | ENA run accession，业务去重键；导入器要求非空。 |
| `instrument_platform` | TEXT，可空 | ENA 平台原值；空串转 NULL，NULL 表示未提供。 |
| `instrument_model` | TEXT，可空 | ENA 仪器型号原值；空串转 NULL。 |
| `first_public` | DATE，可空 | ENA 首次公开日期；空值转 NULL，非空时按 ISO 日期解析。 |
| `status` | TEXT，必需，默认 `completed` | `planned/running/completed/failed`；ENA 导入器固定写 completed，未从 ENA 请求独立状态字段。 |
| `record_origin` | TEXT，必需，无默认 | public_ena 或 teaching_simulation；当前导入为 public_ena。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地登记时间，不是测序完成时间。 |

**键/约束：** 主键 `sequencing_run_id`；候选键 `run_accession`。007 起 `data_file.sequencing_run_id` 引用本表，由测序记录可直接查到它产生的 FASTQ。

## 9. 表 8：`data_file` — 文件元数据

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `file_id` | BIGINT，必需，IDENTITY | 文件内部主键。 |
| `file_name` | TEXT，必需 | 文件名；trim 后非空。远程文件取路径最后一段，本地输出使用安全 basename；不要求全局唯一。 |
| `storage_uri` | TEXT，必需，UNIQUE | 存储位置且 trim 后非空。ENA 路径前加 `https://`；本地结果为相对 `results/...` 或 `staging/...`。也是完成接口的冲突键。 |
| `file_format` | TEXT，必需 | 004 起为 FASTQ、FASTA、SAM、BAM、CRAM、VCF、BED、GTF、TSV、CSV、HTML、TXT、JSON 或 OTHER。上传文件按扩展名选定格式后再按内容校验；其他本地文件按扩展名识别，未知为 OTHER。 |
| `size_bytes` | BIGINT，可空 | 文件大小，单位字节；NULL 表示未提供，0 表示已知的空文件。必须 NULL 或 >=0。 |
| `checksum_algorithm` | TEXT，可空 | NULL、MD5 或 SHA256。ENA FASTQ 使用 MD5；本地教学结果和完成输出使用 SHA256。 |
| `checksum_value` | TEXT，可空 | 校验和文本；MD5 为 32 位十六进制，SHA256 为 64 位十六进制。导入器把 ENA MD5 转小写。NULL 表示未登记校验和。 |
| `is_remote` | BOOLEAN，必需，无默认 | true 表示只登记远程位置；false 表示本地受控文件。远程 true 必须搭配 public_ena。 |
| `record_origin` | TEXT，必需，无默认 | public_ena、teaching_simulation、local_upload（004，成员上传）或 local_pipeline（004，内置流程输出）。 |
| `sequencing_run_id` | BIGINT，可空，FK → `sequencing_run`，ON DELETE RESTRICT | 007 新增；产生该文件的测序记录。ENA 远程 FASTQ 必须非空（迁移时按 URI 中的 run accession 回填），本地文件为 NULL。触发器要求文件关联的样本就是该测序所属的样本。 |
| `uploaded_by` | BIGINT，可空，FK | 004 新增；上传者，引用 app_user，ON DELETE RESTRICT。local_upload 必须非空，其他来源必须为 NULL。 |
| `format_check` | JSONB，可空 | 004 新增；上传时校验器返回的摘要（format、compressed、records、读长范围、列头等）。local_upload 必须是 JSON 对象且校验和为 SHA256。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地文件元数据登记时间，不是文件生成时间。 |

**键/约束：** 主键 `file_id`；候选键 `storage_uri`。CHECK 限定格式、大小、算法和值格式，并要求远程记录为 public_ena。003 的 `data_file_checksum_valid` 明确允许算法和值都为 NULL；若登记校验和，则两者必须非空并符合对应格式，不再依赖普通布尔表达式对 NULL/UNKNOWN 的放行行为。007 增加 `data_file_ena_has_sequencing_run`（ENA 远程文件必须有测序记录）、部分索引 `idx_data_file_sequencing_run`，以及在 data_file 和 file_sample 上的触发器 `*_run_sample_valid`。

## 10. 表 9：`file_sample` — 文件与样本关系

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `file_id` | BIGINT，必需，PK/FK | 文件；引用 data_file，ON DELETE RESTRICT。 |
| `sample_id` | BIGINT，必需，PK/FK | 样本；引用 sample，ON DELETE RESTRICT。 |

**键/约束：** 复合主键 `(file_id,sample_id)` 防止相同关系重复；没有角色、时间或来源列。公开/模拟属性须从关联文件和样本读取，不能在本行另设一套口径。

## 11. 表 10：`workflow_version` — 流程定义版本

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `workflow_version_id` | BIGINT，必需，IDENTITY | 流程版本内部主键。 |
| `workflow_name` | TEXT，必需 | 流程名，如 variant-call、rna-quant；trim 后非空。 |
| `version` | TEXT，必需 | 三段数字格式 `数字.数字.数字`；不是任意自由文本。 |
| `container_image` | TEXT，必需 | 容器镜像标识；trim 后非空。教学种子使用 local/... 标识，不证明存在远程镜像仓库。 |
| `container_digest` | TEXT，可空 | 若提供，须为 `sha256:` 加 64 位小写十六进制；NULL 表示未登记不可变镜像摘要。 |
| `definition_json` | JSONB，必需 | 流程定义对象，含 steps、parameter_schema、required 等；`jsonb_typeof` 必须为 object。 |
| `definition_checksum` | TEXT，必需，UNIQUE | 定义规范 JSON 的 SHA256，64 位小写十六进制；DB 校验格式，bootstrap 负责实际计算。 |
| `record_origin` | TEXT，必需，默认 `teaching_simulation` | teaching_simulation（只记录状态）或 builtin_pipeline（004，服务器真实执行；definition_json 另含 engine、input_formats、defaults、outputs）。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地流程版本登记时间。 |

**键/约束：** 主键 `workflow_version_id`；候选键 `(workflow_name,version)` 和 `definition_checksum`。任一 analysis_run 使用后，触发器拒绝该行的 UPDATE/DELETE；外键也 RESTRICT。

## 12. 表 11：`analysis_run` — 一次分析尝试（含 002 审核字段）

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `analysis_run_id` | BIGINT，必需，IDENTITY | 分析尝试内部主键。 |
| `project_id` | BIGINT，必需 | 项目范围；与 sample_id 组成外键及候选键的一部分，无单独 project 外键。 |
| `sample_id` | BIGINT，必需 | 分析样本；与 project_id 共同引用 project_sample，ON DELETE RESTRICT。 |
| `run_label` | TEXT，必需 | 项目内可读标签，trim 后非空；API 限制 1–150 字符。 |
| `workflow_version_id` | BIGINT，必需，FK | 使用的确定流程版本；ON DELETE RESTRICT。 |
| `record_origin` | TEXT，必需，默认 `teaching_simulation` | teaching_simulation 或 local_pipeline（004）。触发器 `analysis_run_origin_valid` 要求：local_pipeline ⇔ 流程版本为 builtin_pipeline。 |
| `parameters` | JSONB，必需，默认 `{}` | 本次参数对象；DB 要求 object，service 按流程 schema 检查必需项、未知项、类型、范围和枚举。空对象不等于通过所有流程校验。 |
| `status` | TEXT，必需，默认 `created` | created、running、succeeded 或 failed；转换见状态文档。 |
| `created_by` | BIGINT，必需，FK | 登记该尝试的用户；ON DELETE RESTRICT。重试时为执行重试者，不复制父创建者。 |
| `retry_of_run_id` | BIGINT，可空，自引用 FK | NULL 表示首次尝试；非空指向直接失败父运行，ON DELETE RESTRICT，不能等于本行 ID。 |
| `failure_reason` | TEXT，可空 | failed 的业务失败原因；API 对失败操作强制 1–1000 字符。非失败状态由状态 CHECK 要求为 NULL；003 的状态 CHECK 还要求 failed 时原因 IS NOT NULL 且 trim 后非空。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 尝试登记时间。 |
| `started_at` | TIMESTAMPTZ，可空 | created 时必须 NULL；running/succeeded/failed 时必须非空。 |
| `finished_at` | TIMESTAMPTZ，可空 | created/running 时必须 NULL；succeeded/failed 时必须非空。 |
| `row_version` | INTEGER，必需，默认 1 | 状态更新版本号，必须 >0；状态触发器每次加 1，审核字段更新不会增加它。 |
| `review_status` | TEXT，必需，默认 `pending` | 002 新增；pending、approved 或 rejected。默认存在于所有运行，不代表非成功运行已可审核。 |
| `reviewed_by` | BIGINT，可空，FK | 002 新增；审核人，引用 app_user，ON DELETE RESTRICT。pending 时必须 NULL，approved/rejected 时必须非空。 |
| `reviewed_at` | TIMESTAMPTZ，可空 | 002 新增；审核时间；与 reviewed_by 同样受 pending/非 pending 配套约束。 |
| `review_note` | TEXT，可空 | 002 新增；审核说明，NULL 表示未填写；即使已审核也允许 NULL。API 若提供则要求 trim 后 1–1000 字符。DB 不禁止 pending 行保留 note。 |

**键/约束：** 主键 `analysis_run_id`；候选键 `(project_id,run_label)`。外键包括项目样本复合关系、流程版本、创建者、父运行、审核者。状态 CHECK 组合约束状态、时间和失败原因；转换触发器只接受 created→running、running→succeeded/failed，007 起变为成功时还要求流程定义中每个必需输出用途都已登记。002 审核 CHECK 使用 `IS NULL/IS NOT NULL` 配套审核人和时间。007 的唯一部分索引 `analysis_run_single_retry` 使每次失败最多有一个直接重试。

## 13. 表 12：`run_input` — 分析输入

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `analysis_run_id` | BIGINT，必需，PK/FK | 所属分析运行；ON DELETE RESTRICT。 |
| `file_id` | BIGINT，必需，PK/FK | 输入文件；ON DELETE RESTRICT。 |
| `input_role` | TEXT，必需 | 输入角色，trim 后非空；创建 API 固定写 `reads`，重试复制父角色。 |

**键/约束：** 复合主键 `(analysis_run_id,file_id)`，所以同一文件在同一运行不能按两个角色重复出现。INSERT 触发器要求文件通过 file_sample 关联该运行样本。表本身没有终态不可变触发器。

## 14. 表 13：`run_output` — 分析输出

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `analysis_run_id` | BIGINT，必需，PK/FK | 所属分析运行；ON DELETE RESTRICT。 |
| `file_id` | BIGINT，必需，PK/FK | 输出文件；ON DELETE RESTRICT。 |
| `output_role` | TEXT，必需 | 输出角色，如 variants、gene_counts；trim 后非空，API 限 1–100 字符。 |
| `is_required` | BOOLEAN，必需，默认 TRUE | 是否为必需输出；成功运行至少一行此值为 true。false 是明确的可选输出，不是 NULL。 |

**键/约束：** 复合主键 `(analysis_run_id,file_id)`。INSERT 触发器校验样本关系；007 的 `run_output_role_declared` 要求 `output_role` 是流程定义 `outputs` 中声明的用途，`is_required` 与定义一致；成功状态触发器检查必需输出；003 的历史触发器拒绝终态下直接 INSERT、UPDATE 或 DELETE。

## 15. 表 14：`status_event` — 分析状态事件

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `status_event_id` | BIGINT，必需，IDENTITY | 事件主键，也用于同时间事件的稳定次序。 |
| `analysis_run_id` | BIGINT，必需，FK | 所属运行；ON DELETE RESTRICT。 |
| `from_status` | TEXT，可空 | 四种分析状态之一；仅初始 created 事件允许 NULL。 |
| `to_status` | TEXT，必需 | 四种分析状态之一；目标状态。 |
| `actor_id` | BIGINT，必需，FK | 事件操作者；ON DELETE RESTRICT。 |
| `event_at` | TIMESTAMPTZ，必需，默认 now() | 事件登记时间。 |
| `note` | TEXT，可空 | 事件说明或失败原因；NULL 表示没有附注。 |

**键/约束：** 主键 `status_event_id`。CHECK 要求 `(from_status IS NULL AND to_status='created')` 或 `from_status` 非空且不同于 `to_status`；它不是完整状态机。UPDATE/DELETE 一律被触发器拒绝，INSERT 仍可追加，合法转换由 service 与 analysis_run 触发器负责。

## 16. 表 15：`qc_measurement` — 一项 QC 测量

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `qc_measurement_id` | BIGINT，必需，IDENTITY | 测量主键。 |
| `sample_id` | BIGINT，可空，FK | 样本目标；ON DELETE RESTRICT。三个目标中恰好一个非空。 |
| `sequencing_run_id` | BIGINT，可空，FK | 测序运行目标；ON DELETE RESTRICT。 |
| `analysis_run_id` | BIGINT，可空，FK | 分析运行目标；ON DELETE RESTRICT。 |
| `metric_name` | TEXT，必需 | 指标名，如 concentration；trim 后非空。 |
| `metric_value` | NUMERIC，必需 | 测量数值；无通用范围 CHECK，0 是有效值，NULL 不允许。数值必须结合 unit 解释。 |
| `unit` | TEXT，必需 | 单位文本，trim 后非空；种子浓度单位为 `ng/uL`，其他指标使用自身单位。 |
| `qc_status` | TEXT，必需 | 本条测量结论：passed、failed 或 warning。样本 QC API 只接收 passed/failed。 |
| `measured_by` | BIGINT，必需，FK | 本地测量登记人；ON DELETE RESTRICT。 |
| `measured_at` | TIMESTAMPTZ，必需，默认 now() | 测量登记时间；不自动驱动 sample 当前状态排序。 |
| `record_origin` | TEXT，必需，默认 `teaching_simulation` | 允许 public_ena、teaching_simulation 或 local_pipeline（004，内置流程计算并挂在运行上的指标）；样本 QC 由 API 写 teaching_simulation。 |

**键/约束：** 主键 `qc_measurement_id`；`num_nonnulls(sample_id,sequencing_run_id,analysis_run_id)=1`。没有 UPDATE/DELETE append-only 触发器；当前 API 只提供样本测量新增和查询。

## 17. 表 16：`import_batch` — 一次导入尝试

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `import_batch_id` | BIGINT，必需，IDENTITY | 导入批次主键。 |
| `source_name` | TEXT，必需 | 来源名称；当前为 European Nucleotide Archive (ENA) Portal API。 |
| `request_urls` | JSONB，必需 | 以 study accession 为键的完整请求 URL 对象；DB 要求 object。 |
| `accessed_at` | TIMESTAMPTZ，必需 | 来源访问时间；固定快照为 `2026-11-28T07:26:00.636036+00:00`。重用快照保留原时间。 |
| `release_version` | TEXT，可空 | 官方发布版本；当前 NULL，因为本次未获得可用官方版本，不伪造。 |
| `raw_sha256` | TEXT，必需 | 原始 JSON 文件 SHA256，64 位小写十六进制。 |
| `subset_sha256` | TEXT，必需 | 选定子集 JSON 文件 SHA256，64 位小写十六进制。 |
| `input_count` | INTEGER，必需 | 本次子集输入 run 记录数，>=0；当前固定快照 48。 |
| `inserted_count` | INTEGER，必需，默认 0 | 新插入的 sequencing_run 数，不是全部新实体总数，>=0。 |
| `duplicate_count` | INTEGER，必需，默认 0 | 已存在 run_accession 导致的重复 run 数，>=0；不是重复文件数。 |
| `updated_count` | INTEGER，必需，默认 0 | 当前导入器固定为 0；冲突记录不更新来源字段。0 不证明内容一致。 |
| `rejected_count` | INTEGER，必需，默认 0 | 正常导入的记录级拒绝数；批次异常回滚后新建的 failed 批次用 1 表示一个 BATCH 级拒绝。 |
| `status` | TEXT，必需，无默认 | running、succeeded 或 failed；由导入器控制，无独立状态触发器。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 本地批次行创建时间，与 ENA accessed_at 分开。 |

**键/约束：** 主键 `import_batch_id`；`raw_sha256` 或快照组合没有 UNIQUE，所以重复导入会生成新的审计批次，同时业务实体保持幂等。统计列均非负。

## 18. 表 17：`import_rejection` — 导入拒绝证据

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `import_rejection_id` | BIGINT，必需，IDENTITY | 拒绝记录主键。 |
| `import_batch_id` | BIGINT，必需，FK | 所属批次；ON DELETE CASCADE。 |
| `record_identifier` | TEXT，可空 | 通常为源 `run_accession`；批次级异常为 `BATCH`；源记录缺少该值时可 NULL。 |
| `reason` | TEXT，必需 | 校验或异常原因；DB 没有额外 trim 非空 CHECK。 |
| `raw_record` | JSONB，必需 | 记录级拒绝保存完整原始 JSON；批次级失败保存含 `error_type` 的对象。DB 只要求非 NULL，不要求 object 类型。 |
| `created_at` | TIMESTAMPTZ，必需，默认 now() | 拒绝证据登记时间。 |

**键/约束：** 主键 `import_rejection_id`；没有唯一约束，同一源记录在不同批次可各有一条拒绝证据。本表没有 append-only 触发器。

## 19. 表 18：`schema_migrations` — 已应用迁移（技术表）

由 `bootstrap.migrate` 在任何版本 SQL 之前创建，不计入 17 张业务、权限及导入表。

| 列 | 类型、必需性、默认 | 含义、来源、缺失语义/单位 |
|---|---|---|
| `version` | TEXT，必需，PRIMARY KEY | 已应用迁移文件名，如 `001_initial.sql`、`002_add_review.sql`、`003_harden_history.sql`；不是单纯语义版本号。 |
| `applied_at` | TIMESTAMPTZ，必需，默认 now() | 迁移登记时间。 |

**键/约束：** 主键 `version`。migrate 先读取已应用版本，再按文件名排序执行未应用 SQL；每个迁移和本行插入在同一事务。没有外键或追加保护触发器。

## 20. 视图 1：`project_sample_summary` — 项目样本当前摘要

视图粒度为一个有至少一条 project_sample 关系的项目一行。INNER JOIN project_sample/sample 使无样本项目不出现在视图；项目 API 左连接后把缺失摘要补 0。

| 列 | 类型 | 含义、缺失语义/单位 |
|---|---|---|
| `project_id` | BIGINT | 项目 ID，来自 project。 |
| `accession` | TEXT | 项目 accession。 |
| `title` | TEXT | 项目标题。 |
| `sample_count` | BIGINT | `COUNT(DISTINCT project_sample.sample_id)`；项目内不同样本数。 |
| `qc_passed_count` | BIGINT | 当前 `sample.qc_status='passed'` 的不同样本数；不是 passed 测量条数。 |
| `qc_failed_count` | BIGINT | 当前 failed 的不同样本数；not_assessed 不在上述两列中。 |
| `file_count` | BIGINT | 项目样本关联的不同 data_file 数；包含输入、远程 FASTQ、输出等所有 file_sample 文件。 |
| `analysis_run_count` | BIGINT | 同 project_id 且同 sample_id 的不同 analysis_run 数；避免文件连接扇出。 |

计数由 `COUNT` 产生，视图行内不会为 NULL；无文件/运行时可为 0。普通视图无独立 NOT NULL 约束声明。

## 21. 视图 2：`workflow_run_summary` — 项目×流程版本运行摘要

粒度为每个 project 与每个 workflow_version 的笛卡尔组合一行，再统计匹配运行；所以零运行组合仍保留。

| 列 | 类型 | 含义、缺失语义/单位 |
|---|---|---|
| `project_id` | BIGINT | 项目 ID。 |
| `project_accession` | TEXT | 项目 accession 的视图别名。 |
| `workflow_version_id` | BIGINT | 流程版本 ID。 |
| `workflow_name` | TEXT | 流程名称。 |
| `version` | TEXT | 流程版本文本。 |
| `run_count` | BIGINT | 该项目使用该版本的 analysis_run 数；无运行为 0。 |
| `succeeded_count` | BIGINT | 其中 succeeded 数；无成功为 0。 |
| `failed_count` | BIGINT | 其中 failed 数；created/running 不计入这两列。 |
| `success_rate_percent` | NUMERIC，可空 | `100*succeeded_count/run_count`，四舍五入到 1 位小数，单位 %；`run_count=0` 时由 NULLIF 得到 NULL，不能展示成已测得 0%。 |

两个视图都没有独立存储、物化刷新、额外来源标记或行级安全策略；应用仍须先执行相应权限检查。
