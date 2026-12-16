# Insight MAS：LangGraph 多智能体数据分析助手

本项目是基于 **LangGraph、LangChain、PostgreSQL 与 FastAPI** 的多智能体数据分析助手。系统把自然语言分析问题拆给职责清晰的智能体，经 LangGraph `StateGraph` 编排和 PostgreSQL 只读查询完成汇总、统计、可视化与独立证据复核，并生成可追溯的分析报告。

> 当前边界：LangChain 规划器通过环境变量可选启用；未配置模型密钥时自动使用确定性规则规划器。无论是否启用 LLM，SQL 编译、只读执行、权限、统计、复核与报告均保持确定性实现。

## 已实现能力

| 能力 | 当前实现 |
| --- | --- |
| LangGraph 编排 | `StateGraph` 定义规划、发现、查询、统计、可视化、复核、修复、报告节点；条件边处理澄清、失败和修复回环 |
| LangGraph 持久化 | 默认使用 `PostgresSaver` 将图执行检查点写入 PostgreSQL；测试可切换 `MemorySaver` 或禁用 |
| LangChain 规划 | `ChatOpenAI.with_structured_output(LLMPlanDraft)` 生成受约束计划；未知指标/维度或调用失败时自动回退规则规划器 |
| 多智能体分工 | 规划、数据治理、查询、统计、可视化、复核、报告七个独立智能体 |
| PostgreSQL 数据层 | 只读应用连接、事务级 `read_only`、语句/锁超时、行数截断；读取 `public.sales` 并执行参数化 SQL |
| SQL 安全治理 | `SqlGuard` 静态预检 + `sqlglot` AST 表白名单/列白名单/函数白名单 + PostgreSQL 只读事务与只读角色 |
| 任务持久化 | `insight_app.task_runs` 保存完整 `TaskState` JSONB、报告和状态；`bootstrap` 负责运行时组装与资源关闭 |
| 证据与复核 | 指标口径、查询结果、派生计算统一证据台账；独立 Reviewer 校验引用、数值、图表与截断状态 |
| FastAPI Web 工作台 | 原生 ES Modules、深浅主题、SVG 图表、证据下钻、结果目录、CSV/SVG 导出、停止等待与响应式页面 |
| 自动化验证 | Python 测试覆盖 LangGraph、LangChain、PostgreSQL 安全策略与真实数据库集成；Node 测试覆盖前端纯逻辑 |

## 快速开始

### 1. 启动 PostgreSQL

项目提供 Docker Compose（PostgreSQL 16）：

```powershell
docker compose up -d
```

初始化脚本会创建：

- `insight_admin`：初始化演示表、任务存储和 LangGraph Checkpoint 表；
- `insight_reader`：仅可连接数据库并 `SELECT public.sales` 的只读角色；
- `public.sales`：示例销售数据表。

默认连接参数与 `.env.example` 一致。如需修改，设置：

```text
INSIGHT_DATABASE_URL             应用查询使用的只读 DSN
INSIGHT_ADMIN_DATABASE_URL       种子导入、任务存储、Checkpoint 使用的管理 DSN
INSIGHT_CHECKPOINT_BACKEND       postgres | memory | none，默认 postgres
INSIGHT_CHECKPOINT_DATABASE_URL  LangGraph PostgresSaver 连接，默认同管理 DSN
```

### 2. 安装依赖

要求 Python 3.11+：

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
```

### 3. 导入演示数据

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m insight_mas seed-db --reset
```

`seed-db` 创建 `public.sales`（如不存在）并导入 `data/sample/sales.csv` 的 36 行数据。

### 4. 运行分析

```powershell
$env:PYTHONPATH = "src"

# 地区销售额与占比
.\.venv\Scripts\python.exe -m insight_mas ask "按地区统计销售额，并给出占比"

# 月度趋势（PostgreSQL to_char + 参数化日期过滤）
.\.venv\Scripts\python.exe -m insight_mas ask "2025 年各月销售额趋势"

# 信息不足时进入澄清
.\.venv\Scripts\python.exe -m insight_mas ask "分析一下业绩"

# 输出完整 TaskState JSON
.\.venv\Scripts\python.exe -m insight_mas ask "各品类销量排名" --json
```

角色权限：

```powershell
# analyst 无权访问 cost / 毛利指标
.\.venv\Scripts\python.exe -m insight_mas ask "按地区统计毛利"

# finance 可执行毛利分析
.\.venv\Scripts\python.exe -m insight_mas ask "按地区统计毛利" --role finance
```

CLI 参数：

```text
insight_mas ask QUESTION [--user USER] [--role ROLE ...] [--session-id ID] [--json]
insight_mas seed-db [--reset] [--project-root PATH]
insight_mas serve [--host 127.0.0.1] [--port 8000] [--reload] [--seed-demo] [--seed-reset]
```

## 启动 FastAPI Web 工作台

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m insight_mas serve --host 127.0.0.1 --port 8000
```

如需在启动前同步示例数据：

```powershell
.\.venv\Scripts\python.exe -m insight_mas serve --seed-demo
```

访问：

- 工作台：`http://127.0.0.1:8000/`
- OpenAPI 文档：`http://127.0.0.1:8000/docs`

Web 工作台能力：

- 分析师 / 财务 / 访客角色切换，快捷问题随角色过滤；
- 核心结论、指标口径、筛选条件、参数化 SQL、证据台账与执行轨迹；
- 原生 SVG 柱状/折线图，支持键盘逐点浏览和精确值 Tooltip；
- 结果页内导航、证据下钻、深浅主题、移动端抽屉焦点管理；
- 表格搜索排序与当前视图 CSV 导出、SVG 下载、打印/PDF；
- `AbortController` 停止等待、过期响应隔离、在线/离线状态；
- 历史记录复用与单条移除，历史仅保存在当前页面会话。

