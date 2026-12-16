# SeqTrack 验证记录

记录日期：2026-12-14（复查后重新执行）。执行环境：Linux x86_64、PostgreSQL 16.15、Python 3.13、Node 22。Compose 镜像使用 PostgreSQL 17.11；容器运行证据仍为 2026-11-28 的记录（见第 6 节）。上一版全部证据保存在 `docs/evidence/archive_2026-11-28/`。测试只重建专用 `seqtrack_p08_test`；业务演示库为 `seqtrack_p08`。本记录不包含口令、Token 或连接字符串。

## 1. 已执行的检查

| 检查 | 实际结果 | 可复核证据 |
|---|---|---|
| 后端 pytest | 141 passed | `docs/evidence/backend_test_results.txt`；测试源码见 `backend/tests/` |
| 前端 Vitest | 16 passed（2 个测试文件） | `docs/evidence/frontend_test_results.txt` |
| React 生产构建 | 成功 |
| 浏览器端到端 | 16 步全部通过：维护者登记、启动、完成；非法 FASTQ 被拒且不留记录；合法 FASTQ 上传；内置 fastq-qc 执行；维护者看不到审核；管理员建号并授予查看者；负责人在英文界面审核并把新账号升为维护者；课题组长新建项目并勾选样本，自动成为负责人；新账号可登记、看不到“新建项目”；查看者无写入口；跨项目 403；390px 八个页面（含新建项目）无横向溢出；无页面脚本错误 | `docs/evidence/browser_flow_results.json`、`scripts/verify_browser_flow.py`、`docs/assets/ui/` | `docs/evidence/frontend_build.txt` |
| 原生 SQL | 12 条业务查询及 2 个执行计划均执行 | `database/queries/business_queries.sql`、`docs/evidence/query_results.json` |
| 一致性审计 | Q08、Q09 均为 0 行；Q12 的 12 个样本均为 2 次测序、3 条 ENA FASTQ 引用 | `scripts/verify_queries.py` 会断言这些条件 |
| 从空数据库重建 | 新建隔离库、执行七项迁移、导入及种子（含 12 个上传样例和 5 次内置流程执行）成功；18 张表计数符合预期，受限应用角色可读取 | `docs/evidence/rebuild_results.json`、`scripts/verify_rebuild.py` |
| 备份与异库恢复 | 归档目录有效；异库事务式恢复成功；18 张表计数和代表性来源链与源库相同 | `docs/evidence/recovery_results.json`、`scripts/verify_recovery.py` |
| OpenAPI 结构与路由对照 | 45 个操作、334 个本地引用有效，44 个操作附真实请求和响应示例（文件下载返回二进制流），每个操作用 `x-permission` 标明所需角色，HTTP 方法/URI 与 Flask 一致 |
| 一键验收（`scripts/acceptance_test.py`） | 在 Nginx 部署上 115 项全部通过：7 个账号的登录与角色、21 个账号×项目访问组合、33 个 `testdata/` 文件的上传结果、重复内容、非法文件名、>20 MiB（413 FILE_TOO_LARGE）、三个内置流程、负责人审核、管理员建号与负责人调整成员、课题组长新建项目（LAB 编号、自动成为负责人、共享样本受限、非 PI 403）、跨项目隔离 | `docs/evidence/acceptance_results.json`、`testdata/manifest.csv` | `docs/evidence/openapi_validation.json`、`scripts/verify_openapi.py` |
| Compose 配置与运行（2026-11-28，复查前版本） | 配置返回 0；db/backend/frontend 均 healthy；初始化重跑前后计数不变；Nginx 路由、非 root、管理员密钥隔离及重启持久化实测通过 | `docs/evidence/deployment_validation.json`、`docs/evidence/compose_runtime_results.json`、`docs/evidence/deployment_runtime.txt` |

