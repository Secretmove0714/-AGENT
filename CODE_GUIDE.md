# 货物管理多 Agent · 代码解析

> v0.4.0 已将单 Agent 升级为多 Agent 架构。完整的需求、权限矩阵和验收标准见
> `MULTI_AGENT_DESIGN.md`；下文保留领域层与安全写通道的实现背景。

> 面向「接手这份代码」的人：读完能知道每个文件负责什么、一次请求怎么穿过全部模块、
> 哪些地方改一行会出事故、以及为什么某些写法看起来绕但必须这么写。

项目：`cargo-agent-langchain/`　代码量：业务 2 488 行（11 个模块）+ 测试 550 行　技术栈：LangChain 1.x / FastAPI / PostgreSQL 16

---

## 0. 三句话概括

1. **一句话定位**：把「从A仓调30箱牛奶到B仓」这类自然语言，变成一次带风险闸门、幂等去重、回读校验的 WMS 写操作。
2. **架构核心**：主管 Agent 负责分派，业务 Agent 只能生成提案，风险和审批由确定性服务处理，**模型无论如何都碰不到 `qty`**。
3. **一条咽喉**：所有写操作最终收敛到 `tools.py::_guarded_write`，只有执行服务能带着风控放行结果进入这条通道。

---

## 1. 全局地图

### 1.1 目录与分层

```
cargo-agent-langchain/
├── main.py                  CLI 入口（6 个演示场景 / 交互对话）
├── run_server.py            uvicorn 启动器（--port / --host / --reload）
├── static/index.html        Web 聊天前端（单文件，零依赖）
├── cargo_agent_lc/
│   ├── app.py      188 行   接入层：HTTP 协议转换 + 8 个接口
│   ├── agent.py             编排入口：多 Agent 调度、结果渲染、审批续跑
│   ├── multi_agent.py       多 Agent：职责注册、提案、风控、执行与 trace
│   ├── nlu.py      123 行   编排层：规则意图分类 + 槽位抽取
│   ├── risk.py     167 行   编排层：前置闸门 + 执行后回读校验
│   ├── memory.py   108 行   编排层：会话态、槽位补齐、幂等指纹
│   ├── tools.py    323 行   能力层：6 个 @tool + 唯一写入咽喉
│   ├── store.py    409 行   数据层：内存台账 + JSON 快照
│   ├── pg_store.py 475 行   数据层：PostgreSQL 台账（同接口）
│   ├── models.py   168 行   领域模型（零依赖）
│   ├── config.py    36 行   阈值与策略（所有"拍脑袋"的数字）
│   ├── audit.py     42 行   审计日志（JSONL 追加）
│   └── llm_factory.py 30 行 模型装配（无 key 返回 None）
└── tests/                  多 Agent、并发、持久化、HTTP 与边界测试
```

### 1.2 依赖方向是单向的

```
app.py ──► agent.py ──► multi_agent.py
                │        ├─ nlu.py / risk.py / memory.py
                │        └─ tools.py ──► store.py ──► models.py
                                   pg_store.py   config.py
```

**没有一条反向 import**。这个约束带来三个好处：

- `models.py` 是零依赖的纯数据类，可以被任何一层引用而不引入循环；
- `store.py` / `pg_store.py` 互不感知，靠**鸭子类型同接口**替换（`build_store()` 一个函数决定用哪个）；
- 测试可以只起 `tools.py + Store` 就把全部业务规则跑一遍，不需要 HTTP、不需要 LLM、不需要数据库。

### 1.3 各层职责与禁则

| 层 | 文件 | 该做 | 明确不做 |
|---|---|---|---|
| 接入 | `app.py` / `main.py` | 校验入参、协议转换、异常兜底 | 任何 `if 库存不足` 之类的业务判断 |
| 编排 | `agent.py` / `nlu.py` | 理解意图、选工具、渲染回复 | 计算库存、直接改 `qty` |
| 闸门 | `risk.py` | 执行前拦截、执行后校验 | 执行写操作本身 |
| 能力 | `tools.py` | 一个工具 = 一个业务动作 | 暴露 `update_table` 这类万能工具 |
| 数据 | `store.py` / `pg_store.py` | 锁内完成"校验 + 扣减"、落盘 | 决定要不要审批（那是闸门的事） |

---

## 2. 一次请求的完整生命周期

以 `POST /chat {"text":"从A仓调30箱牛奶到B仓"}` 为例：

```
① app.py:chat()            pydantic 校验 text 长度 1..500
② agent.handle()           memory.get(session_id) 取会话
③ _continue_pending()      有 pending 槽位先合并（多轮补参数）
④ nlu.parse()              规则分类 → Intent.TRANSFER；正则抽 sku/from_wh/to_wh/qty
⑤ audit.write("nlu")       留痕：原文 + 解析结果
⑥ 路由判定                 意图明确且槽位齐全 → _run_rule（快路径）
⑦ _invoke()                按 TOOL_BY_INTENT 找到 create_transfer，invoke(params)
⑧ _guarded_write()  ← 咽喉
     ├ 幂等指纹 → 命中则返回 replayed，不执行
     ├ RiskGate.precheck() → ALLOW / NEED_APPROVAL / REJECT
     ├ store.apply_transfer() → 锁内 FEFO 分配 + 扣减 + 记流水 + 记单据
     ├ RiskGate.verify_write() → 回读校验前后差额
     └ idem_put + 记指纹
⑨ _report()                tool status → API status；用确定性模板渲染中文回复
⑩ _finish()                session.touch() 写历史 → store.autosave() 落盘 → 返回 dict
```

### 2.1 双路径路由（`agent.py:100-109`）

