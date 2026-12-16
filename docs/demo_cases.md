# 演示案例库

`scripts/bootstrap.py seed` 在原有 12 条 `DEMO-*` 运行之外，再写入下列 `CASE-*` 案例（**教学模拟**，`record_origin = teaching_simulation`，只借用真实 ENA 样本和 FASTQ 元数据作为输入，不代表真实分析结果），以及 12 个上传样例文件和 6 条 `PIPE-*` 内置流程运行（真实计算，输入是合成样例，见文末）。

案例按 `(project_id, run_label)` 判断是否已存在，重复执行 seed 不会新增记录（幂等）。案例定义在 `scripts/bootstrap.py` 的 `CASES` 与 `EXTRA_QC` 中，回归测试见 `backend/tests/test_demo_cases.py`。

## 分析运行案例

| run_label | 项目 | 最终状态 | 演示什么 | 对应验收点 |
|---|---|---|---|---|
| `CASE-PRJDB3559-retry` → `-R1` → `-R2` | PRJDB3559 | 失败 → 失败 → 成功、审核通过 | 三次尝试的重试链：两次失败原因不同（索引版本不匹配、OOM），第三次成功；成功运行有一个必需输出、一个可选输出 | 重试后原失败记录仍存在；从结果追溯到样本和流程版本 |
| `CASE-PRJDB2980-retry` → `-R1` | PRJDB2980 | 失败 → 成功、审核通过 | 输入校验和不一致导致失败，重试成功 | 同上（合作者 `zhaolei` 唯一可见的项目） |
| `CASE-PRJDB3559-review-pending` | PRJDB3559 | 成功、待审核 | 现场演示“审核通过 / 拒绝”；有 VCF 和 HTML 两个输出 | 只有项目负责人能审核；维护者、查看者均为 403 |
| `CASE-PRJDB2980-review-pending` | PRJDB2980 | 成功、待审核 | 同上 | 同上 |
| `CASE-PRJNA392312-review-pending` | PRJNA392312 | 成功、待审核 | RNA 定量流程的待审核结果 | 同上 |
| `CASE-PRJDB3559-review-rejected` | PRJDB3559 | 成功、审核拒绝 | 技术上成功不等于结果可用：`min_mapping_quality=0` 导致低质量变异过多，被拒绝并写明原因 | 审核结论只能给一次，不能覆盖 |
| `CASE-PRJNA392312-review-rejected` | PRJNA392312 | 成功、审核拒绝 | 链特异性参数与文库不符 | 同上 |
| `CASE-PRJNA392312-awaiting-retry` | PRJNA392312 | 失败、尚未重试 | 现场演示“登记重试” | 重试新建记录，父记录不变 |

案例运行的状态事件带有间隔数小时的时间戳，时间线和状态轨道能读出先后顺序。

## QC 测量案例

除原有的 `concentration`（ng/uL）外，每个已评估样本再登记两项指标：

| 指标 | 单位 | 判定规则（教学设定） |
|---|---|---|
| `q30_rate` | % | ≥ 85 通过；80–85 警告；< 80 未通过 |
| `duplication_rate` | % | ≤ 20 通过；> 20 警告 |

每条测量单独判定。样本的 `qc_status` 仍是维护者给出的整体判定（seed 中取自 `concentration`），所以可能出现“某项指标警告但样本整体通过”，答辩时可用来解释“测量”与“判定”的区别。

## 现场可登记的暂存文件

完成运行时只能从 `data/staging/<项目登录号>/` 中选择输出。现在三个项目都有暂存文件：

| 项目 | 暂存文件 |
|---|---|
| PRJDB3559 | `teaching_variant_output.vcf`、`teaching_qc_report.html` |
| PRJDB2980 | `teaching_variant_output.vcf`、`teaching_run_log.txt` |
| PRJNA392312 | `teaching_gene_counts.tsv` |

同一个暂存文件登记一次后 `storage_uri` 即被占用，再次登记会得到 409 并整体回滚。这本身就是“完成事务失败回滚”的演示；如需重复演示，可在暂存目录中复制一份改名后的文件。

## 建议演示路线（约 2 分钟）