这里的“通过”仅指上述命令和断言实际通过。数据库测试通过 Flask test client 调用真实 HTTP 路由和真实 PostgreSQL；浏览器端到端测试另由真实 Chromium 执行。复查新增的 8 个后端测试见 `test_review_fixes.py`（缺参数返回 400、拒绝 NaN、日期与数值格式、样本详情计数）和 `test_demo_cases.py`（重试链、审核案例、viewer 可见范围、QC 指标）。上传与内置流程的 23 个测试见 `test_uploads_pipelines.py`（第 2a 节）；角色与账号管理的 14 个测试见 `test_roles_admin.py`（第 2b 节）；`test_testdata_manifest.py` 逐个核对 `testdata/` 的 34 项。

## 2. 后端测试的预期与实际

每个测试都以独立临时数据目录和重建后的测试数据库运行。下表的“实际”由带明确断言的测试通过得出，不是根据页面外观推断。

| 测试函数 | 关键预期与已通过的实际结果 |
|---|---|
| `test_health_and_login` | 健康检查为 200；有效登录后的 `auth/me` 返回对应用户（`liuyang`）。 |
| `test_invalid_login_and_missing_token` | 错误密码为 401/`INVALID_CREDENTIALS`；无 Token 的项目列表为 401。 |
| `test_project_membership_scope` | 查看者（硕士生 `liuyang`）只看到 PRJDB3559；合作者 `zhaolei` 只看到 PRJDB2980。 |
| `test_sample_filter_pagination_and_empty_result` | QC 筛选和分页生效；不存在的关键词返回空数组及 `total=0`。 |
| `test_invalid_page_and_qc_filter` | 超大页大小和未知 QC 枚举均为 400。 |
| `test_sample_detail_libraries_and_files` | 样本能追到文库、测序和文件；FASTQ/来源筛选后的每项均符合条件。 |
| `test_outsider_cannot_view_restricted_records` | 非项目成员读取样本和运行来源链均为 403。 |
| `test_viewer_cannot_write` | viewer 登记运行为 403/`MAINTAINER_REQUIRED`。 |
| `test_provenance_contains_sample_workflow_inputs_outputs` | 来源链含样本、流程、参数、输入和输出；输入为真实 ENA，输出为教学模拟。 |
| `test_run_list_filters` | 项目、失败状态和流程版本组合筛选只返回匹配运行。 |
| `test_remote_download_rejected_and_local_download_controlled` | 未下载的远程文件为 409；有权本地文件可下载。 |
| `test_used_workflow_version_cannot_be_rewritten` | 直接 SQL 改写已用流程版本被触发器拒绝，原校验和不变。 |
| `test_database_rejects_success_without_required_output` | 直接 SQL 将无必需输出的运行改为成功被拒绝，仍为 running。 |
| `test_status_event_is_append_only` | 直接 UPDATE 状态事件被拒绝。 |
| `test_qc_measurement_requires_exactly_one_target` | 没有目标对象的 QC 测量被 CHECK 拒绝。 |
| `test_snapshot_reimport_is_idempotent` | 重复导入保持项目、样本、测序数量不变；48 条均判重、0 条拒绝。 |
| `test_real_and_simulated_records_are_explicit` | 36 个样本均为真实 ENA；分析均为教学模拟；全部迁移已登记（当前 6 项）。 |
| `test_failed_run_requires_nonblank_reason_at_database_level` | 直接 SQL 不写失败原因就改成 failed 被拒绝，运行仍为 running。 |
| `test_terminal_run_output_cannot_be_added_by_direct_sql` | 绕过 API 向已成功运行追加输出被触发器拒绝。 |
| `test_create_run_and_duplicate_label` | 合法登记返回 201、created、1 个输入；同项目重复标签为 409。 |
| `test_invalid_parameters_create_nothing` | 非法/未知参数为 400，数据库中没有这次运行。 |
| `test_input_must_belong_to_sample` | 输入文件不属于样本时为 400/`INVALID_RUN_INPUT`。 |
| `test_start_and_fail_transition_history` | 启动后为 running；重复启动为 409；失败原因保留；事件依次为 created/running/failed。 |
| `test_retry_preserves_failed_parent` | 重试返回 201 和 created 子运行；父运行仍 failed；来源链包含父记录。 |
| `test_cannot_retry_running` | 重试 running 运行为 409/`RETRY_REQUIRES_FAILURE`。 |
| `test_successful_completion_is_traceable` | 合法暂存输出完成后为 succeeded、待审核；来源链含 SHA256 输出，成功事件恰一条。 |
| `test_missing_staged_output_leaves_run_running` | 不存在的暂存文件为 400；运行仍 running，输出数为 0。 |
| `test_second_output_conflict_rolls_back_first_output` | 第二个输出冲突时，第一个新输出、输出关系、成功事件和状态修改全部回滚。 |
| `test_repeated_completion_conflict_does_not_duplicate` | 重复完成为 409；输出和成功事件均仍只有一条。 |
| `test_concurrent_completion_has_one_winner` | 两线程经 Barrier 同时完成同一 running 运行，状态码恰为 `[200, 409]`；输出和成功事件各 1 条。 |
| `test_completion_requires_one_required_output_and_safe_name` | 只有可选输出为 400；`../` 路径穿越文件名为 400。 |
| `test_review_is_maintainer_only_and_not_overwritable` | viewer 审核为 403；维护者审核成功；覆盖已有结论为 409。 |

