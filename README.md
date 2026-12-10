# 货物管理 Agent · 多 Agent 版

与手写版 `../cargo-agent` 同一套领域层（风险闸门 / 幂等 / 审计），
Agent 层基于 **LangChain 1.x + LangGraph tool calling**，采用
“主管 Agent + 业务 Agent + 确定性风控与执行服务”的多 Agent 架构，
内置模型为 **DeepSeek V4.1 Flash**，数据层支持**三种后端**：
PostgreSQL / JSON 快照 / 纯内存，靠环境变量切换。

演示库存包含 **1,920 个 SKU、14 个品类、3,960 个批次，共 1,415,200 箱**，
覆盖乳制品、饮料、方便食品、粮油调味、个护、办公用品、劳保用品、
包装耗材等场景。

详细需求、权限矩阵、限制边界和验收标准见
[`MULTI_AGENT_DESIGN.md`](MULTI_AGENT_DESIGN.md)。

## 数据层：PostgreSQL（生产推荐）

```bash
# 1. 起 PG（Docker，国内镜像源）
docker run -d --name cargo-pg -e POSTGRES_USER=cargo -e POSTGRES_PASSWORD=cargo123 \
    -e POSTGRES_DB=cargo -p 5432:5432 postgres:16-alpine

# 2. 设置 DB_URL 启动服务
DB_URL=postgresql://cargo:cargo123@localhost:5432/cargo python run_server.py
```

不配置 `DB_URL` 时回退到 JSON 快照 / 纯内存版（`store.py`），业务层零改动。
数据放在 8 张表里（`pg_store.py` 自动建表 + 种子）：

| 表 | 内容 |
|---|---|
| `sku_catalog` | 商品主数据（名称/单价/匹配别名，启动加载进内存） |
| `stock_lines` | 库存批次行，`UNIQUE(sku, warehouse, batch)` + `CHECK(qty >= 0)` |
| `orders` / `moves` | 出入库单据 / 流水 |
| `approvals` | 审批工单（payload 存 jsonb） |
| `idem_cache` | 幂等缓存（5 分钟防连点），按 ts FIFO 淘汰 |
| `seq_counters` | 单据号原子自增（多进程也不会发重号） |
| `sessions` | 会话历史快照 |

**事务正确性**（比 JSON 快照版强的地方）：
- FEFO 分配与扣减在**同一事务**内完成：先 `SELECT ... FOR UPDATE` 锁定候选批次行再扣——天然防超卖，多进程/多实例部署安全
- 序列号用 `INSERT ... ON CONFLICT DO UPDATE ... RETURNING` 原子自增
- 盘亏按 FEFO 跨批次分摊扣减，任何单批次都不会变负（内存版会，PG 版有 CHECK 兜底）

**30 线程并发调拨测试**：无超卖、总账守恒、无负库存（`tests/test_pg_store.py`）。

## 用了哪些 LangChain 原语

| 原语 | 用在哪 |
|---|---|
| `@tool` + `args_schema`（pydantic） | `tools.py`：6 个工具，schema 同时供模型填参和参数校验 |
| `create_agent(model, tools, system_prompt)` | `agent.py`：模型只负责补参和选择只读/提案工具 |
| `ToolMessage` | 模型与工具的结构化信封，回复渲染的数据源 |
| `ChatOpenAI`（langchain-openai） | `llm_factory.py`：兼容任意 OpenAI 协议网关 |

## 多 Agent 编排

```
用户输入
  → Orchestrator Agent（意图、补槽、分派）
      ├─ InventoryQueryAgent        只读查询 / 风险扫描
      ├─ KnowledgeAgent             制度、流程和操作说明检索
      ├─ WarehouseOperationsAgent   只生成入出调提案
      ├─ InventoryControlAgent      账面清单 / 盘点提案
      ├─ RiskControlAgent           确定性风控、审批建单、审批复核
      └─ ExecutionService           唯一库存写入与回读校验
```

标准指令走规则分派，不花模型 token；意图未知或缺槽位时才由模型补参。
模型侧只暴露只读工具和 **proposal-only** 写工具。业务 Agent 生成
`ActionProposal` 后，必须依次经过风险控制与执行服务，不能自行修改库存。

每次请求返回 `trace`、`agents` 和 `trace_id`，前端会显示实际 Agent 链路，
例如“主管 → 仓储 → 风控 → 执行”。

## 本地 RAG 知识库

项目内置 4 篇仓储知识文档，覆盖操作规范、审批安全、系统使用和常见问题。
`KnowledgeAgent` 对这些文档进行 Markdown 分块并建立中英文混合 BM25 索引，
回答时返回命中的知识片段和来源文件。知识 Agent 只读，不能修改库存，也不能审批。