Web API：

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 工作台单页 |
| `GET /api/health` | PostgreSQL、LangGraph 与 Checkpoint 状态；返回 `database_backend=postgresql`、`graph_engine=langgraph` |
| `GET /api/meta` | 角色、快捷问题、智能体与数据集元信息，数据引擎显示 `PostgreSQL · 只读` |
| `POST /api/analyze` | 提交 `{question, role, session_id?, user_id?}`，执行 LangGraph 工作流并返回结构化 `AnalysisResponse` |
| `GET /docs` | FastAPI OpenAPI 文档 |

## LangChain 规划器（可选）

不配置密钥时，`LangChainPlannerAgent` 跳过模型调用并使用确定性规则规划器。配置后，LangChain 模型只负责在可见语义目录内选择指标、维度、年份和操作：

```powershell
$env:INSIGHT_LLM_API_KEY = "..."
$env:INSIGHT_LLM_MODEL = "gpt-4o-mini"
# 可选 OpenAI 兼容网关
$env:INSIGHT_LLM_BASE_URL = "https://your-gateway.example/v1"
```

约束：

- 模型输出必须是 `LLMPlanDraft` 结构化对象，不能生成 SQL、表名或任意表达式；
- 指标/维度必须存在于当前角色可见目录；
- 模型输出校验失败、调用超时或返回未知键时记录告警并回退规则规划器；
- 服务端最终仍由 `AnalysisPlan`、Data Steward、SqlCompiler、PostgresSqlPolicy 与 Reviewer 校验。

## PostgreSQL 安全模型

查询侧使用四层防护：

1. **只读 DSN**：应用查询默认连接 `insight_reader`，仅授权 `SELECT public.sales`；
2. **静态预检**：`SqlGuard` 只允许单条 `SELECT` / `WITH`，拒绝写关键词、注释、多语句、系统 schema 和管理命令；
3. **AST 策略**：`PostgresSqlPolicy` 使用 `sqlglot` 检查表、列和函数白名单，禁止 `SELECT *`、DML/DDL、数据修改 CTE 和高危函数；
4. **事务隔离**：每次查询建立只读事务，设置 `statement_timeout` / `lock_timeout`，超过行数上限返回截断标记。

LangGraph 执行状态由 `PostgresSaver` 写入 `public.checkpoints` 等表；任务快照写入 `insight_app.task_runs`，与业务数据表隔离。

## 运行测试

### Python 测试

标准测试使用测试用 SQLite 关系型替身执行同一套 PostgreSQL SQL 编译与 AST 策略，不依赖外部服务：

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

启用真实 PostgreSQL 集成测试（需已执行 `seed-db` 且只读角色已授权）：

```powershell
$env:INSIGHT_TEST_DATABASE_URL = "postgresql://insight_reader:insight_reader@127.0.0.1:5432/insight_mas"
$env:INSIGHT_TEST_ADMIN_DATABASE_URL = "postgresql://insight_admin:insight_admin@127.0.0.1:5432/insight_mas"
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

Python 测试覆盖：

- LangGraph 图节点、条件边、Checkpointer、修复回环和步骤预算；
- LangChain 结构化规划、年份过滤、非法输出回退与 ChatOpenAI 可选构建；
- PostgreSQL SQL Guard、sqlglot AST 表列/函数策略、只读事务、超时、行截断；
- `PostgresTaskStore` JSONB 往返、真实 `PostgresSaver` 与端到端分析；
- 角色权限、证据复核、Web API、CLI 与安全输出契约。

### Node 前端测试

```powershell
node --test tests/frontend/*.test.mjs
```

覆盖 CSV 公式注入防护、排序、图表比例、请求状态归并和主题逻辑。

## 项目结构

```text
.
├── README.md
├── pyproject.toml
├── docker-compose.yml
├── .env.example
├── config/catalog.json
├── data/sample/sales.csv
├── docker/postgres/init.sql
├── docs/系统架构蓝图.md
├── src/insight_mas/
│   ├── __main__.py
│   ├── bootstrap.py                 # PostgreSQL 种子、LangGraph Runtime 组装
│   ├── config.py                    # DSN、Checkpoint、LLM 环境配置
│   ├── agents/
│   │   ├── llm_planner.py           # LangChain 结构化规划器与规则回退
│   │   ├── planner.py               # 确定性规划基线
│   │   └── ...                      # steward / query / analytics / visualization / reviewer / reporter
│   ├── orchestration/
│   │   ├── orchestrator.py          # LangGraph StateGraph 编排
│   │   └── state_machine.py         # 合法状态迁移约束
│   ├── persistence/postgres.py      # PostgresTaskStore / InMemoryTaskStore
│   ├── tools/
│   │   ├── postgres.py              # ReadOnlyPostgresTool + PostgresSqlPolicy
│   │   ├── sql_guard.py
│   │   ├── sql_compiler.py
│   │   └── ...
│   └── web/                         # FastAPI + 原生 ES Modules 工作台
└── tests/
    ├── test_llm_planner.py
    ├── test_orchestrator.py
    ├── test_postgres_integration.py
    ├── test_sql_security.py
    ├── ...
    └── frontend/*.test.mjs
```

## 当前未包含

- 未实现开放域多表 Join、跨数据源联邦查询和完整语义层建模；
- LangChain LLM 规划器已接入结构化边界，但默认演示不要求外部模型；
- 未实现真实 SSO/OIDC、租户隔离与完整行级策略服务；
- 未执行任意 Python，统计计算仍为白名单算术；
- 历史记录仍为页面会话内存；任务结果已持久化到 PostgreSQL，但尚未提供历史任务查询/恢复 API；
- 不支持知识库/向量检索与多模态数据分析。