### 2a. 上传与内置流程（`test_uploads_pipelines.py`）

| 测试函数 | 关键预期与已通过的实际结果 |
|---|---|
| `test_valid_upload_is_registered_with_format_check` | gzip FASTQ 上传为 201、`local_upload`、记录数 200；磁盘内容与上传字节一致；列表显示上传人。 |
| `test_invalid_files_are_rejected_and_leave_nothing_behind`（5 个参数化用例） | 质量串长度不符的 FASTQ、无列头 VCF、end<start 的 BED、伪 BAM、不支持的扩展名均为 400，消息说明原因；上传目录文件列表前后一致。 |
| `test_duplicate_upload_is_conflict` | 相同内容再次上传为 409/`DUPLICATE_UPLOAD`。 |
| `test_viewer_and_outsider_cannot_upload` | 查看者 403；非成员 403/404。 |
| `test_upload_size_limit` | 超过 `UPLOAD_MAX_BYTES` 为 413/`FILE_TOO_LARGE`。 |
| `test_sample_must_belong_to_project` | 样本不属于项目为 400/`SAMPLE_NOT_IN_PROJECT`。 |
| `test_fastq_qc_pipeline_executes_and_registers_outputs` | 内置运行为 `local_pipeline`；`start` 被拒（409）；执行后 succeeded，两个输出角色、Q30=100、读段数 200，事件为 created/running/succeeded；再次执行 409。 |
| `test_low_quality_reads_fail_the_q30_metric` | 低质量读段的 Q30 指标判定为 failed。 |
| `test_builtin_pipeline_rejects_wrong_input_format` | 用 VCF 作为 fastq-qc 输入为 400。 |
| `test_teaching_simulation_runs_are_not_executable` | 教学模拟运行执行为 409/`NOT_EXECUTABLE`。 |
| `test_viewer_cannot_execute` | 查看者执行为 403。 |
| `test_concurrent_execute_runs_once` | 两线程同时执行，状态码为 `[200, 409]`，事件只有一次 running 和 succeeded。 |
| `test_pipeline_failure_is_recorded_as_failed_run` | 输入在磁盘上被破坏后执行，运行为 failed、原因以“流程执行失败”开头，无输出、无残留输出目录。 |
| `test_seeded_pipeline_runs` | 种子中的 PIPE 运行状态和审核结论符合案例库。 |
| `test_preview_text_gzip_and_bam` | gzip FASTQ 预览首行为 `@`；BAM 预览解码出头部和 ≥11 列的比对记录；合作者能预览 PRJDB2980 的 BAM，不能预览 PRJDB3559 的文件（403）。 |
| `test_lab_members_are_scoped_to_shared_projects` | 合作者只看到 PRJDB2980 的 4 位成员；维护全部项目者看到 7 位；PI 有职称和研究方向。 |
| `test_upload_metadata_constraints_hold_in_database` | 直接 SQL 清空上传者或给 ENA 文件设上传者被 CHECK 拒绝。 |
| `test_run_origin_must_match_workflow_origin` | 直接 SQL 把教学模拟运行改为 `local_pipeline` 被触发器拒绝。 |