```python
if self.model is None and (parsed.intent is Intent.UNKNOWN or parsed.missing):
    # 没配模型，只能反问补槽
    ...
if parsed.intent is Intent.UNKNOWN or parsed.missing:
    return self._run_agent(...)   # 慢路径：LangChain agent 图
return self._run_rule(...)        # 快路径：规则直调工具
```

| 路径 | 触发条件 | 代价 | 谁决定参数 |
|---|---|---|---|
| 快路径 | 意图已知 + 必填槽位齐全 | 0 token | 正则抽取 |
| 慢路径 | 意图未知 或 缺槽位 | 1 次模型调用 | 模型填参（pydantic 校验） |
| 降级 | 慢路径抛异常 | 0 token | 反问用户 |

> **关键设计**：慢路径不是"更聪明的路径"，只是"规则覆盖不到时的兜底"。
> 因此绝大多数线上流量（固定说法）根本不经过大模型，成本和幻觉风险都被压到最低。

### 2.2 两条路径共用同一套出口

`_run_rule` 和 `_run_agent` 最终都调用 `_report(parsed, session, text, payload, ctx)`。
`payload` 是工具返回的结构化 JSON（`status` / `data` / `risk` / `verify`），
`_report` 只用**确定性模板**把它翻译成中文。

所以：**同一个动作，不管走哪条路径，回复格式、审计字段、状态码完全一致**。
这是能对 Agent 做回归测试的前提——如果让模型自由组织语言，断言就没法写。

### 2.3 状态码映射（`_report`，`agent.py:214-231`）

| 工具层 `status` | API 层 `status` | 含义 |
|---|---|---|
| `done` | `ok` | 执行成功 |
| `replayed` | `replayed` | 幂等命中，未重复扣减 |
| `blocked` | `rejected` | 硬阻断，库存未动 |
| `need_approval` | `need_approval` | 已建工单，等审批 |
| `error` | `error` | 参数非法 / 系统异常 |

> 注意 `blocked` 对外叫 `rejected`：工具层描述"执行结果"，API 层描述"对调用方的语义"。
> 前端徽标用的是后者，改名前请先搜 `static/index.html`。

---

## 3. 逐模块解析

### 3.1 `models.py` — 领域语言

零依赖的 dataclass / Enum 字典。看起来琐碎，但它定义了整套系统的**词汇表**：

| 类型 | 作用 | 关键点 |
|---|---|---|
| `Intent` | 7 种意图枚举 | `str` 混入，可直接 json 序列化 |
| `StockLine` | 一条库存批次行 | `days_to_expire()` 是唯一计算效期的地方，避免各处重复写日期减法 |
| `ParsedIntent` | 解析结果 + `missing` 列表 | `missing` 是路由开关：非空就走慢路径 |
| `RiskDecision` | 闸门结论 + 逐项 `checks` | 保留每条检查的 `passed/level/detail`，前端能逐条展示 |
| `SkuInfo` | 商品主数据 | `match_terms()` 把商品名和别名拼起来给 `find_sku` 用 |
| `MoveRecord` | 流水行 | 用 `__dict__` 直接序列化进快照 |

```python
@dataclass
class StockLine:
    sku: str; warehouse: str; batch: str; qty: int
    prod_date: date | None = None
    exp_date: date | None = None

    def days_to_expire(self, today: date | None = None) -> int | None:
        if self.exp_date is None:
            return None
        return (self.exp_date - (today or date.today())).days
```

> `today` 参数是为了可测试性：测试里传固定日期，就不用 mock `date.today()`。

### 3.2 `config.py` — 所有阈值集中一处

36 行，全是常量。运营要调"仓管员单笔上限"，只需要改这里，不用翻业务代码。

```python
ROLE_LIMITS = {
    "warehouse_keeper": {"qty": 100,   "value": 10_000.0, "can_approve": False},
    "supervisor":       {"qty": 500,   "value": 50_000.0, "can_approve": True},
    "admin":            {"qty": 10**9, "value": 10**12,   "can_approve": True},
}
```

四个内存上限常量（`IDEM_MAX_ENTRIES=2000`、`MOVES_MAX_ENTRIES=5000`、`SESSION_MAX_ENTRIES=256`）
是长期运行的防泄漏阀，不是性能参数——删掉它们，服务跑一周就会 OOM。

### 3.3 `nlu.py` — 规则解析（123 行，没有一处调模型）

三个函数，职责清晰：

**`classify(text)`** —— 关键词计数 + 一条正则补丁：

```python
INTENT_RULES = [
    (Intent.ALERT, ("预警", "临期", "快过期", ...)),   # 顺序即优先级
    (Intent.TRANSFER, ("调拨", "调到", ...)),
    ...
]
```

`TRANSFER_PATTERN = re.compile(r"调[^，。；\s]{0,12}?(到|至|往|去)")` 是为了兜住
「调 **600箱** 到 B仓」——关键词"调到"被数量隔断了，纯字符串匹配会漏。

**`_extract(text, store, intent)`** —— 正则抽槽位：

| 槽位 | 正则 | 坑 |
|---|---|---|
| `qty` | `(\d+)\s*(箱|件|托|...)` | 必须带量词，否则"30"会被误抽 |
| `from_wh` / `to_wh` | `从\s*([ABC])` / `(?:到|至|去|往)\s*([ABC])` | 中文方位介词有 4 种说法 |
| `sku` | 委托 `store.find_sku()` | 支持"牛奶"→`SKU-1001`、别名、SKU 子串 |
| `batch` | `批次\s*[:：]?\s*([A-Za-z0-9\-]{2,})` | 要求至少 2 字符，避免误匹配 |

**`_finalize(...)`** —— 算 `missing`：

```python
required = REQUIRED_SLOTS.get(intent, ())
missing = [name for name in required if slots.get(name) in (None, "", 0)]
```

> `0` 也算缺失。这是刻意的：`qty=0` 是非法业务输入，应该走反问而不是执行。