支持的提问示例：

```text
库存不足怎么处理？
FEFO 是什么规则？
调拨需要哪些审批？
为什么重复提交没有再次扣减？
```

默认知识目录是 `knowledge/`，可通过 `KNOWLEDGE_PATH` 修改。
本地检索不依赖外部向量数据库，模型不可用时仍可返回知识片段。

## 安全边界（模型绕不过去）

所有写操作最终仍收敛在 `tools.py::_guarded_write`，并增加了前置的 Agent 边界：

```
Orchestrator → 专业 Agent 生成 ActionProposal
  → RiskControlAgent 做确定性 precheck
      REJECT        → 不进入执行服务
      NEED_APPROVAL → 创建工单，不进入执行服务
      ALLOW         → ExecutionService
  → _guarded_write 再次保护
  → 幂等检查（session + 动作指纹，300s 窗口）
  → 风险闸门复核
      REJECT        → 返回 blocked（模型拿到的是 JSON，改不了结局）
      ALLOW         → 执行 → 回读校验 verify_write → 写入幂等缓存
```

测试里专门验证了这一点：`test_agent_path_cannot_bypass_risk_gate` 让假模型
故意调 `create_transfer(A仓 → A仓)`，结果被闸门拦下，库存纹丝不动。

## 快速开始

```bash
pip install -r requirements.txt   # langchain + fastapi + psycopg（PG 驱动）
pip install -r requirements-dev.txt   # 运行测试时再装 pytest / httpx

python main.py                    # 6 个场景（内存版，无 key 全走快路径）
python -m pytest -q               # PG 未启动时自动跳过数据库集成测试

python main.py --chat             # /as supervisor 切角色，/approve <ticket> 审批

$env:DB_URL="postgresql://cargo:cargo123@localhost:5432/cargo"   # 启用 PostgreSQL
```

### 模型配置

项目会自动加载根目录 `.env`（该文件已被 `.gitignore` 排除）。当前默认模型为
DeepSeek V4.1 Flash，模型 API 标识是 `deepseek-flash`：

```dotenv
DEEPSEEK_API_KEY=你的密钥
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
```

也可以使用 `LLM_API_KEY` / `OPENAI_API_KEY` 接入其他 OpenAI 兼容网关，
并通过 `LLM_MODEL`、`LLM_BASE_URL` 覆盖模型和地址。模型不可用时会自动降级到规则模式。

### Web 登录与角色

登录页支持“登录”和“注册账号”两个页签。注册人员设置唯一昵称和密码，
可选上传 JPG、PNG 或 WebP 头像（最大 2 MB）；注册成功后自动登录。
昵称是登录账号。注册时可选择员工账号，或在持有审批人注册码时创建
`supervisor` 审批人账号；请求体不能指定其他角色。
登录页提供独立的“审批人注册”入口，也可直接访问
<http://127.0.0.1:8000/register/approver>。

- 个人账号密码使用随机盐和 PBKDF2-HMAC-SHA256 哈希后保存，不保存明文。
- `USER_DB_PATH` 控制账号数据库，默认 `data/users.sqlite3`。
- `AVATAR_DIR` 控制头像文件目录，默认 `data/avatars`。
- `APPROVER_REGISTRATION_CODE` 是独立的审批人注册码；未配置时审批人自助注册
  保持关闭，不再回退到主管密码。
- 主管保留兼容登录：昵称填写“主管”，密码使用 `SUPERVISOR_PASSWORD`。
- `EMPLOYEE_PASSWORD` 和两个旧角色密码继续供命令行/接口兼容，但不能从页面切换角色。
- `SESSION_SECRET` 用于签名 Session Cookie，必须至少 32 个字符。

在 `.env` 中设置：

```dotenv
EMPLOYEE_PASSWORD=设置员工密码
SUPERVISOR_PASSWORD=设置主管密码
APPROVER_REGISTRATION_CODE=设置审批人注册码
SESSION_SECRET=请设置至少32位随机字符串
USER_DB_PATH=data/users.sqlite3
AVATAR_DIR=data/avatars
APP_ENV=development
```

缺少任何认证配置时服务会拒绝启动，不会使用弱默认密码。登录成功后设置
`cargo_session` Cookie，内容包含账号 ID、昵称、角色、头像地址、创建时间和
过期时间，不包含原始密码。
Cookie 使用 `HttpOnly` 和 `SameSite=Lax`，默认有效期 8 小时；HTTPS 或
`APP_ENV=production` 时自动启用 `Secure`。浏览器点击“退出登录”调用
`POST /auth/logout`，服务端立即撤销当前令牌并删除 Cookie。