### 2b. 两层角色与账号管理（`test_roles_admin.py`）

| 测试函数 | 关键预期与已通过的实际结果 |
|---|---|
| `test_me_reports_system_role_and_memberships` | 陈晓为 admin、三个项目维护者；王建华为三个项目负责人；刘洋只有 PRJDB3559 查看者。 |
| `test_only_admin_can_list_and_create_users` | 负责人列账号、建账号均为 403 `ADMIN_REQUIRED`；管理员建号为 201，响应不含密码散列，新账号能登录。 |
| `test_create_user_validation`（3 例） | 非法用户名、短密码、非法系统角色均为 400。 |
| `test_duplicate_username_is_conflict` | 重名为 409 `USERNAME_TAKEN`。 |
| `test_deactivate_and_reset_password` | 停用后登录 401、已签发的 Token 也失效；重置后旧密码 401、新密码 200。 |
| `test_admin_cannot_lock_out_the_system` | 管理员停用自己为 409。 |
| `test_admin_assigns_project_roles_and_access_follows` | 授予查看者后能读不能上传；升维护者、移除后访问随之变化；记录授权人。 |
| `test_owner_manages_only_own_project` | 负责人能管本项目；在只读项目管理成员为 403 `OWNER_REQUIRED`；维护者不能移除成员；账号目录只对负责人/管理员开放。 |
| `test_project_keeps_at_least_one_owner` | 两位负责人时可降级其一；只剩一位时移除为 409 `LAST_OWNER`。 |
| `test_last_owner_trigger_holds_in_database` | 直接 SQL 把唯一负责人改为 viewer 被触发器拒绝。 |
| `test_review_queue_lists_only_owned_pending_results` | “待我审核”只含负责人项目中已成功待审核的结果；维护者和查看者的队列为空。 |
| `test_review_is_owner_only_and_not_overwritable`（`test_transactions.py`） | 查看者和维护者审核均 403；负责人审核成功；覆盖为 409。 |
| `test_pi_creates_project_and_becomes_owner`（`test_lab_projects.py`） | 课题组长建项目得 201、编号 `LAB-<年份>-<序号>`、来源 `lab_project`；自己是唯一负责人；选中的 3 个样本已加入。 |
| `test_accessions_are_sequential` | 连续两次新建（PI 与管理员各一次）编号递增 1。 |
| `test_members_without_pi_role_cannot_create` | 技术员、博士后（另一项目负责人）、查看者新建项目均 403 `PI_REQUIRED`。 |
| `test_create_validates_input` | 缺名称、空白名称、超长名称、说明非字符串、`sample_ids` 非数组或含 0/布尔值，均 400。 |
| `test_only_samples_the_creator_owns_can_be_shared` | 李敏不负责 PRJDB2980，加入那里的样本为 403 `SAMPLE_NOT_SHAREABLE`，可共享样本列表也不含它们。 |
| `test_owner_adds_samples_later_and_repeats_are_ignored` | 之后加入样本，重复的计入 `already_present`；查看者加入为 403。 |
| `test_admin_can_grant_pi_role` / `test_admin_cannot_demote_self_to_pi` | 管理员可建 pi 账号，非法系统角色 400；管理员不能把自己改成 pi（409）。 |
| `test_database_rejects_inconsistent_lab_projects` | 直接 SQL：自建项目缺新建者、ENA 项目带新建者、自建项目编号格式不符，均被检查约束拒绝。 |

### 并发与回滚的判定方式

完成接口对运行行执行 `SELECT ... FOR UPDATE`，再检查 running 状态和必需输出。文件、文件—样本关系、运行输出、成功状态和状态事件处于同一数据库事务。第二个完成请求在锁释放后看到 succeeded，因此得到 409，而不是再插入一份输出。

`test_second_output_conflict_rolls_back_first_output` 特意让同一请求的第一个输出可登记、第二个输出已存在。响应虽为 409，断言还直接查询数据库，确认第一个输出也没有残留；仅检查响应码不足以证明回滚。