**第 82 行有个容易被改坏的地方**：

```python
if intent is not Intent.TRANSFER:
    if from_wh:
        slots["warehouse"] = from_wh
```

调拨**故意不写**冗余的 `warehouse` 字段。原因见 §5.1——多写一个字段会让幂等指纹在补槽前后算出两个不同的值，幂等直接失效。

### 3.4 `risk.py` — 三层闸门 + 回读校验

#### 前置：`precheck(parsed, role)`

检查项按"能否回滚"分级，用内部闭包 `add()` 累积：

```python
def add(name, ok, level, detail):
    checks.append(RiskCheck(...))
    if not ok:
        if level == "block":    hard_block = True
        elif level == "approval": need_approval = True
        reasons.append(detail)
```

| 级别 | 触发条件 | 后果 |
|---|---|---|
| `block` | 商品不存在、仓库非法、调出=调入、数量≤0、**库存不足** | 直接拒绝，不建单 |
| `approval` | 超角色数量配额、超金额阈值、禁止跨仓调拨的品类 | 建工单，库存不动 |
| `warn` | 执行后低于安全库存、存在临期批次 | 只记录，照常执行 |
| `info` | 各项通过 | 仅留痕 |

最终判定优先级（`risk.py:115-121`）：

```python
if hard_block:      Decision.REJECT
elif need_approval: Decision.NEED_APPROVAL
else:               Decision.ALLOW
```

> **为什么库存不足算 `block` 而不是 `need_approval`？**
> 因为审批也解决不了——审批期间库存不会凭空变多。这类错误重试无意义，必须让用户改参数。

> **`warn` 也会被塞进 `reasons`**，所以 `reasons` 非空 ≠ 被拦截。
> 判断是否放行只能看 `decision` 字段。前端展示时要注意这个区别。

#### 后置：`verify_write(intent, slots, result)` — 静态方法，167 行文件的最后 40 行

执行成功 ≠ 账对了。所以每个写操作做完都要拿"执行后的库存"和"执行前 ± 数量"对一遍：

```python
if intent is Intent.TRANSFER:
    checks.append({"name": "调出仓扣减", "passed": result["from_after"] == result["from_before"] - qty, ...})
    checks.append({"name": "调入仓增加", "passed": result["to_after"] == result["to_before"] + qty, ...})
```

还会校验**批次分配守恒**（`sum(allocation) == qty`）——这是为了抓 FEFO 拆分逻辑的 bug：
只要有一箱没被分配出去，总账就会慢慢漂移。

> 这一层是"上生产"和"能演示"的分界线。没有回读校验，一个并发 bug 可以静默吃掉几百箱货，
> 而系统会一直告诉你"操作成功"。

### 3.5 `store.py` — 内存台账（409 行）

#### 数据结构

```python
self._lines: dict[str, StockLine]     # key = "SKU-1001|WH-A|M2409"
self.orders: dict[str, dict]          # 单据号 → 单据
self.moves: list[MoveRecord]          # 流水（上限 5000）
self.approvals: dict[str, dict]       # 工单号 → 工单
self.idem: dict[str, dict]            # 幂等缓存（上限 2000，FIFO）
self.catalog: dict[str, SkuInfo]      # 商品主数据（种子生成）
```

为什么用 `dict` 而不是 `list`：库存行的唯一键是 `(sku, warehouse, batch)`，用拼接 key 做 O(1) 命中，扣减时直接定位，不需要遍历。

#### FEFO 分配：`allocate()`

```python
cands.sort(key=lambda line: (line.exp_date or date.max, line.batch))  # 先到期先出
available = sum(line.qty for line in cands)
if available < qty:
    raise InsufficientStock(f"... 可用仅 {available}，不足 {qty}", available)
```

**先算总量、再拆批次，不够就整体抛异常**——绝不做"部分扣减"。
这是库存系统的基本要求：扣了一半再失败，账就再也对不上了。

#### 四个 `apply_*`：锁内的"校验 + 扣减 + 记账"

```python
def apply_transfer(self, *, sku, from_wh, to_wh, qty, operator, idem_key, batch=None):
    with self._lock:                              # ① 全程持锁（RLock，可重入）
        allocation = self.allocate(...)           # ② 先校验，失败即抛
        order_no = self.next_no("TR")
        from_before = self.total(sku, from_wh)    # ③ 记执行前快照（给回读校验用）
        for b, take in allocation:
            src.qty -= take                       # ④ 扣源仓
            dst = self._line(sku, to_wh, b, template=src)
            dst.qty += take                       # ⑤ 入目标仓，继承批次效期
            self._record(...)                     # ⑥ 逐批次记流水
        self.orders[order_no] = order
        self._autosave()                          # ⑦ 落盘
        return {**order, "from_before": ..., "from_after": ...}
```

`template=src` 是个细节：调拨要**保留原批次的生产日期和效期**，否则货一到 B 仓就变成"无有效期"，FEFO 立刻失效。

#### 快照持久化（`save_snapshot` / `load_snapshot`）

```python
tmp = self.snapshot_path.with_suffix(".tmp")
tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
os.replace(tmp, self.snapshot_path)      # 原子替换
```

`os.replace` 在 POSIX 和 Windows 上都是原子操作，所以不存在"读到半个 JSON"的窗口。
`load_snapshot` 解析失败时 `return False`，保留种子数据——**宁可回到干净初始状态，也不让服务起不来**。

#### `lines()` 返回副本

```python
out = [dataclasses.replace(line) for line in self._lines.values() ...]
```

`dataclasses.replace()` 生成浅拷贝。理由：`risk.py`、`tools.py`、`app.py` 都会拿 `lines()` 的结果去遍历，
如果返回内部对象，任何一个调用方在锁外改一下 `line.qty`，台账就被篡改了，而且没有任何报错。