所有业务页面和 API 都要求登录。写请求还要求 `Origin` 与当前站点同源。
同一 IP 一分钟内连续失败 5 次后返回 HTTP 429，窗口过期后自动恢复。
会话存储键包含服务端用户 ID，不同账号即使填写相同客户端会话名称也无法
读取对方历史。页面同时设置 CSP、禁止嵌入、MIME 嗅探保护等安全响应头。

### 后台控制与调用记录

员工和主管登录后都可以从工作台点击“后台控制”，或直接访问
<http://127.0.0.1:8000/admin>。页面展示：

- 业务调用、工具调用、审批、登录、失败和审计事件数量。
- 按日期统计的业务调用趋势，以及按账号统计的使用排行。
- 登录、对话、风险检查、工具调用和审批等历史事件。
- 注册账号、角色、注册时间以及是否上传头像。

后台页只提供只读统计和 CSV 导出；库存写入与审批操作仍必须在工作台完成。
服务重启后会继续读取 `AUDIT_PATH` 对应的审计文件，不会丢失此前调用记录。
员工视图只返回个人调用和个人账号信息；主管视图才返回全量业务记录、账号目录
和团队使用排行。申请人与审批人为同一账号时，审批和驳回都会被拒绝。

### 系统架构与能力边界

登录后可访问 <http://127.0.0.1:8000/system>。页面从实际 Agent 注册表、
工具 Schema、RAG 状态和角色配置动态生成，展示：

- Web、FastAPI、多 Agent 编排、风险控制、执行与数据层的完整链路。
- 7 个 Agent 的职责、可调用工具、库存写权限和审批权限。
- 库存查询、业务办理、盘点、审批、RAG 问答和调用审计等技能。
- 员工/主管配额、库存写入规则、模型边界、Session 和审计边界。
- 本地知识库来源、文档分块数及当前运行参数。

该页面是只读说明页，不提供角色切换或绕过审批的操作入口。

## FastAPI 服务 + Web 前端

```bash
python run_server.py              # 默认 127.0.0.1:8000；--port/--host/--reload 可调
```

打开 <http://127.0.0.1:8000> 后会跳转到登录页。登录后进入响应式工作台
（`static/index.html`，纯静态零依赖）：
左侧发自然语言指令，右侧实时显示库存总量、在库 SKU、临期/低库存风险、
待审批工单和可筛选的库存明细；超配额工单可在对话或工作台直接审批。
交互式 API 文档在 <http://127.0.0.1:8000/docs>，同样要求登录。

| 接口 | 方法 | 说明 |
|---|---|---|
| `/login` | GET | 登录页面；已有 Session 时跳转工作台 |
| `/register/approver` | GET | 审批人注册入口，跳转到注册页并选中审批人 |
| `/auth/register` | POST | 昵称、密码和可选头像注册；审批人需注册码 |
| `/auth/login` | POST | 使用昵称和密码登录个人账号 |
| `/auth/me` | GET | 返回当前账号昵称、头像、角色与过期时间 |
| `/auth/logout` | POST | 注销 Session 并跳转登录页 |
| `/avatars/{user_id}` | GET | 当前登录用户读取自己的头像 |
| `/admin` | GET | 员工与主管的调用记录和使用统计页面 |
| `/admin/overview` | GET | 后台统计、账号列表与历史审计事件 JSON |
| `/system` | GET | 项目框架、Agent 能力、工具和边界展示页面 |
| `/system/overview` | GET | 动态生成架构、能力与边界数据 |
| `/chat` | POST | 主入口：自然语言 → 意图 → 闸门 → 工具 → 回复 |
| `/approve` `/reject` | POST | 审批通过 / 驳回工单 |
| `/stock` | GET | 库存快照（可按 sku / warehouse 过滤） |
| `/dashboard` | GET | 工作台聚合数据（库存、风险、待审批） |
| `/tickets` | GET | 待审批工单列表 |
| `/history` | GET | 会话历史（最近 20 轮）+ 待处理槽位，支持前端刷新恢复 |
| `/tools` | GET | 已注册工具及参数 schema |
| `/agents` | GET | Agent 职责、工具白名单与写权限 |
| `/knowledge/status` | GET | 知识库文档数、分块数和来源 |
| `/knowledge/search` | GET | 检索知识片段并返回来源 |
| `/knowledge/reload` | POST | 重新加载知识库，仅主管可用 |
| `/audit` | GET | 审计日志（倒序，`limit` 控制） |
| `/health` | GET | 匿名健康检查（模型名 / 商品数） |

