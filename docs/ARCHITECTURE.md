# 架构说明

## 总体链路

```mermaid
flowchart LR
    Browser[原生 HTML / CSS / JS] -->|Cookie Session + Origin| API[FastAPI routers]
    API --> Auth[AuthManager + UserStore/PgUserStore]
    API --> Workbench[workbench 路由]
    Workbench --> Agent[CargoAgentLC]
    Agent --> Budget[RequestBudget]
    Agent --> Model[ModelRuntime]
    Model --> Breaker[重试 / 退避 / 熔断]
    Agent --> Orch[MultiAgentOrchestrator]
    Orch --> Query[只读查询 Agent]
    Orch --> Proposal[仓储 / 盘点提案 Agent]
    Proposal --> Risk[RiskGate]
    Risk -->|ALLOW| Exec[ExecutionService]
    Risk -->|NEED_APPROVAL| Ticket[审批工单]
    Risk -->|REJECT / FORBIDDEN| Stop[阻断或 403]
    Exec --> Guard[_guarded_write]
    Guard --> Store[Store / PgStore]
    Guard --> Audit[哈希链 AuditLog]
    API --> Admin[admin / system 路由]
    Admin --> Audit
```

模型只做语言理解、补槽和生成提案。库存事实来自 `Store` / `PgStore`，
风险结论来自确定性 `RiskGate`，库存写入只由 `ExecutionService` 经
`_guarded_write` 调用 `apply_*`。

## 模块边界

| 目录/模块 | 职责 |
|---|---|
| `routers/auth.py` | 登录、注册、审批邀请注册、头像、改密、撤销设备、注销 |
| `routers/workbench.py` | 对话、审批、库存、看板、知识检索、兼容 `/audit` |
| `routers/admin.py` | 后台概览、邀请和账号管理、审计分页与流式 CSV |
| `routers/system.py` | 架构说明、存活/就绪探针、OpenAPI 文档、Prometheus 指标 |
| `services/` | Session/配额、头像、审批适配、审计查询、工具目录 |
| `schemas/api.py` | `ChatRequest`、`ChatResponse`、`ApprovalDecision` 等 Pydantic 契约 |
| `dependencies.py` / `errors.py` | 共享鉴权依赖与 HTTP 异常 |
| `budget.py` / `model_runtime.py` | 请求预算、模型错误分类、重试、退避和熔断 |
| `migrations.py` | SQLite / PostgreSQL 版本化、幂等迁移入口 |
| `observability.py` | 结构化日志、request_id/trace_id、指标和延迟分位数 |
| `authorization.py` | 仓库级授权判定 |

原有 `app.py` 只保留应用生命周期、中间件、异常处理、路由注册和静态资源入口。

## 原子幂等

幂等键保持为 `session_id + 动作指纹`，窗口 300 秒；动作指纹字段含义未变。

```mermaid
stateDiagram-v2
    [*] --> processing: idem_claim 成功
    processing --> completed: 库存写入与回读校验成功
    processing --> failed: 执行异常 / 阻断 / 需审批释放
    completed --> replayed: 窗口内重复请求
    failed --> processing: 允许安全重试
    processing --> processing: 并发重复请求返回 processing
    processing --> processing: 租约到期后可重新认领
```

- `Store` 用 `RLock` 原子更新状态机，并写入 JSON 快照。
- `PgStore` 用行锁事务和 `idem_cache.status / owner / lease_until` 串行化同键请求。
- 并发重复请求最多一个进入执行，其他返回 `replayed` 或明确的 `processing`。
- 失败会立即释放占位；成功后才写入首次结果供重放。

## 审计可靠性

- 每条事件包含 `event_id`、`prev_hash`、`event_hash`，规范化 SHA-256 形成链。
- JSONL 是兼容存储和 PostgreSQL 主存储失败时的回退目标；多 Worker 追加用文件锁。
- 主存储失败会记录结构化 `audit_write_failed`，健康状态降级，`/health/ready` 返回 503。
- 关键写入先写 `write_started`；关键事件在 JSONL 回退也失败时抛出 `AuditWriteError`。
- PostgreSQL 审计在事务级 advisory lock 内串联哈希，支持筛选分页与完整性校验。

## 预算与模型降级

`RequestBudget` 同时限制 Agent 交接、工具调用、模型调用、Token、总耗时和事件数量。
`ModelRuntime` 区分超时、限流、认证、网络、服务端与未知错误：

1. 超时、限流、网络和服务端错误按指数退避有限重试。
2. 认证失败和配额耗尽不重试。
3. 连续失败达到阈值后熔断，冷却后允许半开探测。
4. 每次模型调用记录模型名、Token、耗时、估算成本和降级原因。
5. 模型不可用时标准业务仍走确定性规则快路径。

## 数据与迁移

`migrations.py` 维护 SQLite 3 个版本、PostgreSQL 4 个版本。生产可先执行迁移，
再设 `AUTO_MIGRATE=0` 禁止启动时自动迁移。数据库结构兼容 0.7.0 已有数据。

## RAG 治理

知识文档支持 `version`、`effective_from`、`expires_at`、`owner`、`status` 头信息。
过期、未生效或非 active 文档不进入索引。`knowledge/eval_set.json` 保存评测问题，
`KnowledgeBase.evaluate()` 统计 Recall@K、MRR、来源正确率和无答案拒答率。