### 3.6 `pg_store.py` — PostgreSQL 版（475 行，接口完全一致）

`build_store()` 一个函数决定用哪套：

```python
def build_store():
    dsn = os.getenv("DB_URL", "").strip()
    if dsn:
        from .pg_store import PgStore
        return PgStore(dsn)
    return Store(snapshot_path=os.getenv("SNAPSHOT_PATH") or None)
```

**延迟 import** 是关键：没装 `psycopg` 的环境照样能跑内存版，不会因为 import 失败而整个服务起不来。

#### 8 张表与职责

| 表 | 关键约束 | 说明 |
|---|---|---|
| `sku_catalog` | PK `sku` | 启动时全量读进内存，`find_sku` 不查库 |
| `stock_lines` | `UNIQUE(sku,warehouse,batch)` + `CHECK(qty>=0)` | 批次行，约束兜底负库存 |
| `orders` | PK `order_no` | `allocation` 存 jsonb |
| `moves` | PK `move_id` | 流水 |
| `approvals` | PK `ticket_id` | `payload` 存 jsonb |
| `idem_cache` | PK `idem_key` | 幂等缓存，`ORDER BY ts DESC OFFSET N` 淘汰 |
| `seq_counters` | PK `name` | 单据号自增（`TR`/`OB`/`IB`/`ST`/`mv` 各一条） |
| `sessions` | PK `session_id` | 会话历史 jsonb |

#### 三个"只有真库才暴露"的实现要点

**① FEFO 必须锁行**（`_allocate_and_deduct`）：

```sql
SELECT batch, qty, exp_date FROM stock_lines
WHERE sku=%s AND warehouse=%s AND qty>0
ORDER BY exp_date NULLS LAST, batch
FOR UPDATE
```

`FOR UPDATE` 锁住候选批次行直到事务结束，等价于内存版的 `RLock`。
没有它，两个并发请求会读到同一份可用量，各自判定"够"，然后一起扣 → 超卖。

**② 事务内不能用 `self.total()`**

```python
@staticmethod
def _total_on(conn, sku, warehouse):
    return conn.execute("SELECT COALESCE(SUM(qty),0) ...", (sku, warehouse)).fetchone()[0]
```

`self.total()` 会从连接池**另取一条连接**。而另一条连接处于不同事务，看不到当前事务未提交的扣减——
于是 `from_after` 会算成扣减前的值，回读校验永远失败（而且只在高并发下偶发，极难查）。

**③ 单据号必须复用一个连接**

```python
order_no = self._order_no_on(conn, "TR")   # 不是 self.next_no("TR")
```

`next_no()` 同样会另取连接。在事务里再申请池连接，池满时就是自己等自己——死锁。

#### 盘亏的正确写法（`apply_stocktake`）

内存版盘亏是 `lines[0].qty += diff`，如果单批次不够扣就变成负数（内存版没约束，不报错但账错了）。
PG 版改成按 FEFO 跨批次分摊：

```python
left = -diff
for r in rows:
    take = min(r[1], left)
    UPDATE stock_lines SET qty = qty - take ...
    left -= take
```

配合 `CHECK (qty >= 0)`，写错就直接报错，不会静默污染数据。

### 3.7 `tools.py` — 能力层与唯一写入咽喉（323 行，最重要）

#### 6 个工具，两种命运

| 工具 | 类型 | 是否过 `_guarded_write` |
|---|---|---|
| `query_stock` | 读 | 否（无副作用，直查） |
| `stock_alert` | 读 | 否 |
| `create_transfer` | 写 | **是** |
| `create_outbound` | 写 | **是** |
| `create_inbound` | 写 | **是** |
| `run_stocktake` | 读/写 | **是**（因为可能调账） |

#### 每个工具都是"参数归一 → 咽喉 → 返回 JSON 字符串"

```python
@tool("create_transfer", description="创建跨仓调拨单。写操作：自动过风险闸门、幂等去重、FEFO 选批次、执行后回读校验。",
      args_schema=TransferInput)
def create_transfer(sku: str, from_wh: str, to_wh: str, qty: int, batch: str | None = None) -> str:
    params = {"sku": _sku(sku), "from_wh": _norm_wh(from_wh),
              "to_wh": _norm_wh(to_wh), "qty": int(qty), "batch": batch}
    if not params["sku"]:
        return _json({... "status": "error", "message": f"无法识别商品：{sku}"})
    return _guarded_write(ctx, tool_name="create_transfer", intent=Intent.TRANSFER,
                          params=params, execute=lambda: store.apply_transfer(...))
```

`_norm_wh()` 是防模型乱填的第一道网：

```python
text = str(value).upper().replace(" ", "").replace("仓库", "仓")
if text in WAREHOUSES: return text
match = re.search(r"[ABC]", text)
return f"WH-{match.group(0)}" if match else text
```

`"A仓"` / `"a"` / `"WH-A 仓"` / `"WH-A"` 全部归一到 `WH-A`。
模型填参不可信，这一层必须容错——但容错后依然要过闸门的"仓库合法性"检查，不能靠归一化当校验。

#### `_guarded_write`：80 行，五个阶段