文件系统动作不属于 PostgreSQL ACID 事务。手动完成只读取已存在的受控暂存文件；上传和内置流程会写文件，采用“临时位置 → 校验/计算 → 原子改名 → 数据库事务 → 失败时补偿删除”的顺序，详见 `docs/state_and_provenance.md` 第 5 节。

## 3. 前端工具测试

| 用例 | 已验证行为 |
|---|---|
| 文件大小格式化 | 0 B、1536 B→1.50 KB、空值→占位符。 |
| 仅日期的值 | `2014-05-01` 原样显示，不经时区换算。 |
| 流程参数表单 | 按流程定义转换整数与小数、省略空的可选参数；缺必填或数值非法时报错（3 个用例）。 |
| 中英切换 | 状态、来源、角色按语言显示；中英词条完全对应且无空值；英文下错误按错误码翻译并保留行号等细节（3 个用例）。 |
| 角色权限 | 负责人 > 维护者 > 查看者，管理员可管理任意项目成员。 |
| 内置流程输入过滤 | 只接受声明格式的本地文件；教学模拟流程不限制（2 个用例）。 |
| 格式校验摘要 | 把后端 `format_check` 转成可读条目。 |
| JSON 展示 | 有效 JSON 格式化；普通文本不被吞掉。 |
| 查询参数更新 | 改筛选时保留其他条件、清空页码和空搜索值。 |
| 未知状态 | 不被静默改成已知状态，便于发现协议问题。 |

React 生产构建也已独立成功。真实浏览器中的权限和写入流程由 `verify_browser_flow.py` 验证。

## 4. 查询与执行计划

`query_results.json` 保存完整 SQL、行、环境、原始 JSON 执行计划和三次测量，不只保存截图。

| 查询 | 当前固定快照的结果 |
|---|---|
| Q01 拟南芥 QC 通过样本 | 9 行 |
| Q02 指定样本文库—测序—文件链 | 2 行 |
| Q03 项目派生摘要 | 3 个项目，各 12 个样本；运行 PRJDB2980 9、PRJDB3559 12、PRJNA392312 8 |
| Q04 流程×项目派生统计 | 18 行（6 个流程版本 × 3 个项目）；零运行组合保留 |
| Q05 文件格式与来源 | 25 个分组；60 条 ENA 远程 FASTQ、13 个教学模拟文件、12 个上传文件、11 个内置流程输出 |
| Q06 输出反查完整来源 | 1 行，含流程、参数和真实输入 |
| Q07 失败运行的有界重试链 | 3 行：案例库 #13 failed → #14 failed → #15 succeeded |
| Q08 成功但缺必需输出 | 0 行 |
| Q09 当前状态与最后事件不一致 | 0 行 |
| Q10 两研究共享样本 | 0 行；这是当前子集事实，不是模型禁止共享 |
| Q11 失败原因与最近事件 | 3 行，原因非空 |
| Q12 多次测序的样本 | 12 行，各 2 次测序、3 条 ENA FASTQ 引用；按主键去重，只计 `public_ena` 文件（上传的合成 FASTQ 不属于公开测序记录） |

P01 项目/QC/物种筛选返回 9 行，根节点三次总耗时为 0.034、0.035、0.029 ms。P02 项目失败运行列表返回 3 行，根节点三次总耗时为 0.027、0.014、0.012 ms。这是小数据、可能暖缓存环境下的实测，不是通用性能承诺。P02 规划器实际使用 `idx_analysis_review`；不能因另建了项目/状态索引就宣称它一定被选用。

## 5. 重建、备份与恢复

测试 fixture 每次从空 `seqtrack_p08_test` 执行全部七项迁移、固定快照导入和演示种子，因此 141 项后端测试已经实际覆盖从空库建结构及最小数据。另有 `verify_rebuild.py` 在从未存在的 `seqtrack_p08_rebuild` 中完整执行初始化，核对 18 张表计数、中文失败原因、真实/模拟来源及代表性输出，并用受限 `seqtrack_app` 另行连接读取；通过后只删除该临时重建库。完整结果见 `docs/evidence/rebuild_results.json`。

