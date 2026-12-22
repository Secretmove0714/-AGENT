# 货物管理多 Agent

基于 **Python 3.13、FastAPI、LangChain 1.x / LangGraph、PostgreSQL / JSON 快照 /
内存台账** 的受控仓储 Agent。默认模型为 DeepSeek V4.1 Flash（`deepseek-flash`），
未配置 API Key 时确定性规则快路径仍可完成全部标准业务。

当前版本：`0.11.0`。

## 核心边界

```text
用户输入
  -> Orchestrator（规则优先、模型按需补槽）
      -> 查询 / 知识 / 仓储提案 / 盘点提案 Agent
          -> RiskGate（库存、配额、金额、仓库授权）
              -> REJECT / FORBIDDEN：不执行
              -> NEED_APPROVAL：建工单，人工审批后复核
              -> ALLOW -> ExecutionService
                  -> _guarded_write
                      -> 原子幂等占位（processing / completed / failed）
                      -> 唯一 Store/PgStore apply_*
                      -> 回读校验
                      -> 哈希链审计
```

- 模型只能查询或生成 `ActionProposal`，不能调用库存写入方法。
- 库存写入只能经过 `RiskGate`、审批流程和唯一 `ExecutionService`。
- 身份只来自服务端签名 Session；请求体中的 `role`、`operator`、`approver` 被拒绝。
- 仓库权限在服务端强制校验；调拨同时要求调出仓和调入仓权限。
- 并发重复请求由 `Store` / `PgStore` 原子占位串行化，至多一次库存写入。
- 关键审计事件形成 SHA-256 前序哈希链，写入失败会降级就绪检查并切换 JSONL 回退。

详细设计：

- [PRD V2.0 实施与验收](docs/PRD_V2实施与验收.md) · 主管工作台、多仓测算、逐仓确认、回执归档
- [架构与请求链路](docs/ARCHITECTURE.md)
- [权限矩阵](docs/PERMISSIONS.md)
- [部署、迁移与备份恢复](docs/DEPLOYMENT.md)
- [安全设计与失败策略](docs/SECURITY.md)
- [多 Agent 需求与验收](MULTI_AGENT_DESIGN.md)
- [代码阅读指南](CODE_GUIDE.md)