```python
def _guarded_write(ctx, *, tool_name, intent, params, execute) -> str:
    # ① 幂等
    fp = fingerprint(intent.value, params)
    key = f"{ctx.session_id}:{fp}"
    cached = ctx.store.idem_get(key)
    if cached and ctx.memory.recent_fingerprint(session, fp, config.IDEM_WINDOW_SECONDS):
        replay = dict(cached["payload"]); replay["status"] = "replayed"
        return _json(replay)

    # ② 闸门
    decision = ctx.gate.precheck(ParsedIntent(intent=intent, slots=dict(params)), ctx.role)
    if decision.decision is Decision.REJECT:
        return _json({"status": "blocked", "reasons": decision.reasons, ...})
    if decision.decision is Decision.NEED_APPROVAL:
        ticket_id = ctx.store.create_ticket({...})     # 库存不动，只建单
        return _json({"status": "need_approval", "ticket_id": ticket_id, ...})

    # ③ 执行
    try:
        data = execute()
    except InsufficientStock as exc:
        return _json({"status": "error", "message": str(exc)})    # 库存不足
    except (TypeError, ValueError) as exc:
        return _json({"status": "error", "message": f"参数不合法：{exc}"})
    except Exception as exc:                                       # 兜底，绝不让 agent 图崩
        return _json({"status": "error", "message": f"系统异常：{type(exc).__name__}: {exc}"})

    # ④ 回读校验
    verify = ctx.gate.verify_write(intent, params, data)

    # ⑤ 记缓存 + 记指纹
    ctx.store.idem_put(key, {"ts": time.time(), "order_no": data.get("order_no"), "payload": payload})
    ctx.memory.mark_fingerprint(session, fp)
    return _json(payload)
```

**为什么必须是"唯一"咽喉？** 如果每个工具自己实现一遍校验，早晚有一个漏掉。
现在只有一条路能改库存，测试只要覆盖这一条路径，就等于覆盖了全部写操作（`tests/test_lc_flow.py` 正是这么做的）。

#### 顺序不能换：幂等 → 闸门 → 执行

- 幂等放在闸门前：用户连点两次，第二次不该再生成一张工单（否则审批台会被刷屏）。
- 闸门放在执行前：`need_approval` 命中时**一行库存代码都不能跑**。
- 校验放在执行后：只有真扣了才知道账对不对。

#### 幂等指纹的规范化（`fingerprint`）

```python
warehouse = None if intent_value == Intent.TRANSFER.value else params.get("warehouse")
material = json.dumps({"intent":..., "sku":..., "warehouse": warehouse,
                       "from_wh":..., "to_wh":..., "qty":..., "batch":...},
                      sort_keys=True, ensure_ascii=False)
return hashlib.md5(material.encode("utf-8")).hexdigest()[:12]
```

`sort_keys=True` 保证字段顺序不影响哈希；`TRANSFER` 强制忽略 `warehouse`（详见 §5.1）。

#### pydantic `args_schema` 的双重身份

```python
class TransferInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    from_wh: str = Field(description=f"调出仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
```

同一份 schema 同时是：给模型看的**工具说明**（`/tools` 接口直接把它吐出去）、
给调用方做的**参数校验**（`gt=0` 在进业务前就拦掉负数）。
写一次、两处生效，这是 LangChain 工具定义相对手写函数注册的实质收益。

### 3.8 `memory.py` — 三层记忆，只实现了两层

```python
@dataclass
class Session:
    session_id: str
    turns: int = 0
    last_intent: str | None = None
    last_slots: dict = field(default_factory=dict)
    pending: dict | None = None          # ← 待补槽位（多轮对话的核心）
    pending_ticket: str | None = None
    fingerprints: dict[str, float] = field(default_factory=dict)  # 指纹 → 时间戳
    history: list[dict] = field(default_factory=list)              # 最近 20 轮
```

**`pending` 是"多轮补参数"的全部秘密**：

```
用户：调60箱牛奶到B仓     → missing=["from_wh"] → session.pending = 本次解析结果 → 反问
用户：从A仓               → 缺 from_wh，但与 pending 同意图 → merged = pending.slots | 本轮.slots
                          → 重新 _finalize → 槽位齐全 → 执行
```

合并逻辑在 `agent.py::_continue_pending`，含两个必要的"清空"分支：

```python
if parsed.intent is not Intent.UNKNOWN and not parsed.missing:
    session.pending = None; return parsed          # 用户换了完整的指令，丢掉旧 pending
if parsed.intent is not Intent.UNKNOWN and parsed.intent.value != pending["intent"]:
    session.pending = None; return parsed          # 用户换了一件事，不要跨意图拼接
```

**线程安全 + LRU**：

```python
self._sessions: OrderedDict[str, Session] = OrderedDict()
def get(self, session_id):
    with self._lock:
        ...
        self._sessions.move_to_end(session_id)      # 最近使用沉底
        while len(self._sessions) > self._max:      # 超限淘汰最久未活跃
            self._sessions.popitem(last=False)
```

FastAPI 的同步端点跑在线程池里，`get()` 会被并发调用。不持锁就会出现两个线程同时创建同名 Session、
互相覆盖 `pending` 的竞态。

**指纹窗口**：

```python
def recent_fingerprint(self, session, fingerprint, window_seconds):
    ts = session.fingerprints.get(fingerprint)
    return ts if ts and time.time() - ts <= window_seconds else None
```

指纹只存时间戳、按会话隔离，超过 50 条时清掉 1 小时前的旧记录——防止长期会话把内存撑爆。

### 3.9 `audit.py` — 42 行，但每次写操作都要过

```python
with self._lock:
    self.tail.append(event)                     # 内存环形缓冲（最近 500 条，给 /audit）
    if self.path:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
```

事件类型：`nlu` / `risk` / `idempotent_replay` / `approval_required` / `tool_call` / `verify` /
`approval_done` / `approval_rejected` / `agent_error`。

**为什么文件写失败要 `except OSError: pass`？**
审计日志不能成为业务可用性的单点。磁盘满时应该报警，但不该让一次调拨失败。
（反过来说：生产环境这里应该投递到 Kafka/日志服务，而不是本地文件。）

### 3.10 `agent.py` — 编排层（449 行，最需要读懂的一个）

#### `handle()` 的四步

