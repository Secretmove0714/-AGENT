# 代码阅读指南

本指南对应 `0.8.0`。系统仍遵循一条主原则：**模型负责理解与提案，确定性代码负责
风险、审批、幂等、库存写入和审计**。

## 1. 目录地图

```text
cargo_agent_lc/
├── app.py                 # FastAPI 生命周期、中间件、异常处理、路由注册
├── routers/
│   ├── auth.py            # 登录、注册、邀请、头像、改密、撤销设备
│   ├── workbench.py       # 对话、审批、库存、看板、知识检索、/audit
│   ├── admin.py           # 概览、邀请/账号管理、审计分页、流式 CSV
│   └── system.py          # /system、/health/*、/docs、/metrics
├── services/
│   ├── session_service.py # Cookie、身份载荷、配额、头像落盘
│   ├── avatar_service.py  # Data URL 与图像解码入口
│   ├── approval_service.py# HTTP 审批适配
│   ├── audit_service.py   # 审计脱敏、分页、CSV、后台聚合
│   └── catalog_service.py # 工具 Schema 与系统架构页数据
├── schemas/api.py         # Pydantic 请求/响应/审批决策
├── dependencies.py        # 身份与同源依赖
├── errors.py              # HTTP 共享异常
├── migrations.py          # SQLite/PostgreSQL 版本化迁移
├── budget.py              # RequestBudget
├── model_runtime.py       # 模型错误分类、重试退避、熔断、用量审计
├── observability.py       # JSON 日志、request_id、指标、P50/P95
├── authorization.py       # 仓库级授权
├── audit.py / pg_audit.py # 哈希链审计与 PostgreSQL 后端
├── user_store.py / pg_user_store.py # 账号、邀请、会话撤销
├── rate_limit.py          # 内存 / SQLite / PostgreSQL 限流与配额
├── auth.py                # 密码校验、签名 Session、AuthManager
├── store.py / pg_store.py # 库存台账与原子幂等
├── tools.py               # 6 个工具与 _guarded_write
├── risk.py                # 前置风险闸门与回读校验
├── multi_agent.py         # Agent 注册、提案、风控、执行和 trace
├── agent.py               # 主入口、模型慢路径、审批续跑、结果渲染
├── memory.py / models.py  # 会话记忆与领域契约
├── knowledge.py           # BM25 检索、文档治理和评测
└── llm_factory.py         # ChatOpenAI 装配
```

前端：

```text
static/
├── login.html / index.html / admin.html / system.html / docs.html
├── css/  # 每页独立样式
└── js/   # 每页独立脚本
```

## 2. 一次写请求

1. `routers/workbench.py::chat` 从签名 Cookie 得到 `Identity`，消费用户/会话/IP 配额。
2. `CargoAgentLC.handle` 创建 `RequestBudget`，规则解析成功走快路径。
3. `MultiAgentOrchestrator` 生成 `ActionProposal`，交给 `RiskGate.precheck`。
4. `RiskGate` 检查参数、库存、配额、金额和仓库范围：
   `REJECT` / `FORBIDDEN` / `NEED_APPROVAL` / `ALLOW`。
5. 仅在 `ALLOW` 或人工审批复核通过后，`ExecutionService` 调用受控工具。
6. `_guarded_write` 用 `session_id + fingerprint` 原子认领幂等键。
7. 先写关键 `write_started` 审计，再调用 `Store/PgStore.apply_*`。
8. 回读校验，写 `verify` 和 `tool_call`，完成幂等记录并缓存首次结果。
9. 确定性模板渲染回复，返回 `agents`、`trace`、`budget` 与 `verify`。

## 3. 不能破坏的不变量

| 不变量 | 位置 |
|---|---|
| 库存只由 `apply_*` 在锁/事务内变更 | `store.py` / `pg_store.py` |
| 所有写操作必须经过 `_guarded_write` | `tools.py` |
| 库存写入前必须通过 RiskGate 和审批 | `risk.py` / `multi_agent.py` |
| 写入后必须回读校验 | `_guarded_write` |
| 幂等键并发时只有一个 owner 进入执行 | `idem_claim` / `idem_complete` |
| 身份只来自服务端 Session | `dependencies.py` / `auth.py` |
| 仓库范围来自账号库并服务端强制校验 | `authorization.py` / `risk.py` |
| 模型只能拿只读与提案工具 | `multi_agent.py::build_resolution_tools` |
| 关键审计不可写时不能静默继续 | `audit.py` / `tools.py` |
| 不改身份密码、Session 版本或权限字段时不能信任客户端 | `schemas/api.py`（`extra=forbid`） |

## 4. 常见扩展点

### 加业务工具

1. `models.py` 增加 `Intent`。
2. `nlu.py` 增加关键词与必填槽位。
3. `risk.py` 的 `WRITE_INTENTS` 和校验规则。
4. `tools.py` 增加 `@tool`，所有写入走 `_guarded_write`。
5. `multi_agent.py` 更新 Agent 路由和 proposal-only 工具。
6. `agent.py` 更新 `TOOL_PARAMS` 与确定性渲染。
7. 增加风险、幂等、权限、回读和回归测试。

### 加数据库字段

在 `migrations.py` 追加新版本，不修改已发布版本；SQLite/PostgreSQL 语句都保持幂等。
在 SQLite 和 Pg 存储实现同步字段映射，并增加旧库升级测试。

### 加模型供应商

在 `llm_factory.py` 装配兼容 OpenAI 协议的模型；错误映射与熔断由
`model_runtime.py` 统一处理，不要在业务路由里直接调用模型。

## 5. 测试布局

- `tests/test_lc_flow.py`：领域、多 Agent 与假模型图路径。
- `tests/test_auth.py`：登录、Session、现有权限边界。
- `tests/test_p0_security.py`：并发幂等、邀请、审计、生命周期、仓库 403。
- `tests/test_p1_architecture.py`：预算、模型容错、迁移、新路由、配额。
- `tests/test_p2_experience.py`：CSP/静态资源、指标、筛选导出、RAG 评测。
- `tests/test_pg_store.py`：真实 PostgreSQL 集成（CI 中执行）。
- `tests/test_direct_execution.py`：模块直接运行与 GBK 输出兼容。

详细架构和部署说明分别见 `docs/ARCHITECTURE.md`、`docs/DEPLOYMENT.md`。