1. 以 `chenxiao` 登录，项目概况页点“次运行失败”，进入 `CASE-PRJDB3559-retry-R2`，展示状态轨道、来源链和重试链。
2. 打开 `DEMO-PRJDB3559-running`，在“下一步”中选择暂存文件，登记输出并完成；页面提示“等待项目负责人审核”。换 `wangjh` 登录，从“待我审核”进入并通过。
3. 打开 `CASE-PRJNA392312-awaiting-retry`，登记重试，跳转到新运行，返回检查原失败记录仍在。
4. 退出，以 `liuyang`（只读）登录，打开同一运行，确认没有任何写操作入口；访问 PRJDB2980 的运行返回 403。

## 实验室成员

| 账户 | 成员 | 身份 | 角色 | 在 seed 中做了什么 |
|---|---|---|---|---|
| `wangjh` | 王建华 | PI，教授 | 课题组长（可新建项目）；三个项目的负责人 | 审核全部已审核结果；现场可演示“新建项目” |
| `limin` | 李敏 | 博士后 | PRJDB3559 负责人、PRJNA392312 查看者 | PRJDB3559 的运行登记人 |
| `zhangyu` | 张宇 | 博士研究生 | PRJNA392312 负责人、PRJDB3559 查看者 | PRJNA392312 的运行登记人，上传计数矩阵与 GTF |
| `chenxiao` | 陈晓 | 生物信息工程师 | **系统管理员**；三个项目的维护者 | PRJDB2980 的运行登记人，上传比对、变异、BED、参考片段 |
| `zhouting` | 周婷 | 实验技术员 | 三个项目的维护者 | 登记样本 QC，上传原始 FASTQ |
| `liuyang` | 刘洋 | 硕士研究生 | PRJDB3559 查看者 | 只读 |
| `zhaolei` | 赵磊 | 合作单位研究员 | PRJDB2980 查看者 | 只读 |

## 上传样例与内置流程运行

`data/upload_examples/` 中 12 个文件由 `scripts/make_upload_examples.py` 生成：格式真实（`pysam` 与本系统校验器都能读），体量很小（共约 400 KB），读段名沿用 ENA 运行号，序列、质量和变异是随机合成的。seed 通过与 API 相同的 `register_upload` 把它们登记为 `local_upload`，再用 `execute_run` 真实执行以下运行：

| run_label | 流程 | 输入 | 结果 | 演示什么 |
|---|---|---|---|---|
| `PIPE-PRJDB3559-fastq-qc` | fastq-qc 1.0.0 | `SAMD00026864_R1.fastq.gz` | 成功，Q30 达标，审核通过 | 真实计算的输出和指标 |
| `PIPE-PRJDB3559-fastq-qc-lowq` | fastq-qc 1.0.0 | `SAMD00026865_R1_lowq.fastq.gz` | 成功，Q30 未达标，审核拒绝 | 流程“跑成功”不等于数据合格 |
| `PIPE-PRJDB2980-fastq-qc` | fastq-qc 1.0.0 | R1 + R2 | 成功，待审核 | 双端输入 |
| `PIPE-PRJDB2980-vcf-stats` | vcf-stats 1.0.0 | `SAMD00018702_calls.vcf` | 成功，审核通过 | 变异数、QUAL 达标比例、Ti/Tv |
| `PIPE-PRJNA392312-count-summary` | count-summary 1.0.0 | `PRJNA392312_counts.tsv`（关联 4 个样本） | 成功，待审核 | 文库大小、CPM 矩阵 |
| `PIPE-PRJDB3559-fastq-qc-pending` | fastq-qc 1.0.0 | `SAMD00026864_R1.fastq.gz` | 已登记，未执行 | 现场点“执行” |

运行输出写在 `DATA_ROOT/results/<项目>/runs/<运行号>/`，上传文件写在 `DATA_ROOT/uploads/<项目>/`；这两处是运行时生成的，不进入仓库和提交包，`init` 会重新生成。

现场演示上传：在 PRJDB3559 的“文件”页点“上传文件”，先选一个故意写错的 FASTQ（例如质量串比序列短一位），页面会指出出错的行且不保存任何东西；再上传 `data/upload_examples/PRJDB3559/SAMD00026864_R1.fastq.gz` 的一个改名副本会得到 409（同内容已上传），说明去重依据是 SHA-256 而不是文件名。
