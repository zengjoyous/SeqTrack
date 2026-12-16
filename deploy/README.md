# SeqTrack P08 部署与备份恢复

## Docker Compose 部署

前置条件：支持 Compose v2 的 Docker 引擎。部署命令在 Linux、macOS 和 Windows 的 Docker Desktop 终端中一致，不依赖 PowerShell 或批处理专用语法。

1. 在 `.env` 中设置 `.env.example` 列出的所有密码和密钥。不要把该文件提交到版本库，也不要把密钥放到前端环境变量或构建参数中。
2. 静默检查配置：`docker compose config -q`。
3. 构建并启动：`docker compose up --build -d`。
4. 打开 `http://localhost:8080`；可用 `HTTP_PORT` 修改宿主机 HTTP 端口。健康接口为 `/api/v1/health`。

启动顺序为 PostgreSQL 健康检查、一次性 `init`、后端健康检查、Nginx。`init` 仅在专用目标库中工作：

- 使用管理员 `PG*` 变量连接，通过 psycopg 的 `Identifier`/`Literal` 创建或更新受限角色 `seqtrack_app`。
- 复用 `scripts/bootstrap.py` 执行 `database/migrations`、校验并导入 ENA 快照、执行 `seed_demo`。
- 已应用的迁移会跳过；相同校验和且已成功导入的 ENA 快照会跳过，避免重复导入批次；演示数据写入具有冲突处理。
- 管理员密码只传给数据库和初始化/数据库工具容器。Gunicorn 仅接收应用角色变量，配置层用 `psycopg.conninfo.make_conninfo` 生成连接字符串，因此密码中的 URI 特殊字符无需手工转义。

Nginx 原样反向代理 `/api/v1` 与 `/api/v1/...`，React 子路由回退到 `index.html`，而 `/api/...` 不会进入该回退。PostgreSQL 不发布宿主机端口；后端也只暴露在 Compose 内网。

### 日志与状态

```sh
docker compose ps
docker compose logs -f db init backend frontend
docker compose logs init
docker compose restart backend frontend
```

`init` 是一次性任务，退出码 0 后后端才启动。初始化失败时先查看 `docker compose logs init`，修复配置后重新执行 `docker compose up -d`。重复执行是幂等的。

PostgreSQL 数据保存在 `postgres_data` 卷，本机生成/登记的应用数据保存在 `app_data` 卷。`docker compose down` 默认保留卷；不要对需要保留的数据执行 `docker compose down -v`。

## 备份、隔离验证与恢复

`dbadmin` 是带 `profile=tools` 的一次性工具容器，使用 PostgreSQL 17.11-alpine 自带的 `pg_dump`、`pg_restore` 和 `psql`。密码通过 Compose 环境传给 `PGPASSWORD`，不会出现在命令行参数中。备份写入宿主机 `./backups`，应按敏感数据保护该目录。

创建自定义格式备份并检查归档目录：

```sh
docker compose --profile tools run --rm dbadmin backup \
  --database seqtrack_p08 \
  --output /app/backups/seqtrack_p08_latest.dump --force
```

完整验证会在随机命名的 `seqtrack_p08_verify_*` 临时库中实际恢复、检查核心表和迁移记录、恢复应用角色权限，然后只删除临时库；不会修改 `seqtrack_p08`：

```sh
docker compose --profile tools run --rm dbadmin verify \
  --database seqtrack_p08 \
  --backup /app/backups/seqtrack_p08_latest.dump
```

替换恢复必须先停止写入方。脚本先恢复至 `seqtrack_p08_restore_*` 并验证，只有成功后才删除明确确认的目标库并重命名暂存库：

```sh
docker compose stop frontend backend
docker compose --profile tools run --rm dbadmin restore \
  --database seqtrack_p08 \
  --backup /app/backups/seqtrack_p08_latest.dump \
  --confirm seqtrack_p08 --replace
docker compose start backend frontend
```

`--confirm` 必须与 `--database` 完全一致。不提供 `--replace` 时，目标库必须不存在，这可用于创建新的恢复目标。所有命令都要求显式 `--database`，且只接受 `seqtrack_[a-z0-9_]+`；`seqtrack_p08` 和 `seqtrack_p08_test` 均受支持，其他库名（包括 `library_web_lab`）会被拒绝。

每个子命令都支持全局 `--dry-run`（放在子命令之前），例如：

```sh
docker compose --profile tools run --rm dbadmin --dry-run restore \
  --database seqtrack_p08_test \
  --backup /app/backups/seqtrack_p08_latest.dump \
  --confirm seqtrack_p08_test
```

干跑不会执行外部工具、SQL 或创建备份文件。实际运行会明确打印 `Executing`、`Created`、`Dropped`、`Renamed` 等动作。若目标已删除而暂存库重命名失败，脚本会保留暂存库并输出警告，避免再次丢失恢复副本。

## 使用本机现有 PostgreSQL 17（非容器方式）

此方式仅供本机开发；Compose 部署不需要也不会把容器数据库映射到 5432。确保 PostgreSQL 17 客户端工具在 `PATH` 中，在独立数据库 `seqtrack_p08` 上操作，切勿使用其他项目数据库。

以下是 POSIX shell 示例；密码应通过安全的终端输入或现有秘密管理方式设置，不要写进命令历史。Windows 可直接使用 Docker Compose 主流程，或为同一变量使用 PowerShell 的环境变量语法。

```sh
export PGHOST=127.0.0.1
export PGPORT=5432
export PGUSER=postgres
read -rsp "PostgreSQL administrator password: " PGPASSWORD; export PGPASSWORD; printf '\n'

# 首次使用时，在 postgres 维护库中单独创建 seqtrack_p08；已存在则跳过。
psql --dbname postgres --command "CREATE DATABASE seqtrack_p08;"

export PGDATABASE=seqtrack_p08
export APP_DB_USER=seqtrack_app
# 另设 APP_DB_PASSWORD、SEED_MAINTAINER_PASSWORD、SEED_VIEWER_PASSWORD、
# SEED_OUTSIDER_PASSWORD，然后执行：
python scripts/docker_init.py
```

本机后端也使用拆分变量，避免手工拼接密码 URI：

```sh
export APP_DB_HOST=127.0.0.1
export APP_DB_PORT=5432
export APP_DB_NAME=seqtrack_p08
export APP_DB_USER=seqtrack_app
# APP_DB_PASSWORD 与 SECRET_KEY 应已在环境中设置。
cd backend
waitress-serve --host=127.0.0.1 --port=5001 wsgi:app
```

本机数据库工具使用相同的 `PGHOST/PGPORT/PGUSER/PGPASSWORD` 环境约定，但目标仍须由参数明确给出：

```sh
python scripts/db_admin.py backup --database seqtrack_p08
python scripts/db_admin.py verify --database seqtrack_p08 --backup backups/<backup-file>.dump
```