```python
def handle(self, text, session_id="default", operator="u1001", role=config.DEFAULT_ROLE):
    session = self.memory.get(session_id)
    parsed = self._continue_pending(session, nlu.parse(text, self.store))   # ① 合并上一轮
    self.audit.write("nlu", ...)                                           # ② 留痕
    if self.model is None and (parsed.intent is Intent.UNKNOWN or parsed.missing):
        ... return self._finish(..., "clarify", ...)                       # ③ 无法解析且无模型
    if parsed.intent is Intent.UNKNOWN or parsed.missing:
        return self._run_agent(...)                                        # ④ 慢路径
    return self._run_rule(...)                                             # ⑤ 快路径
```

#### `_invoke()`：规则路径如何复用 LangChain 工具

```python
def _invoke(self, ctx, intent, slots):
    tool_name = TOOL_BY_INTENT[intent]
    lc_tool = next(t for t in build_tools(ctx) if t.name == tool_name)
    params = {k: slots[k] for k in TOOL_PARAMS.get(intent, ()) if slots.get(k) is not None}
    return json.loads(lc_tool.invoke(params))
```

`TOOL_PARAMS` 是**参数白名单**：

```python
TOOL_PARAMS = {
    Intent.TRANSFER: ("sku", "from_wh", "to_wh", "qty", "batch"),
    ...
}
```

为什么需要它？规则解析出来的 `slots` 里可能有 `due_in_days`、`warehouse`（调拨时冗余）这类
工具 schema 里没有的字段。不过滤就 `invoke()`，pydantic 会直接抛 `unexpected keyword argument`。

#### `_run_agent()`：慢路径的三个保护

```python
try:
    graph = create_agent(self.model, build_tools(ctx), system_prompt=SYSTEM_PROMPT)
    result = graph.invoke({"messages": [("user", text)]})
except Exception as exc:                       # ① 网关挂了不能拖垮业务
    ... 降级为反问 ...

for message in reversed(result["messages"]):   # ② 从后往前找 ToolMessage
    if isinstance(message, ToolMessage):
        payload = json.loads(_text_of(message)); break

if payload is None:                            # ③ 模型没调工具，把它的话当追问
    return self._finish(..., "clarify", _text_of(result["messages"][-1]) ...)
```

`SYSTEM_PROMPT` 的五条硬规则值得逐条读——它们是"提示词层面的安全边界"：

```
1. 库存事实只能来自工具返回，禁止自行计算或编造库存数字。
2. 用户指令缺少必要参数时，直接向用户追问缺什么，禁止编造参数。
3. 工具返回 status=blocked 或 need_approval 时，把 reasons 原样告知用户，禁止重试或换工具绕过。
4. 一次只调用一个工具，拿到结果即停止，不要连环调用。
5. 仓库编码固定为 WH-A / WH-B / WH-C；商品传 SKU 编码或名称均可。
```

> 第 3 条是在防"模型自主绕过闸门"：它完全可能被用户说服"再试一次 A仓→A仓"。
> 但即便它真的试了，闸门依然会拦——提示词是第一道，代码是最后一道。

#### `approve()`：审批通过 ≠ 放行

```python
# 审批通过 ≠ 放行一切：库存可能已被搬走，按最高配额复核一次
recheck = self.gate.precheck(ParsedIntent(intent=intent, slots=slots), "admin")
if recheck.decision is Decision.REJECT:
    self.store.close_ticket(ticket_id, "rejected", approver)
    return self._finish(..., "rejected", "审批时复核未通过，工单已关闭：\n...")
```

注意 `"admin"` 这个角色：复核的目的是**只查库存和参数合法性，不再查配额**——否则主管审批 600 箱时
会因为"600 > 主管上限 500"再次卡住，工单永远批不掉。

然后 `_report` 走同一条出口，最后：

```python
self.store.close_ticket(ticket_id, "approved" if result["status"] == "ok" else "failed", approver)
result["reply"] = f"[审批通过 · {approver}] " + result["reply"]
```

#### `_finish()`：唯一收口

```python
def _finish(self, session, text, parsed, status, reply, *, path, ...):
    session.touch(text, reply, parsed.intent.value)
    session.last_slots = dict(parsed.slots)
    self.store.autosave()      # 历史在 touch 之后才产生，这里补一次落盘
    return {"status": status, "reply": reply, "session_id": ..., "intent": ...,
            "slots": ..., "plan": ..., "path": path, "risk": risk,
            "results": results, "verify": verify, "ticket_id": ticket_id,
            "replayed": status == "replayed" or ...}
```

两个细节：

- `store.autosave()` 必须在 `touch()` **之后**。工具执行时的落盘发生在 `touch` 之前，本轮对话
  还没进快照——这也是之前一个持久化 bug 的根因（见 §5.4）。
- 返回体里的 `replayed` 是**冗余字段**：兼容老前端，同时覆盖"顶层 status 是 replayed"和
  "工具层是 replayed 但顶层被映射"两种情况。

### 3.11 `app.py` — 接入层（188 行）

结构极简，只做四件事：

```python
@asynccontextmanager
async def lifespan(application):
    from .agent import build_store
    application.state.agent = CargoAgentLC(store=build_store(),
                                           audit_path=os.getenv("AUDIT_PATH", "data/audit.jsonl") or None)
    yield
```

**Agent 单例挂在 `app.state` 上**，而不是模块级变量：多个 worker 各自持有一份，测试里也能重复启停。
`build_store()` 在这一刻才读 `DB_URL`——所以环境变量必须在进程启动前设好。

全局异常兜底：

```python
@app.exception_handler(Exception)
async def on_unhandled(request, exc):
    return JSONResponse(status_code=500, content={
        "status": "error",
        "reply": f"服务内部错误：{type(exc).__name__}。操作未生效，请稍后重试或联系管理员。"})
```

