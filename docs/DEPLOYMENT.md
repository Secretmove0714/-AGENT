# 部署、迁移与运维

## 本地运行

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe run_server.py
```

生产要求 Python 3.13。当前开发机的验证环境如为更高版本，应在 CI 的 Python 3.13
环境中再次运行完整测试。

## 配置

从 `.env.example` 复制并通过密钥管理系统注入。关键变量：

| 变量 | 说明 |
|---|---|
| `EMPLOYEE_PASSWORD` / `SUPERVISOR_PASSWORD` | 兼容入口密码；必须非空且不同 |
| `SESSION_SECRET` | HMAC 签名密钥，至少 32 字符 |
| `APPROVER_REGISTRATION_CODE` | 仅非生产兼容；生产置空并使用邀请 |
| `APP_ENV` | `production` 时 Cookie Secure、未配置仓库范围默认拒绝 |
| `DB_URL` | 配置后启用 PostgreSQL 库存、账号、邀请、限流和审计 |
| `AUTO_MIGRATE` | 默认 `1`；生产建议迁移后设 `0` |
| `USER_DB_PATH` / `AVATAR_DIR` | SQLite 演示账号库与头像目录 |
| `RATE_LIMIT_BACKEND` | `sqlite`（默认）或 `postgres`；测试可用 `memory` |
| `AUDIT_PATH` / `AUDIT_FALLBACK_PATH` | JSONL 主/回退路径 |
| `TRUSTED_PROXIES` | 显式可信代理 IP/CIDR，逗号分隔 |
| `METRICS_TOKEN` | 可选；允许 Prometheus Bearer 抓取 `/metrics` |
| `CHAT_*_QUOTA_PER_MINUTE` / `KNOWLEDGE_QUOTA_PER_MINUTE` / `MODEL_QUOTA_PER_MINUTE` | 调用配额，`0` 关闭 |
| `REQUEST_MAX_*` / `MODEL_*` | 请求预算、重试退避与费用估算 |

不要提交 `.env`、数据库、头像、日志或虚拟环境。

## 数据库迁移

迁移由 `cargo_agent_lc.migrations` 统一执行，并记录在 `schema_migrations`：

```powershell
# SQLite（单机演示）
.\.venv\Scripts\python.exe -m cargo_agent_lc.migrations sqlite --path data/users.sqlite3

# PostgreSQL（生产）
.\.venv\Scripts\python.exe -m cargo_agent_lc.migrations postgres --dsn "$env:DB_URL"
```

迁移幂等、兼容 0.7.0 表结构。生产发布顺序：

1. 备份数据库。
2. 运行迁移命令并检查 `schema_migrations`。
3. 设置 `AUTO_MIGRATE=0` 启动应用。
4. 检查 `/health/live`、`/health/ready` 和 `/metrics`。

## Docker Compose

```powershell
$env:POSTGRES_PASSWORD = "由密钥系统注入"
$env:DB_URL = "postgresql://cargo:$env:POSTGRES_PASSWORD@postgres:5432/cargo"
$env:EMPLOYEE_PASSWORD = "随机强密码"
$env:SUPERVISOR_PASSWORD = "另一个随机强密码"
$env:SESSION_SECRET = "至少32字符随机值"
docker compose up --build -d
```

`docker-compose.yml` 的 app 容器先运行迁移再启动 Uvicorn；`AUTO_MIGRATE=0`
禁止应用自行隐式迁移。单机 SQLite 演示可把 Uvicorn worker 保持为 1；
PostgreSQL 模式可显式增加 `--workers`，共享限流、账号和库存状态都在数据库中。

## 备份与恢复

### PostgreSQL

```bash
pg_dump --format=custom --file=cargo-$(date +%F).dump "$DB_URL"
pg_restore --clean --if-exists --dbname="$DB_URL" cargo-YYYY-MM-DD.dump
```

恢复演练应在隔离数据库完成，再核对 `stock_lines` 总量、`schema_migrations`、
`audit_events` 哈希链和 `users` 账号数。

### JSON 快照与审计回退

- `Store` 每次写入用临时文件 + `os.replace` 原子更新 `SNAPSHOT_PATH`。
- 备份 JSON 快照和 `AUDIT_PATH` / `AUDIT_FALLBACK_PATH`；恢复前先停服务。
- `AuditLog.verify_integrity()`（或数据库校验函数）检查哈希链是否连续。

## 探针与指标

- `/health/live`：进程存活，不访问依赖。
- `/health/ready`：检查 PostgreSQL/库存后端、知识库和审计可写性；降级返回 503。
- `/metrics`：主管 Session 或 `Authorization: Bearer $METRICS_TOKEN` 可访问。
- 指标包含 HTTP 请求、错误率、P50/P95、工具调用与失败率、模型 Token/费用、
  审计写入失败数。

## 反向代理

- 默认不读取 `X-Forwarded-For`，客户端直连地址决定限流键。
- 只有直连对端命中 `TRUSTED_PROXIES` 时，才解析 `X-Forwarded-For/Proto/Host`。
- TLS 在可信反向代理终止时，`/auth/login` 的 `Secure` Cookie 判断使用可信的
  `X-Forwarded-Proto`。
- 不要把 `TRUSTED_PROXIES` 设为 `0.0.0.0/0` 或 `::/0`。

## CI

`.github/workflows/ci.yml` 在 Python 3.13 + PostgreSQL 16 上执行：

- Ruff 静态检查
- Python 编译检查
- Node 前端脚本语法检查
- 完整 pytest（内存和 SQLite）
- `tests/test_pg_store.py` 真实 PostgreSQL 集成测试