`/chat` 返回的 `status`：`ok`（执行成功）、`clarify`（反问补槽）、
`need_approval`（已生成工单，带 `ticket_id`）、`blocked` / `rejected`（硬阻断）、
`replayed`（幂等命中，未重复扣减）、`error`（参数或系统错误）。
同时返回 `architecture=multi_agent`、实际参与的 `agents` 和结构化 `trace`。
前端据此渲染状态徽标和审批卡片。
知识类问题会经过“主管 → 知识库 Agent”，回复中附带文档来源。

`/chat`、`/approve`、`/reject` 不再接受 `role`、`operator` 或 `approver`
字段。身份和审批权限只从服务器签名 Session 获取，客户端伪造这些字段会得到
HTTP 422；员工调用审批接口会得到 HTTP 403。

服务层只做「协议转换」：请求模型（pydantic）校验入参，Agent 单例由 lifespan
管理，业务逻辑一行不进 `app.py`——所有写操作仍收敛在 `tools.py::_guarded_write`。

## 持久化与长期运行

```bash
SNAPSHOT_PATH=data/snapshot.json python run_server.py
```

配置 `SNAPSHOT_PATH` 后（留空则纯内存，适合测试）：

- **自动落盘**：每次写操作和每轮对话结束都原子保存 JSON 快照
  （临时文件 + `os.replace`，不存在读到半截快照的窗口）
- **重启恢复**：库存批次、单据、审批工单、幂等缓存、出入库流水、
  会话历史（含幂等指纹）全部恢复——**进程重启后同一指令依然被识别为重放**
- **序列号续接**：单据号不会从 0001 重新开始
- **快照损坏降级**：文件损坏时自动回退到干净种子数据，服务照常启动

长期运行的内存上限（`config.py`）：幂等缓存 2000 条 FIFO 淘汰、
出入库流水保留 5000 条、会话按 LRU 淘汰（256 个）。
并发安全：FastAPI 线程池下，audit 写入持锁、SessionMemory 持锁、
`Store.lines()` 返回数据类副本（锁外改不动台账）。

## 测试

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

### 独立项目检查器

根目录的 `acceptance_test.py` 是独立验收程序，覆盖库存种子、自然语言查询、
系列商品、未知 SKU、风险扫描、调拨、风险阻断、幂等、审批、盘点、快照和审计。
写操作全部在隔离的内存库中执行，不会修改正在运行服务的库存。

```powershell
# 检查业务逻辑，并自动检查本地运行中的服务
.\.venv\Scripts\python.exe acceptance_test.py

# 服务未启动时只检查隔离业务逻辑
.\.venv\Scripts\python.exe acceptance_test.py --offline-only

# 运行中的服务不可达时也判定为失败
.\.venv\Scripts\python.exe acceptance_test.py --require-live

# 同时输出 JSON 报告
.\.venv\Scripts\python.exe acceptance_test.py --require-live --json-report acceptance-report.json
```

测试覆盖快照 round-trip（库存/工单/会话/幂等跨重启）、流水淘汰后的序列续接、
快照损坏降级、盘点幂等指纹、并发审批状态迁移、会话 LRU、`lines()` 副本不可变、
audit 并发写、并发调拨总账守恒、工作台聚合、HTTP 幂等重放与异常兜底。

## 离线验证 agent 图

没有 API key 也能测 agent 循环——用 `GenericFakeChatModel` 脚本化吐
`AIMessage(tool_calls=...)`，LangGraph 会真实执行工具并把 ToolMessage 喂回下一轮。
`TestLangChainAgentGraph` 4 个用例覆盖：模型填参成功执行、故意越权被拦、超配额建工单、模型宕机降级。

## 与手写版的差异清单

| 维度 | 手写版 `cargo-agent` | LangChain 版 `cargo-agent-langchain` |
|---|---|---|
| 工具定义 | 自研注册表 + 手写参数过滤 | `@tool` + pydantic `args_schema`，自动校验 |
| Agent 编排 | 意图→槽位→固定工具映射 | 主管分派 + 3 个业务 Agent + 确定性风控/执行 |
| 自然语言理解 | 纯规则（含 LLM 兜底钩子） | 规则优先，失败时由模型生成只读结果或操作提案 |
| 模型依赖 | 完全可选 | 可选；agent 图路径需要支持 tool-calling 的模型 |
| 回复渲染 | 确定性模板 | 相同（都从工具结构化结果渲染） |
| 领域层 | models/config/store/risk/audit/memory | 完全相同（逐字节复用） |

## 什么时候选哪个

- **要接企微群、PDA 等固定入口，指令格式可预期** → 手写版更稳，省 token。
- **要开放自然语言入口并保留严格权限边界** → 多 Agent 版能将长尾表达、业务提案、
  风险审批与库存执行分开，且任何模型错误都不会直接变成扣错账。
- 生产建议：两版共用同一领域层，固定入口走规则路由，自由文本交给主管 Agent 补参。