**统一返回结构**是这个项目能有一个"什么都不用改"的前端的原因：不管成功、失败、异常，
前端拿到的都是 `{status, reply, ...}`。

`/tools` 端点把工具 schema 直接暴露出来：

```python
schema = t.args_schema.model_json_schema()
out.append({"name": t.name, "description": t.description,
            "params": schema.get("properties", {}), "required": schema.get("required", [])})
```

用途有两个：调试时看模型到底"看到"了什么；将来做前端动态表单时，不用再手抄一遍参数定义。

### 3.12 `llm_factory.py` / `main.py` / `run_server.py`

- **`build_chat_model()`**：从 `.env` 或进程环境读取 `DEEPSEEK_API_KEY` / `LLM_API_KEY` / `OPENAI_API_KEY`；
  项目默认接入 DeepSeek V4.1 Flash（API 模型标识 `deepseek-flash`）。没有密钥时返回 `None`，
  进入"纯规则模式"；`temperature=0` + `timeout=30`，也可通过 `LLM_BASE_URL` / `LLM_MODEL` 接入其他兼容网关。
- **`main.py`**：6 个演示场景，和手写版一一对应（查询 / 缺槽位 / 幂等 / 超配额 / 硬阻断 / 风险扫描），
  方便两个实现横向比对行为是否一致。
- **`run_server.py`**：只是 `uvicorn.run()` 的参数封装，加 `--reload` 时注意它会起 reloader 子进程，
  `app.state` 会被重建（内存版数据会重置，PG 版不受影响）。

---

## 4. 一个调拨例子的字段流转

以 `从A仓调30箱牛奶到B仓`（仓管员角色，A仓可用 820）为例：

| 阶段 | 产物 | 实际值 |
|---|---|---|
| 规则解析 | `ParsedIntent` | `intent=transfer, slots={sku:SKU-1001, from_wh:WH-A, to_wh:WH-B, qty:30}, missing=[]` |
| 路由 | `path` | `rule`（槽位齐全，不进模型） |
| 工具入参 | `params` | 同上，经 `_sku`/`_norm_wh` 归一 |
| 幂等 | `fp` / `key` | `a1b2c3d4e5f6` / `s1:a1b2c3d4e5f6` |
| 闸门 | `RiskDecision` | `allow`；checks 含`商品存在性/仓库合法性/数量合法性/库存充足性/角色配额/金额阈值`，另有 warn`效期优先`（M2409 剩 9 天） |
| 执行 | `data` | `order_no=TR202611110001`、`allocation=[{batch:M2409,qty:30}]`、`from_before=820, from_after=790, to_before=120, to_after=150` |
| 回读 | `verify` | `passed=True`；调出仓扣减 ✓、调入仓增加 ✓、批次分配守恒 ✓ |
| 落盘 | `idem` / `snapshot` | 幂等缓存写入；JSON 快照或 PG 事务提交 |
| 渲染 | `reply` | 「调拨完成：全脂牛奶 × 30 箱 / A仓 820 → 790 / B仓 120 → 150 / 批次分配：M2409 × 30（FEFO）/ 单据号：TR202611110001 / 回读校验：通过」 |

---

## 5. 九个踩过的坑（都已修，但很容易改回去）

### 5.1 幂等指纹里多写一个字段，幂等就失效

补槽位时把 `warehouse` 也写进了 slots（"从A仓调"里的 A 仓既是 `from_wh` 也可能被当成 `warehouse`）。
结果：补槽前指纹含 `warehouse=null`，补槽后含 `warehouse=WH-A`，两次算出不同 key，幂等直接失效。

修法两处：`nlu._extract` 里 TRANSFER 不写 `warehouse`；`fingerprint()` 里 TRANSFER 强制忽略它。
**双保险**，因为任一单点都可能被后来的改动破坏。

### 5.2 审批通过 ≠ 放行

等待审批的几分钟里，库存可能已被别人搬走。若 `approve()` 直接执行，就会在闸门之外完成一次超卖。
修法：审批时用 `admin` 角色重跑 `precheck`，库存不足则关闭工单并说明原因。
测试 `test_approval_does_not_rerun_when_stock_changed` 专门钉住这个行为。

### 5.3 临期预警里出现 `qty=0` 的幽灵批次

调拨把源仓批次扣到 0，行还留在 `_lines` 里。不过滤就会告警"0 箱牛奶还剩 9 天过期"。
修法：`stock_alert` 里 `if line.qty <= 0: continue`；`/stock` 接口也做了同样的过滤。

### 5.4 会话历史漏进快照

`session.touch()`（写历史）发生在工具执行**之后**，而快照在工具执行时落盘——本轮对话永远差一拍。
修法：`_finish()` 里 `touch()` 之后再 `autosave()`。这类 bug 单测很难发现，只有真重启才暴露。

### 5.5 快照恢复的序列号 off-by-one

`itertools.count(max(len(self.moves), 1))` → 恢复后第一张单据号与已有单据重号。
修法：`count(len(...) + 1)`。凡是"从集合长度推导下一个 ID"的地方都要警惕这个错。

### 5.6 事务内用另一个连接读数据

`apply_transfer` 里调 `self.total()`，它从池里另取连接，读不到当前事务未提交的扣减 →
`from_after` 永远等于 `from_before`，回读校验 100% 失败。
修法：`_total_on(conn, ...)`，全程复用同一连接。

### 5.7 事务内再申请池连接 → 死锁

`next_no()` 同样另取连接。事务持有连接 A，又申请连接 B；池上限 8，并发 8 时就自锁。
修法：`_order_no_on(conn, prefix)`。

### 5.8 psycopg3 无法推断 `%s IS NULL` 的类型

```sql
WHERE (%s IS NULL OR sku = %s)      -- 报 IndeterminateDatatype
WHERE (%s::text IS NULL OR sku = %s) -- 正确
```