## 快速开始

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe run_server.py
```

打开 <http://127.0.0.1:8000>，会跳转到登录页。首次使用需要提供认证环境变量：

```dotenv
EMPLOYEE_PASSWORD=由密钥系统注入
SUPERVISOR_PASSWORD=另一个由密钥系统注入的密码
SESSION_SECRET=至少32个字符的随机值
APPROVER_REGISTRATION_CODE=
APP_ENV=development
```

完整变量见 [.env.example](.env.example) 与 [部署文档](docs/DEPLOYMENT.md)。项目不会
使用弱默认密码；缺少认证配置会拒绝启动。不要提交 `.env`、数据库、头像、日志或虚拟环境。

## 数据层

### PostgreSQL（生产推荐）

配置 `DB_URL` 后，库存、账号、Session 撤销、审批邀请、共享限流、配额和哈希链审计
统一使用 PostgreSQL。迁移由版本化迁移器集中执行：

```powershell
.\.venv\Scripts\python.exe -m cargo_agent_lc.migrations postgres --dsn "$env:DB_URL"
```

生产先迁移，再设置 `AUTO_MIGRATE=0` 启动。`docker-compose.yml` 已给出 PostgreSQL 16
和应用容器示例。备份恢复及 Docker 说明见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

### JSON 快照 / 纯内存

未配置 `DB_URL` 时使用 `Store`：

- 配置 `SNAPSHOT_PATH`：每次写入做临时文件 + `os.replace` 原子落盘，恢复库存、单据、
  审批、幂等状态、流水、会话与序列号。
- 不配置：纯内存，适合测试。
- 不配置 `DB_URL` 时，账号默认使用 SQLite（`USER_DB_PATH`），限流/配额也存入同一
  SQLite 文件，支持同机多 Worker 共享。

## 账号与访问控制

- 个人账号密码使用 Argon2id 加盐哈希；旧 PBKDF2 哈希在成功登录时透明升级。
- 修改密码、主管重置密码、停用账号或撤销全部会话后，旧 Cookie 立即失效；停用后
  重新启用也不会恢复旧会话。
- 主管在后台控制页创建一次性审批人邀请、查看脱敏状态并撤销。明文注册码仅在创建
  时返回一次，数据库只保存 SHA-256 哈希；注册与消耗次数在同一事务完成。
- 工单支持审批意见、驳回原因和版本号；状态被其他主管更新后，旧版本提交返回 HTTP
  409，不会覆盖新状态。工作台显示最近 15 分钟活跃成员、库存变更和审批动态。
- 需要审批的操作可指定合格主管；指定工单只能由被指定人审批或驳回，其他主管
  返回 403。支持主管按版本锁改派并记录改派原因和完整审计。
- 主管工作台提供“审批中心”窗口和待办徽标，按待我审批、未指定、团队只读和
  已处理分类；支持搜索、仓库筛选、分页、审批意见、冲突刷新和自动轮询。
- 生产环境禁用静态 `APPROVER_REGISTRATION_CODE` 兼容入口，只接受邀请。
- 仓库范围：`WH-A`、`WH-B`、`WH-C`。未配置范围在开发演示中兼容全仓，在
  `APP_ENV=production` 中默认无仓库权限（失败关闭）。
- 登录和注册限流、聊天/知识/模型配额使用共享存储；默认不信任任何代理头，只有
  `TRUSTED_PROXIES` 命中时才解析 `X-Forwarded-*`。
- 头像保留 2 MB 和 JPG/PNG/WebP 限制，并做完整解码、尺寸/像素上限、无 EXIF 重编码。

## Agent、模型与预算

- 7 个角色：主管编排、库存查询、知识检索、仓储提案、盘点提案、风控、执行服务。
- 统一 `RequestBudget` 独立限制交接次数、工具调用、模型调用、Token、总耗时和事件数。
- 模型错误区分超时、限流、认证、网络、服务端和未知错误；可重试错误指数退避，
  连续失败触发熔断，认证/配额错误立即降级。
- 每次模型调用记录模型名、Token、耗时、估算成本和降级原因。
- 规则快路径不消耗模型配额，模型不可用时仍返回确定性结果或补槽提示。

## RAG 知识库

知识文档支持版本、生效日期、有效期、负责人和状态头信息；过期、未生效或废弃文档
不会进入检索索引。评测集位于 `knowledge/eval_set.json`，统计 Recall@K、MRR、
来源正确率和无答案拒答率。主管可访问 `GET /knowledge/evaluation` 查看最近评测。

## Web 与接口

页面：

- `/login`：登录、员工注册、审批人邀请注册
- `/`：工作台（对话、库存、预警、工单）
- `/admin`：后台统计、账号生命周期、仓库授权、审批邀请、服务端分页筛选与流式 CSV
- `/system`：按实际注册表生成的架构、Agent 和权限边界
- `/docs`：登录后可见的自托管 OpenAPI 浏览页

界面 CSS/JS 已全部拆分至 `static/css/`、`static/js/`。CSP 为严格
`default-src 'self'; script-src 'self'; style-src 'self'`，不含内联脚本授权或外部 CDN。

主要接口：

| 接口 | 方法 | 说明 |
|---|---|---|
| `/auth/login` `/auth/register` | POST | 登录、验证码/邀请注册 |
| `/auth/me` `/auth/password` | GET/POST | 当前身份、自主改密 |
| `/auth/sessions/revoke-all` `/auth/logout` | POST | 撤销全部设备、注销当前会话 |
| `/approvers/eligible` | GET | 查询有效且具备仓库权限的主管审批人 |
| `/approvals` `/approvals/inbox` `/approvals/summary` | GET | 主管审批中心入口、分页收件箱与待办徽标 |
| `/chat` | POST | 自然语言业务入口 |
| `/approve` `/reject` | POST | 主管审批/驳回（申请人不能自审） |
| `/tickets/{id}/assign` | POST | 主管改派待审批工单（需要版本号和原因） |
| `/stock` `/dashboard` `/tickets` `/tickets/history` `/history` | GET | 按身份和仓库范围限定的工作台、协作动态和工单历史 |
| `/knowledge/search` `/knowledge/evaluation` | GET | RAG 检索、主管评测 |
| `/audit` | GET | 兼容的最近事件数组（按角色脱敏） |
| `/admin/audit` | GET | 日期、用户、事件、会话、工单、单号、仓库、状态、文本筛选及分页 |
| `/admin/audit/export` | GET | 后端流式 CSV |
| `/admin/invites` `/admin/users/{id}/...` | GET/POST | 邀请与账号生命周期管理 |
| `/health/live` `/health/ready` | GET | 存活、依赖与审计就绪探针 |
| `/metrics` | GET | Prometheus 风格指标（主管或 Bearer Token） |

`/chat` 状态：`ok`、`replayed`、`processing`、`clarify`、`need_approval`、
`rejected`、`forbidden`、`error`。跨仓越权返回 HTTP 403。

## 可观测性

- 每个响应包含 `X-Request-ID`；有对话链路时包含 `X-Trace-Id`。
- 请求日志为 JSON 结构化格式，携带 request_id、trace_id、方法、路径、状态和耗时。
- `/metrics` 输出 HTTP 请求、错误率、P50/P95、工具调用/失败率、模型 Token/费用、
  审计写入失败数。
- `/health/live` 只验证进程；`/health/ready` 验证数据库、知识库和审计写入能力。

## 测试与验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check cargo_agent_lc tests
.\.venv\Scripts\python.exe -m compileall -q cargo_agent_lc tests run_server.py main.py acceptance_test.py
node scripts/check_js.mjs
git diff --check
```

PostgreSQL 集成测试在 `DB_URL` 指向可用数据库时实际运行；不可达时测试会明确显示
skipped，不能视为通过。CI 配置了 PostgreSQL 16 服务并单独运行 `tests/test_pg_store.py`。

独立验收程序：

```powershell
.\.venv\Scripts\python.exe acceptance_test.py --offline-only
.\.venv\Scripts\python.exe acceptance_test.py --require-live
```

## 文档维护

- 领域行为与边界见 `MULTI_AGENT_DESIGN.md`
- 代码阅读路线见 `CODE_GUIDE.md`
- 运维、迁移、备份恢复见 `docs/DEPLOYMENT.md`
- 安全失败策略与 CSRF 评估见 `docs/SECURITY.md`
- 权限矩阵见 `docs/PERMISSIONS.md`
