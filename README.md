# SeqTrack · 测序样本与分析结果追踪系统

BIO3514 数据库原理课程项目 P08，小组成员：曾静怡、郑诗霏。系统记录项目、样本、文库、测序、文件、流程版本和每一次分析尝试，让任何一份结果都能追溯到它的样本、输入文件、流程版本和参数。

- **技术栈**：PostgreSQL 17 · Flask 3（REST API）· React 19 + Vite · Nginx · Gunicorn · Docker Compose
- **数据**：3 个 ENA 研究、36 个样本、48 条测序记录的固定快照（真实元数据）；12 个格式真实、内容合成的小样例文件（FASTQ/FASTA/SAM/BAM/VCF/BED/GTF/计数矩阵）；其余运行、QC 和结果文件是标记为 `teaching_simulation` 的教学模拟数据。
- **上传与流程**：上传时按文件内容校验格式（不只看扩展名）并计算 SHA-256；3 个内置流程（`fastq-qc`、`vcf-stats`、`count-summary`）在服务器上真实计算，输出和 QC 指标自动登记。
- **角色**：系统管理员管账号；课题组长（PI）可以新建项目；每个项目有负责人（审核、管成员）、维护者（写数据）、查看者（只读）。7 位虚构成员（PI、博士后、博士生、工程师、技术员、硕士生、合作者）在不同项目里角色不同，看到的界面也不同。
- **界面**：中英文一键切换，手机和电脑都能用。
- **一致性**：登记输出和标记成功在同一事务中完成；并发完成或并发执行只有一个成功；上传失败不留文件；失败重试新建记录，不覆盖旧记录；viewer / maintainer 按项目鉴权。

结项报告：[`docs/report.pdf`](docs/report.pdf)（源文件 `docs/report.qmd`）。

---

## 目录