PG 需要知道参数类型才能规划计划；传 `None` 时无从推断，必须显式转换。

### 5.9 幂等命中被映射成 `ok`

LC 版早期把 `status="replayed"` 映射成顶层 `ok`，调用方无法区分"真执行"和"重放跳过"——
而这恰恰是幂等最重要的信号。修法：`_report` 里单独映射为 `replayed`，并保留 `replayed: true` 冗余字段。

---

## 6. 四条不能破的不变量

改代码前请先确认下面四条是否还在。它们不是风格偏好，是正确性前提。

| # | 不变量 | 破坏后果 | 守护位置 |
|---|---|---|---|
| 1 | 库存只能由 `apply_*` 在锁/事务内改 | 账实不符，且无报错 | `store.py` / `pg_store.py` |
| 2 | 所有写操作必须过 `_guarded_write` | 出现绕过闸门和幂等的后门 | `tools.py` |
| 3 | 每次写后必须 `verify_write` 回读 | 静默错账 | `_guarded_write` 第 ④ 步 |
| 4 | 回复由确定性模板渲染，模型不自由发挥 | 无法回归测试、审计口径漂移 | `agent._report` |

---

## 7. 三条阅读路线

**15 分钟（只想知道它怎么跑）**
`README.md` → `tools.py::_guarded_write`（80 行）→ 跑 `python main.py` 看 6 个场景输出。

**1 小时（要接手维护）**
按 §2 的十步顺序读：`app.py:106` → `agent.py:93` → `nlu.py:108` → `risk.py:22` →
`tools.py:83` → `store.py:266` → `agent.py:214`。
再读 `tests/test_lc_flow.py`，它把每个业务断言写成了可执行的规格。

**半天（要改成生产系统）**
`pg_store.py` 全文 + §5.6/5.7/5.8 三个事务坑 + `README.md` 的上线 checklist。

---

## 8. 扩展指南

### 8.1 加一个新工具（例如"报损"）

需要改 4 个地方，缺一不可：

1. `models.py`：`Intent` 加 `SCRAP = "scrap"`
2. `nlu.py`：`INTENT_RULES` 加关键词、`REQUIRED_SLOTS` 加必填槽位
3. `risk.py`：`WRITE_INTENTS` 加进去（否则闸门对它会直接放行）
4. `tools.py`：`@tool` 定义 + `args_schema` + 走 `_guarded_write`；同步更新 `TOOL_BY_INTENT`
5. `agent.py`：`TOOL_PARAMS` 加参数白名单、`_format_ok` 加渲染分支

> 第 3 步最容易漏。漏了不会报错，只是这个动作完全不受风险控制——最难发现的一类问题。

### 8.2 接真实 WMS

保持 `Store` 的公开方法签名不变，实现一个 `WmsStore`：

```python
class WmsStore:
    def apply_transfer(self, *, sku, from_wh, to_wh, qty, operator, idem_key, batch=None):
        resp = wms_client.post("/transfer", json={..., "idempotency_key": idem_key})
        return {...}   # 必须包含 order_no / allocation / from_before / from_after
```

然后在 `build_store()` 里按 `WMS_BASE_URL` 分支。`tools.py`、`risk.py`、`agent.py` 一行不用改。
注意：`idem_key` 一定要透传给 WMS——本地幂等只能防重复点击，防不了"服务重启后上游重试"。

### 8.3 加鉴权

当前 HTTP 层已经使用 `auth.py`：

- 员工和主管分别通过 `EMPLOYEE_PASSWORD`、`SUPERVISOR_PASSWORD` 登录；
- 密码使用 `secrets.compare_digest()` 比较；
- 登录后设置 HMAC 签名的 `cargo_session` Cookie；
- 业务 API 从 Session 读取角色，拒绝请求体中的 `role`、`operator` 和 `approver`；
- 审批接口额外要求服务器 Session 角色为 `supervisor`；
- 写请求校验 `Origin`，Cookie 使用 `HttpOnly` 和 `SameSite=Lax`；
- 同一客户端 IP 每分钟最多 5 次失败登录。

`agent.handle()` 和内部审批方法仍保留 `operator` / `role` 参数，供命令行和内部调用使用；
HTTP 接入层负责把不可信的浏览器身份转换为服务器验证后的身份。

---

## 9. 已知取舍（不是 bug，但要知道）

1. **会话历史全量重写**：`PgStore.autosave()` 每轮 `DELETE FROM sessions` 再全量插入。
   会话数上千后会变慢，正解是按 `session_id` 增量 upsert。
2. **审计日志在本地文件**：多副本部署时每个实例写各自的文件，无法统一检索。
3. **`Store` 的 `_autosave` 是全量快照**：写一次落一次整盘 JSON，库存行上万后开销明显，
   那时应该直接用 PG 版。

---

## 10. 一句话总结每个文件

| 文件 | 一句话 |
|---|---|
| `models.py` | 定义这套系统能说的所有"词" |
| `config.py` | 所有阈值，运营改这里 |
| `nlu.py` | 正则把中文变成结构化槽位，不花一分钱 token |
| `risk.py` | 执行前拦三档，执行后对一次账 |
| `store.py` | 内存台账，锁内改账，可选 JSON 落盘 |
| `pg_store.py` | 同一本账，换成行锁事务，能多实例跑 |
| `tools.py` | 6 个业务动作 + 唯一写入咽喉 |
| `memory.py` | 记住上一轮缺什么参数，防 5 分钟内连点 |
| `audit.py` | 每一步都留痕，42 行不含糊 |
| `agent.py` | 决定走快路径还是模型，然后把结果翻译成人话 |
| `app.py` | 协议转换，不做业务判断 |
| `llm_factory.py` | 有 key 就给模型，没有就纯规则，两条路都能跑 |