恢复演练另行使用 `pg_dump` 自定义格式，将备份恢复到新数据库 `seqtrack_p08_recovery`，而不是覆盖源库。归档目录经 `pg_restore --list` 验证；恢复采用 `--exit-on-error --single-transaction --no-owner --no-privileges`。比较通过后仅删除这个临时恢复库。最新结果中的 `schema_migrations=5`、36 个样本、48 条测序记录、29 个分析运行（其中 6 个内置流程运行）、76 条状态事件、113 条 QC 测量、12 个上传文件等均与源库一致；中文失败原因和成功输出的样本、流程版本、SHA256、来源标记也一致。

这是逻辑备份恢复演练，不是物理快照、异地容灾或任意时点恢复能力。dump 文件不进入源码压缩包；可用脚本重新生成。

## 6. Compose 实际运行与重启

> 本节记录的是 2026-11-28、复查前版本的容器运行，计数对应当时的 12 个演示运行。复查后的版本见第 6a 节的非容器同构部署实测；Dockerfile、`compose.yaml`、`nginx.conf` 在复查中未改动。

`compose_runtime_results.json` 记录了真实本地容器和 HTTP 请求结果：db/backend/frontend 均为 healthy，init 退出码为 0；`/healthz` 与 `/api/v1/health` 返回 200，React 子路由 `/projects/1` 返回 200 HTML，两个未知 API 路径均返回 404 JSON。初始化单独重跑前后，3 项目、36 样本、12 分析运行、27 状态事件和 3 输出关系的计数不变；随后重启 db/backend/frontend，计数仍不变。后端还通过了非 root 运行和不携带管理员数据库密钥的检查。

首次构建受到本机镜像站 DNS 故障影响，随后从 AWS Public ECR 的 Docker Official Images 命名空间取得四个指定版本的基础镜像，未修改 Docker 全局配置。第一次启动还发现 `env_file` 把本机 `DATABASE_URL` 带入后端；现已在 Compose 中显式清空本地连接及管理员变量，重建后端后恢复健康。完整过程和证据边界见 `docs/evidence/deployment_runtime.txt`。

## 6a. 复查后版本的部署实测（2026-12-14，非容器）

复查环境可以运行 Docker 守护进程，但无法访问镜像仓库，所以按生产拓扑直接部署：PostgreSQL 16.15（TCP 强制 scram-sha-256）→ Gunicorn（2 worker × 4 线程，非 root 用户，仅持有应用账户口令）→ Nginx 1.24（仓库 `deploy/nginx.conf`，仅上游地址改为 `127.0.0.1:8000`）。初始化使用 Compose `init` 服务同一个 `scripts/docker_init.py`。

`scripts/verify_native_runtime.py` 检查项与 `verify_compose_runtime.py` 相同，结果见 `docs/evidence/native_runtime_results.json`：健康检查与 API 代理 200；两个 React 子路由回退到 `index.html`；两个未知 API 路径为 JSON 404；重跑初始化前后 10 项计数一致（项目 3、样本 36、分析运行 29、状态事件 76、输出 24、文件 96、上传文件 12、QC 113、导入批次 1、迁移 5）；初始化与后端使用同一个非 root 用户，上传目录与流程输出目录归该用户所有；后端非 root 且环境中无管理员口令；重启三个服务后计数不变。浏览器端到端流程（`browser_flow_results.json`）也在此部署上通过，包括经 Nginx（`client_max_body_size 25m`）的真实文件上传和内置流程执行。`docker compose config` 校验通过。

## 7. 尚未取得的证据

- 复查后的版本没有在容器中重新构建和启动（复查环境无法访问镜像仓库）；同等检查已在非容器部署上完成（第 6a 节）。有 Docker 的机器上可运行 `python scripts/verify_compose_runtime.py --restart` 补充。
- 未生成真人操作录屏。演示说明可以让使用者现场复现，但不冒充录屏证据。

这些限制不否定已经通过的 API、数据库、构建、恢复和 Compose 检查，也不应被写成额外测试已经通过。