1. [本地部署（推荐：Docker）](#1-本地部署推荐docker)
2. [本地开发环境（不用 Docker）](#2-本地开发环境不用-docker)
3. [使用系统](#3-使用系统)
4. [测试与验证](#4-测试与验证)
5. [常见问题](#5-常见问题)
6. [仓库结构](#6-仓库结构)
7. [数据边界](#7-数据边界)
8. [提交清单](#8-提交清单)

---

## 1. 本地部署（推荐：Docker）

这是课程要求的正式部署方式：Nginx 发布前端并反向代理 API，Gunicorn 运行 Flask，PostgreSQL 只在容器内部网络可见。全程大约 5 分钟，首次需要下载镜像。

### 1.1 安装 Docker

| 系统 | 做法 |
|---|---|
| Windows 10/11 | 安装 [Docker Desktop](https://www.docker.com/products/docker-desktop/)，安装时勾选 WSL 2。装完启动它，等左下角显示 *Engine running*。 |
| macOS | 安装 Docker Desktop（Apple 芯片选 Apple Silicon 版本），启动后等菜单栏的鲸鱼图标停止动画。 |
| Linux | 按官方文档安装 Docker Engine 和 Compose 插件；把自己加入 `docker` 组或在命令前加 `sudo`。 |

确认可用：

```bash
docker --version
docker compose version
```

### 1.2 准备 `.env`

在项目根目录（有 `compose.yaml` 的目录）复制模板：

```bash
# macOS / Linux
cp .env.example .env
# Windows PowerShell
Copy-Item .env.example .env
```

用文本编辑器打开 `.env`，把 6 个占位值换成你自己的随机值。可以用下面的命令生成（每次运行得到一个新值）：

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

| 变量 | 用途 | 建议 |
|---|---|---|
| `POSTGRES_PASSWORD` | 数据库管理员口令，只给初始化和备份工具用 | 32 位以上随机十六进制 |
| `APP_DB_PASSWORD` | 后端使用的受限账户 `seqtrack_app` 的口令 | 与上一个不同 |
| `SECRET_KEY` | 登录令牌签名密钥 | 64 位十六进制（至少 32 个字符） |
| `SEED_LAB_PASSWORD` | 7 个实验室演示账户共用的初始登录密码（只在第一次初始化时使用） | 自己记得住即可 |
| `UPLOAD_MAX_BYTES`（可选） | 单个上传文件上限，默认 20971520（20 MiB） | Nginx 允许 25 MiB 请求体，调大时同步改 `deploy/nginx.conf` |

注意：口令里不要使用 `$`（Compose 会把它当成变量）；用十六进制最省事。`.env` 已在 `.gitignore` 中，不要提交或打包。

### 1.3 启动

```bash
docker compose up --build -d
```

启动顺序是：`db` 健康 → `init` 执行迁移、导入 ENA 快照、写入演示数据后退出 → `backend` 健康 → `frontend` 启动。查看状态：

```bash
docker compose ps
```

看到 `db`、`backend`、`frontend` 都是 `healthy` 后（`init` 是一次性任务，执行完就退出，`docker compose ps -a` 里显示 `Exited (0)` 是正常的），打开 <http://127.0.0.1:8080>，用 `chenxiao`（系统管理员，三个项目的维护者）和你在 `.env` 里设置的 `SEED_LAB_PASSWORD` 登录；想审核结果用 `wangjh`（PI，三个项目的负责人）。

> 从旧版本升级：旧版账户是 `maintainer/viewer/outsider`，现在换成了实验室成员和两层角色（迁移 004、005）。`init` 会补上迁移和新账户，但旧账户和旧数据仍留在库里。想要干净的演示数据，备份后执行 `docker compose down -v` 再 `docker compose up --build -d`。

### 1.4 日常操作

| 要做什么 | 命令 |
|---|---|
| 查看日志 | `docker compose logs -f backend`（或 `init`、`frontend`、`db`） |
| 停止（保留数据） | `docker compose down` |
| 再次启动 | `docker compose up -d` |
| 改了代码后重建 | `docker compose up --build -d` |
| 换端口（8080 被占用） | 在 `.env` 加一行 `HTTP_PORT=8090`，再 `docker compose up -d` |
| 清空数据从头开始 | `docker compose down -v` 然后 `docker compose up --build -d`（**会删除数据库卷**） |

重复执行 `up` 是安全的：`init` 会跳过已执行的迁移和已导入的同一快照，演示数据按名称去重。

### 1.5 备份与恢复

备份文件写到本机 `backups/` 目录：

```bash
docker compose --profile tools run --rm dbadmin backup --database seqtrack_p08 --with-files
docker compose --profile tools run --rm dbadmin verify --database seqtrack_p08 --backup /app/backups/<生成的文件名>.dump
docker compose --profile tools run --rm dbadmin files --database seqtrack_p08
```

`--with-files` 会把上传、结果和暂存目录一起打包成 `<文件名>.files.tar.gz`。`verify` 会把备份恢复到一个临时库核对后删除，不动正式库。`files` 对比数据目录和数据库，列出没被任何记录引用的文件和登记了却找不到的文件，加 `--remove` 可清理多余文件。替换式恢复（会覆盖正式库）见 [`docs/demo_guide.md`](docs/demo_guide.md) 第 2 节。

### 1.6 部署验收（提交前跑一次）

```bash
python -m pip install -r backend/requirements.txt          # 脚本依赖
python scripts/verify_compose_runtime.py --restart           # 健康、路由、重跑 init 与重启后的计数
python -m pip install playwright && python -m playwright install chromium
python scripts/verify_browser_flow.py                        # 真实浏览器走完整业务流程
```

`verify_browser_flow.py` 会向数据库新增一条教学模拟运行、一个上传的合成 FASTQ 和一次真实执行的 `fastq-qc`。结果写入 `docs/evidence/`。

不用容器、直接在 Linux 上按同样拓扑部署（Nginx + Gunicorn + PostgreSQL）时，用 `scripts/verify_native_runtime.py` 做同样的检查，运行 `python scripts/verify_native_runtime.py --help` 查看参数。

---

## 2. 本地开发环境（不用 Docker）

适合改代码时使用：后端用 Flask 开发服务器（热重载），前端用 Vite 开发服务器。注意 Flask 开发服务器不是正式部署方式。

### 2.1 需要安装

- **Python 3.11 及以上**
- **Node.js 20.19+ 或 22.12+**（含 npm；Vite 7 的要求）
- **PostgreSQL 16 或 17**（服务端和 `psql`、`pg_dump`、`pg_restore`）
  - Windows：EDB 安装包，安装时记住 `postgres` 用户的密码，并把 `C:\Program Files\PostgreSQL\17\bin` 加入 PATH
  - macOS：`brew install postgresql@17 && brew services start postgresql@17`
  - Ubuntu：`sudo apt install postgresql`

### 2.2 建库和应用账户

用管理员身份连接（Windows 打开 *SQL Shell (psql)*；macOS/Linux 用 `psql -U postgres` 或 `sudo -u postgres psql`），执行：

```sql
CREATE DATABASE seqtrack_p08;
CREATE ROLE seqtrack_app LOGIN PASSWORD '换成随机口令'
    NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE seqtrack_p08 TO seqtrack_app;
```

表、序列的读写权限由下一步的迁移脚本授予，不要给应用账户超级用户或建库权限。

### 2.3 配置 `.env`

在项目根目录新建 `.env`（与 Docker 用的是同一个文件，可以同时保留两组变量）：

```dotenv
ADMIN_DATABASE_URL=postgresql://postgres:<管理员口令>@127.0.0.1:5432/seqtrack_p08
DATABASE_URL=postgresql://seqtrack_app:<应用口令>@127.0.0.1:5432/seqtrack_p08
SECRET_KEY=<64 位十六进制>
SEED_LAB_PASSWORD=<自定>
```

口令中如有 `@`、`:`、`/` 等字符，需要做 URL 编码；用十六进制随机值可以避免这个问题。

### 2.4 安装依赖并初始化数据库

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r backend/requirements.txt
python scripts/bootstrap.py all      # 迁移 + 导入 ENA 快照 + 演示数据（含案例库）
```

看到 `Demo users, workflows, QC and analysis runs seeded` 即成功。这个命令可以重复执行。

### 2.5 启动后端和前端

终端一（后端，端口 5000）：

```bash
cd backend
python -m flask --app wsgi run --debug --port 5000
```

终端二（前端，端口 5173）：

```bash
cd frontend
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173>。Vite 会把 `/api` 转发到 5000 端口，前端不直接连数据库。

想在不用 Docker 的情况下模拟生产形态：`npm run build && npx vite preview --port 8080`，后端用 `gunicorn -b 127.0.0.1:5000 wsgi:app`（Linux/macOS）或 `waitress-serve --port=5000 wsgi:app`（Windows）。

---

## 3. 使用系统

界面右下角（登录页在右上角）可以在**中文 / English** 之间切换，选择会记住。

### 3.1 角色与权限

权限分两层：

| 层级 | 角色 | 能做什么 |
|---|---|---|
| 系统 | **系统管理员** | 创建、停用账号，重置密码，为任意项目分配成员和角色（“用户管理”页）；也可新建项目 |
| 系统 | **课题组长（PI）** | 新建实验室项目（编号 `LAB-<年份>-<序号>`），新建者自动成为负责人；可把自己负责项目中的样本加进去（“新建项目”页） |
| 系统 | 普通成员 | 只按项目角色行事 |
| 项目 | **负责人** | 维护者的全部操作，外加**审核结果**、管理本项目成员（添加已有账号、改角色、移除） |
| 项目 | 维护者 | 上传文件、登记 QC、登记 / 开始 / 执行 / 完成 / 失败 / 重试运行 |
| 项目 | 查看者 | 只读：浏览、预览、下载 |

项目至少保留一位负责人，系统至少保留一位启用的管理员。界面按角色变化：查看者看不到任何写操作；负责人左栏多一个“待我审核”，样本页多一个“加入样本”；课题组长和管理员多一个“新建项目”；管理员还多一个“用户管理”。后端对每个请求都做同样的检查，前端隐藏按钮只是方便。

### 3.2 演示实验室

7 个虚构成员共用 `.env` 里的 `SEED_LAB_PASSWORD`：

| 账户 | 成员 | 身份 | 系统角色 | PRJDB3559 | PRJNA392312 | PRJDB2980 |
|---|---|---|---|---|---|---|
| `chenxiao` | 陈晓 | 生物信息工程师 | **管理员** | 维护者 | 维护者 | 维护者 |
| `wangjh` | 王建华 | PI，教授 | **课题组长** | 负责人 | 负责人 | 负责人 |
| `limin` | 李敏 | 博士后 | 普通 | 负责人 | 查看者 | — |
| `zhangyu` | 张宇 | 博士研究生 | 普通 | 查看者 | 负责人 | — |
| `zhouting` | 周婷 | 实验技术员 | 普通 | 维护者 | 维护者 | 维护者 |
| `liuyang` | 刘洋 | 硕士研究生 | 普通 | 查看者 | — | — |
| `zhaolei` | 赵磊 | 合作单位研究员 | 普通 | — | — | 查看者 |

这些账号和成员关系只在第一次初始化时写入。之后在界面里做的修改（停用账号、重置密码、调整成员）不会被再次 `docker compose up` 覆盖；想恢复初始状态，备份后 `docker compose down -v` 重建。

### 3.3 主要功能

**上传文件**（维护者、负责人）：在项目的“文件”页点“上传文件”，或在样本详情的“文件”标签展开上传。支持 FASTQ / FASTA（可 `.gz`）、VCF（可 `.gz`）、SAM、BAM、BED、GTF、计数矩阵 TSV/CSV。服务器按内容逐条校验（如 FASTQ 的四行结构与质量串长度、VCF 列头与列数、BAM 的 BGZF 块和记录长度），失败时说明是哪一行出错并且不保存任何东西；同一项目里内容相同（SHA-256 相同）的文件不能重复上传。`data/upload_examples/` 里有 12 个可直接上传的样例；它们格式真实、体量很小、内容是合成的（`python scripts/make_upload_examples.py` 可重新生成，需要 `pysam`）。

**内置流程**：登记运行时选择“内置流程”分组里的版本（`fastq-qc`、`vcf-stats`、`count-summary`），输入只能是对应格式的本地文件；登记后在运行页点“执行”，服务器真实计算，输出文件、QC 指标和成功状态在一个事务里登记。计算出错时运行记为失败并写明原因。“教学模拟”分组里的流程仍然只记录状态，不会真的运行。

**审核**（负责人）：维护者把运行做成功后，结果出现在负责人的“待我审核”里；负责人通过或拒绝（拒绝须写意见），结论不能覆盖。

**新建项目**（课题组长、管理员）：左栏“新建项目”，填写名称和说明，从自己负责的项目里搜索、勾选样本；保存后得到编号 `LAB-<年份>-<序号>`，新建者自动成为负责人，再到“项目成员”页加人。之后负责人还可以在样本页“加入样本”。样本加入新项目后，它的文件和 QC 记录对新项目成员可见，所以只能加入自己负责的项目中的样本。

**成员与账号**：负责人在“项目成员”页管理本项目成员；管理员在“用户管理”页建账号、停用、重置密码、给任意项目分配角色，也可以把某个账号设为课题组长。

左栏下方是当前项目的运行状态分布与成功率；“概览”页按你的角色列出待办。演示数据包含一个案例库，例如 `CASE-PRJDB3559-retry-R2`（两次失败后成功的重试链）和 `CASE-PRJDB3559-review-pending`（待审核），完整列表和 2 分钟演示路线见 [`docs/demo_cases.md`](docs/demo_cases.md)。

完成运行时只能选择 `data/staging/<项目号>/` 中的文件。每个暂存文件只能登记一次；再次登记会返回 409 并整体回滚，这本身就是事务回滚的演示。

---

## 4. 测试与验证

**最快的验收方式**：部署启动后，在项目根目录运行

```bash
python scripts/acceptance_test.py            # 默认 http://127.0.0.1:8080；只用 Python 标准库
```

它用 7 个账号走一遍：登录与角色、按角色的访问权限、`testdata/` 里每个文件的上传结果、三个内置流程的真实执行、负责人审核、管理员建号与负责人调整成员、课题组长新建项目、跨项目隔离，逐条打印 PASS/FAIL（约 115 项）。可以重复运行。手工点击的测试清单见 [`docs/test_plan.md`](docs/test_plan.md)。

`testdata/` 里有 13 个格式正确的文件和 20 个故意出错的文件（FASTQ 质量串长度不对、VCF 缺表头、截断的 BAM、start 大于 end 的 BED……），`testdata/manifest.csv` 写明每个文件应该被接受还是拒绝、拒绝的原因和错误码。`python scripts/make_testdata.py` 可重新生成（需要 `pysam`）。

完整的自动化检查：

```bash
# 后端（自动新建并使用独立的 seqtrack_p08_test 库，不影响演示库）
cd backend && python -m pytest -q && cd ..

# 前端
cd frontend && npm test && npm run build && cd ..

# 数据库与接口
python scripts/verify_openapi.py                          # OpenAPI 与 Flask 路由一一对应
python scripts/verify_queries.py                          # 12 条业务 SQL + 2 个执行计划
python scripts/verify_rebuild.py                          # 从空库完整重建并核对计数
python scripts/verify_recovery.py --database seqtrack_p08 # 备份 → 恢复到临时库 → 核对

# 浏览器端到端（需先启动 Docker 部署或开发服务器）
python scripts/verify_browser_flow.py --base-url http://127.0.0.1:8080

# 重新生成报告（需要 pandoc 与 playwright）
python scripts/render_report.py
```

所有脚本都把结果写入 `docs/evidence/`，汇总说明见 [`docs/verification.md`](docs/verification.md)。

---

## 5. 常见问题

| 现象 | 原因与处理 |
|---|---|
| `init` 退出码不是 0 | `docker compose logs init` 查看。最常见是 `.env` 缺变量或口令里有 `$`。改完后 `docker compose up -d`。 |
| `backend` 一直不是 healthy | `docker compose logs backend`。若提示 `SECRET_KEY must contain at least 32 characters`，加长 `SECRET_KEY`。 |
| 改了 `.env` 里的数据库口令后连不上 | 数据库卷里保存的是旧口令。开发阶段可 `docker compose down -v` 重建；需要保留数据时先备份。 |
| 8080 端口被占用 | 在 `.env` 设置 `HTTP_PORT=8090`。 |
| 登录提示用户名或密码错误 | 用户名是 `chenxiao` 等成员账户（见第 3.2 节），密码是**第一次初始化时** `.env` 中的 `SEED_LAB_PASSWORD`。之后再改 `.env` 不会改已有账号的密码；请让管理员在“用户管理”里重置，或 `docker compose down -v` 重建。 |
| 看不到“新建运行”“上传文件”或审核按钮 | 你在当前项目里的角色不够：上传和登记要维护者或负责人，审核只有负责人。看左栏项目下拉框下面的角色标签。 |
| 上传提示“不是合法的文件” | 文件内容不符合所选格式；提示里有出错的行号。扩展名决定按哪种格式校验。 |
| 上传返回 413 | 超过 `UPLOAD_MAX_BYTES`（默认 20 MiB）。大体量测序数据请只登记元数据。 |
| 本地开发 `bootstrap.py` 报权限错误 | `ADMIN_DATABASE_URL` 必须是数据库所有者或超级用户；`DATABASE_URL` 才用 `seqtrack_app`。 |
| 后端测试报 `permission denied to create database` | 测试会新建 `seqtrack_p08_test`，`ADMIN_DATABASE_URL` 的账户需要建库权限。 |
| 下载 ENA 文件返回 409 | 设计如此：ENA FASTQ 只登记元数据，不保存内容。 |
| 拉取镜像失败 | 检查网络或在 Docker Desktop 设置镜像加速；也可以先走第 2 节的本地开发方式。 |

---

## 6. 仓库结构

| 路径 | 内容 |
|---|---|
| `backend/` | Flask API（`app/api/`）、业务服务与事务（`app/services/`）、格式校验（`app/formats.py`）、内置流程（`app/pipelines.py`）、测试 |
| `frontend/` | React 页面、组件与测试 |
| `database/migrations/` | 001 初始结构、002 审核字段、003 历史保护加固、004 上传/内置流程/实验室成员、005 两层角色（系统管理员、项目负责人）、006 实验室自建项目与课题组长角色、007 来源完整性（FASTQ 关联测序、单次重试、输出用途按流程定义、质控判定一致、运行列表索引） |
| `database/queries/business_queries.sql` | 12 条业务 SQL 与 2 个执行计划 |
| `scripts/` | 快照抓取、初始化、各类验证、报告渲染 |
| `data/` | ENA 固定快照（`raw/`、`processed/`）、教学模拟结果（`results/`）、暂存文件（`staging/`）、上传样例（`upload_examples/`）；运行时生成的 `uploads/` 与 `results/*/runs/` 不入库 |
| `deploy/`、`compose.yaml` | Nginx 配置、容器入口与编排 |
| `docs/report.qmd`、`docs/report.pdf` | 结项报告 |
| `docs/openapi.yaml` | 45 个 HTTP 操作的接口约定 |
| `testdata/`、`docs/test_plan.md`、`scripts/acceptance_test.py` | 测试文件集、手工测试清单、一键验收脚本 |
| `frontend/src/i18n/` | 中英文词条（`messages.js`）与语言切换 |
| `docs/design.md`、`docs/data_dictionary.md` | 数据模型、关系模式、约束、索引与字段字典 |
| `docs/state_and_provenance.md` | 状态转换、来源链、事务与并发 |
| `docs/data_provenance.md`、`docs/demo_cases.md` | 真实与模拟数据清单、演示案例库 |
| `docs/verification.md`、`docs/evidence/` | 验证汇总与原始证据（上一版保存在 `archive_2026-11-28/`） |
| `docs/review_2026-12.md` | 2026-12 复查记录 |
| `docs/demo_guide.md` | 部署细节、备份恢复与现场演示脚本 |

---

## 7. 数据边界

- `public_ena`：研究、样本、文库、测序和远程 FASTQ 元数据，来自 2026-11-28 的 ENA Portal API 快照，请求 URL 与 SHA-256 见 `data/raw/manifest.json`。FASTQ 内容未下载。
- `teaching_simulation`：教学模拟流程版本、分析运行、QC 测量、状态事件和本地结果文件。它们用于演示追踪逻辑，**不是**真实分析结果，不得描述为 ENA 数据。
- `local_upload`：实验室成员上传的文件。格式经过真实校验，但仓库自带的样例内容是合成的（读段名沿用 ENA 运行号，序列和变异是随机生成）。
- `builtin_pipeline` / `local_pipeline`：内置流程版本，以及由它在服务器上真实计算得到的运行、输出文件和 QC 指标。计算是真实的，但输入是合成样例，所以数值本身没有生物学意义。
- 许可：ENA 属于 INSDC，公开记录不附加使用或再分发限制；EMBL-EBI 使用条款（<https://www.ebi.ac.uk/about/terms-of-use>）也不对其提供的数据增加额外限制。快照只含元数据，随源码提交。

---

## 8. 提交清单

课程要求提交 Git 仓库地址和固定的 commit 或 tag。在项目根目录执行（`.gitignore` 已排除 `.env`、备份和运行时生成的文件）：

```bash
git init
git add .
git status            # 确认列表里没有 .env 和 backups/
git commit -m "SeqTrack P08 final submission"
git tag -a v1.0-final -m "BIO3514 P08 final"
git remote add origin <你们的仓库地址>
git push -u origin main --tags
```

提交前在本机再跑一遍容器版本：

```bash
docker compose down -v          # 清掉旧数据卷，否则 init 会因旧密码失败
docker compose up -d --build
python scripts/verify_compose_runtime.py --restart
python scripts/acceptance_test.py
```

| 交付物 | 位置 |
|---|---|
| 报告 PDF 与源文件 | `docs/report.pdf`、`docs/report.qmd` |
| 答辩幻灯片 | `docs/slides.pptx`、`docs/slides.pdf`（由 `scripts/render_slides.py` 生成） |
| API 文档 | `docs/openapi.yaml`（45 个接口，含权限和示例） |
| 演示脚本与备用视频 | `docs/demo_guide.md`、`docs/demo.mp4`（约 2 分 37 秒，由 `scripts/record_demo.py` 在演示部署上录制） |
| 分工与个人说明 | `docs/contribution.md`（每人的“合作情况与反思”由本人填写） |
| 测试与恢复证据 | `docs/evidence/` |

