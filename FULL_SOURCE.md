# 货物管理多 Agent · 全量源码合集

> 生成时间：2026-12-09 17:40　|　文件 36 个　|　代码 7,885 行
>
> 本文档按「阅读顺序」而非目录顺序编排：先看入口，再看配置与模型，
> 然后数据层、能力层、编排层、接入层，最后是工程配置与测试。
>
> 不收录运行时产物（`data/audit.jsonl`、`data/snapshot.json`、`__pycache__`），
> 它们不是代码。逐模块讲解见 `CODE_GUIDE.md`。

## 目录


**入口层** — 两个启动入口：命令行演示与 HTTP 服务

- `01` main.py — CLI 入口：6 个演示场景 + 交互对话
- `02` run_server.py — uvicorn 启动器，支持 --host / --port / --reload

**配置与领域模型** — 零依赖的词汇表与全部业务阈值

- `03` cargo_agent_lc/config.py — 安全库存、角色配额、效期窗口、内存上限
- `04` cargo_agent_lc/models.py — Intent / StockLine / ParsedIntent / RiskDecision 等
- `05` cargo_agent_lc/seed_data.py — 多品类演示商品与大规模库存种子

**数据层** — 库存台账的两个实现：内存版与 PostgreSQL 版，接口完全一致

- `06` cargo_agent_lc/store.py — 内存台账 + JSON 快照，锁内完成校验与扣减
- `07` cargo_agent_lc/pg_store.py — PostgreSQL 台账，行锁事务 + 原子序列号

**能力层** — 6 个 LangChain 工具与唯一写入咽喉

- `08` cargo_agent_lc/tools.py — @tool 定义 + _guarded_write（幂等/闸门/回读）

**编排层** — 主管分派 → 业务提案 → 风控 → 执行 → 渲染

- `09` cargo_agent_lc/risk.py — 三层前置闸门 + 执行后回读校验
- `10` cargo_agent_lc/nlu.py — 规则意图分类与槽位抽取（不调模型）
- `11` cargo_agent_lc/memory.py — 会话态、待补槽位、幂等指纹，LRU 淘汰
- `12` cargo_agent_lc/knowledge.py — 本地 RAG 文档切分、BM25 检索和来源引用
- `13` cargo_agent_lc/multi_agent.py — 多 Agent 注册、权限、提案、风控与 trace
- `14` cargo_agent_lc/agent.py — 多 Agent 入口、结果渲染、审批续跑

**接入层** — HTTP 协议转换与 Web 前端

- `15` cargo_agent_lc/__init__.py — 包导出
- `16` cargo_agent_lc/auth.py — 密码登录、签名 Session、角色和失败限流
- `17` cargo_agent_lc/app.py — FastAPI 认证路由、业务 API 和全局异常兜底
- `18` static/index.html — Web 聊天前端（单文件，零外部依赖）
- `19` static/login.html — 密码登录页面（单文件，零外部依赖）

**工程配置** — 依赖、环境变量样例、忽略规则

- `20` requirements.txt — Python 依赖
- `21` requirements-dev.txt — 测试依赖
- `22` .env.example — 环境变量样例（DB_URL / LLM_* / 审计与快照）
- `23` .gitignore — 忽略规则

**测试** — 领域、Agent 边界、持久化、并发、HTTP 与 PostgreSQL

- `24` tests/test_auth.py — 密码登录、Session、角色权限、CSRF 和限流
- `25` tests/test_knowledge.py — RAG 检索、知识 Agent 路由和 HTTP 权限
- `26` tests/test_lc_flow.py — 领域行为 + agent 图离线验证（假模型）
- `27` tests/test_optimizations.py — 持久化、内存上限、并发安全、HTTP 层
- `28` tests/test_direct_execution.py — 模块直接运行与编码兼容
- `29` tests/test_pg_store.py — PostgreSQL 数据层（库不可达时自动跳过）

**验收程序** — 独立运行的项目验收测试器

- `30` acceptance_test.py — 业务、Agent 边界与在线服务验收

**知识库** — 本地 RAG 文档语料

- `31` knowledge/仓储操作规范.md — 库存查询、入出调盘和 FEFO 规则
- `32` knowledge/审批与安全规则.md — 角色、审批、幂等和安全边界
- `33` knowledge/系统使用说明.md — 登录、业务操作和 trace 使用方式
- `34` knowledge/常见问题.md — 常见异常与规则问答

**附录：项目说明** — README 全文（安装、接口、上线 checklist）

- `35` README.md — 项目说明与使用方式
- `36` MULTI_AGENT_DESIGN.md — 多 Agent 需求、权限与验收标准

## 文件索引

| # | 文件 | 行数 | 说明 |
|---|---|---|---|
| 01 | `main.py` | 131 | CLI 入口：6 个演示场景 + 交互对话 |
| 02 | `run_server.py` | 28 | uvicorn 启动器，支持 --host / --port / --reload |
| 03 | `cargo_agent_lc/config.py` | 58 | 安全库存、角色配额、效期窗口、内存上限 |
| 04 | `cargo_agent_lc/models.py` | 169 | Intent / StockLine / ParsedIntent / RiskDecision 等 |
| 05 | `cargo_agent_lc/seed_data.py` | 211 | 多品类演示商品与大规模库存种子 |
| 06 | `cargo_agent_lc/store.py` | 451 | 内存台账 + JSON 快照，锁内完成校验与扣减 |
| 07 | `cargo_agent_lc/pg_store.py` | 493 | PostgreSQL 台账，行锁事务 + 原子序列号 |
| 08 | `cargo_agent_lc/tools.py` | 349 | @tool 定义 + _guarded_write（幂等/闸门/回读） |
| 09 | `cargo_agent_lc/risk.py` | 190 | 三层前置闸门 + 执行后回读校验 |
| 10 | `cargo_agent_lc/nlu.py` | 152 | 规则意图分类与槽位抽取（不调模型） |
| 11 | `cargo_agent_lc/memory.py` | 117 | 会话态、待补槽位、幂等指纹，LRU 淘汰 |
| 12 | `cargo_agent_lc/knowledge.py` | 276 | 本地 RAG 文档切分、BM25 检索和来源引用 |
| 13 | `cargo_agent_lc/multi_agent.py` | 706 | 多 Agent 注册、权限、提案、风控与 trace |
| 14 | `cargo_agent_lc/agent.py` | 557 | 多 Agent 入口、结果渲染、审批续跑 |
| 15 | `cargo_agent_lc/__init__.py` | 27 | 包导出 |
| 16 | `cargo_agent_lc/auth.py` | 213 | 密码登录、签名 Session、角色和失败限流 |
| 17 | `cargo_agent_lc/app.py` | 541 | FastAPI 认证路由、业务 API 和全局异常兜底 |
| 18 | `static/index.html` | 835 | Web 聊天前端（单文件，零外部依赖） |
| 19 | `static/login.html` | 238 | 密码登录页面（单文件，零外部依赖） |
| 20 | `requirements.txt` | 11 | Python 依赖 |
| 21 | `requirements-dev.txt` | 5 | 测试依赖 |
| 22 | `.env.example` | 25 | 环境变量样例（DB_URL / LLM_* / 审计与快照） |
| 23 | `.gitignore` | 17 | 忽略规则 |
| 24 | `tests/test_auth.py` | 244 | 密码登录、Session、角色权限、CSRF 和限流 |
| 25 | `tests/test_knowledge.py` | 132 | RAG 检索、知识 Agent 路由和 HTTP 权限 |
| 26 | `tests/test_lc_flow.py` | 326 | 领域行为 + agent 图离线验证（假模型） |
| 27 | `tests/test_optimizations.py` | 276 | 持久化、内存上限、并发安全、HTTP 层 |
| 28 | `tests/test_direct_execution.py` | 58 | 模块直接运行与编码兼容 |
| 29 | `tests/test_pg_store.py` | 131 | PostgreSQL 数据层（库不可达时自动跳过） |
| 30 | `acceptance_test.py` | 385 | 业务、Agent 边界与在线服务验收 |
| 31 | `knowledge/仓储操作规范.md` | 29 | 库存查询、入出调盘和 FEFO 规则 |
| 32 | `knowledge/审批与安全规则.md` | 25 | 角色、审批、幂等和安全边界 |
| 33 | `knowledge/系统使用说明.md` | 25 | 登录、业务操作和 trace 使用方式 |
| 34 | `knowledge/常见问题.md` | 21 | 常见异常与规则问答 |
| 35 | `README.md` | 287 | 项目说明与使用方式 |
| 36 | `MULTI_AGENT_DESIGN.md` | 146 | 多 Agent 需求、权限与验收标准 |
| | **合计** | **7,885** | 36 个文件 |


## 入口层

_两个启动入口：命令行演示与 HTTP 服务_

### 01. `main.py`

CLI 入口：6 个演示场景 + 交互对话　（131 行）

````python
"""命令行入口：与手写版相同的 6 个场景，便于两个实现横向对比。

    python main.py          # 跑演示（无 API key 时走规则快路径）
    python main.py --chat   # 交互式对话
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cargo_agent_lc import CargoAgentLC, Store, WAREHOUSES, harden_console  # noqa: E402

LINE = "─" * 68


def banner(index: str, title: str) -> None:
    print(f"\n{LINE}\n 场景 {index}｜{title}\n{LINE}")


def indent(text: str, pad: str = "        ") -> str:
    return "\n".join(pad + line if line.strip() else line for line in text.splitlines())


def show(user_text: str, result: dict) -> None:
    print(f"用户：{user_text}")
    print(f"状态：{result['status']}   意图：{result['intent']}   路径：{result['path']}")
    if result.get("slots"):
        print(f"槽位：{result['slots']}")
    print("回复：")
    print(indent(result["reply"]))


def snapshot(store: Store) -> str:
    parts = []
    for sku in ("SKU-1001", "SKU-1002", "SKU-1003"):
        info = store.sku_info(sku)
        nums = " ".join(f"{WAREHOUSES[wh].split(' ')[0]}={store.total(sku, wh)}" for wh in WAREHOUSES)
        parts.append(f"  {info.name:<18}{nums}")
    return "当前库存快照：\n" + "\n".join(parts)


def run_demo() -> None:
    agent = CargoAgentLC(audit_path="data/audit.jsonl")
    print(f"模型：{agent.llm_name}" + ("（未配置 key，全部走规则快路径）" if agent.model is None else "（LangChain agent 图已就绪）"))

    banner("1", "只读查询：不触发任何闸门")
    show("查一下A仓的牛奶还有多少", agent.handle("查一下A仓的牛奶还有多少", "s1"))

    banner("2", "槽位缺失：先反问，不猜")
    r = agent.handle("调60箱牛奶到B仓", "s2")
    show("调60箱牛奶到B仓", r)
    print("\n用户补充：从A仓")
    r = agent.handle("从A仓", "s2")
    show("从A仓", r)
    print(snapshot(agent.store))

    banner("3", "幂等：同一指令 5 分钟内重复提交，不重复扣减")
    before = agent.store.total("SKU-1001", "WH-A")
    r = agent.handle("从A仓调60箱牛奶到B仓", "s2")
    after = agent.store.total("SKU-1001", "WH-A")
    show("从A仓调60箱牛奶到B仓（重复提交）", r)
    print(f"→ A仓库存 {before} → {after}，{'未发生二次扣减 √' if before == after else '发生二次扣减 ×'}")

    banner("4", "超配额：转人工审批，审批后自动续跑")
    r = agent.handle("从A仓调600箱牛奶到B仓", "s4", operator="u1001", role="warehouse_keeper")
    show("从A仓调600箱牛奶到B仓", r)
    ticket = r["ticket_id"]
    print(f"\n[审批台] 张主管（supervisor）审批工单 {ticket}")
    r = agent.approve(ticket, approver="张主管", role="supervisor")
    print("用户：审批通过")
    print(f"状态：{r['status']}")
    print("回复：")
    print(indent(r["reply"]))

    banner("5", "硬阻断：库存不足，执行必然失败，直接拦下")
    before = agent.store.total("SKU-1001", "WH-A")
    r = agent.handle("从A仓出库900箱牛奶", "s5")
    after = agent.store.total("SKU-1001", "WH-A")
    show("从A仓出库900箱牛奶", r)
    print(f"→ A仓库存 {before} → {after}，{'未发生变动 √' if before == after else '异常变动 ×'}")

    banner("6", "风险扫描：临期 + 低于安全库存")
    show("哪些货快过期了", agent.handle("哪些货快过期了", "s6"))

    print(f"\n{LINE}")
    print(snapshot(agent.store))
    print(f"\n审计日志：data/audit.jsonl（{len(agent.audit.tail)} 条事件）")
    print(f"{LINE}\n")


def run_chat() -> None:
    agent = CargoAgentLC(audit_path="data/audit.jsonl")
    print(f"货物管理 Agent（LangChain）已就绪（{agent.llm_name}）。输入 exit 退出。")
    session, operator, role = "cli", "u1001", "warehouse_keeper"
    while True:
        try:
            text = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.lower() in {"exit", "quit", "q"}:
            break
        if text.startswith("/approve "):
            result = agent.approve(text.split(maxsplit=1)[1], "cli-manager", "supervisor")
        elif text.startswith("/as "):
            role = text.split(maxsplit=1)[1].strip()
            print(f"[切换角色] {role}")
            continue
        else:
            result = agent.handle(text, session, operator, role)
        print(f"[{result['status']}|{result['path']}] {result['reply']}")


def main() -> None:
    harden_console()
    parser = argparse.ArgumentParser(description="货物管理 Agent（LangChain 版）")
    parser.add_argument("--chat", action="store_true", help="交互式对话模式")
    args = parser.parse_args()
    if args.chat:
        run_chat()
    else:
        run_demo()


if __name__ == "__main__":
    main()
````

### 02. `run_server.py`

uvicorn 启动器，支持 --host / --port / --reload　（28 行）

````python
"""启动开发服务器：python run_server.py（默认 127.0.0.1:8000）

    python run_server.py                  # 默认端口
    python run_server.py --port 9000      # 指定端口
    python run_server.py --host 0.0.0.0   # 局域网可访问
"""
from __future__ import annotations

import argparse

import uvicorn

from cargo_agent_lc import harden_console


def main() -> None:
    harden_console()
    parser = argparse.ArgumentParser(description="货物管理 Agent FastAPI 服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="开发热重载")
    args = parser.parse_args()
    uvicorn.run("cargo_agent_lc.app:app", host=args.host, port=args.port,
                reload=args.reload)


if __name__ == "__main__":
    main()
````


## 配置与领域模型

_零依赖的词汇表与全部业务阈值_

### 03. `cargo_agent_lc/config.py`

安全库存、角色配额、效期窗口、内存上限　（58 行）

````python
"""业务阈值与策略配置。所有"拍脑袋"的数字集中在这里，方便运营调参。"""
from __future__ import annotations

from pathlib import Path

# 本地开发从项目根目录的 .env 读取配置；已存在的进程环境变量优先。
# .env 已被 .gitignore 排除，密钥不要写入源码或示例文件。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:  # 未安装 python-dotenv 时仍支持系统环境变量
    pass

# 安全库存：低于该值的 SKU/仓 组合进入补货预警
SAFETY_STOCK: dict[str, int] = {
    "SKU-1001": 100,
    "SKU-1002": 50,
    "SKU-1003": 200,
    "SKU-1004": 40,
    "SKU-1005": 80,
    "SKU-1006": 300,
    "SKU-1007": 120,
    "SKU-1008": 60,
    "SKU-1009": 60,
    "SKU-1010": 100,
    "SKU-1011": 150,
    "SKU-1012": 50,
}
# 未单独配置阈值的新增 SKU 使用统一安全线，避免新增商品绕过低库存预警。
DEFAULT_SAFETY_STOCK = 100

# 效期预警窗口（天）
EXPIRY_WARN_DAYS = 30
# 临期批次优先出库的强提醒窗口（天）
EXPIRY_URGENT_DAYS = 10

# 角色配额：单笔写操作的上限，超过则转人工审批
ROLE_LIMITS: dict[str, dict] = {
    "warehouse_keeper": {"qty": 100, "value": 10_000.0, "can_approve": False},
    "supervisor": {"qty": 500, "value": 50_000.0, "can_approve": True},
    "admin": {"qty": 10**9, "value": 10**12, "can_approve": True},
}
DEFAULT_ROLE = "warehouse_keeper"

# 幂等去重窗口（秒）：窗口内重复提交同一动作视为连点，返回首次结果
IDEM_WINDOW_SECONDS = 300

# 幂等缓存上限（条）：超出按 FIFO 淘汰，防止长期运行内存泄漏
IDEM_MAX_ENTRIES = 2000
# 出入库流水保留上限（条）
MOVES_MAX_ENTRIES = 5000
# 会话上限（个）：超出按 LRU 淘汰最久未活跃的会话
SESSION_MAX_ENTRIES = 256

# 允许跨仓调拨的品类（有些品类禁止跨仓调拨，例如冷链）
TRANSFER_BLOCKED_CATEGORIES: tuple[str, ...] = ()
````

### 04. `cargo_agent_lc/models.py`

Intent / StockLine / ParsedIntent / RiskDecision 等　（169 行）

````python
"""领域模型与基础类型。这一层不依赖任何外部库，也不依赖 Agent。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any, Callable


class Intent(str, Enum):
    QUERY_STOCK = "query_stock"
    INBOUND = "inbound"
    OUTBOUND = "outbound"
    TRANSFER = "transfer"
    STOCKTAKE = "stocktake"
    ALERT = "alert"
    KNOWLEDGE = "knowledge"
    UNKNOWN = "unknown"


class ToolKind(str, Enum):
    READ = "read"
    WRITE = "write"


class Decision(str, Enum):
    ALLOW = "allow"
    NEED_APPROVAL = "need_approval"
    REJECT = "reject"


@dataclass(frozen=True)
class SkuInfo:
    sku: str
    name: str
    unit: str
    unit_price: float
    category: str
    aliases: tuple[str, ...] = ()

    def match_terms(self) -> tuple[str, ...]:
        return (self.name,) + tuple(self.aliases)


@dataclass
class StockLine:
    sku: str
    warehouse: str
    batch: str
    qty: int
    prod_date: date | None = None
    exp_date: date | None = None

    def days_to_expire(self, today: date | None = None) -> int | None:
        if self.exp_date is None:
            return None
        return (self.exp_date - (today or date.today())).days


@dataclass
class MoveRecord:
    move_id: str
    order_no: str
    kind: str
    sku: str
    batch: str
    from_wh: str
    to_wh: str
    qty: int
    operator: str
    at: str
    idem_key: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "move_id": self.move_id,
            "order_no": self.order_no,
            "kind": self.kind,
            "sku": self.sku,
            "batch": self.batch,
            "from": self.from_wh,
            "to": self.to_wh,
            "qty": self.qty,
            "operator": self.operator,
            "at": self.at,
        }


@dataclass
class ToolResult:
    tool: str
    ok: bool
    kind: str = ToolKind.READ.value
    data: Any = None
    error: str | None = None
    elapsed_ms: float = 0.0
    replayed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "kind": self.kind,
            "data": self.data,
            "error": self.error,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "replayed": self.replayed,
        }


@dataclass
class RiskCheck:
    name: str
    passed: bool
    level: str  # info / warn / block
    detail: str


@dataclass
class RiskDecision:
    decision: Decision
    reasons: list[str] = field(default_factory=list)
    checks: list[RiskCheck] = field(default_factory=list)
    ticket_id: str | None = None

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ALLOW

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "reasons": self.reasons,
            "ticket_id": self.ticket_id,
            "checks": [
                {"name": c.name, "passed": c.passed, "level": c.level, "detail": c.detail}
                for c in self.checks
            ],
        }


@dataclass
class ParsedIntent:
    intent: Intent
    slots: dict[str, Any]
    missing: list[str] = field(default_factory=list)
    confidence: float = 0.5
    source: str = "rule"
    raw: str = ""
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent.value,
            "slots": self.slots,
            "missing": self.missing,
            "confidence": round(self.confidence, 2),
            "source": self.source,
        }


@dataclass
class ToolSpec:
    name: str
    description: str
    kind: ToolKind
    params: dict[str, str]
    func: Callable[..., Any]
    requires_approval: bool = False
````

### 05. `cargo_agent_lc/seed_data.py`

多品类演示商品与大规模库存种子　（211 行）

````python
"""演示用商品主数据与初始库存。

内存版和 PostgreSQL 版共用这里的数据，避免两套 seed 随时间漂移。
库存行格式：(sku, warehouse, batch, qty, days_to_expiry)。
"""
from __future__ import annotations

BASE_CATALOG: tuple[tuple[str, str, str, float, str, tuple[str, ...]], ...] = (
    ("SKU-1001", "全脂牛奶 250ml×24", "箱", 68.0, "乳制品",
     ("全脂牛奶", "牛奶", "鲜奶")),
    ("SKU-1002", "低脂酸奶 100g×12", "箱", 54.0, "乳制品",
     ("低脂酸奶", "酸奶")),
    ("SKU-1003", "抽纸 3层×24", "箱", 42.0, "纸品",
     ("抽纸", "纸巾", "面巾纸")),
    ("SKU-1004", "洗衣液 2kg×6", "箱", 96.0, "日化",
     ("洗衣液", "洗衣")),
    ("SKU-1005", "苏打饼干 400g×12", "箱", 58.0, "休闲食品",
     ("苏打饼干", "饼干")),
    ("SKU-1006", "天然矿泉水 550ml×24", "箱", 36.0, "饮料",
     ("矿泉水", "饮用水", "瓶装水")),
    ("SKU-1007", "红烧牛肉面 12桶", "箱", 48.0, "方便食品",
     ("红烧牛肉面", "方便面", "泡面", "牛肉面")),
    ("SKU-1008", "烘焙咖啡豆 1kg", "箱", 128.0, "饮品原料",
     ("咖啡豆", "咖啡")),
    ("SKU-1009", "柠檬洗洁精 1.5kg×8", "箱", 72.0, "日化",
     ("洗洁精", "洗涤剂")),
    ("SKU-1010", "USB-C 数据线 1m×20", "箱", 160.0, "数码配件",
     ("数据线", "USB-C", "type-c")),
    ("SKU-1011", "A4 复印纸 500张×5包", "箱", 135.0, "办公用品",
     ("A4纸", "复印纸", "打印纸")),
    ("SKU-1012", "一次性手套 100只×10盒", "箱", 88.0, "劳保用品",
     ("一次性手套", "手套", "丁腈手套")),
    ("SKU-1013", "即食燕麦片 1kg×8", "箱", 76.0, "谷物食品",
     ("燕麦片", "麦片", "燕麦")),
    ("SKU-1014", "特级初榨橄榄油 1L×6", "箱", 228.0, "粮油调味",
     ("橄榄油", "食用油")),
    ("SKU-1015", "酿造生抽酱油 1.9L×6", "箱", 96.0, "粮油调味",
     ("生抽", "酱油")),
    ("SKU-1016", "白砂糖 1kg×10", "箱", 62.0, "粮油调味",
     ("白砂糖", "白糖", "砂糖")),
    ("SKU-1017", "无糖绿茶饮料 500ml×15", "箱", 45.0, "饮料",
     ("绿茶饮料", "绿茶")),
    ("SKU-1018", "青柠气泡水 480ml×24", "箱", 58.0, "饮料",
     ("气泡水", "苏打水")),
    ("SKU-1019", "番茄意面酱 400g×12", "箱", 84.0, "粮油调味",
     ("意面酱", "番茄酱")),
    ("SKU-1020", "黑巧克力 100g×24", "箱", 168.0, "休闲食品",
     ("黑巧克力", "巧克力")),
    ("SKU-1021", "每日坚果 30g×20", "箱", 118.0, "休闲食品",
     ("每日坚果", "坚果")),
    ("SKU-1022", "速溶燕麦咖啡 18g×24", "箱", 92.0, "饮品原料",
     ("速溶咖啡", "燕麦咖啡")),
    ("SKU-1023", "蜂蜜柚子茶 1kg×6", "箱", 138.0, "饮品原料",
     ("柚子茶", "蜂蜜茶")),
    ("SKU-1024", "纯净水 5L×4", "箱", 32.0, "饮料",
     ("纯净水", "大桶水")),
    ("SKU-1025", "菌菇自热米饭 12盒", "箱", 108.0, "方便食品",
     ("自热米饭", "自热饭")),
    ("SKU-1026", "原味火腿肠 50g×40", "箱", 96.0, "方便食品",
     ("火腿肠", "香肠")),
    ("SKU-1027", "衣物柔顺剂 2kg×6", "箱", 78.0, "日化",
     ("柔顺剂", "衣物护理")),
    ("SKU-1028", "厨房油污清洁剂 500ml×12", "箱", 88.0, "日化",
     ("油污清洁剂", "厨房清洁剂")),
    ("SKU-1029", "含氟牙膏 120g×24", "箱", 72.0, "个护用品",
     ("含氟牙膏", "牙膏")),
    ("SKU-1030", "清爽洗发水 750ml×12", "箱", 168.0, "个护用品",
     ("洗发水", "洗发露")),
    ("SKU-1031", "植物香皂 100g×36", "箱", 60.0, "个护用品",
     ("香皂", "肥皂")),
    ("SKU-1032", "加厚垃圾袋 50L×10卷", "箱", 56.0, "日化",
     ("垃圾袋", "清洁袋")),
    ("SKU-1033", "一次性纸杯 200ml×40", "箱", 48.0, "纸品",
     ("纸杯", "一次性杯子")),
    ("SKU-1034", "厨房吸油纸 2卷×12", "箱", 72.0, "纸品",
     ("厨房纸", "吸油纸")),
    ("SKU-1035", "黑色签字笔 0.5mm×100", "箱", 110.0, "办公用品",
     ("签字笔", "中性笔", "黑笔")),
    ("SKU-1036", "透明文件袋 A4×50", "箱", 85.0, "办公用品",
     ("文件袋", "透明袋")),
    ("SKU-1037", "标准订书机 12个", "箱", 96.0, "办公用品",
     ("订书机", "订书器")),
    ("SKU-1038", "白板笔 10支×20", "箱", 95.0, "办公用品",
     ("白板笔", "马克笔")),
    ("SKU-1039", "65W 氮化镓充电器 20个", "箱", 420.0, "数码配件",
     ("充电器", "氮化镓充电器")),
    ("SKU-1040", "静音无线鼠标 20个", "箱", 360.0, "数码配件",
     ("无线鼠标", "鼠标")),
    ("SKU-1041", "七合一 USB 扩展坞 10个", "箱", 380.0, "数码配件",
     ("扩展坞", "USB扩展坞")),
    ("SKU-1042", "4K HDMI 线 2m×20", "箱", 220.0, "数码配件",
     ("HDMI线", "高清线")),
    ("SKU-1043", "一次性防护口罩 50只×20", "箱", 180.0, "劳保用品",
     ("防护口罩", "口罩")),
    ("SKU-1044", "高亮反光背心 50件", "箱", 95.0, "劳保用品",
     ("反光背心", "安全背心")),
    ("SKU-1045", "耐磨工作手套 120双", "箱", 168.0, "劳保用品",
     ("工作手套", "耐磨手套")),
    ("SKU-1046", "缓冲气泡膜 50m×12", "箱", 86.0, "包装耗材",
     ("气泡膜", "缓冲膜")),
    ("SKU-1047", "封箱胶带 48mm×36", "箱", 72.0, "包装耗材",
     ("封箱胶带", "透明胶带")),
    ("SKU-1048", "可降解购物袋 30个×20", "箱", 64.0, "包装耗材",
     ("购物袋", "环保袋")),
)


_BASE_SEED_LINES: tuple[tuple[str, str, str, int, int], ...] = (
    ("SKU-1001", "WH-A", "M2409", 320, 9),
    ("SKU-1001", "WH-A", "M2410", 500, 45),
    ("SKU-1001", "WH-B", "M2410", 120, 40),
    ("SKU-1002", "WH-A", "Y2411", 90, 5),
    ("SKU-1002", "WH-B", "Y2412", 60, 60),
    ("SKU-1003", "WH-A", "P2408", 800, 720),
    ("SKU-1003", "WH-B", "P2409", 150, 700),
    ("SKU-1004", "WH-A", "L2407", 150, 540),
    ("SKU-1005", "WH-A", "B2601", 240, 180),
    ("SKU-1005", "WH-B", "B2602", 160, 240),
    ("SKU-1006", "WH-A", "W2601", 900, 365),
    ("SKU-1006", "WH-B", "W2602", 720, 420),
    ("SKU-1006", "WH-C", "W2603", 1200, 500),
    ("SKU-1007", "WH-A", "N2601", 360, 75),
    ("SKU-1007", "WH-B", "N2602", 300, 120),
    ("SKU-1008", "WH-A", "C2601", 80, 210),
    ("SKU-1008", "WH-B", "C2602", 45, 260),
    ("SKU-1009", "WH-A", "D2601", 220, 540),
    ("SKU-1009", "WH-C", "D2602", 180, 620),
    ("SKU-1010", "WH-A", "U2601", 320, 720),
    ("SKU-1010", "WH-B", "U2602", 260, 720),
    ("SKU-1010", "WH-C", "U2603", 200, 720),
    ("SKU-1011", "WH-A", "A2601", 480, 900),
    ("SKU-1011", "WH-B", "A2602", 360, 850),
    ("SKU-1011", "WH-C", "A2603", 300, 820),
    ("SKU-1012", "WH-A", "G2601", 180, 600),
    ("SKU-1012", "WH-B", "G2602", 150, 540),
)


def _expanded_seed_lines() -> tuple[tuple[str, str, str, int, int], ...]:
    """为新增 SKU 生成双仓批次，36 个 SKU 合计 26,535 箱。"""
    warehouse_pairs = (
        ("WH-A", "WH-B"),
        ("WH-A", "WH-C"),
        ("WH-B", "WH-C"),
    )
    out: list[tuple[str, str, str, int, int]] = []
    for index, catalog_row in enumerate(BASE_CATALOG[12:]):
        sku = catalog_row[0]
        target_qty = 740 if index == 35 else 737
        wh_a, wh_b = warehouse_pairs[index % len(warehouse_pairs)]
        batch_prefix = f"E{sku[-4:]}"
        exp_days = 180 + (index * 17) % 540
        out.extend((
            (sku, wh_a, f"{batch_prefix}A", 400, exp_days),
            (sku, wh_b, f"{batch_prefix}B", target_qty - 400, exp_days + 30),
        ))
    return tuple(out)


BASE_SEED_LINES: tuple[tuple[str, str, str, int, int], ...] = (
    _BASE_SEED_LINES + _expanded_seed_lines()
)


SCALE_FACTOR = 40


def _scaled_catalog() -> tuple[tuple[str, str, str, float, str, tuple[str, ...]], ...]:
    """将基础商品扩展为 40 个系列，同时保留原 48 个 SKU 编码。"""
    out: list[tuple[str, str, str, float, str, tuple[str, ...]]] = []
    for product_index, row in enumerate(BASE_CATALOG):
        sku, name, unit, price, category, terms = row
        out.append(row)
        for series in range(2, SCALE_FACTOR + 1):
            variant_no = product_index * (SCALE_FACTOR - 1) + series - 2
            variant_sku = f"SKU-{20000 + variant_no:05d}"
            out.append((
                variant_sku,
                f"{name}（系列{series:02d}）",
                unit,
                price,
                category,
                tuple(f"{term}系列{series:02d}" for term in terms)
                + (f"{name}系列{series:02d}",),
            ))
    return tuple(out)


def _scaled_lines() -> tuple[tuple[str, str, str, int, int], ...]:
    """每个商品系列复制基础商品的批次结构，总量严格放大 40 倍。"""
    by_base: dict[str, list[tuple[str, str, str, int, int]]] = {}
    for line in BASE_SEED_LINES:
        by_base.setdefault(line[0], []).append(line)

    out: list[tuple[str, str, str, int, int]] = []
    for product_index, base in enumerate(BASE_CATALOG):
        base_sku = base[0]
        for series in range(1, SCALE_FACTOR + 1):
            if series == 1:
                variant_sku = base_sku
            else:
                variant_no = product_index * (SCALE_FACTOR - 1) + series - 2
                variant_sku = f"SKU-{20000 + variant_no:05d}"
            for _, warehouse, batch, qty, exp_days in by_base.get(base_sku, []):
                variant_batch = batch if series == 1 else f"{batch}-S{series:02d}"
                out.append((variant_sku, warehouse, variant_batch, qty, exp_days))
    return tuple(out)


SEED_CATALOG = _scaled_catalog()
SEED_LINES = _scaled_lines()
````


## 数据层

_库存台账的两个实现：内存版与 PostgreSQL 版，接口完全一致_

### 06. `cargo_agent_lc/store.py`

内存台账 + JSON 快照，锁内完成校验与扣减　（451 行）

````python
"""数据层 + 外部系统适配（示例用内存实现，生产替换为 WMS/ERP 适配器）。

关键约定：所有库存变动必须走本模块的 apply_* 方法，在锁内完成"校验 + 扣减"。
Agent 永远不碰 qty 字段，它只能调用这些方法。

可选快照持久化：传入 snapshot_path 后，每次写操作成功都会原子落盘一份 JSON
快照（临时文件 + os.replace），进程重启时自动恢复库存、工单、幂等缓存与流水。
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config
from .models import MoveRecord, SkuInfo, StockLine
from .seed_data import SEED_CATALOG, SEED_LINES

WAREHOUSES: dict[str, str] = {
    "WH-A": "A仓 · 华东",
    "WH-B": "B仓 · 华北",
    "WH-C": "C仓 · 华南",
}


class InsufficientStock(Exception):
    def __init__(self, message: str, available: int = 0):
        super().__init__(message)
        self.available = available


class Store:
    """库存台账。线程安全，事务语义在方法内部完成。"""

    def __init__(self, seed: bool = True, snapshot_path: str | Path | None = None):
        self._lock = threading.RLock()
        self._lines: dict[str, StockLine] = {}
        # 单调计数器必须单独持久化。不能从 len(moves) 推断：流水达到上限后
        # 会淘汰旧记录，重启时用 len() 重算会生成重复的 move_id。
        self._move_seq = 1
        self._order_seq = 1
        self.catalog: dict[str, SkuInfo] = {}
        self.orders: dict[str, dict] = {}
        self.moves: list[MoveRecord] = []
        self.approvals: dict[str, dict] = {}
        self.idem: dict[str, dict] = {}
        self.snapshot_path = Path(snapshot_path) if snapshot_path else None
        self.session_memory = None  # 由上层 attach，用于把会话历史一并纳入快照
        self._snapshot_sessions: list[dict] = []
        if seed:
            self.seed()
        if self.snapshot_path:
            self.load_snapshot()

    def attach_memory(self, memory) -> None:
        """注入 SessionMemory，并把上次快照里的会话历史恢复回去。"""
        self.session_memory = memory
        if self._snapshot_sessions:
            memory.restore(self._snapshot_sessions)
            self._snapshot_sessions = []

    # ------------------------------------------------------------------ 初始化
    def seed(self) -> None:
        today = date.today()
        self.catalog = {
            sku: SkuInfo(sku, name, unit, price, category, tuple(terms))
            for sku, name, unit, price, category, terms in SEED_CATALOG
        }
        for sku, wh, batch, qty, exp_days in SEED_LINES:
            self._lines[self._key(sku, wh, batch)] = StockLine(
                sku=sku,
                warehouse=wh,
                batch=batch,
                qty=qty,
                prod_date=today - timedelta(days=90),
                exp_date=today + timedelta(days=exp_days),
            )

    # ------------------------------------------------------------------ 基础
    @staticmethod
    def _key(sku: str, wh: str, batch: str) -> str:
        return f"{sku}|{wh}|{batch}"

    def next_no(self, prefix: str) -> str:
        with self._lock:
            value = self._order_seq
            self._order_seq += 1
        return f"{prefix}{date.today():%Y%m%d}{value:04d}"

    def _next_move_seq(self) -> int:
        with self._lock:
            value = self._move_seq
            self._move_seq += 1
            return value

    def find_sku(self, text: str) -> str | None:
        if not text:
            return None
        upper = text.upper()
        exact_hits = [
            (len(sku), -order, sku)
            for order, sku in enumerate(self.catalog)
            if sku.upper() in upper
        ]
        if exact_hits:
            return max(exact_hits)[2]
        hits: list[tuple[int, int, str]] = []
        for order, (sku, info) in enumerate(self.catalog.items()):
            for term in info.match_terms():
                if term and term in text:
                    # 同等长度时优先基础商品（目录顺序更靠前），避免“牛奶”被
                    # 随机匹配到某个扩展系列。
                    hits.append((len(term), -order, sku))
        return max(hits)[2] if hits else None

    def sku_info(self, sku: str) -> SkuInfo | None:
        return self.catalog.get(sku)

    def lines(self, sku: str | None = None, warehouse: str | None = None) -> list[StockLine]:
        """返回行记录的副本（dataclasses.replace）：调用方在锁外也改不到台账内部状态。"""
        import dataclasses
        with self._lock:
            out = [
                dataclasses.replace(line) for line in self._lines.values()
                if (sku is None or line.sku == sku)
                and (warehouse is None or line.warehouse == warehouse)
            ]
        return sorted(out, key=lambda x: (x.sku, x.warehouse, x.exp_date or date.max))

    def total(self, sku: str, warehouse: str) -> int:
        with self._lock:
            return sum(
                line.qty for line in self._lines.values()
                if line.sku == sku and line.warehouse == warehouse
            )

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            out: dict[str, int] = {}
            for line in self._lines.values():
                k = f"{line.sku}@{line.warehouse}"
                out[k] = out.get(k, 0) + line.qty
            return out

    # ------------------------------------------------------------------ 快照持久化
    def autosave(self) -> None:
        """公开入口：供编排层在每轮回复落定后保存（会话历史在工具执行后才写入）。"""
        self._autosave()

    def _autosave(self) -> None:
        """写操作成功后调用（已持有锁或无并发窗口）。失败不阻断业务。"""
        if not self.snapshot_path:
            return
        try:
            self.save_snapshot()
        except OSError:
            pass

    def save_snapshot(self) -> None:
        """原子落盘：写临时文件后 os.replace，避免写一半被读到。"""
        if not self.snapshot_path:
            return
        with self._lock:
            data = {
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "lines": [
                    {"sku": l.sku, "warehouse": l.warehouse, "batch": l.batch,
                     "qty": l.qty,
                     "prod_date": l.prod_date.isoformat() if l.prod_date else None,
                     "exp_date": l.exp_date.isoformat() if l.exp_date else None}
                    for l in self._lines.values() if l.qty != 0
                ],
                "orders": self.orders,
                "approvals": self.approvals,
                "idem": self.idem,
                "moves": [m.__dict__ for m in self.moves[-config.MOVES_MAX_ENTRIES:]],
                "sessions": self.session_memory.dump() if self.session_memory else [],
                "seq": {"move": self._move_seq, "order": self._order_seq, "next": True},
            }
        self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.snapshot_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.snapshot_path)

    def load_snapshot(self) -> bool:
        """启动时恢复业务数据。目录种子（商品主数据）保留，仅覆盖台账/单据/缓存。"""
        if not self.snapshot_path or not self.snapshot_path.exists():
            return False
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False  # 快照损坏时宁可用干净种子，也不让服务起不来
        with self._lock:
            self._lines = {}
            for row in data.get("lines", []):
                self._lines[self._key(row["sku"], row["warehouse"], row["batch"])] = StockLine(
                    sku=row["sku"], warehouse=row["warehouse"], batch=row["batch"],
                    qty=int(row["qty"]),
                    prod_date=date.fromisoformat(row["prod_date"]) if row.get("prod_date") else None,
                    exp_date=date.fromisoformat(row["exp_date"]) if row.get("exp_date") else None,
                )
            self.orders = data.get("orders", {})
            self.approvals = data.get("approvals", {})
            self.idem = data.get("idem", {})
            self.moves = [MoveRecord(**m) for m in data.get("moves", [])]
            seq = data.get("seq") or {}
            try:
                # 旧快照的 seq 存的是“已用数量”，不是下一个值；只能按已加载单据推算。
                if seq.get("next"):
                    self._move_seq = max(1, int(seq["move"]))
                    self._order_seq = max(1, int(seq["order"]))
                else:
                    self._move_seq = len(self.moves) + 1
                    self._order_seq = len(self.orders) + 1
            except (KeyError, TypeError, ValueError):
                self._move_seq = len(self.moves) + 1
                self._order_seq = len(self.orders) + 1
            self._snapshot_sessions = data.get("sessions", [])
        return True

    # ------------------------------------------------------------------ FEFO 分配
    def allocate(self, sku: str, warehouse: str, qty: int, batch: str | None = None) -> list[tuple[str, int]]:
        """按 FEFO（先到期先出）拆分批次。不足则抛异常，不做部分扣减。"""
        with self._lock:
            cands = [
                line for line in self._lines.values()
                if line.sku == sku and line.warehouse == warehouse and line.qty > 0
            ]
            if batch:
                cands = [line for line in cands if line.batch == batch]
            cands.sort(key=lambda line: (line.exp_date or date.max, line.batch))
            available = sum(line.qty for line in cands)
            if qty <= 0:
                raise InsufficientStock("数量必须大于 0", available)
            if available < qty:
                raise InsufficientStock(
                    f"{WAREHOUSES.get(warehouse, warehouse)} 可用仅 {available}，不足 {qty}", available
                )
            plan: list[tuple[str, int]] = []
            left = qty
            for line in cands:
                if left <= 0:
                    break
                take = min(line.qty, left)
                plan.append((line.batch, take))
                left -= take
            return plan

    def _line(self, sku: str, warehouse: str, batch: str, template: StockLine | None = None) -> StockLine:
        key = self._key(sku, warehouse, batch)
        line = self._lines.get(key)
        if line is None:
            line = StockLine(
                sku=sku, warehouse=warehouse, batch=batch, qty=0,
                prod_date=template.prod_date if template else None,
                exp_date=template.exp_date if template else None,
            )
            self._lines[key] = line
        return line

    def _record(self, *, order_no, kind, sku, batch, from_wh, to_wh, qty, operator, idem_key) -> MoveRecord:
        move = MoveRecord(
            move_id=f"MV{self._next_move_seq():06d}",
            order_no=order_no, kind=kind, sku=sku, batch=batch,
            from_wh=from_wh, to_wh=to_wh, qty=qty, operator=operator,
            at=datetime.now().isoformat(timespec="seconds"), idem_key=idem_key,
        )
        self.moves.append(move)
        if len(self.moves) > config.MOVES_MAX_ENTRIES:
            del self.moves[:-config.MOVES_MAX_ENTRIES]  # 流水只留最近 N 条，防内存泄漏
        return move

    # ------------------------------------------------------------------ 业务动作
    def apply_transfer(self, *, sku: str, from_wh: str, to_wh: str, qty: int,
                       operator: str, idem_key: str, batch: str | None = None) -> dict:
        with self._lock:
            allocation = self.allocate(sku, from_wh, qty, batch)
            order_no = self.next_no("TR")
            from_before = self.total(sku, from_wh)
            to_before = self.total(sku, to_wh)
            for b, take in allocation:
                src = self._lines[self._key(sku, from_wh, b)]
                src.qty -= take
                dst = self._line(sku, to_wh, b, template=src)
                dst.qty += take
                self._record(order_no=order_no, kind="transfer", sku=sku, batch=b,
                             from_wh=from_wh, to_wh=to_wh, qty=take,
                             operator=operator, idem_key=idem_key)
            order = {
                "order_no": order_no, "kind": "transfer", "sku": sku,
                "from": from_wh, "to": to_wh, "qty": qty,
                "allocation": [{"batch": b, "qty": q} for b, q in allocation],
                "status": "done", "operator": operator,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.orders[order_no] = order
            self._autosave()
            return {
                **order,
                "from_before": from_before, "from_after": self.total(sku, from_wh),
                "to_before": to_before, "to_after": self.total(sku, to_wh),
            }

    def apply_outbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                       idem_key: str, batch: str | None = None) -> dict:
        with self._lock:
            allocation = self.allocate(sku, warehouse, qty, batch)
            order_no = self.next_no("OB")
            before = self.total(sku, warehouse)
            for b, take in allocation:
                self._lines[self._key(sku, warehouse, b)].qty -= take
                self._record(order_no=order_no, kind="outbound", sku=sku, batch=b,
                             from_wh=warehouse, to_wh="", qty=take,
                             operator=operator, idem_key=idem_key)
            order = {
                "order_no": order_no, "kind": "outbound", "sku": sku,
                "from": warehouse, "to": "", "qty": qty,
                "allocation": [{"batch": b, "qty": q} for b, q in allocation],
                "status": "done", "operator": operator,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.orders[order_no] = order
            self._autosave()
            return {**order, "before": before, "after": self.total(sku, warehouse)}

    def apply_inbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                      idem_key: str, batch: str | None = None, exp_days: int = 180) -> dict:
        with self._lock:
            today = date.today()
            batch = batch or f"IN{today:%y%m%d}{self._next_move_seq() % 100:02d}"
            order_no = self.next_no("IB")
            before = self.total(sku, warehouse)
            dst = self._line(sku, warehouse, batch)
            dst.qty += qty
            dst.prod_date = today
            dst.exp_date = today + timedelta(days=exp_days)
            self._record(order_no=order_no, kind="inbound", sku=sku, batch=batch,
                         from_wh="", to_wh=warehouse, qty=qty,
                         operator=operator, idem_key=idem_key)
            order = {
                "order_no": order_no, "kind": "inbound", "sku": sku,
                "from": "", "to": warehouse, "qty": qty, "batch": batch,
                "allocation": [{"batch": batch, "qty": qty}],
                "status": "done", "operator": operator,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.orders[order_no] = order
            self._autosave()
            return {**order, "before": before, "after": self.total(sku, warehouse)}

    def apply_stocktake(self, *, warehouse: str, sku: str, counted_qty: int,
                        operator: str, idem_key: str) -> dict:
        with self._lock:
            book = self.total(sku, warehouse)
            diff = counted_qty - book
            order_no = self.next_no("ST")
            if diff != 0:
                lines = [line for line in self._lines.values()
                         if line.sku == sku and line.warehouse == warehouse]
                if diff > 0:
                    if lines:
                        lines[0].qty += diff
                    else:
                        self._line(sku, warehouse, "ST-ADJ").qty += diff
                else:
                    # 与 PG 版一致：盘亏按 FEFO 跨批次分摊，任何批次都不变为负。
                    left = -diff
                    for line in sorted(lines, key=lambda item: (
                            item.exp_date or date.max, item.batch)):
                        if left <= 0:
                            break
                        take = min(line.qty, left)
                        line.qty -= take
                        left -= take
                self._record(order_no=order_no, kind="stocktake", sku=sku, batch="ADJ",
                             from_wh=warehouse, to_wh=warehouse, qty=abs(diff),
                             operator=operator, idem_key=idem_key)
            order = {
                "order_no": order_no, "kind": "stocktake", "sku": sku,
                "from": warehouse, "to": warehouse, "qty": abs(diff),
                "status": "done", "operator": operator,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.orders[order_no] = order
            self._autosave()
            return {**order, "book": book, "counted": counted_qty, "diff": diff,
                    "after": self.total(sku, warehouse)}

    # ------------------------------------------------------------------ 幂等 & 审批
    def idem_get(self, key: str) -> dict | None:
        with self._lock:
            return self.idem.get(key)

    def idem_put(self, key: str, payload: dict) -> None:
        with self._lock:
            self.idem[key] = payload
            if len(self.idem) > config.IDEM_MAX_ENTRIES:  # FIFO 淘汰最旧的指纹
                for k in list(self.idem)[:len(self.idem) - config.IDEM_MAX_ENTRIES]:
                    self.idem.pop(k, None)

    def create_ticket(self, payload: dict) -> str:
        with self._lock:
            ticket_id = f"AP{uuid.uuid4().hex[:8].upper()}"
            self.approvals[ticket_id] = {
                "ticket_id": ticket_id,
                "status": "pending",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "payload": payload,
            }
            self._autosave()
            return ticket_id

    def get_ticket(self, ticket_id: str) -> dict | None:
        with self._lock:
            return self.approvals.get(ticket_id)

    def pending_tickets(self) -> list[dict]:
        with self._lock:
            return [t for t in self.approvals.values() if t.get("status") == "pending"]

    def transition_ticket(self, ticket_id: str, *, from_status: str,
                          to_status: str, approver: str) -> bool:
        """原子迁移工单状态，避免并发审批者同时处理同一张工单。"""
        with self._lock:
            ticket = self.approvals.get(ticket_id)
            if not ticket or ticket.get("status") != from_status:
                return False
            ticket["status"] = to_status
            ticket["approver"] = approver
            ticket["updated_at"] = datetime.now().isoformat(timespec="seconds")
            if to_status not in {"pending", "processing"}:
                ticket["closed_at"] = ticket["updated_at"]
            self._autosave()
            return True

    def close_ticket(self, ticket_id: str, status: str, approver: str) -> bool:
        """关闭待处理工单；已关闭工单不会被二次覆盖。"""
        return self.transition_ticket(ticket_id, from_status="pending",
                                      to_status=status, approver=approver)
````

### 07. `cargo_agent_lc/pg_store.py`

PostgreSQL 台账，行锁事务 + 原子序列号　（493 行）

````python
"""PostgreSQL 数据层：与内存版 Store 同接口，业务层零改动切换。

设计要点
--------
1. 接口对齐：实现 Store 的全部公开方法（catalog / lines / total / snapshot /
   apply_* / idem_* / 工单 / 会话快照），tools.py、risk.py、agent.py、app.py
   不需要任何修改即可切换。
2. 事务语义：FEFO 分配和扣减在同一个事务里完成，先 SELECT ... FOR UPDATE
   锁定候选批次行，再扣减——等价于内存版的 RLock，天然防超卖。
3. 序列号：seq_counters 表用 INSERT ... ON CONFLICT DO UPDATE ... RETURNING
   原子自增，多进程部署也不会发出重复单据号。
4. 商品主数据（catalog）启动时从 sku_catalog 表加载进内存——它是低频变更的
   读密集数据，没有理由每次 find_sku 都查库。
5. 会话历史：SessionMemory 仍在进程内，但通过 autosave() 定期 dump 到
   sessions 表，重启后 attach_memory() 恢复——与 JSON 快照版行为一致。
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta

from psycopg_pool import ConnectionPool

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .config import IDEM_MAX_ENTRIES, MOVES_MAX_ENTRIES
from .memory import SessionMemory
from .models import MoveRecord, SkuInfo, StockLine
from .seed_data import SEED_CATALOG, SEED_LINES
from .store import InsufficientStock, WAREHOUSES

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sku_catalog (
    sku        text PRIMARY KEY,
    name       text NOT NULL,
    unit       text NOT NULL,
    price      numeric(12,2) NOT NULL,
    category   text NOT NULL,
    match_terms jsonb NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS stock_lines (
    id        bigserial PRIMARY KEY,
    sku       text NOT NULL,
    warehouse text NOT NULL,
    batch     text NOT NULL,
    qty       integer NOT NULL DEFAULT 0 CHECK (qty >= 0),
    prod_date date,
    exp_date  date,
    UNIQUE (sku, warehouse, batch)
);
CREATE INDEX IF NOT EXISTS idx_stock_lines_sku_wh ON stock_lines (sku, warehouse);
CREATE TABLE IF NOT EXISTS orders (
    order_no   text PRIMARY KEY,
    kind       text NOT NULL,
    sku        text NOT NULL,
    from_wh    text NOT NULL DEFAULT '',
    to_wh      text NOT NULL DEFAULT '',
    qty        integer NOT NULL,
    allocation jsonb NOT NULL DEFAULT '[]',
    status     text NOT NULL DEFAULT 'done',
    operator   text NOT NULL,
    created_at text NOT NULL
);
CREATE TABLE IF NOT EXISTS moves (
    move_id  text PRIMARY KEY,
    order_no text NOT NULL,
    kind     text NOT NULL,
    sku      text NOT NULL,
    batch    text NOT NULL,
    from_wh  text NOT NULL DEFAULT '',
    to_wh    text NOT NULL DEFAULT '',
    qty      integer NOT NULL,
    operator text NOT NULL,
    at       text NOT NULL,
    idem_key text NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    ticket_id  text PRIMARY KEY,
    status     text NOT NULL,
    created_at text NOT NULL,
    payload    jsonb NOT NULL,
    approver   text,
    closed_at  text
);
CREATE TABLE IF NOT EXISTS idem_cache (
    idem_key text PRIMARY KEY,
    ts       double precision NOT NULL,
    order_no text,
    payload  jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS seq_counters (
    name  text PRIMARY KEY,
    value integer NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id text PRIMARY KEY,
    data       jsonb NOT NULL
);
"""


class PgStore:
    """PostgreSQL 版库存台账。与内存版 Store 公开接口完全一致。"""

    def __init__(self, dsn: str, seed: bool = True, pool_min: int = 1, pool_max: int = 8):
        self.pool = ConnectionPool(dsn, min_size=pool_min, max_size=pool_max,
                                   name="cargo-pg", open=True, kwargs={"autocommit": True})
        self.catalog: dict[str, SkuInfo] = {}
        self.session_memory: SessionMemory | None = None
        self._init_schema()
        self._seed_if_empty(seed)

    # ------------------------------------------------------------------ 初始化
    def _init_schema(self) -> None:
        with self.pool.connection() as conn:
            conn.execute(_SCHEMA)

    def _seed_if_empty(self, seed: bool) -> None:
        if seed:
            with self.pool.connection() as conn, conn.transaction():
                existing = {
                    row[0] for row in conn.execute("SELECT sku FROM sku_catalog").fetchall()
                }
                new_skus = {row[0] for row in SEED_CATALOG if row[0] not in existing}
                catalog_rows = [
                    (sku, name, unit, price, cat,
                     json.dumps(list(terms), ensure_ascii=False))
                    for sku, name, unit, price, cat, terms in SEED_CATALOG
                ]
                # 已存在的 SKU 不改库存；只给本次新增的 SKU 补初始批次。
                today = date.today()
                stock_rows = [
                    (sku, wh, batch, qty, today - timedelta(days=90),
                     today + timedelta(days=exp_days))
                    for sku, wh, batch, qty, exp_days in SEED_LINES
                    if sku in new_skus
                ]
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO sku_catalog (sku, name, unit, price, category, match_terms)"
                        " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (sku) DO NOTHING",
                        catalog_rows,
                    )
                    cur.executemany(
                        "INSERT INTO stock_lines (sku, warehouse, batch, qty, prod_date, exp_date)"
                        " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (sku, warehouse, batch) DO NOTHING",
                        stock_rows,
                    )
        # catalog 常驻内存（低频变更的读密集主数据）
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT sku, name, unit, price, category, match_terms"
                                " FROM sku_catalog").fetchall()
        self.catalog = {
            r[0]: SkuInfo(r[0], r[1], r[2], float(r[3]), r[4], tuple(r[5] or []))
            for r in rows
        }

    # ------------------------------------------------------------------ 会话历史（随库持久化）
    def attach_memory(self, memory: SessionMemory) -> None:
        self.session_memory = memory
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT data FROM sessions").fetchall()
        memory.restore([r[0] for r in rows])

    def autosave(self) -> None:
        if not self.session_memory:
            return
        items = self.session_memory.dump()
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM sessions")
            for item in items:
                conn.execute("INSERT INTO sessions (session_id, data) VALUES (%s,%s)"
                             " ON CONFLICT (session_id) DO UPDATE SET data = EXCLUDED.data",
                             (item["session_id"], json.dumps(item, ensure_ascii=False)))

    # ------------------------------------------------------------------ 基础查询
    @staticmethod
    def _total_on(conn, sku: str, warehouse: str) -> int:
        """事务内版本：必须用同一个连接读，才能看到本事务的未提交变更。"""
        return conn.execute(
            "SELECT COALESCE(SUM(qty),0) FROM stock_lines WHERE sku=%s AND warehouse=%s",
            (sku, warehouse)).fetchone()[0]

    def next_no(self, prefix: str) -> str:
        name = prefix
        with self.pool.connection() as conn:
            value = self._next_counter(conn, name)
        return f"{prefix}{date.today():%Y%m%d}{value:04d}"

    @staticmethod
    def _next_counter(conn, name: str) -> int:
        """事务内版本：用调用方的连接原子自增，不额外占用池连接。"""
        return conn.execute(
            "INSERT INTO seq_counters (name, value) VALUES (%s, 1)"
            " ON CONFLICT (name) DO UPDATE SET value = seq_counters.value + 1"
            " RETURNING value", (name,)).fetchone()[0]

    @staticmethod
    def _order_no_on(conn, prefix: str) -> str:
        return f"{prefix}{date.today():%Y%m%d}{PgStore._next_counter(conn, prefix):04d}"

    def find_sku(self, text: str) -> str | None:
        if not text:
            return None
        upper = text.upper()
        exact_hits = [
            (len(sku), -order, sku)
            for order, sku in enumerate(self.catalog)
            if sku.upper() in upper
        ]
        if exact_hits:
            return max(exact_hits)[2]
        hits: list[tuple[int, int, str]] = []
        for order, (sku, info) in enumerate(self.catalog.items()):
            for term in info.match_terms():
                if term and term in text:
                    hits.append((len(term), -order, sku))
        return max(hits)[2] if hits else None

    def sku_info(self, sku: str) -> SkuInfo | None:
        return self.catalog.get(sku)

    def lines(self, sku: str | None = None, warehouse: str | None = None) -> list[StockLine]:
        query = ("SELECT sku, warehouse, batch, qty, prod_date, exp_date FROM stock_lines"
                 " WHERE (%s::text IS NULL OR sku = %s)"
                 " AND (%s::text IS NULL OR warehouse = %s)"
                 " ORDER BY sku, warehouse, exp_date NULLS LAST")
        with self.pool.connection() as conn:
            rows = conn.execute(query, (sku, sku, warehouse, warehouse)).fetchall()
        return [StockLine(sku=r[0], warehouse=r[1], batch=r[2], qty=r[3],
                          prod_date=r[4], exp_date=r[5]) for r in rows]

    def total(self, sku: str, warehouse: str) -> int:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT COALESCE(SUM(qty),0) FROM stock_lines WHERE sku=%s AND warehouse=%s",
                (sku, warehouse)).fetchone()[0]

    def snapshot(self) -> dict[str, int]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT sku, warehouse, SUM(qty) FROM stock_lines GROUP BY sku, warehouse"
            ).fetchall()
        return {f"{r[0]}@{r[1]}": r[2] for r in rows}

    # ------------------------------------------------------------------ FEFO + 业务动作
    def _allocate_and_deduct(self, conn, *, sku: str, warehouse: str, qty: int,
                             batch: str | None, out_kind: str) -> list[tuple[str, int]]:
        """锁行 → FEFO 拆分 → 扣减。不满足直接抛异常，无部分扣减。"""
        rows = conn.execute(
            "SELECT batch, qty, exp_date FROM stock_lines"
            " WHERE sku=%s AND warehouse=%s AND qty>0"
            " ORDER BY exp_date NULLS LAST, batch FOR UPDATE",
            (sku, warehouse)).fetchall()
        if batch:
            rows = [r for r in rows if r[0] == batch]
        available = sum(r[1] for r in rows)
        if qty <= 0:
            raise InsufficientStock("数量必须大于 0", available)
        if available < qty:
            raise InsufficientStock(
                f"{WAREHOUSES.get(warehouse, warehouse)} 可用仅 {available}，不足 {qty}", available)
        plan: list[tuple[str, int]] = []
        left = qty
        for r in rows:
            if left <= 0:
                break
            take = min(r[1], left)
            plan.append((r[0], take))
            left -= take
        for b, take in plan:
            conn.execute("UPDATE stock_lines SET qty = qty - %s"
                         " WHERE sku=%s AND warehouse=%s AND batch=%s",
                         (take, sku, warehouse, b))
        return plan

    def _upsert_in(self, conn, *, sku: str, warehouse: str, batch: str, qty: int,
                   prod_date: date | None, exp_date: date | None, add_qty: int) -> None:
        conn.execute(
            "INSERT INTO stock_lines (sku, warehouse, batch, qty, prod_date, exp_date)"
            " VALUES (%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (sku, warehouse, batch) DO UPDATE SET"
            "   qty = stock_lines.qty + EXCLUDED.qty,"
            "   prod_date = COALESCE(stock_lines.prod_date, EXCLUDED.prod_date),"
            "   exp_date = COALESCE(stock_lines.exp_date, EXCLUDED.exp_date)",
            (sku, warehouse, batch, add_qty, prod_date, exp_date))

    def _record_move(self, conn, *, order_no: str, kind: str, sku: str, batch: str,
                     from_wh: str, to_wh: str, qty: int, operator: str, idem_key: str) -> None:
        move_id = f"MV{self._next_seq(conn):06d}"
        conn.execute(
            "INSERT INTO moves (move_id, order_no, kind, sku, batch, from_wh, to_wh,"
            " qty, operator, at, idem_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (move_id, order_no, kind, sku, batch, from_wh, to_wh, qty, operator,
             datetime.now().isoformat(timespec="seconds"), idem_key))

    def _next_seq(self, conn) -> int:
        return self._next_counter(conn, "mv")

    def _insert_order(self, conn, *, order_no: str, kind: str, sku: str,
                      from_wh: str, to_wh: str, qty: int, allocation: list[tuple[str, int]],
                      operator: str) -> None:
        conn.execute(
            "INSERT INTO orders (order_no, kind, sku, from_wh, to_wh, qty, allocation,"
            " status, operator, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,'done',%s,%s)",
            (order_no, kind, sku, from_wh, to_wh, qty,
             json.dumps([{"batch": b, "qty": q} for b, q in allocation], ensure_ascii=False),
             operator, datetime.now().isoformat(timespec="seconds")))

    def apply_transfer(self, *, sku: str, from_wh: str, to_wh: str, qty: int,
                       operator: str, idem_key: str, batch: str | None = None) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            from_before = self._total_on(conn, sku, from_wh)
            to_before = self._total_on(conn, sku, to_wh)
            plan = self._allocate_and_deduct(conn, sku=sku, warehouse=from_wh,
                                             qty=qty, batch=batch, out_kind="transfer")
            order_no = self._order_no_on(conn, "TR")
            for b, take in plan:
                src = conn.execute(
                    "SELECT prod_date, exp_date FROM stock_lines"
                    " WHERE sku=%s AND warehouse=%s AND batch=%s", (sku, from_wh, b)
                ).fetchone()
                self._upsert_in(conn, sku=sku, warehouse=to_wh, batch=b, qty=take,
                                prod_date=src[0], exp_date=src[1], add_qty=take)
                self._record_move(conn, order_no=order_no, kind="transfer", sku=sku,
                                  batch=b, from_wh=from_wh, to_wh=to_wh, qty=take,
                                  operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="transfer", sku=sku,
                               from_wh=from_wh, to_wh=to_wh, qty=qty,
                               allocation=plan, operator=operator)
            return {"order_no": order_no, "kind": "transfer", "sku": sku,
                    "from": from_wh, "to": to_wh, "qty": qty,
                    "allocation": [{"batch": b, "qty": q} for b, q in plan],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "from_before": from_before, "from_after": self._total_on(conn, sku, from_wh),
                    "to_before": to_before, "to_after": self._total_on(conn, sku, to_wh)}

    def apply_outbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                       idem_key: str, batch: str | None = None) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            before = self._total_on(conn, sku, warehouse)
            plan = self._allocate_and_deduct(conn, sku=sku, warehouse=warehouse,
                                             qty=qty, batch=batch, out_kind="outbound")
            order_no = self._order_no_on(conn, "OB")
            for b, take in plan:
                self._record_move(conn, order_no=order_no, kind="outbound", sku=sku,
                                  batch=b, from_wh=warehouse, to_wh="", qty=take,
                                  operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="outbound", sku=sku,
                               from_wh=warehouse, to_wh="", qty=qty,
                               allocation=plan, operator=operator)
            return {"order_no": order_no, "kind": "outbound", "sku": sku,
                    "from": warehouse, "to": "", "qty": qty,
                    "allocation": [{"batch": b, "qty": q} for b, q in plan],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "before": before, "after": self._total_on(conn, sku, warehouse)}

    def apply_inbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                      idem_key: str, batch: str | None = None, exp_days: int = 180) -> dict:
        today = date.today()
        with self.pool.connection() as conn, conn.transaction():
            batch = batch or f"IN{today:%y%m%d}{self._next_seq(conn) % 100:02d}"
            before = self._total_on(conn, sku, warehouse)
            self._upsert_in(conn, sku=sku, warehouse=warehouse, batch=batch,
                            qty=qty, prod_date=today, exp_date=today + timedelta(days=exp_days),
                            add_qty=qty)
            order_no = self._order_no_on(conn, "IB")
            self._record_move(conn, order_no=order_no, kind="inbound", sku=sku,
                              batch=batch, from_wh="", to_wh=warehouse, qty=qty,
                              operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="inbound", sku=sku,
                               from_wh="", to_wh=warehouse, qty=qty,
                               allocation=[(batch, qty)], operator=operator)
            return {"order_no": order_no, "kind": "inbound", "sku": sku,
                    "from": "", "to": warehouse, "qty": qty, "batch": batch,
                    "allocation": [{"batch": batch, "qty": qty}],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "before": before, "after": self._total_on(conn, sku, warehouse)}

    def apply_stocktake(self, *, warehouse: str, sku: str, counted_qty: int,
                        operator: str, idem_key: str) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            book = self._total_on(conn, sku, warehouse)
            diff = counted_qty - book
            order_no = self._order_no_on(conn, "ST")
            if diff != 0:
                rows = conn.execute(
                    "SELECT batch, qty FROM stock_lines WHERE sku=%s AND warehouse=%s"
                    " ORDER BY exp_date NULLS LAST, batch FOR UPDATE", (sku, warehouse)
                ).fetchall()
                if diff > 0:  # 盘盈：加到最早到期的批次
                    self._upsert_in(conn, sku=sku, warehouse=warehouse,
                                    batch=rows[0][0] if rows else "ST-ADJ",
                                    qty=diff, prod_date=None, exp_date=None, add_qty=diff)
                else:  # 盘亏：按 FEFO 从多批次扣，保证任何单批次都不会变成负数
                    left = -diff
                    for r in rows:
                        if left <= 0:
                            break
                        take = min(r[1], left)
                        conn.execute("UPDATE stock_lines SET qty = qty - %s"
                                     " WHERE sku=%s AND warehouse=%s AND batch=%s",
                                     (take, sku, warehouse, r[0]))
                        left -= take
                self._record_move(conn, order_no=order_no, kind="stocktake", sku=sku,
                                  batch="ADJ", from_wh=warehouse, to_wh=warehouse,
                                  qty=abs(diff), operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="stocktake", sku=sku,
                               from_wh=warehouse, to_wh=warehouse, qty=abs(diff),
                               allocation=[], operator=operator)
            return {"order_no": order_no, "kind": "stocktake", "sku": sku,
                    "from": warehouse, "to": warehouse, "qty": abs(diff),
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "book": book, "counted": counted_qty, "diff": diff,
                    "after": self._total_on(conn, sku, warehouse)}

    # ------------------------------------------------------------------ 幂等 & 审批
    def idem_get(self, key: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT ts, order_no, payload FROM idem_cache"
                               " WHERE idem_key=%s", (key,)).fetchone()
        return {"ts": row[0], "order_no": row[1], "payload": row[2]} if row else None

    def idem_put(self, key: str, payload: dict) -> None:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "INSERT INTO idem_cache (idem_key, ts, order_no, payload) VALUES (%s,%s,%s,%s)"
                " ON CONFLICT (idem_key) DO UPDATE SET ts=EXCLUDED.ts, payload=EXCLUDED.payload",
                (key, payload.get("ts", 0), payload.get("order_no"),
                 json.dumps(payload["payload"], ensure_ascii=False)))
            # FIFO 淘汰：保留最近的 N 条
            conn.execute(
                "DELETE FROM idem_cache WHERE idem_key IN ("
                "  SELECT idem_key FROM idem_cache ORDER BY ts DESC OFFSET %s)",
                (IDEM_MAX_ENTRIES,))

    def create_ticket(self, payload: dict) -> str:
        ticket_id = f"AP{uuid.uuid4().hex[:8].upper()}"
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO approvals (ticket_id, status, created_at, payload)"
                " VALUES (%s,'pending',%s,%s)",
                (ticket_id, datetime.now().isoformat(timespec="seconds"),
                 json.dumps(payload, ensure_ascii=False)))
        return ticket_id

    def get_ticket(self, ticket_id: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT ticket_id, status, created_at, payload, approver, closed_at"
                " FROM approvals WHERE ticket_id=%s", (ticket_id,)).fetchone()
        if not row:
            return None
        return {"ticket_id": row[0], "status": row[1], "created_at": row[2],
                "payload": row[3], "approver": row[4], "closed_at": row[5]}

    def transition_ticket(self, ticket_id: str, *, from_status: str,
                          to_status: str, approver: str) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE approvals SET status=%s, approver=%s, closed_at=%s"
                " WHERE ticket_id=%s AND status=%s RETURNING ticket_id",
                (to_status, approver, None if to_status == "processing"
                 else datetime.now().isoformat(timespec="seconds"),
                 ticket_id, from_status)).fetchone()
        return row is not None

    def close_ticket(self, ticket_id: str, status: str, approver: str) -> bool:
        return self.transition_ticket(ticket_id, from_status="pending",
                                      to_status=status, approver=approver)

    def pending_tickets(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id, status, created_at, payload FROM approvals"
                " WHERE status='pending' ORDER BY created_at").fetchall()
        return [{"ticket_id": r[0], "status": r[1], "created_at": r[2],
                 "payload": r[3]} for r in rows]

    def close(self) -> None:
        self.pool.close()
````


## 能力层

_6 个 LangChain 工具与唯一写入咽喉_

### 08. `cargo_agent_lc/tools.py`

@tool 定义 + _guarded_write（幂等/闸门/回读）　（349 行）

````python
"""能力层：LangChain 工具定义。

与手写版的差别：工具用 LangChain 的 @tool + args_schema(pydantic) 定义，
既给确定性路由直调，也作为 create_agent 的 tool-calling 工具集。

关键不变量：风险闸门、幂等、回读校验全部收敛在 _guarded_write 里——
这是唯一的写入咽喉，模型还是规则路由都绕不过去。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config
from .audit import AuditLog
from .memory import SessionMemory
from .models import Decision, Intent, ParsedIntent
from .risk import RiskGate
from .store import InsufficientStock, Store, WAREHOUSES

WAREHOUSE_DESC = "WH-A / WH-B / WH-C"

TOOL_BY_INTENT = {
    Intent.QUERY_STOCK: "query_stock",
    Intent.ALERT: "stock_alert",
    Intent.KNOWLEDGE: "search_knowledge",
    Intent.TRANSFER: "create_transfer",
    Intent.OUTBOUND: "create_outbound",
    Intent.INBOUND: "create_inbound",
    Intent.STOCKTAKE: "run_stocktake",
}


@dataclass
class ToolContext:
    store: Store
    gate: RiskGate
    memory: SessionMemory
    audit: AuditLog
    operator: str = "system"
    session_id: str = "default"
    role: str = config.DEFAULT_ROLE
    knowledge: Any = None


# --------------------------------------------------------------------- 工具函数
def fingerprint(intent_value: str, params: dict) -> str:
    """同一会话内"同一动作"的唯一指纹。TRANSFER 忽略冗余 warehouse（见 README）。"""
    warehouse = None if intent_value == Intent.TRANSFER.value else params.get("warehouse")
    material = json.dumps({
        "intent": intent_value,
        "sku": params.get("sku"),
        "warehouse": warehouse,
        "from_wh": params.get("from_wh"),
        "to_wh": params.get("to_wh"),
        "qty": params.get("qty"),
        "batch": params.get("batch"),
        "counted_qty": params.get("counted_qty"),
        "exp_days": params.get("exp_days"),
    }, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(material.encode("utf-8")).hexdigest()[:12]


def _norm_wh(value: Any) -> str | None:
    """容错归一：'A仓' / 'a' / 'WH-A' / 'WH-A 仓' 都归到 WH-A。模型填参不可信。"""
    if value is None:
        return None
    text = str(value).strip().upper().replace(" ", "").replace("仓库", "仓")
    if text in WAREHOUSES:
        return text
    match = re.fullmatch(r"(?:WH[-_]?)?([ABC])仓?", text)
    return f"WH-{match.group(1)}" if match else text


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


# --------------------------------------------------------------------- 写入咽喉
def _guarded_write(ctx: ToolContext, *, tool_name: str, intent: Intent,
                   params: dict, execute: Callable[[], dict]) -> str:
    fp = fingerprint(intent.value, params)
    key = f"{ctx.session_id}:{fp}"
    session = ctx.memory.get(ctx.session_id)

    cached = ctx.store.idem_get(key)
    cached_at = float(cached.get("ts", 0)) if cached else 0.0
    # 以持久化缓存中的时间戳为准：进程重启和多实例共享 PG 时仍能正确去重。
    if cached and time.time() - cached_at <= config.IDEM_WINDOW_SECONDS:
        ctx.audit.write("idempotent_replay", session=ctx.session_id,
                        fingerprint=fp, order=cached.get("order_no"))
        replay = dict(cached["payload"])
        replay["status"] = "replayed"
        return _json(replay)

    parsed = ParsedIntent(intent=intent, slots=dict(params))
    decision = ctx.gate.precheck(parsed, ctx.role)
    risk = decision.as_dict()
    ctx.audit.write("risk", session=ctx.session_id, tool=tool_name, decision=risk)

    if decision.decision is Decision.REJECT:
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "blocked", "reasons": decision.reasons, "risk": risk})
    if decision.decision is Decision.NEED_APPROVAL:
        ticket_id = ctx.store.create_ticket({
            "intent": intent.value, "slots": dict(params), "role": ctx.role,
            "operator": ctx.operator, "session_id": ctx.session_id,
            "reasons": decision.reasons, "tool": tool_name,
        })
        session.pending_ticket = ticket_id
        ctx.audit.write("approval_required", session=ctx.session_id, ticket=ticket_id,
                        reasons=decision.reasons)
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "need_approval", "ticket_id": ticket_id,
                      "reasons": decision.reasons, "risk": risk})

    try:
        data = execute()
    except InsufficientStock as exc:
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "error", "message": str(exc)})
    except (TypeError, ValueError) as exc:
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "error", "message": f"参数不合法：{exc}"})
    except Exception as exc:  # 兜底：任何异常都不允许让 agent 图直接崩掉
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "error", "message": f"系统异常：{type(exc).__name__}: {exc}"})

    verify = ctx.gate.verify_write(intent, params, data)
    ctx.audit.write("verify", session=ctx.session_id, tool=tool_name,
                    passed=verify["passed"], checks=verify["checks"])
    ctx.audit.write("tool_call", session=ctx.session_id, tool=tool_name,
                    order=data.get("order_no"))
    warnings = [c.detail for c in decision.checks if not c.passed and c.level == "warn"]
    payload = {"tool": tool_name, "intent": intent.value, "slots": params,
               "status": "done", "data": data, "verify": verify,
               "warnings": warnings, "order_no": data.get("order_no"), "risk": risk}
    ctx.store.idem_put(key, {"ts": time.time(), "order_no": data.get("order_no"),
                             "payload": payload})
    ctx.memory.mark_fingerprint(session, fp)
    return _json(payload)


# --------------------------------------------------------------------- 输入 schema
class QueryStockInput(BaseModel):
    sku: str | None = Field(default=None, description="SKU 编码或商品名，如 SKU-1001 / 牛奶；不传查全部")
    warehouse: str | None = Field(default=None, description=f"仓库编码，{WAREHOUSE_DESC}；不传查全部仓库")


class AlertInput(BaseModel):
    days: int = Field(default=config.EXPIRY_WARN_DAYS, gt=0, le=3650,
                      description="临期预警窗口天数，默认 30")


class TransferInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    from_wh: str = Field(description=f"调出仓，{WAREHOUSE_DESC}")
    to_wh: str = Field(description=f"调入仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，指定批次号；不传按 FEFO 自动选")


class OutboundInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    warehouse: str = Field(description=f"出库仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，指定批次号")


class InboundInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    warehouse: str = Field(description=f"入库仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，批次号；不传自动生成")
    exp_days: int = Field(default=180, gt=0, le=3650, description="保质期天数，默认 180")


class StocktakeInput(BaseModel):
    warehouse: str = Field(description=f"盘点仓，{WAREHOUSE_DESC}")
    sku: str | None = Field(default=None, description="可选，SKU 编码或商品名")
    counted_qty: int | None = Field(default=None, ge=0,
                                    description="实盘数量；不传则只输出账面清单，不调账")


# --------------------------------------------------------------------- 工具工厂
def build_tools(ctx: ToolContext) -> list[StructuredTool]:
    store = ctx.store

    def _sku(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if text.upper() in store.catalog:
            return text.upper()
        return store.find_sku(text)

    def _line_payload(line, info):
        days = line.days_to_expire()
        return {"sku": line.sku, "name": info.name if info else line.sku,
                "warehouse": line.warehouse, "batch": line.batch, "qty": line.qty,
                "unit": info.unit if info else "件",
                "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                "days_to_expire": days,
                "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS}

    @tool("query_stock", description="查询库存，按批次展开并含效期。只读操作，无风险。",
          args_schema=QueryStockInput)
    def query_stock(sku: str | None = None, warehouse: str | None = None) -> str:
        sku_code = _sku(sku)
        wh = _norm_wh(warehouse)
        if sku and not sku_code:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        if warehouse and wh not in WAREHOUSES:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"仓库不存在：{warehouse}"})
        rows = [_line_payload(line, store.sku_info(line.sku))
                for line in store.lines(sku_code, wh)]
        totals: dict[str, int] = {}
        for row in rows:
            totals[row["sku"]] = totals.get(row["sku"], 0) + row["qty"]
        return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                      "status": "done",
                      "data": {"rows": rows, "total": sum(totals.values()), "by_sku": totals}})

    @tool("stock_alert", description="扫描临期批次和低于安全库存的商品。只读操作。",
          args_schema=AlertInput)
    def stock_alert(days: int = config.EXPIRY_WARN_DAYS) -> str:
        expiring, low = [], []
        totals_by_stock: dict[tuple[str, str], int] = {}
        for line in store.lines():
            key = (line.sku, line.warehouse)
            totals_by_stock[key] = totals_by_stock.get(key, 0) + line.qty
            if line.qty <= 0:
                continue
            row = _line_payload(line, store.sku_info(line.sku))
            if row["days_to_expire"] is not None and row["days_to_expire"] <= days:
                expiring.append(row)
        for (sku, wh), total in totals_by_stock.items():
            info = store.sku_info(sku)
            if not info:
                continue
            safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
            if total < safety:
                low.append({"sku": sku, "name": info.name, "warehouse": wh,
                            "qty": total, "safety": safety, "gap": safety - total})
        return _json({"tool": "stock_alert", "intent": Intent.ALERT.value, "status": "done",
                      "data": {"expiring": expiring, "low_stock": low,
                               "window_days": int(days)}})

    @tool("create_transfer", description="创建跨仓调拨单。写操作：自动过风险闸门、幂等去重、FEFO 选批次、执行后回读校验。",
          args_schema=TransferInput)
    def create_transfer(sku: str, from_wh: str, to_wh: str, qty: int,
                        batch: str | None = None) -> str:
        params = {"sku": _sku(sku), "from_wh": _norm_wh(from_wh),
                  "to_wh": _norm_wh(to_wh), "qty": int(qty), "batch": batch}
        if not params["sku"]:
            return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_transfer", intent=Intent.TRANSFER, params=params,
            execute=lambda: store.apply_transfer(
                sku=params["sku"], from_wh=params["from_wh"], to_wh=params["to_wh"],
                qty=params["qty"], batch=params["batch"],
                operator=ctx.operator, idem_key=ctx.session_id),
        )

    @tool("create_outbound", description="创建出库单。写操作：自动过风险闸门、幂等去重、FEFO 选批次、回读校验。",
          args_schema=OutboundInput)
    def create_outbound(sku: str, warehouse: str, qty: int,
                        batch: str | None = None) -> str:
        params = {"sku": _sku(sku), "warehouse": _norm_wh(warehouse),
                  "qty": int(qty), "batch": batch}
        if not params["sku"]:
            return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_outbound", intent=Intent.OUTBOUND, params=params,
            execute=lambda: store.apply_outbound(
                sku=params["sku"], warehouse=params["warehouse"], qty=params["qty"],
                batch=params["batch"], operator=ctx.operator, idem_key=ctx.session_id),
        )

    @tool("create_inbound", description="创建入库单。写操作：自动过风险闸门与幂等去重。",
          args_schema=InboundInput)
    def create_inbound(sku: str, warehouse: str, qty: int, batch: str | None = None,
                       exp_days: int = 180) -> str:
        params = {"sku": _sku(sku), "warehouse": _norm_wh(warehouse),
                  "qty": int(qty), "batch": batch, "exp_days": int(exp_days)}
        if not params["sku"]:
            return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_inbound", intent=Intent.INBOUND, params=params,
            execute=lambda: store.apply_inbound(
                sku=params["sku"], warehouse=params["warehouse"], qty=params["qty"],
                batch=params["batch"], exp_days=params["exp_days"],
                operator=ctx.operator, idem_key=ctx.session_id),
        )

    @tool("run_stocktake", description="盘点。不传实盘数量则输出账面清单；传了则生成盘盈亏并调账。",
          args_schema=StocktakeInput)
    def run_stocktake(warehouse: str, sku: str | None = None,
                      counted_qty: int | None = None) -> str:
        wh = _norm_wh(warehouse)
        sku_code = _sku(sku)
        counted = int(counted_qty) if counted_qty is not None else None

        if wh not in WAREHOUSES:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "error", "message": f"仓库不存在：{warehouse}"})
        if sku and not sku_code:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        if counted is None:
            # 只读盘点清单不应进入写入咽喉，也不应占用幂等指纹。
            rows = [_line_payload(line, store.sku_info(line.sku))
                    for line in store.lines(sku_code, wh)]
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "done",
                          "data": {"mode": "book_list", "warehouse": wh, "rows": rows}})
        return _guarded_write(ctx, tool_name="run_stocktake", intent=Intent.STOCKTAKE,
                              params={"warehouse": wh, "sku": sku_code,
                                      "counted_qty": counted},
                              execute=lambda: store.apply_stocktake(
                                  warehouse=wh, sku=sku_code, counted_qty=counted,
                                  operator=ctx.operator, idem_key=ctx.session_id))

    return [query_stock, stock_alert, create_transfer, create_outbound,
            create_inbound, run_stocktake]
````


## 编排层

_主管分派 → 业务提案 → 风控 → 执行 → 渲染_

### 09. `cargo_agent_lc/risk.py`

三层前置闸门 + 执行后回读校验　（190 行）

````python
"""风险闸门：所有写操作在执行前必须通过这里。

三层拦截：
1. 硬阻断（REJECT）—— 参数非法、库存不足、仓库/商品不存在。这类错误执行后无法回滚。
2. 转人工（NEED_APPROVAL）—— 超角色配额、超金额阈值、触碰禁调品类。
3. 软提醒（WARN）—— 临期批次、库存将低于安全线。只记录，不拦。
"""
from __future__ import annotations

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config
from .models import Decision, Intent, ParsedIntent, RiskCheck, RiskDecision
from .store import WAREHOUSES, Store

WRITE_INTENTS = {Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND, Intent.STOCKTAKE}


class RiskGate:
    def __init__(self, store: Store):
        self.store = store

    # ------------------------------------------------------------------ 前置
    def precheck(self, parsed: ParsedIntent, role: str = config.DEFAULT_ROLE) -> RiskDecision:
        intent, slots = parsed.intent, parsed.slots
        checks: list[RiskCheck] = []
        reasons: list[str] = []
        hard_block = False
        need_approval = False

        def add(name: str, ok: bool, level: str, detail: str) -> None:
            nonlocal hard_block, need_approval
            checks.append(RiskCheck(name=name, passed=ok, level=level, detail=detail))
            if not ok:
                if level == "block":
                    hard_block = True
                    reasons.append(detail)
                elif level == "warn":
                    reasons.append(detail)
                elif level == "approval":
                    need_approval = True
                    reasons.append(detail)

        if intent not in WRITE_INTENTS:
            return RiskDecision(decision=Decision.ALLOW, checks=[], reasons=[])

        sku = slots.get("sku")
        qty = slots.get("qty")
        impact_qty = qty

        if sku and sku not in self.store.catalog:
            add("商品存在性", False, "block", f"商品 {sku} 不在主数据中，已阻断")
        elif sku:
            add("商品存在性", True, "info", f"商品 {sku} 校验通过")

        warehouses = [w for w in (slots.get("warehouse"), slots.get("from_wh"), slots.get("to_wh")) if w]
        for wh in warehouses:
            if wh not in WAREHOUSES:
                add("仓库合法性", False, "block", f"仓库 {wh} 不存在")
        if warehouses and all(wh in WAREHOUSES for wh in warehouses):
            add("仓库合法性", True, "info", "仓库编码校验通过")

        if intent is Intent.TRANSFER and slots.get("from_wh") and slots.get("from_wh") == slots.get("to_wh"):
            add("调拨路径", False, "block", "调出仓与调入仓相同，已阻断")

        if intent in {Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND}:
            if not isinstance(qty, int) or qty <= 0:
                add("数量合法性", False, "block", "数量必须为正整数")
            else:
                add("数量合法性", True, "info", f"数量 {qty} 校验通过")
        elif intent is Intent.STOCKTAKE:
            counted = slots.get("counted_qty")
            if not isinstance(counted, int) or counted < 0:
                add("盘点数量合法性", False, "block", "实盘数量必须为非负整数")
            elif sku and slots.get("warehouse"):
                book = self.store.total(sku, slots["warehouse"])
                impact_qty = abs(counted - book)
                add("盘点调整量", True, "info",
                    f"账面 {book}，实盘 {counted}，调整量 {impact_qty}")

        # 库存充足性：库存不够是硬错误，执行必然失败，直接阻断
        if intent in {Intent.TRANSFER, Intent.OUTBOUND} and isinstance(qty, int) and qty > 0:
            wh = slots.get("from_wh") or slots.get("warehouse")
            if sku and wh:
                available = self.store.total(sku, wh)
                if available < qty:
                    add("库存充足性", False, "block",
                        f"{WAREHOUSES.get(wh, wh)} 可用 {available}，不足 {qty}，已阻断")
                else:
                    add("库存充足性", True, "info", f"{WAREHOUSES.get(wh, wh)} 可用 {available}，满足 {qty}")
                    if available - qty < config.SAFETY_STOCK.get(
                            sku, config.DEFAULT_SAFETY_STOCK):
                        add("安全库存", False, "warn",
                            f"执行后 {WAREHOUSES.get(wh, wh)} 剩余 {available - qty}，低于安全库存")

        # 角色配额
        limits = config.ROLE_LIMITS.get(role, config.ROLE_LIMITS[config.DEFAULT_ROLE])
        if isinstance(impact_qty, int) and impact_qty > 0:
            if impact_qty > limits["qty"]:
                add("角色配额", False, "approval",
                    f"调整量 {impact_qty} 超过 {role} 单笔上限 {limits['qty']}，需上级审批")
            else:
                add("角色配额", True, "info", f"调整量 {impact_qty} 在 {role} 配额内")
            info = self.store.sku_info(sku) if sku else None
            if info and impact_qty * info.unit_price > limits["value"]:
                add("金额阈值", False, "approval",
                    f"货值变动 ￥{impact_qty * info.unit_price:,.0f} 超过阈值 "
                    f"￥{limits['value']:,.0f}，需审批")
            elif info:
                add("金额阈值", True, "info",
                    f"货值变动 ￥{impact_qty * info.unit_price:,.0f} 在阈值内")

        # 品类禁调
        info = self.store.sku_info(sku) if sku else None
        if intent is Intent.TRANSFER and info and info.category in config.TRANSFER_BLOCKED_CATEGORIES:
            add("品类合规", False, "approval", f"{info.category} 品类禁止跨仓调拨，需专项审批")

        # 临期批次提醒
        if intent in {Intent.TRANSFER, Intent.OUTBOUND} and sku:
            wh = slots.get("from_wh") or slots.get("warehouse")
            urgent = []
            for line in self.store.lines(sku, wh):
                days = line.days_to_expire()
                if days is not None and days <= config.EXPIRY_URGENT_DAYS:
                    urgent.append(line)
            if urgent:
                batch_desc = "、".join(f"{line.batch}(剩{line.days_to_expire()}天)" for line in urgent)
                add("效期优先", False, "warn",
                    f"该仓存在临期批次 {batch_desc}，将按 FEFO 优先出库")

        if hard_block:
            decision = Decision.REJECT
        elif need_approval:
            decision = Decision.NEED_APPROVAL
        else:
            decision = Decision.ALLOW
        return RiskDecision(decision=decision, reasons=reasons, checks=checks)

    # ------------------------------------------------------------------ 审批人校验
    @staticmethod
    def can_approve(role: str) -> bool:
        return bool(config.ROLE_LIMITS.get(role, {}).get("can_approve"))

    # ------------------------------------------------------------------ 执行后校验
    @staticmethod
    def verify_write(intent: Intent, slots: dict, result: dict) -> dict:
        """回读校验：执行成功 ≠ 账对了。必须校验前后库存差额。"""
        checks: list[dict] = []
        if not isinstance(result, dict):
            return {"passed": False, "checks": [{"name": "返回结构", "passed": False}]}
        qty = slots.get("qty") or 0

        if intent is Intent.TRANSFER:
            checks.append({
                "name": "调出仓扣减", "passed": result.get("from_after") == result.get("from_before", 0) - qty,
                "detail": f"{result.get('from_before')} → {result.get('from_after')}（期望 -{qty}）",
            })
            checks.append({
                "name": "调入仓增加", "passed": result.get("to_after") == result.get("to_before", 0) + qty,
                "detail": f"{result.get('to_before')} → {result.get('to_after')}（期望 +{qty}）",
            })
        elif intent is Intent.OUTBOUND:
            checks.append({
                "name": "出库扣减", "passed": result.get("after") == result.get("before", 0) - qty,
                "detail": f"{result.get('before')} → {result.get('after')}（期望 -{qty}）",
            })
        elif intent is Intent.INBOUND:
            checks.append({
                "name": "入库增加", "passed": result.get("after") == result.get("before", 0) + qty,
                "detail": f"{result.get('before')} → {result.get('after')}（期望 +{qty}）",
            })
        elif intent is Intent.STOCKTAKE and "diff" in result:
            ok = result.get("after") == result.get("counted")
            checks.append({"name": "账实一致", "passed": ok,
                           "detail": f"调整后账面 {result.get('after')}，实盘 {result.get('counted')}"})

        allocation = result.get("allocation") or []
        if allocation:
            allocated = sum(item.get("qty", 0) for item in allocation)
            checks.append({"name": "批次分配守恒", "passed": allocated == qty,
                           "detail": f"分配合计 {allocated}，单据数量 {qty}"})

        return {"passed": all(c["passed"] for c in checks), "checks": checks}
````

### 10. `cargo_agent_lc/nlu.py`

规则意图分类与槽位抽取（不调模型）　（152 行）

````python
"""NLU：规则版意图分类 + 槽位抽取。

设计取向：意图空间窄（5 写 2 读），规则路由是确定性的快路径；
规则搞不定（意图未知 / 槽位缺失）才交给 LangChain agent 图，由模型填参。
"""
from __future__ import annotations

import re

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .models import Intent, ParsedIntent
from .store import Store

# 顺序即优先级：先匹配更具体的意图
INTENT_RULES: list[tuple[Intent, tuple[str, ...]]] = [
    (Intent.KNOWLEDGE, ("知识库", "制度", "规范", "流程", "怎么处理", "如何处理",
                        "如何操作", "怎么操作", "审批规则", "权限规则", "操作说明",
                        "常见问题", "是什么", "什么规则", "怎么审批",
                        "哪些审批", "审批要求", "审批条件")),
    (Intent.ALERT, ("预警", "临期", "快过期", "要过期", "缺货", "低库存", "安全库存", "补货")),
    (Intent.TRANSFER, ("调拨", "调到", "移到", "调往", "转运", "调过去", "移库",
                       "调货", "挪货", "挪到")),
    (Intent.OUTBOUND, ("出库", "发货", "领用", "发出", "出仓", "提货")),
    (Intent.INBOUND, ("入库", "收货", "到货", "上架", "进仓")),
    (Intent.STOCKTAKE, ("盘点", "对账", "盘库", "清点")),
    (Intent.QUERY_STOCK, ("库存", "还有多少", "查一下", "查询", "余量", "剩多少", "有多少", "够不够")),
]

SLOT_LABELS = {
    "sku": "商品（哪个 SKU）",
    "warehouse": "仓库",
    "from_wh": "调出仓",
    "to_wh": "调入仓",
    "qty": "数量",
    "counted_qty": "实盘数量",
}

REQUIRED_SLOTS = {
    Intent.QUERY_STOCK: (),
    Intent.ALERT: (),
    Intent.TRANSFER: ("sku", "from_wh", "to_wh", "qty"),
    Intent.OUTBOUND: ("sku", "warehouse", "qty"),
    Intent.INBOUND: ("sku", "warehouse", "qty"),
    Intent.STOCKTAKE: ("warehouse",),
    Intent.KNOWLEDGE: ("query",),
    Intent.UNKNOWN: (),
}

QTY_RE = re.compile(r"(\d+)\s*(箱|件|托|个|瓶|包|袋)")
COUNTED_RE = re.compile(
    r"(?:实盘(?:数量)?|实际盘点|盘点数|盘到)\s*(?:为|是|[:：])?\s*"
    r"(\d+)\s*(?:箱|件|托|个|瓶|包|袋)?"
)
SKU_TOKEN_RE = re.compile(r"SKU\s*[-－]?\s*(\d{3,})", re.IGNORECASE)
WH_RE = re.compile(r"([ABC])\s*仓")
FROM_RE = re.compile(r"从\s*([ABC])")
TO_RE = re.compile(r"(?:到|至|去|往)\s*([ABC])")
BATCH_RE = re.compile(r"批次\s*[:：]?\s*([A-Za-z0-9\-]{2,})")
# 「调 600箱 到 B仓」这类词中间夹了数量，关键词匹配会漏，用模式补
TRANSFER_PATTERN = re.compile(r"调[^，。；\s]{0,12}?(到|至|往|去)")
DATE_WORDS = {"今天": 0, "明天": 1, "明早": 1, "明日": 1, "后天": 2, "大后天": 3}


def _extract(text: str, store: Store, intent: Intent) -> dict:
    slots: dict = {}
    if intent is Intent.KNOWLEDGE:
        slots["query"] = text
        slots["top_k"] = 3
    m = QTY_RE.search(text)
    if m:
        slots["qty"] = int(m.group(1))
    m = BATCH_RE.search(text)
    if m:
        slots["batch"] = m.group(1)

    sku = store.find_sku(text)
    if sku:
        slots["sku"] = sku
    elif (m_sku := SKU_TOKEN_RE.search(text)):
        # 保留未知 SKU，让风险闸门给出明确阻断，而不是把它当成“查全部”。
        slots["sku"] = f"SKU-{m_sku.group(1)}"

    from_wh = to_wh = None
    m_from = FROM_RE.search(text)
    m_to = TO_RE.search(text)
    whs = WH_RE.findall(text)
    if m_from:
        from_wh = f"WH-{m_from.group(1)}"
    if m_to:
        to_wh = f"WH-{m_to.group(1)}"
    if len(whs) >= 2:
        from_wh = from_wh or f"WH-{whs[0]}"
        to_wh = to_wh or f"WH-{whs[1]}"

    if from_wh:
        slots["from_wh"] = from_wh
    if to_wh:
        slots["to_wh"] = to_wh
    # 调拨用 from_wh / to_wh 表达，不再冗余写 warehouse，否则幂等指纹会不一致
    if intent is not Intent.TRANSFER:
        if from_wh:
            slots["warehouse"] = from_wh
        elif len(whs) == 1:
            slots["warehouse"] = f"WH-{whs[0]}"

    for word, days in DATE_WORDS.items():
        if word in text:
            slots["due_in_days"] = days
            break
    if intent is Intent.STOCKTAKE and (m_counted := COUNTED_RE.search(text)):
        slots["counted_qty"] = int(m_counted.group(1))
    return slots


def classify(text: str) -> tuple[Intent, float]:
    best, best_hits = Intent.UNKNOWN, 0
    for intent, keywords in INTENT_RULES:
        hits = sum(1 for kw in keywords if kw in text)
        if hits > best_hits:
            best, best_hits = intent, hits
    if TRANSFER_PATTERN.search(text) and best is not Intent.TRANSFER:
        return Intent.TRANSFER, 0.85
    if best_hits == 0:
        return Intent.UNKNOWN, 0.3
    return best, 0.95 if best_hits >= 2 else 0.75


def parse(text: str, store: Store) -> ParsedIntent:
    """确定性解析。返回的 intent / missing 由上层决定走规则工具直调还是交给 agent 图。"""
    text = (text or "").strip()
    intent, confidence = classify(text)
    slots = _extract(text, store, intent)
    return _finalize(intent, slots, confidence, source="rule", raw=text)


def _finalize(intent: Intent, slots: dict, confidence: float, *, source: str,
              raw: str, notes: list[str] | None = None) -> ParsedIntent:
    required = REQUIRED_SLOTS.get(intent, ())
    missing = [name for name in required if slots.get(name) in (None, "", 0)]
    if (intent is Intent.STOCKTAKE
            and not (slots.get("sku") and slots.get("counted_qty") is not None)):
        notes = (notes or []) + ["未提供实盘数量，仅输出账面盘点清单"]
    return ParsedIntent(intent=intent, slots=slots, missing=missing,
                        confidence=confidence, source=source, raw=raw, notes=notes or [])
````

### 11. `cargo_agent_lc/memory.py`

会话态、待补槽位、幂等指纹，LRU 淘汰　（117 行）

````python
"""会话记忆：短期上下文 + 槽位补齐 + 幂等指纹。

分三层（本项目只实现前两层，第三层留给向量库）：
1. 会话态：当前意图、待补槽位、待审批工单。
2. 操作指纹：用于识别 5 分钟内的重复提交。
3. 长期偏好：常用仓库、惯用商品，落在向量库，此处预留接口。

线程安全：FastAPI 会把同步端点丢进线程池并发执行，get()/reset() 必须持锁。
内存上限：会话按 LRU 淘汰（默认 256 个），防止长期运行无限增长。
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config


@dataclass
class Session:
    session_id: str
    turns: int = 0
    last_intent: str | None = None
    last_slots: dict = field(default_factory=dict)
    pending: dict | None = None
    pending_ticket: str | None = None
    fingerprints: dict[str, float] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)

    def touch(self, user_text: str, reply: str, intent: str) -> None:
        self.turns += 1
        self.last_intent = intent
        self.history.append({"turn": self.turns, "user": user_text, "agent": reply})
        self.history = self.history[-20:]


class SessionMemory:
    def __init__(self, max_sessions: int = config.SESSION_MAX_ENTRIES) -> None:
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_sessions

    def get(self, session_id: str) -> Session:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                session = Session(session_id=session_id)
                self._sessions[session_id] = session
            else:
                self._sessions.move_to_end(session_id)  # LRU：最近使用沉底
            while len(self._sessions) > self._max:       # 淘汰最久未活跃会话
                self._sessions.popitem(last=False)
            return session

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    # ------------------------------------------------------------------ 快照恢复
    def dump(self) -> list[dict]:
        """导出全部会话（供快照持久化）。"""
        with self._lock:
            return [
                {"session_id": s.session_id, "turns": s.turns,
                 "last_intent": s.last_intent, "last_slots": s.last_slots,
                 "pending": s.pending, "pending_ticket": s.pending_ticket,
                 "fingerprints": dict(s.fingerprints), "history": list(s.history)}
                for s in self._sessions.values()
            ]

    def restore(self, items: list[dict]) -> int:
        """从快照恢复会话。返回恢复的会话数。"""
        n = 0
        with self._lock:
            for item in items or []:
                try:
                    session = Session(
                        session_id=str(item["session_id"]),
                        turns=int(item.get("turns", 0)),
                        last_intent=item.get("last_intent"),
                        last_slots=item.get("last_slots") or {},
                        pending=item.get("pending"),
                        pending_ticket=item.get("pending_ticket"),
                        fingerprints={k: float(v) for k, v in (item.get("fingerprints") or {}).items()},
                        history=list(item.get("history") or []),
                    )
                except (KeyError, TypeError, ValueError):
                    continue  # 单条损坏不拖垮整体
                self._sessions[session.session_id] = session
                n += 1
            while len(self._sessions) > self._max:  # 恢复同样受 LRU 上限约束
                self._sessions.popitem(last=False)
        return n

    @staticmethod
    def mark_fingerprint(session: Session, fingerprint: str) -> None:
        session.fingerprints[fingerprint] = time.time()
        if len(session.fingerprints) > 50:
            cutoff = time.time() - 3600
            session.fingerprints = {k: v for k, v in session.fingerprints.items() if v >= cutoff}

    def recent_fingerprint(self, session: Session, fingerprint: str, window_seconds: int) -> float | None:
        ts = session.fingerprints.get(fingerprint)
        if ts and time.time() - ts <= window_seconds:
            return ts
        return None
````

### 12. `cargo_agent_lc/knowledge.py`

本地 RAG 文档切分、BM25 检索和来源引用　（276 行）

````python
"""轻量本地 RAG 知识库。

知识文档会被解析、分块并建立 BM25 索引。查询返回带来源的检索片段，
上层知识 Agent 使用这些片段生成可追溯的回答。
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


SUPPORTED_SUFFIXES = {".md", ".txt"}
SYNONYMS = {
    "调货": "调拨",
    "移库": "调拨",
    "转运": "调拨",
    "出货": "出库",
    "发货": "出库",
    "进货": "入库",
    "收货": "入库",
    "安全线": "安全库存",
    "审核": "审批",
}


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    title: str
    source: str
    section: str
    text: str
    terms: Counter


class KnowledgeBase:
    def __init__(self, directory: str | Path, *, chunk_size: int = 520,
                 overlap: int = 80):
        self.directory = Path(directory)
        self.chunk_size = chunk_size
        self.overlap = overlap
        self._lock = threading.RLock()
        self._chunks: list[KnowledgeChunk] = []
        self._documents = 0
        self._idf: dict[str, float] = {}
        self._avgdl = 1.0
        self.reload()

    @property
    def document_count(self) -> int:
        with self._lock:
            return self._documents

    @property
    def chunk_count(self) -> int:
        with self._lock:
            return len(self._chunks)

    def status(self) -> dict:
        with self._lock:
            sources = sorted({
                chunk.source for chunk in self._chunks
            })
            return {
                "enabled": bool(self._chunks),
                "directory": str(self.directory),
                "documents": self._documents,
                "chunks": len(self._chunks),
                "sources": sources,
                "retrieval": "local_bm25",
            }

    def reload(self) -> dict:
        files = []
        if self.directory.exists():
            files = sorted(
                path for path in self.directory.iterdir()
                if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
            )
        chunks: list[KnowledgeChunk] = []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            chunks.extend(self._chunk_document(path, text))

        with self._lock:
            self._chunks = chunks
            self._documents = len(files)
            self._avgdl = (
                sum(len(chunk.terms) for chunk in chunks) / len(chunks)
                if chunks else 1.0
            )
            self._idf = self._build_idf(chunks)
        return self.status()

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        query = (query or "").strip()
        if not query:
            return []
        query_terms = set(self._tokenize(query))
        if not query_terms:
            return []

        with self._lock:
            chunks = list(self._chunks)
            idf = dict(self._idf)
            avgdl = self._avgdl

        scored: list[tuple[float, KnowledgeChunk]] = []
        for chunk in chunks:
            score = 0.0
            length = max(1, len(chunk.terms))
            for term in query_terms:
                frequency = chunk.terms.get(term, 0)
                if frequency <= 0:
                    continue
                inverse = idf.get(term, 0.0)
                denominator = frequency + 1.5 * (
                    1 - 0.75 + 0.75 * length / max(avgdl, 1)
                )
                score += inverse * frequency * 2.5 / denominator
            if score:
                title_terms = set(self._tokenize(chunk.title + " " + chunk.section))
                score += 1.8 * len(query_terms & title_terms)
                normalized_query = self._normalize(query)
                if normalized_query and normalized_query in self._normalize(chunk.text):
                    score += 3.0
                coverage = len(query_terms & set(chunk.terms)) / len(query_terms)
                score += coverage * 1.5
                scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
        result = []
        for score, chunk in scored[:max(1, min(int(top_k), 10))]:
            result.append({
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "section": chunk.section,
                "source": chunk.source,
                "score": round(score, 4),
                "text": chunk.text.strip(),
            })
        return result

    def retrieval_payload(self, query: str, top_k: int = 3) -> dict:
        hits = self.search(query, top_k)
        sources = []
        for hit in hits:
            if hit["source"] not in sources:
                sources.append(hit["source"])
        if hits:
            answer = (
                "根据知识库检索结果：\n\n"
                + "\n\n".join(
                    f"【{hit['title']} · {hit['section']}】\n{hit['text']}"
                    for hit in hits[:2]
                )
            )
            status = "done"
            message = ""
        else:
            answer = "知识库中没有检索到足够相关的内容。"
            status = "done"
            message = answer
        return {
            "tool": "search_knowledge",
            "intent": "knowledge",
            "status": status,
            "query": query,
            "data": {
                "answer": answer,
                "results": hits,
                "sources": sources,
                "retrieval": "local_bm25",
            },
            "message": message,
        }

    def _chunk_document(self, path: Path, text: str) -> list[KnowledgeChunk]:
        raw_sections = re.split(r"(?m)^(#{1,6})\s+(.+?)\s*$", text)
        sections: list[tuple[str, str]] = []
        document_title = path.stem
        if raw_sections and raw_sections[0].strip():
            sections.append(("概述", raw_sections[0].strip()))
        for index in range(1, len(raw_sections), 3):
            heading = raw_sections[index + 1].strip()
            body = raw_sections[index + 2].strip()
            if index == 1 and not sections:
                document_title = heading
            if body:
                sections.append((heading, body))

        chunks: list[KnowledgeChunk] = []
        for section_name, body in sections:
            paragraphs = [
                paragraph.strip()
                for paragraph in re.split(r"\n\s*\n|(?<=。)\s*\n", body)
                if paragraph.strip()
            ]
            buffer = ""
            for paragraph in paragraphs:
                if len(buffer) + len(paragraph) + 2 <= self.chunk_size:
                    buffer = f"{buffer}\n\n{paragraph}".strip()
                    continue
                if buffer:
                    chunks.append(self._make_chunk(
                        path, document_title, section_name, buffer, len(chunks)
                    ))
                while len(paragraph) > self.chunk_size:
                    cut = max(
                        paragraph.rfind("。", 0, self.chunk_size),
                        paragraph.rfind("\n", 0, self.chunk_size),
                        self.chunk_size,
                    )
                    piece = paragraph[:cut].strip()
                    paragraph = paragraph[cut:].strip()
                    if piece:
                        chunks.append(self._make_chunk(
                            path, document_title, section_name, piece, len(chunks)
                        ))
                buffer = paragraph
            if buffer:
                chunks.append(self._make_chunk(
                    path, document_title, section_name, buffer, len(chunks)
                ))
        return chunks

    def _make_chunk(self, path: Path, title: str, section: str,
                    text: str, index: int) -> KnowledgeChunk:
        return KnowledgeChunk(
            chunk_id=f"{path.stem}:{section}:{index}",
            title=title,
            source=path.name,
            section=section,
            text=text,
            terms=Counter(self._tokenize(f"{title} {section} {text}")),
        )

    @classmethod
    def _build_idf(cls, chunks: Iterable[KnowledgeChunk]) -> dict[str, float]:
        chunks = list(chunks)
        document_frequency: dict[str, int] = defaultdict(int)
        for chunk in chunks:
            document_frequency.update({term: 1 for term in chunk.terms})
        count = max(len(chunks), 1)
        return {
            term: math.log((count + 1) / (frequency + 1)) + 1
            for term, frequency in document_frequency.items()
        }

    @staticmethod
    def _normalize(text: str) -> str:
        normalized = text.lower()
        for source, target in SYNONYMS.items():
            normalized = normalized.replace(source, target)
        return re.sub(r"\s+", "", normalized)

    @classmethod
    def _tokenize(cls, text: str) -> list[str]:
        normalized = cls._normalize(text)
        tokens: list[str] = []
        for part in re.findall(r"[a-z0-9][a-z0-9_-]*|[\u4e00-\u9fff]+", normalized):
            if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", part):
                if len(part) > 1:
                    tokens.append(part)
                continue
            if len(part) == 1:
                tokens.append(part)
            else:
                tokens.extend(part[index:index + 2]
                              for index in range(len(part) - 1))
        return [token for token in tokens if token.strip()]
````

### 13. `cargo_agent_lc/multi_agent.py`

多 Agent 注册、权限、提案、风控与 trace　（706 行）

````python
"""多 Agent 编排与边界控制。

架构：
    OrchestratorAgent
      ├─ InventoryQueryAgent    只读
      ├─ WarehouseOperationsAgent  仅生成写入提案
      ├─ InventoryControlAgent     仅生成盘点提案
      ├─ RiskControlAgent          确定性风险判断与审批建单
      └─ ExecutionService          唯一库存写入执行者

模型只用于理解长尾指令和补全参数。库存事实来自工具，风险结论来自 RiskGate，
库存变更只能通过 ExecutionService 调用原有受控工具完成。
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则相对导入会失败。
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config
from .audit import AuditLog
from .knowledge import KnowledgeBase
from .memory import Session, SessionMemory
from .models import Decision, Intent, ParsedIntent, RiskDecision
from .risk import RiskGate
from .store import Store
from .tools import (
    TOOL_BY_INTENT,
    AlertInput,
    InboundInput,
    OutboundInput,
    QueryStockInput,
    ToolContext,
    TransferInput,
    _json,
    _norm_wh,
)

ToolInvoker = Callable[[ToolContext, Intent, dict], dict]


class ProposedStocktakeInput(BaseModel):
    warehouse: str = Field(description="盘点仓，WH-A / WH-B / WH-C")
    sku: str = Field(description="SKU 编码或商品名")
    counted_qty: int = Field(ge=0, description="实盘数量")


AGENT_REGISTRY: dict[str, dict[str, Any]] = {
    "orchestrator_agent": {
        "role": "识别意图、补槽、选择专业 Agent、限制转交次数并汇总结果",
        "allowed_tools": [],
        "can_write": False,
        "can_approve": False,
    },
    "inventory_query_agent": {
        "role": "查询库存批次、效期、临期和低库存风险",
        "allowed_tools": ["query_stock", "stock_alert"],
        "can_write": False,
        "can_approve": False,
    },
    "knowledge_agent": {
        "role": "检索本地仓储制度、流程、审批规则和操作说明，并返回文档来源",
        "allowed_tools": ["search_knowledge"],
        "can_write": False,
        "can_approve": False,
    },
    "warehouse_operations_agent": {
        "role": "生成入库、出库和调拨的结构化操作提案",
        "allowed_tools": ["create_transfer", "create_outbound", "create_inbound"],
        "can_write": False,
        "can_approve": False,
    },
    "inventory_control_agent": {
        "role": "生成盘点清单和盘点调整提案",
        "allowed_tools": ["run_stocktake"],
        "can_write": False,
        "can_approve": False,
    },
    "risk_control_agent": {
        "role": "确定性校验库存、配额、金额、仓库和品类，并创建审批工单",
        "allowed_tools": [],
        "can_write": False,
        "can_approve": False,
    },
    "execution_service": {
        "role": "唯一允许执行库存写入并进行回读校验的服务",
        "allowed_tools": [
            "create_transfer", "create_outbound", "create_inbound", "run_stocktake"
        ],
        "can_write": True,
        "can_approve": False,
    },
}

READ_ROUTES = {
    Intent.QUERY_STOCK: "inventory_query_agent",
    Intent.ALERT: "inventory_query_agent",
}
WRITE_ROUTES = {
    Intent.TRANSFER: "warehouse_operations_agent",
    Intent.OUTBOUND: "warehouse_operations_agent",
    Intent.INBOUND: "warehouse_operations_agent",
    Intent.STOCKTAKE: "inventory_control_agent",
}
KNOWLEDGE_ROUTE = {Intent.KNOWLEDGE: "knowledge_agent"}


@dataclass(frozen=True)
class ActionProposal:
    proposal_id: str
    trace_id: str
    intent: Intent
    slots: dict
    requested_by: str
    session_id: str
    role: str
    operator: str
    agent: str

    def as_dict(self) -> dict:
        return {
            "proposal_id": self.proposal_id,
            "trace_id": self.trace_id,
            "intent": self.intent.value,
            "slots": self.slots,
            "requested_by": self.requested_by,
            "session_id": self.session_id,
            "role": self.role,
            "operator": self.operator,
            "agent": self.agent,
        }


@dataclass(frozen=True)
class ApprovedProposal:
    proposal: ActionProposal
    decision: RiskDecision


@dataclass
class MultiAgentOutcome:
    payload: dict
    path: str
    trace: list[dict] = field(default_factory=list)
    agents: list[str] = field(default_factory=list)


class TraceRecorder:
    def __init__(self, audit: AuditLog):
        self.audit = audit
        self.trace_id = f"T{uuid.uuid4().hex[:12].upper()}"
        self.events: list[dict] = []

    def add(self, agent: str, action: str, status: str,
            *, from_agent: str | None = None, detail: str = "") -> None:
        event = {
            "seq": len(self.events) + 1,
            "trace_id": self.trace_id,
            "at": datetime.now().isoformat(timespec="seconds"),
            "from": from_agent,
            "agent": agent,
            "action": action,
            "status": status,
            "detail": detail,
        }
        self.events.append(event)
        self.audit.write("agent_trace", **event)


class InventoryQueryAgent:
    name = "inventory_query_agent"
    allowed_intents = frozenset(READ_ROUTES)

    def execute(self, intent: Intent, slots: dict, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        if intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许处理 {intent.value}")
        return invoke(ctx, intent, slots)


class InventoryKnowledgeAgent:
    name = "knowledge_agent"

    def execute(self, query: str, top_k: int, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        return invoke(ctx, Intent.KNOWLEDGE, {
            "query": query,
            "top_k": max(1, min(int(top_k), 8)),
        })


class _ProposalAgent:
    name = ""
    allowed_intents: frozenset[Intent] = frozenset()

    def propose(self, parsed: ParsedIntent, session: Session, operator: str,
                role: str, trace_id: str) -> ActionProposal:
        if parsed.intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许处理 {parsed.intent.value}")
        if parsed.missing:
            raise ValueError("缺少必要参数：" + "、".join(parsed.missing))
        return ActionProposal(
            proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
            trace_id=trace_id,
            intent=parsed.intent,
            slots=dict(parsed.slots),
            requested_by=session.session_id,
            session_id=session.session_id,
            role=role,
            operator=operator,
            agent=self.name,
        )


class WarehouseOperationsAgent(_ProposalAgent):
    name = "warehouse_operations_agent"
    allowed_intents = frozenset({
        Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND,
    })


class InventoryControlAgent(_ProposalAgent):
    name = "inventory_control_agent"
    allowed_intents = frozenset({Intent.STOCKTAKE})


class RiskControlAgent:
    name = "risk_control_agent"

    def __init__(self, store: Store, gate: RiskGate, audit: AuditLog):
        self.store = store
        self.gate = gate
        self.audit = audit

    def approve(self, proposal: ActionProposal, session: Session,
                *, raw: str = "") -> tuple[RiskDecision, ApprovedProposal | None]:
        parsed = ParsedIntent(intent=proposal.intent, slots=dict(proposal.slots))
        decision = self.gate.precheck(parsed, proposal.role)
        self.audit.write(
            "risk",
            session=proposal.session_id,
            trace_id=proposal.trace_id,
            proposal_id=proposal.proposal_id,
            agent=self.name,
            decision=decision.as_dict(),
        )

        if decision.decision is Decision.NEED_APPROVAL:
            ticket_id = self.store.create_ticket({
                "intent": proposal.intent.value,
                "slots": dict(proposal.slots),
                "role": proposal.role,
                "operator": proposal.operator,
                "session_id": proposal.session_id,
                "reasons": decision.reasons,
                "tool": TOOL_BY_INTENT[proposal.intent],
                "raw": raw,
                "trace_id": proposal.trace_id,
                "proposal_id": proposal.proposal_id,
                "requested_by_agent": proposal.agent,
            })
            decision.ticket_id = ticket_id
            session.pending_ticket = ticket_id
            self.audit.write(
                "approval_required",
                session=proposal.session_id,
                trace_id=proposal.trace_id,
                proposal_id=proposal.proposal_id,
                ticket=ticket_id,
                reasons=decision.reasons,
            )

        if decision.decision is Decision.ALLOW:
            return decision, ApprovedProposal(proposal=proposal, decision=decision)
        return decision, None

    def recheck_approved_ticket(
            self, proposal: ActionProposal) -> tuple[RiskDecision, ApprovedProposal | None]:
        """人工审批后按最高配额再次核验，但不重复创建工单。"""
        decision = self.gate.precheck(
            ParsedIntent(intent=proposal.intent, slots=dict(proposal.slots)), "admin"
        )
        self.audit.write(
            "approval_recheck",
            session=proposal.session_id,
            trace_id=proposal.trace_id,
            proposal_id=proposal.proposal_id,
            agent=self.name,
            decision=decision.as_dict(),
        )
        if decision.decision is Decision.ALLOW:
            return decision, ApprovedProposal(proposal=proposal, decision=decision)
        return decision, None


class ExecutionService:
    name = "execution_service"
    allowed_intents = frozenset(WRITE_ROUTES)

    def execute(self, approved: ApprovedProposal, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        proposal = approved.proposal
        if proposal.intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许执行 {proposal.intent.value}")
        if approved.decision.decision is not Decision.ALLOW:
            raise PermissionError("未获风险控制 Agent 放行")
        return invoke(ctx, proposal.intent, proposal.slots)


class MultiAgentOrchestrator:
    def __init__(self, store: Store, gate: RiskGate, memory: SessionMemory,
                 audit: AuditLog, knowledge: KnowledgeBase):
        self.store = store
        self.memory = memory
        self.audit = audit
        self.query_agent = InventoryQueryAgent()
        self.knowledge_agent = InventoryKnowledgeAgent()
        self.warehouse_agent = WarehouseOperationsAgent()
        self.inventory_agent = InventoryControlAgent()
        self.risk_agent = RiskControlAgent(store, gate, audit)
        self.executor = ExecutionService()

    @staticmethod
    def agent_catalog() -> dict[str, dict[str, Any]]:
        return AGENT_REGISTRY

    def _proposal_agent(self, intent: Intent) -> _ProposalAgent:
        if intent in self.warehouse_agent.allowed_intents:
            return self.warehouse_agent
        if intent in self.inventory_agent.allowed_intents:
            return self.inventory_agent
        raise PermissionError(f"没有可处理 {intent.value} 的写入 Agent")

    def run_parsed(self, parsed: ParsedIntent, session: Session, text: str,
                   operator: str, role: str, ctx: ToolContext,
                   invoke: ToolInvoker) -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit)
        trace.add("orchestrator_agent", "request_received", "ok",
                  from_agent="user", detail=f"intent={parsed.intent.value}")

        if parsed.intent in READ_ROUTES:
            agent = READ_ROUTES[parsed.intent]
            trace.add(agent, "handoff", "ok", from_agent="orchestrator_agent",
                      detail=parsed.intent.value)
            payload = self.query_agent.execute(parsed.intent, parsed.slots, ctx, invoke)
            trace.add(agent, "read_completed", payload.get("status", "error"),
                      from_agent="orchestrator_agent")
            return MultiAgentOutcome(payload, "multi_rule", trace.events,
                                     ["orchestrator_agent", agent])

        if parsed.intent is Intent.KNOWLEDGE:
            trace.add("knowledge_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="search_knowledge")
            payload = self.knowledge_agent.execute(
                str(parsed.slots.get("query") or text),
                int(parsed.slots.get("top_k", 3)),
                ctx,
                invoke,
            )
            trace.add("knowledge_agent", "retrieval_completed",
                      payload.get("status", "error"),
                      from_agent="orchestrator_agent",
                      detail=f"sources={','.join(payload.get('data', {}).get('sources', []))}")
            return MultiAgentOutcome(
                payload, "multi_rule", trace.events,
                ["orchestrator_agent", "knowledge_agent"],
            )

        if parsed.intent is Intent.STOCKTAKE and parsed.slots.get("counted_qty") is None:
            trace.add("inventory_control_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="book_list")
            payload = invoke(ctx, Intent.STOCKTAKE, parsed.slots)
            trace.add("inventory_control_agent", "book_list_completed",
                      payload.get("status", "error"), from_agent="orchestrator_agent")
            return MultiAgentOutcome(
                payload, "multi_rule", trace.events,
                ["orchestrator_agent", "inventory_control_agent"],
            )

        if parsed.intent not in WRITE_ROUTES:
            raise ValueError(f"不支持的意图：{parsed.intent.value}")

        proposal_agent = self._proposal_agent(parsed.intent)
        trace.add(proposal_agent.name, "handoff", "ok",
                  from_agent="orchestrator_agent", detail=parsed.intent.value)
        proposal = proposal_agent.propose(parsed, session, operator, role, trace.trace_id)
        trace.add(proposal_agent.name, "proposal_created", "ok",
                  from_agent="orchestrator_agent", detail=proposal.proposal_id)
        return self.run_proposal(
            proposal, session, ctx, invoke, trace,
            path_source="multi_rule",
            agents=["orchestrator_agent", proposal_agent.name],
            raw=text,
        )

    def run_proposal(self, proposal: ActionProposal, session: Session,
                     ctx: ToolContext, invoke: ToolInvoker,
                     trace: TraceRecorder | None = None, *,
                     path_source: str = "multi_rule",
                     agents: list[str] | None = None,
                     raw: str = "") -> MultiAgentOutcome:
        trace = trace or TraceRecorder(self.audit)
        agents = list(agents or ["orchestrator_agent", proposal.agent])
        trace.add("risk_control_agent", "handoff", "ok",
                  from_agent=proposal.agent, detail=proposal.proposal_id)
        decision, approved = self.risk_agent.approve(
            proposal, session, raw=raw)
        agents.append("risk_control_agent")
        trace.add("risk_control_agent", "decision", decision.decision.value,
                  detail="; ".join(decision.reasons))

        if decision.decision is Decision.REJECT:
            payload = {
                "tool": TOOL_BY_INTENT[proposal.intent],
                "intent": proposal.intent.value,
                "slots": proposal.slots,
                "status": "blocked",
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, path_source, trace.events, agents)

        if decision.decision is Decision.NEED_APPROVAL:
            payload = {
                "tool": TOOL_BY_INTENT[proposal.intent],
                "intent": proposal.intent.value,
                "slots": proposal.slots,
                "status": "need_approval",
                "ticket_id": decision.ticket_id,
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, path_source, trace.events, agents)

        assert approved is not None
        trace.add("execution_service", "handoff", "ok",
                  from_agent="risk_control_agent", detail=proposal.proposal_id)
        agents.append("execution_service")
        payload = self.executor.execute(approved, ctx, invoke)
        payload["trace_id"] = trace.trace_id
        trace.add("execution_service", "execution_completed",
                  payload.get("status", "error"), from_agent="risk_control_agent")
        return MultiAgentOutcome(payload, path_source, trace.events, agents)

    def run_model_resolution(self, parsed: ParsedIntent, payload: dict,
                             session: Session, operator: str, role: str,
                             ctx: ToolContext, invoke: ToolInvoker,
                             *, raw: str = "") -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit)
        trace.add("orchestrator_agent", "model_resolution", "ok",
                  from_agent="user", detail=f"model_payload={payload.get('status')}")

        intent = Intent(payload.get("intent", parsed.intent.value))
        slots = dict(payload.get("slots") or {})
        if payload.get("status") == "proposed":
            proposal = ActionProposal(
                proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
                trace_id=trace.trace_id,
                intent=intent,
                slots=slots,
                requested_by=session.session_id,
                session_id=session.session_id,
                role=role,
                operator=operator,
                agent=self._proposal_agent(intent).name,
            )
            trace.add(proposal.agent, "proposal_created", "ok",
                      from_agent="orchestrator_agent", detail=proposal.proposal_id)
            return self.run_proposal(
                proposal, session, ctx, invoke, trace,
                path_source="multi_model",
                agents=["orchestrator_agent", proposal.agent],
                raw=raw,
            )

        if intent in READ_ROUTES:
            agent = READ_ROUTES[intent]
            trace.add(agent, "handoff", "ok", from_agent="orchestrator_agent")
            return MultiAgentOutcome(payload, "multi_model", trace.events,
                                     ["orchestrator_agent", agent])
        if intent is Intent.KNOWLEDGE:
            trace.add("knowledge_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="search_knowledge")
            return MultiAgentOutcome(
                payload, "multi_model", trace.events,
                ["orchestrator_agent", "knowledge_agent"],
            )
        return MultiAgentOutcome(payload, "multi_model", trace.events,
                                 ["orchestrator_agent"])

    def execute_approved_ticket(
            self, ticket_id: str, intent: Intent, slots: dict,
            session: Session, operator: str, approver: str, role: str,
            ctx: ToolContext, invoke: ToolInvoker, *,
            requested_by_agent: str = "") -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit)
        proposal_agent = requested_by_agent or self._proposal_agent(intent).name
        proposal = ActionProposal(
            proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
            trace_id=trace.trace_id,
            intent=intent,
            slots=dict(slots),
            requested_by=session.session_id,
            session_id=session.session_id,
            role=role,
            operator=operator,
            agent=proposal_agent,
        )
        agents = ["orchestrator_agent", proposal_agent]
        trace.add("orchestrator_agent", "approval_received", "ok",
                  from_agent="human_approver",
                  detail=f"ticket={ticket_id}; approver={approver}")
        trace.add("risk_control_agent", "approval_recheck", "started",
                  from_agent="orchestrator_agent", detail=proposal.proposal_id)
        agents.append("risk_control_agent")
        decision, approved = self.risk_agent.recheck_approved_ticket(proposal)
        trace.add("risk_control_agent", "approval_recheck",
                  decision.decision.value, detail="; ".join(decision.reasons))
        if approved is None:
            payload = {
                "tool": TOOL_BY_INTENT[intent],
                "intent": intent.value,
                "slots": slots,
                "status": "blocked",
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "ticket_id": ticket_id,
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, "multi_approval", trace.events, agents)

        trace.add("execution_service", "approval_handoff", "ok",
                  from_agent="risk_control_agent", detail=ticket_id)
        agents.append("execution_service")
        payload = self.executor.execute(approved, ctx, invoke)
        payload["trace_id"] = trace.trace_id
        trace.add("execution_service", "approval_execution_completed",
                  payload.get("status", "error"), from_agent="risk_control_agent")
        return MultiAgentOutcome(payload, "multi_approval", trace.events, agents)


def _resolve_sku(store: Store, value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.upper() in store.catalog:
        return text.upper()
    return store.find_sku(text)


def build_resolution_tools(ctx: ToolContext):
    """模型只能读取库存或生成写提案，不能直接执行写操作。"""
    store = ctx.store

    class KnowledgeSearchInput(BaseModel):
        query: str = Field(min_length=1, max_length=500,
                           description="要查询的制度、流程、规则或操作问题")
        top_k: int = Field(default=3, ge=1, le=8,
                           description="返回的知识片段数量")

    @tool("search_knowledge",
          description="检索本地仓储制度、操作流程、审批规则和使用说明，返回带来源的知识片段。只读操作。",
          args_schema=KnowledgeSearchInput)
    def search_knowledge(query: str, top_k: int = 3) -> str:
        if ctx.knowledge is None:
            return _json({"tool": "search_knowledge", "intent": Intent.KNOWLEDGE.value,
                          "status": "error", "message": "知识库未配置"})
        return _json(ctx.knowledge.retrieval_payload(query, top_k))

    @tool("create_transfer",
          description="生成跨仓调拨提案，不执行库存变更。传入商品、调出仓、调入仓和数量。",
          args_schema=TransferInput)
    def propose_transfer(sku: str, from_wh: str, to_wh: str, qty: int,
                         batch: str | None = None) -> str:
        slots = {"sku": _resolve_sku(store, sku), "from_wh": _norm_wh(from_wh),
                 "to_wh": _norm_wh(to_wh), "qty": int(qty), "batch": batch}
        if not slots["sku"]:
            return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                      "slots": slots, "status": "proposed"})

    @tool("create_outbound",
          description="生成出库提案，不执行库存变更。传入商品、仓库和数量。",
          args_schema=OutboundInput)
    def propose_outbound(sku: str, warehouse: str, qty: int,
                         batch: str | None = None) -> str:
        slots = {"sku": _resolve_sku(store, sku), "warehouse": _norm_wh(warehouse),
                 "qty": int(qty), "batch": batch}
        if not slots["sku"]:
            return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                      "slots": slots, "status": "proposed"})

    @tool("create_inbound",
          description="生成入库提案，不执行库存变更。传入商品、仓库和数量。",
          args_schema=InboundInput)
    def propose_inbound(sku: str, warehouse: str, qty: int, batch: str | None = None,
                        exp_days: int = 180) -> str:
        slots = {"sku": _resolve_sku(store, sku), "warehouse": _norm_wh(warehouse),
                 "qty": int(qty), "batch": batch, "exp_days": int(exp_days)}
        if not slots["sku"]:
            return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                      "slots": slots, "status": "proposed"})

    @tool("run_stocktake",
          description="生成盘点调账提案，不执行库存变更。",
          args_schema=ProposedStocktakeInput)
    def propose_stocktake(warehouse: str, sku: str, counted_qty: int) -> str:
        slots = {"warehouse": _norm_wh(warehouse),
                 "sku": _resolve_sku(store, sku),
                 "counted_qty": int(counted_qty)}
        if not slots["sku"]:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                      "slots": slots, "status": "proposed"})

    @tool("query_stock",
          description="查询库存，按批次展开并含效期。只读操作。",
          args_schema=QueryStockInput)
    def query_stock(sku: str | None = None, warehouse: str | None = None) -> str:
        sku_code = _resolve_sku(store, sku)
        wh = _norm_wh(warehouse)
        if sku and not sku_code:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        slots = {"sku": sku_code, "warehouse": wh}
        rows = []
        for line in store.lines(slots["sku"], slots["warehouse"]):
            info = store.sku_info(line.sku)
            days = line.days_to_expire()
            rows.append({
                "sku": line.sku, "name": info.name if info else line.sku,
                "warehouse": line.warehouse, "batch": line.batch, "qty": line.qty,
                "unit": info.unit if info else "件",
                "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                "days_to_expire": days,
                "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS,
            })
        return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                      "status": "done",
                      "data": {"rows": rows, "total": sum(row["qty"] for row in rows),
                               "by_sku": {}}})

    @tool("stock_alert",
          description="扫描临期批次和低库存商品。只读操作。",
          args_schema=AlertInput)
    def stock_alert(days: int = config.EXPIRY_WARN_DAYS) -> str:
        expiring = []
        totals: dict[tuple[str, str], int] = {}
        for line in store.lines():
            totals[(line.sku, line.warehouse)] = (
                totals.get((line.sku, line.warehouse), 0) + line.qty
            )
            if line.qty > 0:
                info = store.sku_info(line.sku)
                left = line.days_to_expire()
                if left is not None and left <= int(days):
                    expiring.append({
                        "sku": line.sku, "name": info.name if info else line.sku,
                        "warehouse": line.warehouse, "batch": line.batch,
                        "qty": line.qty, "unit": info.unit if info else "件",
                        "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                        "days_to_expire": left,
                        "urgent": left <= config.EXPIRY_URGENT_DAYS,
                    })
        low = []
        for (sku, warehouse), qty in totals.items():
            info = store.sku_info(sku)
            safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
            if info and qty < safety:
                low.append({"sku": sku, "name": info.name, "warehouse": warehouse,
                            "qty": qty, "safety": safety, "gap": safety - qty})
        return _json({"tool": "stock_alert", "intent": Intent.ALERT.value,
                      "status": "done",
                      "data": {"expiring": expiring, "low_stock": low,
                               "window_days": int(days)}})

    return [
        query_stock, stock_alert, search_knowledge, propose_transfer, propose_outbound,
        propose_inbound, propose_stocktake,
    ]
````

### 14. `cargo_agent_lc/agent.py`

多 Agent 入口、结果渲染、审批续跑　（557 行）

````python
"""编排层：LangChain agent 图 + 确定性快路径的双路径设计。

路由规则：
1. 规则解析就能拿到完整意图和槽位 → 直接调工具（快路径，不花模型 token，零幻觉）。
2. 规则解析失败（意图未知 / 槽位缺失）且模型可用 → 交给 create_agent 图，
   由模型决定调哪个工具、怎么填参；闸门在工具内部，模型填错也会被拦。
3. 模型不可用 → 反问补槽（与手写版行为一致）。

回复不交给模型自由发挥：从 ToolMessage 里取工具的结构化结果，用确定性模板渲染，
保证同一动作无论走哪条路径，回复格式和审计口径完全一致。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, ToolMessage

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config, nlu
from .audit import AuditLog
from .llm_factory import build_chat_model
from .knowledge import KnowledgeBase
from .memory import Session, SessionMemory
from .models import Intent, ParsedIntent
from .multi_agent import MultiAgentOrchestrator, build_resolution_tools
from .risk import RiskGate
from .store import Store, WAREHOUSES
from .tools import TOOL_BY_INTENT, ToolContext, build_tools

_MODEL_UNSET = object()


def build_store():
    """数据层工厂：设置 DB_URL 走 PostgreSQL，否则走内存版（可选 JSON 快照）。"""
    dsn = os.getenv("DB_URL", "").strip()
    if dsn:
        from .pg_store import PgStore  # 延迟导入：未装 psycopg 时纯内存模式照常可用
        return PgStore(dsn)
    return Store(snapshot_path=os.getenv("SNAPSHOT_PATH") or None)


def _wh(code: str | None) -> str:
    return WAREHOUSES.get(code, code) if code else "—"

SYSTEM_PROMPT = """你是仓库货物管理系统的意图解析 Agent，负责补全参数并分派给专业 Agent。

硬规则：
1. 库存事实只能来自工具返回，禁止自行计算或编造库存数字。
2. 用户指令缺少必要参数时，直接向用户追问缺什么，禁止编造参数。
3. 写操作工具只生成操作提案，不会修改库存，禁止声称已经完成操作。
4. 一次只调用一个工具，拿到结果即停止，不要连环调用或自行重试。
5. 仓库编码固定为 WH-A / WH-B / WH-C；商品传 SKU 编码或名称均可。
6. 查询使用 query_stock 或 stock_alert；制度、流程、规则和操作说明使用 search_knowledge。
7. 写操作用 create_transfer / create_outbound / create_inbound / run_stocktake。
8. 当意图和参数已经明确时，必须立即调用对应工具，不能只返回说明或帮助文本。
9. 调拨/挪货/移库使用 create_transfer；发货/领用使用 create_outbound；收货/到货使用 create_inbound。"""

TOOL_PARAMS = {
    Intent.QUERY_STOCK: ("sku", "warehouse"),
    Intent.ALERT: ("days",),
    Intent.TRANSFER: ("sku", "from_wh", "to_wh", "qty", "batch"),
    Intent.OUTBOUND: ("sku", "warehouse", "qty", "batch"),
    Intent.INBOUND: ("sku", "warehouse", "qty", "batch", "exp_days"),
    Intent.STOCKTAKE: ("warehouse", "sku", "counted_qty"),
    Intent.KNOWLEDGE: ("query", "top_k"),
}


def _text_of(message: BaseMessage) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or ""))
            else:
                parts.append(str(block))
        return "".join(parts)
    return str(content)


class CargoAgentLC:
    def __init__(self, store: Store | None = None, model=_MODEL_UNSET,
                 audit_path: str | None = "data/audit.jsonl",
                 snapshot_path: str | None = None,
                 knowledge: KnowledgeBase | None = None):
        self.store = store or Store(snapshot_path=snapshot_path)
        # 调用方显式传 model=None 表示禁用模型；省略参数才自动读取 .env 配置。
        self.model = build_chat_model() if model is _MODEL_UNSET else model
        self.gate = RiskGate(self.store)
        self.memory = SessionMemory()
        self.store.attach_memory(self.memory)  # 会话历史随快照持久化
        self.audit = AuditLog(audit_path)
        knowledge_path = os.getenv("KNOWLEDGE_PATH")
        self.knowledge = knowledge or KnowledgeBase(
            knowledge_path or Path(__file__).resolve().parent.parent / "knowledge"
        )
        self.multi_agent = MultiAgentOrchestrator(
            self.store, self.gate, self.memory, self.audit, self.knowledge
        )

    @property
    def llm_name(self) -> str:
        return getattr(self.model, "model_name", None) or (
            "rule-only" if self.model is None else type(self.model).__name__)

    # ================================================================== 主入口
    def handle(self, text: str, session_id: str = "default", operator: str = "u1001",
               role: str = config.DEFAULT_ROLE) -> dict:
        session = self.memory.get(session_id)
        parsed = self._continue_pending(session, nlu.parse(text, self.store))
        self.audit.write("nlu", session=session_id, operator=operator, text=text,
                         parsed=parsed.as_dict())

        if self.model is None and (parsed.intent is Intent.UNKNOWN or parsed.missing):
            if parsed.missing:
                session.pending = parsed.as_dict()
                return self._finish(session, text, parsed, "clarify",
                                    self._clarify_text(parsed), path="multi_rule")
            return self._finish(
                session, text, parsed, "clarify", self._help_text(), path="multi_rule"
            )

        if parsed.intent is Intent.UNKNOWN or parsed.missing:
            return self._run_agent(parsed, session, text, operator, role)
        return self._run_rule(parsed, session, text, operator, role)

    # ================================================================== 快路径：规则路由直调工具
    def _run_rule(self, parsed: ParsedIntent, session: Session, text: str,
                  operator: str, role: str) -> dict:
        ctx = self._ctx(session, operator, role)
        outcome = self.multi_agent.run_parsed(
            parsed, session, text, operator, role, ctx, self._invoke
        )
        return self._report(
            parsed, session, text, outcome.payload, ctx,
            path=outcome.path, trace=outcome.trace, agents=outcome.agents,
        )

    # ================================================================== 慢路径：LangChain agent 图
    def _run_agent(self, parsed: ParsedIntent, session: Session, text: str,
                   operator: str, role: str) -> dict:
        ctx = self._ctx(session, operator, role)
        try:
            graph = create_agent(
                self.model, build_resolution_tools(ctx), system_prompt=SYSTEM_PROMPT
            )
            result = graph.invoke({"messages": [("user", text)]})
        except Exception as exc:  # 模型网关挂了不能拖垮业务，降级回规则行为
            self.audit.write("agent_error", session=session.session_id,
                             error=f"{type(exc).__name__}: {exc}")
            if parsed.missing:
                session.pending = parsed.as_dict()
                return self._finish(session, text, parsed, "clarify",
                                    self._clarify_text(parsed) + "\n（模型暂不可用，已切换规则模式）",
                                    path="multi_model")
            return self._finish(
                session, text, parsed, "clarify", self._help_text(), path="multi_model"
            )

        payload = None
        for message in reversed(result["messages"]):
            if isinstance(message, ToolMessage):
                try:
                    payload = json.loads(_text_of(message))
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:  # 模型没有调工具，把它的话当作追问/说明
            if parsed.intent is not Intent.UNKNOWN and parsed.missing:
                session.pending = parsed.as_dict()
            return self._finish(session, text, parsed, "clarify",
                                _text_of(result["messages"][-1]) or self._clarify_text(parsed),
                                path="multi_model")
        outcome = self.multi_agent.run_model_resolution(
            parsed, payload, session, operator, role, ctx, self._invoke, raw=text
        )
        return self._report(
            parsed, session, text, outcome.payload, ctx,
            path=outcome.path, trace=outcome.trace, agents=outcome.agents,
        )

    # ================================================================== 审批
    def approve(self, ticket_id: str, approver: str = "manager",
                role: str = "supervisor") -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "reply": f"工单 {ticket_id} 不存在", "ticket_id": ticket_id}
        if ticket["status"] != "pending":
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理",
                    "ticket_id": ticket_id}
        if not RiskGate.can_approve(role):
            return {"status": "error", "reply": f"角色 {role} 无审批权限", "ticket_id": ticket_id}
        if not self.store.transition_ticket(ticket_id, from_status="pending",
                                            to_status="processing", approver=approver):
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 已被其他审批人处理",
                    "ticket_id": ticket_id}

        info = ticket["payload"]
        intent = Intent(info["intent"])
        slots = dict(info["slots"])
        session = self.memory.get(info["session_id"])

        ctx = self._ctx(session, approver, "admin")
        outcome = self.multi_agent.execute_approved_ticket(
            ticket_id, intent, slots, session,
            operator=info.get("operator", approver),
            approver=approver,
            role="admin",
            ctx=ctx,
            invoke=self._invoke,
            requested_by_agent=info.get("requested_by_agent", ""),
        )
        result = self._report(ParsedIntent(intent=intent, slots=slots), session,
                              info.get("raw", ""), outcome.payload, ctx,
                              path=outcome.path, trace=outcome.trace,
                              agents=outcome.agents)
        self.store.transition_ticket(
            ticket_id, from_status="processing",
            to_status=("approved" if result["status"] in {"ok", "replayed"}
                       else "rejected" if result["status"] == "rejected"
                       else "failed"),
            approver=approver,
        )
        self.audit.write("approval_done", ticket=ticket_id, approver=approver,
                         status=result["status"])
        result["ticket_id"] = ticket_id
        result["reply"] = f"[审批通过 · {approver}] " + result["reply"]
        session.pending_ticket = None
        return result

    def reject_ticket(self, ticket_id: str, approver: str = "manager",
                     role: str = "supervisor") -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 不存在"}
        if ticket.get("status") != "pending":
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理"}
        if not RiskGate.can_approve(role):
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"角色 {role} 无审批权限"}
        if not self.store.close_ticket(ticket_id, "rejected", approver):
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 已被其他审批人处理"}
        self.audit.write("approval_rejected", ticket=ticket_id, approver=approver)
        return {"status": "rejected", "ticket_id": ticket_id,
                "reply": f"工单 {ticket_id} 已驳回"}

    # ================================================================== 工具调用
    def _ctx(self, session: Session, operator: str, role: str) -> ToolContext:
        return ToolContext(store=self.store, gate=self.gate, memory=self.memory,
                           audit=self.audit, operator=operator,
                           session_id=session.session_id, role=role,
                           knowledge=self.knowledge)

    def _invoke(self, ctx: ToolContext, intent: Intent, slots: dict) -> dict:
        if intent is Intent.KNOWLEDGE:
            return self.knowledge.retrieval_payload(
                str(slots.get("query", "")), int(slots.get("top_k", 3))
            )
        tool_name = TOOL_BY_INTENT[intent]
        lc_tool = next(t for t in build_tools(ctx) if t.name == tool_name)
        params = {k: slots[k] for k in TOOL_PARAMS.get(intent, ()) if slots.get(k) is not None}
        return json.loads(lc_tool.invoke(params))

    # ================================================================== 结果渲染
    def _report(self, parsed: ParsedIntent, session: Session, text: str,
                payload: dict, ctx: ToolContext, *, path: str,
                trace: list[dict] | None = None,
                agents: list[str] | None = None) -> dict:
        status = payload.get("status")
        if status == "done":
            reply, status = self._format_ok(payload), "ok"
        elif status == "replayed":
            reply, status = ("该指令刚刚执行过，本次未重复扣减库存。\n\n"
                             + self._format_ok(payload)), "replayed"
        elif status == "blocked":
            reply, status = self._format_blocked(payload), "rejected"
        elif status == "need_approval":
            reply, status = self._format_approval(payload), "need_approval"
        else:
            reply, status = (f"操作未完成：{payload.get('message', '未知错误')}\n"
                             "（未产生任何库存变动）"), "error"
        return self._finish(session, text, parsed, status, reply, risk=payload.get("risk"),
                            results=[payload], verify=payload.get("verify"),
                            path=path, ticket_id=payload.get("ticket_id"),
                            trace=trace, agents=agents)

    def _format_ok(self, payload: dict) -> str:
        intent = payload["intent"]
        data = payload.get("data") or {}
        if intent == Intent.QUERY_STOCK.value:
            body = self._fmt_stock(data)
        elif intent == Intent.ALERT.value:
            body = self._fmt_alert(data)
        elif intent == Intent.KNOWLEDGE.value:
            body = self._fmt_knowledge(data)
        elif intent == Intent.TRANSFER.value:
            body = self._fmt_transfer(payload, data)
        elif intent == Intent.OUTBOUND.value:
            body = self._fmt_outbound(payload, data)
        elif intent == Intent.INBOUND.value:
            body = self._fmt_inbound(payload, data)
        elif intent == Intent.STOCKTAKE.value:
            body = self._fmt_stocktake(data)
        else:
            body = json.dumps(data, ensure_ascii=False, indent=2)
        warnings = payload.get("warnings") or []
        if warnings:
            body += "\n\n提示：\n" + "\n".join(f"  · {w}" for w in warnings)
        return body

    @staticmethod
    def _fmt_knowledge(data: dict) -> str:
        results = data.get("results") or []
        if not results:
            return data.get("answer") or "知识库中没有检索到足够相关的内容。"
        lines = ["知识库检索结果", ""]
        for index, hit in enumerate(results[:3], 1):
            lines.append(f"{index}. {hit['title']} · {hit['section']}")
            lines.append(hit["text"].strip())
            if index < min(3, len(results)):
                lines.append("")
        sources = data.get("sources") or []
        if sources:
            lines.extend(("", "来源：" + "、".join(sources)))
        return "\n".join(lines)

    def _fmt_stock(self, data: dict) -> str:
        rows = data.get("rows") or []
        if not rows:
            return "没有查到符合条件的库存记录。"
        lines, current = [], None
        for row in rows:
            key = (row["sku"], row["warehouse"])
            if key != current:
                current = key
                lines.append(f"\n{row['name']}（{row['sku']}） · "
                             f"{_wh(row['warehouse'])}")
            tail = ""
            if row["exp_date"]:
                tail = f" · 效期 {row['exp_date']}"
                if row["urgent"]:
                    tail += f"（剩 {row['days_to_expire']} 天，临期）"
            lines.append(f"  批次 {row['batch']}  {row['qty']} {row['unit']}{tail}")
        return "库存查询结果" + "\n".join(lines) + f"\n\n合计 {data['total']} {rows[0]['unit']}"

    def _fmt_alert(self, data: dict) -> str:
        expiring, low = data.get("expiring") or [], data.get("low_stock") or []
        if not expiring and not low:
            return f"未来 {data.get('window_days', 30)} 天无临期批次，库存水位均高于安全线。"
        lines = [f"风险扫描（临期窗口 {data.get('window_days', 30)} 天）"]
        if expiring:
            lines.append("\n临期批次（建议优先出库或调拨）：")
            for row in expiring:
                lines.append(f"  · {row['name']} {row['batch']} @ {_wh(row['warehouse'])}"
                             f"  {row['qty']} {row['unit']}  剩 {row['days_to_expire']} 天")
        if low:
            lines.append("\n低于安全库存（建议补货）：")
            for row in low:
                lines.append(f"  · {row['name']} @ {_wh(row['warehouse'])}"
                             f"  现有 {row['qty']} / 安全线 {row['safety']}  缺口 {row['gap']}")
        return "\n".join(lines)

    def _fmt_transfer(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        name = info.name if info else slots.get("sku")
        unit = info.unit if info else "件"
        alloc = "、".join(f"{a['batch']} × {a['qty']}" for a in data.get("allocation", []))
        lines = [
            f"调拨完成：{name} × {slots.get('qty')} {unit}",
            f"  {_wh(slots.get('from_wh'))}  {data.get('from_before')} → {data.get('from_after')}",
            f"  {_wh(slots.get('to_wh'))}  {data.get('to_before')} → {data.get('to_after')}",
            f"  批次分配：{alloc or '—'}（FEFO，先到期先出）",
            f"  单据号：{data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_outbound(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        alloc = "、".join(f"{a['batch']} × {a['qty']}" for a in data.get("allocation", []))
        lines = [
            f"出库完成：{info.name if info else slots.get('sku')} × {slots.get('qty')} "
            f"{info.unit if info else '件'}",
            f"  {_wh(slots.get('warehouse'))}  {data.get('before')} → {data.get('after')}",
            f"  批次分配：{alloc or '—'}（FEFO）",
            f"  单据号：{data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_inbound(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        lines = [
            f"入库完成：{info.name if info else slots.get('sku')} × {slots.get('qty')} "
            f"{info.unit if info else '件'}",
            f"  {_wh(slots.get('warehouse'))}  {data.get('before')} → {data.get('after')}",
            f"  批次 {data.get('batch')}，单据号 {data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_stocktake(self, data: dict) -> str:
        if data.get("mode") == "book_list":
            rows = data.get("rows") or []
            if not rows:
                return f"{_wh(data.get('warehouse'))} 无在库记录。"
            lines = [f"{_wh(data.get('warehouse'))} 账面盘点清单："]
            for row in rows:
                lines.append(f"  · {row['name']} 批次 {row['batch']}  账面 {row['qty']} {row['unit']}")
            lines.append("\n告诉我实盘数量即可生成盘盈亏并调账。")
            return "\n".join(lines)
        diff = data.get("diff", 0)
        sign = "盘盈" if diff > 0 else ("盘亏" if diff < 0 else "账实相符")
        return (f"盘点完成（{sign}）：\n"
                f"  账面 {data.get('book')} → 实盘 {data.get('counted')}，差异 {diff:+d}\n"
                f"  单据号：{data.get('order_no')}\n"
                f"  调账后账面：{data.get('after')}")

    @staticmethod
    def _fmt_verify(verify: dict | None) -> str:
        if not verify:
            return ""
        lines = [f"\n  回读校验：{'通过' if verify['passed'] else '未通过'}"]
        for check in verify["checks"]:
            lines.append(f"    {'√' if check['passed'] else '×'} {check['name']}  "
                         f"{check.get('detail', '')}")
        return "\n".join(lines)

    def _format_blocked(self, payload: dict) -> str:
        slots = payload.get("slots") or {}
        lines = ["已阻断，未执行任何库存变动。", "原因："]
        lines += [f"  · {r}" for r in payload.get("reasons", [])]
        suggestion = self._suggest(slots)
        if suggestion:
            lines.append(f"\n建议：{suggestion}")
        return "\n".join(lines)

    def _suggest(self, slots: dict) -> str:
        sku, qty = slots.get("sku"), slots.get("qty")
        wh = slots.get("from_wh") or slots.get("warehouse")
        if sku and wh and isinstance(qty, int):
            available = self.store.total(sku, wh)
            info = self.store.sku_info(sku)
            if 0 < available < qty:
                return (f"{_wh(wh)} 当前可用 {available} {info.unit if info else '件'}，"
                        f"可把数量降到 {available} 以内，或改从其他仓调出。")
        limits = config.ROLE_LIMITS.get(config.DEFAULT_ROLE, {})
        if isinstance(qty, int) and qty > limits.get("qty", 0):
            return f"可拆成多笔不超过 {limits['qty']} 的单据，或提交主管审批。"
        return ""

    def _format_approval(self, payload: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", "")) if slots.get("sku") else None
        summary = f"{info.name if info else slots.get('sku')} × {slots.get('qty')}"
        lines = [
            "该操作超出你的权限，已转人工审批，库存尚未变动。",
            f"  操作：{payload.get('intent')}  {summary}",
            "  原因：",
        ]
        lines += [f"    · {r}" for r in payload.get("reasons", [])]
        lines.append(f"\n工单号：{payload.get('ticket_id')}")
        lines.append("审批通过后我会自动继续执行，无需重新发起。")
        return "\n".join(lines)

    def _clarify_text(self, parsed: ParsedIntent) -> str:
        labels = "、".join(nlu.SLOT_LABELS.get(name, name) for name in parsed.missing)
        return (f"还差一些信息才能执行（{parsed.intent.value}）：缺少 {labels}。\n"
                "补充后我继续处理。")

    @staticmethod
    def _help_text() -> str:
        return (
            "我可以处理这些事：\n"
            "  · 查库存 —— 「A仓的牛奶还有多少」\n"
            "  · 调拨   —— 「从A仓调200箱牛奶到B仓」\n"
            "  · 出库   —— 「A仓出库50箱抽纸」\n"
            "  · 入库   —— 「入库300箱洗衣液到C仓」\n"
            "  · 盘点   —— 「盘点A仓」\n"
            "  · 预警   —— 「哪些货快过期了」"
        )

    # ================================================================== 会话工具
    def _continue_pending(self, session: Session, parsed: ParsedIntent) -> ParsedIntent:
        pending = session.pending
        if not pending:
            return parsed
        if parsed.intent is not Intent.UNKNOWN and not parsed.missing:
            session.pending = None
            return parsed
        if parsed.intent is not Intent.UNKNOWN and parsed.intent.value != pending["intent"]:
            session.pending = None
            return parsed
        merged = dict(pending["slots"])
        merged.update({k: v for k, v in parsed.slots.items() if v is not None})
        session.pending = None
        return nlu._finalize(Intent(pending["intent"]), merged, 0.9,
                             source="merge", raw=parsed.raw,
                             notes=["已合并上一轮的待补槽位"])

    def _finish(self, session: Session, text: str, parsed: ParsedIntent, status: str,
                reply: str, *, path: str = "multi_rule", risk=None, results=None,
                verify=None, plan=None, ticket_id=None, trace=None,
                agents=None) -> dict:
        session.touch(text, reply, parsed.intent.value)
        session.last_slots = dict(parsed.slots)
        self.store.autosave()  # 历史在 touch 之后才产生，这里补一次落盘
        return {
            "status": status,
            "reply": reply,
            "session_id": session.session_id,
            "intent": parsed.intent.value,
            "slots": parsed.slots,
            "plan": plan or ([TOOL_BY_INTENT[parsed.intent]] if parsed.intent in TOOL_BY_INTENT else []),
            "path": path,
            "architecture": "multi_agent",
            "agents": agents or ["orchestrator_agent"],
            "trace": trace or [],
            "risk": risk,
            "results": results or [],
            "verify": verify,
            "ticket_id": ticket_id,
            "replayed": status == "replayed" or (
                bool(results) and results[0].get("status") == "replayed"),
        }


if __name__ == "__main__":
    # 直接运行本文件（IDE 里 Run 这个 .py）时的自检入口：证明导入链和规则快路径是活的。
    # 完整的 6 场景演示在项目根目录 main.py。
    from .console import harden_console

    harden_console()
    _agent = CargoAgentLC(audit_path=None)  # 自检不落盘，避免污染 data/audit.jsonl
    print(f"{_agent.llm_name}：规则快路径自检")
    _result = _agent.handle("查一下A仓的牛奶还有多少", "selfcheck")
    print(f"[{_result['status']}|{_result['path']}] {_result['reply']}")
    print("完整 6 场景演示：python main.py")
````


## 接入层

_HTTP 协议转换与 Web 前端_

### 15. `cargo_agent_lc/__init__.py`

包导出　（27 行）

````python
"""货物管理 Agent（LangChain 版）——领域层复用，Agent 层基于 LangChain 1.x。"""
# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .agent import CargoAgentLC
from .console import harden_console
from .llm_factory import build_chat_model
from .models import Intent
from .multi_agent import MultiAgentOrchestrator
from .store import Store, WAREHOUSES

__all__ = [
    "CargoAgentLC",
    "Store",
    "WAREHOUSES",
    "Intent",
    "MultiAgentOrchestrator",
    "build_chat_model",
    "harden_console",
]
__version__ = "0.5.0"
````

### 16. `cargo_agent_lc/auth.py`

密码登录、签名 Session、角色和失败限流　（213 行）

````python
"""密码认证、签名 Session 和登录失败限流。

密码只在环境变量中配置。Session Cookie 使用 HMAC 签名，载荷只包含角色、
创建时间和过期时间，不保存密码或用户输入。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass


SESSION_COOKIE = "cargo_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
LOGIN_WINDOW_SECONDS = 60
LOGIN_MAX_FAILURES = 5
VALID_ROLES = {"warehouse_keeper", "supervisor"}
ROLE_DISPLAY_NAMES = {
    "warehouse_keeper": "员工",
    "supervisor": "主管",
}


class AuthConfigurationError(RuntimeError):
    """认证环境变量缺失或不合法。"""


@dataclass(frozen=True)
class Identity:
    role: str
    created_at: int
    expires_at: int

    @property
    def display_name(self) -> str:
        return ROLE_DISPLAY_NAMES[self.role]

    @property
    def can_approve(self) -> bool:
        return self.role == "supervisor"


@dataclass(frozen=True)
class AuthConfig:
    employee_password: str
    supervisor_password: str
    session_secret: str

    @classmethod
    def from_env(cls) -> "AuthConfig":
        values = {
            "EMPLOYEE_PASSWORD": os.getenv("EMPLOYEE_PASSWORD", ""),
            "SUPERVISOR_PASSWORD": os.getenv("SUPERVISOR_PASSWORD", ""),
            "SESSION_SECRET": os.getenv("SESSION_SECRET", ""),
        }
        missing = [name for name, value in values.items() if not value.strip()]
        if missing:
            raise AuthConfigurationError(
                "认证配置缺失：" + "、".join(missing) +
                "。请在 .env 或进程环境中设置，禁止使用默认密码。"
            )
        if len(values["SESSION_SECRET"]) < 32:
            raise AuthConfigurationError(
                "SESSION_SECRET 长度不足：至少需要 32 个字符。"
            )
        if secrets.compare_digest(
            values["EMPLOYEE_PASSWORD"], values["SUPERVISOR_PASSWORD"]
        ):
            raise AuthConfigurationError(
                "EMPLOYEE_PASSWORD 与 SUPERVISOR_PASSWORD 不能相同。"
            )
        return cls(
            employee_password=values["EMPLOYEE_PASSWORD"],
            supervisor_password=values["SUPERVISOR_PASSWORD"],
            session_secret=values["SESSION_SECRET"],
        )


class LoginRateLimiter:
    """按客户端 IP 记录失败次数，窗口过期后自动恢复。"""

    def __init__(self, limit: int = LOGIN_MAX_FAILURES,
                 window_seconds: int = LOGIN_WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, client_ip: str, now: float) -> deque[float]:
        failures = self._failures.get(client_ip)
        if failures is None:
            failures = deque()
            self._failures[client_ip] = failures
        cutoff = now - self.window_seconds
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures

    def is_limited(self, client_ip: str) -> bool:
        now = time.time()
        with self._lock:
            return len(self._prune(client_ip, now)) >= self.limit

    def record_failure(self, client_ip: str) -> None:
        now = time.time()
        with self._lock:
            self._prune(client_ip, now).append(now)

    def clear(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)


class AuthManager:
    def __init__(self, config: AuthConfig):
        self.config = config
        self.rate_limiter = LoginRateLimiter()

    @classmethod
    def from_env(cls) -> "AuthManager":
        return cls(AuthConfig.from_env())

    def authenticate(self, password: str) -> Identity | None:
        """两个密码始终都参与比较，避免通过耗时差异推测角色。"""
        employee_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.employee_password.encode("utf-8")
        )
        supervisor_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.supervisor_password.encode("utf-8")
        )
        if employee_match:
            return self._new_identity("warehouse_keeper")
        if supervisor_match:
            return self._new_identity("supervisor")
        return None

    @staticmethod
    def _new_identity(role: str) -> Identity:
        now = int(time.time())
        return Identity(
            role=role,
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
        )

    def issue_session(self, identity: Identity) -> str:
        payload = {
            "role": identity.role,
            "iat": identity.created_at,
            "exp": identity.expires_at,
        }
        payload_bytes = json.dumps(
            payload, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        payload_token = self._b64encode(payload_bytes)
        signature = hmac.new(
            self.config.session_secret.encode("utf-8"),
            payload_token.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{payload_token}.{self._b64encode(signature)}"

    def read_session(self, token: str | None) -> Identity | None:
        if not token or len(token) > 2048 or "." not in token:
            return None
        try:
            payload_token, signature_token = token.split(".", 1)
            expected = hmac.new(
                self.config.session_secret.encode("utf-8"),
                payload_token.encode("ascii"),
                hashlib.sha256,
            ).digest()
            supplied = self._b64decode(signature_token)
            if not secrets.compare_digest(expected, supplied):
                return None
            payload = json.loads(self._b64decode(payload_token).decode("utf-8"))
            role = str(payload["role"])
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
        except (ValueError, TypeError, KeyError, UnicodeDecodeError, json.JSONDecodeError):
            return None

        now = int(time.time())
        if role not in VALID_ROLES:
            return None
        if issued_at <= 0 or expires_at <= issued_at:
            return None
        if expires_at - issued_at > SESSION_TTL_SECONDS + 60:
            return None
        if issued_at > now + 60 or expires_at <= now:
            return None
        return Identity(role=role, created_at=issued_at, expires_at=expires_at)

    @staticmethod
    def cookie_secure(request_scheme: str) -> bool:
        app_env = os.getenv("APP_ENV", "").strip().lower()
        return request_scheme == "https" or app_env in {"prod", "production"}

    @staticmethod
    def _b64encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    @staticmethod
    def _b64decode(value: str) -> bytes:
        padding = "=" * (-len(value) % 4)
        return base64.urlsafe_b64decode(value + padding)
````

### 17. `cargo_agent_lc/app.py`

FastAPI 认证路由、业务 API 和全局异常兜底　（541 行）

````python
"""FastAPI 服务入口：密码登录、HttpOnly Session、API 与 Web 工作台。"""
from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import __version__, config
from .agent import CargoAgentLC
from .auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    AuthManager,
    Identity,
)
from .console import harden_console
from .store import WAREHOUSES
from .tools import ToolContext, build_tools


harden_console()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


class AuthenticationRequired(Exception):
    pass


class PermissionDenied(Exception):
    pass


class OriginRejected(Exception):
    pass


class LoginRateLimited(Exception):
    pass


@asynccontextmanager
async def lifespan(application: FastAPI):
    # 配置缺失时服务启动失败，避免在无密码或无签名密钥的状态下运行。
    application.state.auth = AuthManager.from_env()
    from .agent import build_store

    application.state.agent = CargoAgentLC(
        store=build_store(),
        audit_path=os.getenv("AUDIT_PATH", "data/audit.jsonl") or None,
    )
    yield


app = FastAPI(
    title="货物管理多 Agent（LangChain + FastAPI）",
    version=__version__,
    description="签名 Session → 主管分派 → 专业 Agent 提案 → 确定性风控 → 唯一执行服务",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


def get_agent() -> CargoAgentLC:
    return app.state.agent


def get_auth() -> AuthManager:
    return app.state.auth


def optional_identity(request: Request) -> Identity | None:
    return get_auth().read_session(request.cookies.get(SESSION_COOKIE))


def require_identity(request: Request) -> Identity:
    identity = optional_identity(request)
    if identity is None:
        raise AuthenticationRequired()
    return identity


def require_supervisor(identity: Identity = Depends(require_identity)) -> Identity:
    if not identity.can_approve:
        raise PermissionDenied()
    return identity


def validate_origin(request: Request) -> None:
    """Cookie 认证的写请求必须来自同源浏览器。"""
    origin = request.headers.get("origin", "").strip()
    if not origin:
        raise OriginRejected()
    parsed = urlsplit(origin)
    expected_host = request.url.netloc.lower()
    if (
        parsed.scheme.lower() != request.url.scheme.lower()
        or parsed.netloc.lower() != expected_host
        or request.headers.get("sec-fetch-site", "").lower() == "cross-site"
    ):
        raise OriginRejected()


@app.exception_handler(AuthenticationRequired)
async def authentication_required_handler(
        request: Request, exc: AuthenticationRequired) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"status": "unauthorized", "reply": "请先登录"},
    )


@app.exception_handler(PermissionDenied)
async def permission_denied_handler(
        request: Request, exc: PermissionDenied) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={"status": "forbidden", "reply": "无审批权限"},
    )


@app.exception_handler(OriginRejected)
async def origin_rejected_handler(
        request: Request, exc: OriginRejected) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={"status": "forbidden", "reply": "请求来源校验失败"},
    )


@app.exception_handler(LoginRateLimited)
async def login_rate_limited_handler(
        request: Request, exc: LoginRateLimited) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"status": "rate_limited", "reply": "尝试次数过多，请稍后再试"},
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
        request: Request, exc: RequestValidationError):
    if request.url.path == "/auth/login":
        auth = get_auth()
        client_ip = request.client.host if request.client else "unknown"
        if auth.rate_limiter.is_limited(client_ip):
            return JSONResponse(
                status_code=429,
                content={"status": "rate_limited", "reply": "尝试次数过多，请稍后再试"},
                headers={"Cache-Control": "no-store"},
            )
        auth.rate_limiter.record_failure(client_ip)
        return JSONResponse(
            status_code=401,
            content={"status": "error", "reply": "密码错误"},
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={
        "status": "error",
        "reply": f"服务内部错误：{type(exc).__name__}。操作未生效，请稍后重试或联系管理员。",
    })


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=500, description="用户自然语言指令")
    session_id: str = Field(default="default", min_length=1, max_length=128)


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256, repr=False)


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "login.html"))


@app.post("/auth/login")
def auth_login(request: Request, req: LoginRequest):
    validate_origin(request)
    auth = get_auth()
    client_ip = request.client.host if request.client else "unknown"
    if auth.rate_limiter.is_limited(client_ip):
        raise LoginRateLimited()

    identity = auth.authenticate(req.password)
    if identity is None:
        auth.rate_limiter.record_failure(client_ip)
        return _no_store(JSONResponse(
            status_code=401,
            content={"status": "error", "reply": "密码错误"},
        ))

    auth.rate_limiter.clear(client_ip)
    token = auth.issue_session(identity)
    response = JSONResponse({
        "status": "ok",
        "role": identity.role,
        "display_name": identity.display_name,
        "expires_at": identity.expires_at,
        "redirect": "/",
    })
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=auth.cookie_secure(request.url.scheme),
        samesite="lax",
        path="/",
    )
    return _no_store(response)


@app.get("/auth/me")
def auth_me(identity: Identity = Depends(require_identity)) -> dict:
    return _no_store(JSONResponse({
        "authenticated": True,
        "role": identity.role,
        "display_name": identity.display_name,
        "can_approve": identity.can_approve,
        "created_at": identity.created_at,
        "expires_at": identity.expires_at,
    }))


@app.post("/auth/logout")
def auth_logout(
        request: Request,
        identity: Identity = Depends(require_identity),
):
    validate_origin(request)
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        secure=get_auth().cookie_secure(request.url.scheme),
        httponly=True,
        samesite="lax",
    )
    return _no_store(response)


@app.get("/", include_in_schema=False)
def index(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "index.html"))


@app.get("/health")
def health() -> dict:
    a = get_agent()
    knowledge = a.knowledge.status()
    return {
        "ok": True,
        "model": a.llm_name,
        "sku_count": len(a.store.catalog),
        "architecture": "multi_agent",
        "agent_count": len(a.multi_agent.agent_catalog()),
        "knowledge_documents": knowledge["documents"],
        "knowledge_chunks": knowledge["chunks"],
    }


@app.get("/docs", include_in_schema=False)
def api_docs(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title=app.title + " API 文档",
    )


@app.get("/openapi.json", include_in_schema=False)
def openapi_schema(_: Identity = Depends(require_identity)) -> dict:
    return app.openapi()


@app.get("/agents")
def agents(_: Identity = Depends(require_identity)) -> dict:
    catalog = get_agent().multi_agent.agent_catalog()
    return {"count": len(catalog), "agents": catalog}


@app.get("/knowledge/status")
def knowledge_status(_: Identity = Depends(require_identity)) -> dict:
    return get_agent().knowledge.status()


@app.get("/knowledge/search")
def knowledge_search(
        q: str = Query(min_length=1, max_length=500),
        top_k: int = Query(3, ge=1, le=8),
        _: Identity = Depends(require_identity),
) -> dict:
    return get_agent().knowledge.retrieval_payload(q, top_k)


@app.post("/knowledge/reload")
def knowledge_reload(
        request: Request,
        _: Identity = Depends(require_supervisor),
) -> dict:
    validate_origin(request)
    return get_agent().knowledge.reload()


@app.post("/chat")
def chat(req: ChatRequest, request: Request,
         identity: Identity = Depends(require_identity)) -> dict:
    validate_origin(request)
    operator = f"session:{identity.role}"
    return get_agent().handle(req.text, req.session_id, operator, identity.role)


@app.post("/approve")
def approve(req: ApproveRequest, request: Request,
            identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    return get_agent().approve(
        req.ticket_id, approver=identity.display_name, role=identity.role
    )


@app.post("/reject")
def reject(req: RejectRequest, request: Request,
           identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    return get_agent().reject_ticket(
        req.ticket_id, approver=identity.display_name, role=identity.role
    )


@app.get("/history")
def history(
        session_id: str = Query("default", min_length=1, max_length=128),
        _: Identity = Depends(require_identity),
) -> dict:
    a = get_agent()
    session = a.memory.get(session_id)
    return {
        "session_id": session_id,
        "turns": session.turns,
        "history": session.history,
        "pending": session.pending,
        "pending_ticket": session.pending_ticket,
    }


@app.get("/stock")
def stock(
        sku: str | None = Query(None, description="按 SKU 过滤，如 SKU-1001"),
        warehouse: str | None = Query(None, description="按仓库过滤，如 WH-A"),
        _: Identity = Depends(require_identity),
) -> dict:
    a = get_agent()
    rows = []
    for line in a.store.lines():
        if sku and line.sku != sku:
            continue
        if warehouse and line.warehouse != warehouse:
            continue
        info = a.store.sku_info(line.sku)
        if line.qty <= 0:
            continue
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "warehouse": line.warehouse,
            "batch": line.batch,
            "qty": line.qty,
            "expiry": str(line.exp_date),
        })
    return {"count": len(rows), "rows": rows}


@app.get("/dashboard")
def dashboard(_: Identity = Depends(require_identity)) -> dict:
    a = get_agent()
    rows: list[dict] = []
    totals_by_stock: dict[tuple[str, str], int] = {}
    for line in a.store.lines():
        if line.qty <= 0:
            continue
        info = a.store.sku_info(line.sku)
        days = line.days_to_expire()
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "unit": info.unit if info else "件",
            "category": info.category if info else "未分类",
            "warehouse": line.warehouse,
            "warehouse_name": WAREHOUSES.get(line.warehouse, line.warehouse),
            "batch": line.batch,
            "qty": line.qty,
            "expiry": line.exp_date.isoformat() if line.exp_date else None,
            "days_to_expire": days,
            "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS,
        })
        key = (line.sku, line.warehouse)
        totals_by_stock[key] = totals_by_stock.get(key, 0) + line.qty

    expiring = [
        row for row in rows
        if row["days_to_expire"] is not None
        and row["days_to_expire"] <= config.EXPIRY_WARN_DAYS
    ]
    low_stock = []
    for (sku, wh), qty in totals_by_stock.items():
        safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
        if qty < safety:
            info = a.store.sku_info(sku)
            low_stock.append({
                "sku": sku,
                "name": info.name if info else sku,
                "warehouse": wh,
                "warehouse_name": WAREHOUSES.get(wh, wh),
                "qty": qty,
                "safety": safety,
                "gap": safety - qty,
            })

    tickets = a.store.pending_tickets()
    return {
        "as_of": date.today().isoformat(),
        "summary": {
            "sku_count": len({row["sku"] for row in rows}),
            "category_count": len({row["category"] for row in rows}),
            "warehouse_count": len({row["warehouse"] for row in rows}),
            "total_qty": sum(row["qty"] for row in rows),
            "low_stock_count": len(low_stock),
            "expiring_count": len(expiring),
            "urgent_count": sum(1 for row in expiring if row["urgent"]),
            "pending_ticket_count": len(tickets),
        },
        "rows": rows,
        "low_stock": sorted(low_stock, key=lambda item: (item["warehouse"], item["sku"])),
        "expiring": sorted(expiring, key=lambda item: item["days_to_expire"]),
        "tickets": tickets,
    }


@app.get("/tickets")
def tickets(_: Identity = Depends(require_identity)) -> dict:
    open_items = get_agent().store.pending_tickets()
    return {"count": len(open_items), "rows": open_items}


@app.get("/tools")
def tools(_: Identity = Depends(require_identity)) -> list[dict]:
    a = get_agent()
    ctx = ToolContext(store=a.store, gate=a.gate, memory=a.memory, audit=a.audit)
    out = []
    for tool in build_tools(ctx):
        schema = tool.args_schema.model_json_schema()
        out.append({
            "name": tool.name,
            "description": tool.description,
            "params": schema.get("properties", {}),
            "required": schema.get("required", []),
        })
    return out


@app.get("/audit")
def audit(
        limit: int = Query(20, ge=1, le=500),
        _: Identity = Depends(require_identity),
) -> list[dict]:
    return get_agent().audit.recent(limit)


@app.get("/static/{file_path:path}")
def static_file(file_path: str, request: Request):
    """登录页所需静态资源匿名；其他静态文件需要有效会话。"""
    requested = (STATIC_DIR / file_path).resolve()
    try:
        requested.relative_to(STATIC_DIR.resolve())
    except ValueError:
        return JSONResponse(status_code=404, content={"status": "error", "reply": "文件不存在"})
    if not requested.is_file():
        return JSONResponse(status_code=404, content={"status": "error", "reply": "文件不存在"})
    if file_path != "login.html" and optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(requested)


if __name__ == "__main__":
    print("cargo_agent_lc.app 是 ASGI 应用模块，请这样启动：")
    print("    python run_server.py")
    print("    uvicorn cargo_agent_lc.app:app --reload")
````

### 18. `static/index.html`

Web 聊天前端（单文件，零外部依赖）　（835 行）

````html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>货物管理 Agent</title>
<style>
  :root {
    --bg: #eef2f7;
    --panel: #ffffff;
    --panel-soft: #f8fafc;
    --border: #dfe6ef;
    --text: #172033;
    --muted: #667085;
    --accent: #175cd3;
    --accent-soft: #eaf2ff;
    --ok: #087443;
    --ok-soft: #e7f8ef;
    --warn: #b54708;
    --warn-soft: #fff4e5;
    --danger: #b42318;
    --danger-soft: #feeceb;
    --shadow: 0 14px 40px rgba(34, 52, 84, .08);
    --radius: 18px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; min-height: 100%; }
  body {
    height: 100vh;
    height: 100dvh;
    overflow: hidden;
    color: var(--text);
    background:
      radial-gradient(circle at 0 0, rgba(23, 92, 211, .09), transparent 34rem),
      linear-gradient(180deg, #f7f9fc 0, var(--bg) 100%);
    font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
  }
  button, input, select { font: inherit; }
  button { cursor: pointer; }
  button:disabled { cursor: not-allowed; opacity: .55; }

  .app-header {
    height: 72px;
    padding: 0 24px;
    display: flex;
    align-items: center;
    gap: 14px;
    border-bottom: 1px solid rgba(223, 230, 239, .9);
    background: rgba(255, 255, 255, .86);
    backdrop-filter: blur(18px);
    position: relative;
    z-index: 2;
  }
  .brand { display: flex; align-items: center; gap: 11px; min-width: 220px; }
  .brand-mark {
    width: 38px; height: 38px; border-radius: 12px;
    display: grid; place-items: center;
    color: #fff; font-weight: 800; font-size: 17px;
    background: linear-gradient(145deg, #175cd3, #3b82f6);
    box-shadow: 0 8px 18px rgba(23, 92, 211, .24);
  }
  .brand h1 { font-size: 16px; margin: 0; letter-spacing: .01em; }
  .brand p { margin: 2px 0 0; font-size: 11px; color: var(--muted); }
  .connection {
    display: flex; align-items: center; gap: 7px;
    font-size: 12px; color: var(--muted);
    padding: 6px 10px; border-radius: 999px; background: var(--panel-soft);
  }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: #98a2b3; }
  .dot.online { background: #12b76a; box-shadow: 0 0 0 4px rgba(18, 183, 106, .12); }
  .header-controls { margin-left: auto; display: flex; align-items: center; gap: 8px; }
  .field { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); }
  .role-badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 6px 10px; border-radius: 999px;
    color: var(--accent); background: var(--accent-soft);
    font-size: 12px; font-weight: 650;
  }
  .role-badge.supervisor { color: var(--ok); background: var(--ok-soft); }
  select, input {
    color: var(--text);
    border: 1px solid var(--border);
    background: var(--panel);
    border-radius: 9px;
    outline: none;
    transition: border-color .15s, box-shadow .15s;
  }
  select:focus, input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(23, 92, 211, .1); }
  select { padding: 8px 28px 8px 10px; }
  #session { width: 112px; padding: 8px 10px; }
  .icon-button, .soft-button {
    border: 1px solid var(--border); background: var(--panel); color: var(--text);
    border-radius: 9px; padding: 8px 11px; font-size: 12px;
  }
  .icon-button:hover, .soft-button:hover { border-color: #b8c5d6; background: #fbfcfe; }

  .workspace {
    height: calc(100vh - 72px);
    height: calc(100dvh - 72px);
    display: grid;
    grid-template-columns: minmax(0, 1fr) 360px;
    gap: 16px;
    padding: 16px 20px 20px;
    min-height: 0;
  }
  .panel {
    min-height: 0;
    background: rgba(255, 255, 255, .94);
    border: 1px solid rgba(223, 230, 239, .95);
    border-radius: var(--radius);
    box-shadow: var(--shadow);
  }
  .conversation {
    display: flex; flex-direction: column; overflow: hidden;
  }
  .conversation-head {
    padding: 17px 20px 14px;
    border-bottom: 1px solid var(--border);
    display: flex; align-items: flex-start; gap: 12px;
  }
  .conversation-head h2 { font-size: 15px; margin: 0 0 4px; }
  .conversation-head p { color: var(--muted); font-size: 12px; margin: 0; }
  .path-note {
    margin-left: auto; display: flex; align-items: center; gap: 6px;
    padding: 6px 9px; border-radius: 999px; font-size: 11px;
    color: var(--accent); background: var(--accent-soft);
  }
  #chat {
    flex: 1; min-height: 0; overflow-y: auto;
    padding: 22px 24px;
    display: flex; flex-direction: column; gap: 15px;
    scroll-behavior: smooth;
  }
  .msg { max-width: min(760px, 82%); display: flex; flex-direction: column; gap: 5px; }
  .msg.user { align-self: flex-end; align-items: flex-end; }
  .msg.agent { align-self: flex-start; align-items: flex-start; }
  .bubble {
    padding: 11px 14px; border-radius: 14px; font-size: 14px;
    line-height: 1.65; white-space: pre-wrap; overflow-wrap: anywhere;
  }
  .msg.user .bubble { color: #fff; background: var(--accent); border-bottom-right-radius: 4px; }
  .msg.agent .bubble { background: var(--panel); border: 1px solid var(--border); border-bottom-left-radius: 4px; }
  .meta { min-height: 17px; display: flex; gap: 7px; align-items: center; font-size: 11px; color: var(--muted); }
  .trace-chain { color: var(--accent); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .status { padding: 2px 7px; border-radius: 999px; font-weight: 650; }
  .status.ok, .status.replayed { color: var(--ok); background: var(--ok-soft); }
  .status.clarify { color: var(--warn); background: var(--warn-soft); }
  .status.need_approval { color: #c4320a; background: #fff1e8; }
  .status.blocked, .status.error, .status.rejected { color: var(--danger); background: var(--danger-soft); }
  .typing { color: var(--muted); font-size: 12px; }
  .typing::after { content: ""; animation: dots 1.2s infinite steps(4); }
  @keyframes dots { 0% { content: ""; } 25% { content: "."; } 50% { content: ".."; } 75%, 100% { content: "..."; } }

  .chips { display: flex; gap: 8px; flex-wrap: wrap; padding: 10px 20px 4px; }
  .chip {
    border: 1px solid var(--border); background: var(--panel);
    color: #475467; border-radius: 999px; padding: 6px 11px; font-size: 12px;
  }
  .chip:hover { color: var(--accent); border-color: #9fc0fb; background: #f7faff; }
  .composer { padding: 12px 20px 17px; display: flex; gap: 10px; }
  #input { flex: 1; min-width: 0; padding: 12px 14px; font-size: 14px; }
  #send {
    min-width: 88px; padding: 0 18px; border: 0; border-radius: 9px;
    color: #fff; background: var(--accent); font-weight: 650; font-size: 13px;
  }
  #send:hover { background: #1249a7; }

  .approval-card {
    max-width: 620px; padding: 12px; border: 1px solid #fedf89;
    border-radius: 12px; background: #fffcf5;
    display: flex; flex-direction: column; gap: 9px; font-size: 13px;
  }
  .approval-card .actions, .ticket-actions { display: flex; gap: 8px; }
  .approval-card button, .ticket-actions button {
    border: 0; border-radius: 8px; padding: 7px 12px; font-size: 12px; font-weight: 650;
  }
  .btn-approve { color: #fff; background: var(--ok); }
  .btn-reject { color: var(--danger); background: #fff; border: 1px solid #fda29b !important; }

  .dashboard { display: flex; flex-direction: column; overflow: hidden; }
  .dashboard-head { display: flex; align-items: center; padding: 17px 17px 10px; }
  .dashboard-head h2 { margin: 0; font-size: 15px; }
  .dashboard-head p { margin: 2px 0 0; font-size: 11px; color: var(--muted); }
  .dashboard-head button { margin-left: auto; }
  .dashboard-scroll { overflow-y: auto; padding: 0 15px 18px; }
  .stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin-bottom: 16px; }
  .stat {
    border: 1px solid var(--border); border-radius: 12px;
    padding: 11px 12px; background: var(--panel-soft);
  }
  .stat-label { font-size: 11px; color: var(--muted); }
  .stat-value { margin-top: 4px; font-size: 21px; font-weight: 750; letter-spacing: -.03em; }
  .stat.alert .stat-value { color: var(--danger); }
  .dashboard-section { margin-top: 16px; }
  .section-head { display: flex; align-items: center; gap: 7px; margin-bottom: 8px; }
  .section-head h3 { margin: 0; font-size: 12px; letter-spacing: .02em; }
  .section-count {
    margin-left: auto; padding: 1px 7px; border-radius: 999px;
    color: var(--muted); background: #eff3f8; font-size: 10px; font-weight: 700;
  }
  .list { display: flex; flex-direction: column; gap: 7px; }
  .risk-row, .ticket-row {
    padding: 10px 11px; border: 1px solid var(--border);
    border-radius: 11px; background: var(--panel);
  }
  .risk-row.critical { border-color: #fecdca; background: #fffafa; }
  .row-top { display: flex; gap: 8px; align-items: flex-start; }
  .row-title { font-size: 12px; font-weight: 650; line-height: 1.45; }
  .row-meta { margin-top: 3px; color: var(--muted); font-size: 10px; line-height: 1.5; }
  .row-value { margin-left: auto; text-align: right; font-size: 11px; font-weight: 700; white-space: nowrap; }
  .row-value.danger { color: var(--danger); }
  .row-value.warn { color: var(--warn); }
  .stock-search { width: 100%; padding: 8px 10px; margin-bottom: 8px; font-size: 12px; }
  .stock-list { max-height: 240px; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; }
  .stock-row {
    display: grid; grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px; align-items: center; padding: 8px 2px;
    border-bottom: 1px solid #edf1f6;
  }
  .stock-row:last-child { border-bottom: 0; }
  .stock-name { min-width: 0; font-size: 11px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .stock-wh { margin-top: 2px; color: var(--muted); font-size: 10px; }
  .stock-qty { font-size: 12px; font-weight: 750; }
  .empty { padding: 12px; border: 1px dashed var(--border); border-radius: 10px; color: var(--muted); font-size: 11px; text-align: center; }
  .ticket-row { border-color: #fedf89; background: #fffcf5; }
  .ticket-row .ticket-actions { margin-top: 9px; }

  @media (max-width: 1050px) {
    body { height: auto; overflow: auto; }
    .workspace { height: auto; grid-template-columns: 1fr; }
    .conversation { min-height: 76vh; }
    .dashboard { min-height: 460px; }
    .dashboard-scroll { overflow: visible; }
    .stock-list { max-height: none; }
  }
  @media (max-width: 720px) {
    .app-header { height: auto; min-height: 68px; padding: 11px 14px; flex-wrap: wrap; }
    .brand { min-width: 0; }
    .connection { display: none; }
    .header-controls { width: 100%; margin-left: 0; order: 2; }
    .header-controls .field { flex: 1; }
    #session { width: 100%; }
    .workspace { padding: 10px; gap: 10px; }
    .conversation { min-height: 74vh; border-radius: 14px; }
    .conversation-head { padding: 14px 15px 12px; }
    .path-note { display: none; }
    #chat { padding: 16px 14px; }
    .msg { max-width: 92%; }
    .chips { padding: 8px 14px 2px; }
    .composer { padding: 10px 14px 14px; }
    #send { min-width: 70px; padding: 0 13px; }
    .dashboard { border-radius: 14px; }
  }
</style>
</head>
<body>
<header class="app-header">
  <div class="brand">
    <div class="brand-mark">货</div>
    <div>
      <h1>货物管理 Agent</h1>
      <p>库存 · 风险 · 审批一体化</p>
    </div>
  </div>
  <div class="connection">
    <span class="dot" id="connection-dot"></span>
    <span id="model-badge">正在连接服务…</span>
  </div>
  <div class="header-controls">
    <span class="role-badge" id="role-badge">身份校验中…</span>
    <label class="field" for="session">
      会话
      <input id="session" value="web-1" title="会话 ID" autocomplete="off">
    </label>
    <button class="icon-button" id="new-session" title="创建新会话">＋ 新会话</button>
    <button class="icon-button" id="logout">退出登录</button>
  </div>
</header>

<div class="workspace">
  <main class="panel conversation">
    <div class="conversation-head">
      <div>
        <h2>作业对话</h2>
        <p>直接说需求，系统会自动识别意图并经过风险校验。</p>
      </div>
      <div class="path-note">规则快路径优先 · 模型按需介入</div>
    </div>
    <div id="chat" role="log" aria-live="polite"></div>
    <div class="chips">
      <button class="chip" data-fill="查一下A仓的牛奶库存">查库存</button>
      <button class="chip" data-fill="从A仓调20箱牛奶到B仓">发起调拨</button>
      <button class="chip" data-fill="入库100箱洗衣液到C仓">快速入库</button>
      <button class="chip" data-fill="盘点A仓，牛奶实盘800箱">按实盘盘点</button>
      <button class="chip" data-fill="查临期预警">临期预警</button>
      <button class="chip" data-fill="库存不足怎么处理">知识库问答</button>
      <button class="chip" data-fill="从A仓出库600箱牛奶">触发审批</button>
    </div>
    <div class="composer">
      <input id="input" placeholder="例如：从A仓调30箱酸奶到B仓（回车发送）" autocomplete="off">
      <button id="send">发送</button>
    </div>
  </main>

  <aside class="panel dashboard">
    <div class="dashboard-head">
      <div>
        <h2>库存工作台</h2>
        <p id="as-of">正在读取实时数据</p>
      </div>
      <button class="soft-button" id="refresh">刷新</button>
    </div>
    <div class="dashboard-scroll">
      <div class="stat-grid">
        <div class="stat">
          <div class="stat-label">库存总量</div>
          <div class="stat-value" id="stat-total">—</div>
        </div>
        <div class="stat">
          <div class="stat-label">在库 SKU / 品类</div>
          <div class="stat-value" id="stat-sku">—</div>
        </div>
        <div class="stat alert">
          <div class="stat-label">风险批次</div>
          <div class="stat-value" id="stat-risk">—</div>
        </div>
        <div class="stat">
          <div class="stat-label">待审批</div>
          <div class="stat-value" id="stat-tickets">—</div>
        </div>
      </div>

      <section class="dashboard-section">
        <div class="section-head">
          <h3>低库存</h3>
          <span class="section-count" id="low-count">0</span>
        </div>
        <div class="list" id="low-list"></div>
      </section>

      <section class="dashboard-section">
        <div class="section-head">
          <h3>临期预警</h3>
          <span class="section-count" id="expiry-count">0</span>
        </div>
        <div class="list" id="expiry-list"></div>
      </section>

      <section class="dashboard-section">
        <div class="section-head">
          <h3>待审批工单</h3>
          <span class="section-count" id="ticket-count">0</span>
        </div>
        <div class="list" id="ticket-list"></div>
      </section>

      <section class="dashboard-section">
        <div class="section-head">
          <h3>库存明细</h3>
          <span class="section-count" id="inventory-count">0</span>
        </div>
        <input class="stock-search" id="stock-filter" placeholder="筛选商品、SKU 或仓库">
        <div class="stock-list" id="stock-list"></div>
      </section>
    </div>
  </aside>
</div>

<script>
const $ = (id) => document.getElementById(id);
const chat = $("chat");
const input = $("input");
const sendBtn = $("send");
let dashboardData = null;
let historyRequest = 0;
let currentUser = null;
const MAX_INVENTORY_ROWS = 120;

const STATUS_NAMES = {
  ok: "已执行",
  clarify: "需补充",
  need_approval: "待审批",
  blocked: "已阻断",
  replayed: "幂等跳过",
  error: "处理失败",
  rejected: "已驳回"
};
const AGENT_NAMES = {
  orchestrator_agent: "主管",
  inventory_query_agent: "查询",
  warehouse_operations_agent: "仓储",
  inventory_control_agent: "盘点",
  risk_control_agent: "风控",
  execution_service: "执行"
};

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatNumber(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function scrollChat() {
  chat.scrollTop = chat.scrollHeight;
}

async function api(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`服务返回了无法解析的响应（HTTP ${response.status}）`);
  }
  if (!response.ok) {
    if (response.status === 401) {
      currentUser = null;
      dashboardData = null;
      chat.replaceChildren();
      window.location.replace("/login");
      throw new Error("登录已失效");
    }
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join("；")
      : data.detail;
    throw new Error(detail || data.reply || `请求失败（HTTP ${response.status}）`);
  }
  return data;
}

function addMsg(role, text, metaHtml = "") {
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  wrap.appendChild(bubble);
  if (metaHtml) {
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.innerHTML = metaHtml;
    wrap.appendChild(meta);
  }
  chat.appendChild(wrap);
  scrollChat();
  return wrap;
}

function statusTag(status, path = "", agents = []) {
  const safeStatus = STATUS_NAMES[status] ? status : "error";
  const pathNames = {
    multi_rule: "多 Agent · 规则",
    multi_model: "多 Agent · 模型补参",
    rule: "规则快路径",
    agent: "Agent 图"
  };
  const pathText = path ? `<span>${pathNames[path] || "多 Agent"}</span>` : "";
  const chain = (agents || []).map((name) => AGENT_NAMES[name] || name).join(" → ");
  const chainHtml = chain ? `<span class="trace-chain">${escapeHtml(chain)}</span>` : "";
  return `<span class="status ${safeStatus}">${STATUS_NAMES[status] || escapeHtml(status)}</span>` +
         pathText + chainHtml;
}

function empty(text) {
  const node = document.createElement("div");
  node.className = "empty";
  node.textContent = text;
  return node;
}

function riskRow(item, kind) {
  const row = document.createElement("div");
  row.className = `risk-row${kind === "expiry" && item.days_to_expire <= 10 ? " critical" : ""}`;
  const top = document.createElement("div");
  top.className = "row-top";
  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "row-title";
  title.textContent = item.name;
  const meta = document.createElement("div");
  meta.className = "row-meta";
  const value = document.createElement("div");
  value.className = `row-value ${kind === "expiry" ? "warn" : "danger"}`;
  if (kind === "expiry") {
    meta.textContent = `${item.warehouse_name} · 批次 ${item.batch}`;
    value.textContent = item.days_to_expire < 0 ? "已过期" : `剩 ${item.days_to_expire} 天`;
  } else {
    meta.textContent = `${item.warehouse_name} · 安全线 ${formatNumber(item.safety)}`;
    value.textContent = `缺 ${formatNumber(item.gap)}`;
  }
  info.append(title, meta);
  top.append(info, value);
  row.appendChild(top);
  return row;
}

function renderTicket(ticket) {
  const row = document.createElement("div");
  row.className = "ticket-row";
  const top = document.createElement("div");
  top.className = "row-top";
  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "row-title";
  title.textContent = `工单 ${ticket.ticket_id}`;
  const meta = document.createElement("div");
  meta.className = "row-meta";
  const payload = ticket.payload || {};
  const slots = payload.slots || {};
  const qty = slots.qty ?? slots.counted_qty ?? "—";
  meta.textContent = `${payload.operator || "unknown"} · 数量 ${qty} · ${ticket.created_at || ""}`;
  info.append(title, meta);
  top.appendChild(info);
  row.appendChild(top);

  const actions = document.createElement("div");
  actions.className = "ticket-actions";
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !currentUser?.can_approve;
  approve.onclick = () => actTicket("/approve", ticket.ticket_id, row);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !currentUser?.can_approve;
  reject.onclick = () => actTicket("/reject", ticket.ticket_id, row);
  actions.append(approve, reject);
  row.appendChild(actions);
  return row;
}

function groupedInventory(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = `${row.sku}|${row.warehouse}`;
    const current = groups.get(key) || {
      sku: row.sku, name: row.name, unit: row.unit, category: row.category,
      warehouse: row.warehouse, warehouse_name: row.warehouse_name,
      qty: 0, batches: 0
    };
    current.qty += row.qty;
    current.batches += 1;
    groups.set(key, current);
  }
  return [...groups.values()].sort((a, b) =>
    a.sku.localeCompare(b.sku) || a.warehouse.localeCompare(b.warehouse)
  );
}

function renderDashboard() {
  if (!dashboardData) return;
  const { summary, low_stock: lowStock, expiring, tickets, rows, as_of: asOf } = dashboardData;
  $("stat-total").textContent = formatNumber(summary.total_qty);
  $("stat-sku").textContent = `${formatNumber(summary.sku_count)} / ${formatNumber(summary.category_count)}`;
  $("stat-risk").textContent = formatNumber(summary.expiring_count + summary.low_stock_count);
  $("stat-tickets").textContent = formatNumber(summary.pending_ticket_count);
  $("as-of").textContent = `数据日期 ${asOf} · 自动同步`;
  $("low-count").textContent = lowStock.length;
  $("expiry-count").textContent = expiring.length;
  $("ticket-count").textContent = tickets.length;

  const lowList = $("low-list");
  lowList.replaceChildren();
  if (lowStock.length) {
    lowStock.forEach((item) => lowList.appendChild(riskRow(item, "low")));
  } else {
    lowList.appendChild(empty("当前库存均高于安全线"));
  }

  const expiryList = $("expiry-list");
  expiryList.replaceChildren();
  if (expiring.length) {
    expiring.forEach((item) => expiryList.appendChild(riskRow(item, "expiry")));
  } else {
    expiryList.appendChild(empty("近期没有临期批次"));
  }

  const ticketList = $("ticket-list");
  ticketList.replaceChildren();
  if (tickets.length) {
    tickets.forEach((ticket) => ticketList.appendChild(renderTicket(ticket)));
  } else {
    ticketList.appendChild(empty("没有待审批工单"));
  }

  renderInventory(rows);
}

function renderInventory(rows) {
  const query = $("stock-filter").value.trim().toLowerCase();
  const groups = groupedInventory(rows).filter((item) => {
    if (!query) return true;
    return `${item.sku} ${item.name} ${item.warehouse} ${item.warehouse_name}`
      .toLowerCase().includes(query);
  });
  $("inventory-count").textContent = groups.length;
  const list = $("stock-list");
  list.replaceChildren();
  if (!groups.length) {
    list.appendChild(empty("没有匹配的库存记录"));
    return;
  }
  for (const item of groups.slice(0, MAX_INVENTORY_ROWS)) {
    const row = document.createElement("div");
    row.className = "stock-row";
    const info = document.createElement("div");
    info.style.minWidth = "0";
    const name = document.createElement("div");
    name.className = "stock-name";
    name.textContent = item.name;
    const meta = document.createElement("div");
    meta.className = "stock-wh";
    meta.textContent = `${item.sku} · ${item.category} · ${item.warehouse_name} · ${item.batches} 个批次`;
    const qty = document.createElement("div");
    qty.className = "stock-qty";
    qty.textContent = `${formatNumber(item.qty)} ${item.unit}`;
    info.append(name, meta);
    row.append(info, qty);
    list.appendChild(row);
  }
  if (groups.length > MAX_INVENTORY_ROWS) {
    list.appendChild(empty(
      `共 ${formatNumber(groups.length)} 项，当前显示前 ${MAX_INVENTORY_ROWS} 项；可使用筛选缩小范围`
    ));
  }
}

async function refreshDashboard(showError = false) {
  $("refresh").disabled = true;
  try {
    dashboardData = await api("/dashboard");
    renderDashboard();
  } catch (error) {
    if (showError) addMsg("agent", `工作台刷新失败：${error.message}`, statusTag("error"));
  } finally {
    $("refresh").disabled = false;
  }
}

function approvalCard(ticketId) {
  const existing = [...chat.querySelectorAll("[data-ticket]")]
    .some((node) => node.dataset.ticket === ticketId);
  if (existing) return;
  const card = document.createElement("div");
  card.className = "approval-card";
  card.dataset.ticket = ticketId;
  const text = document.createElement("div");
  text.textContent = currentUser?.can_approve
    ? `工单 ${ticketId} 正在等待审批，可在对话或右侧工作台处理。`
    : `工单 ${ticketId} 正在等待主管审批。`;
  const actions = document.createElement("div");
  actions.className = "actions";
  const approve = document.createElement("button");
  approve.className = "btn-approve";
  approve.textContent = "通过并执行";
  approve.disabled = !currentUser?.can_approve;
  approve.onclick = () => actTicket("/approve", ticketId, card);
  const reject = document.createElement("button");
  reject.className = "btn-reject";
  reject.textContent = "驳回";
  reject.disabled = !currentUser?.can_approve;
  reject.onclick = () => actTicket("/reject", ticketId, card);
  actions.append(approve, reject);
  card.append(text, actions);
  chat.appendChild(card);
  scrollChat();
}

async function actTicket(url, ticketId, card) {
  const buttons = card.querySelectorAll("button");
  buttons.forEach((button) => { button.disabled = true; });
  const body = {ticket_id: ticketId};
  try {
    const data = await api(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    card.remove();
    addMsg("agent", data.reply || "工单已处理",
      statusTag(data.status, data.path, data.agents));
    if (data.status === "need_approval" && data.ticket_id) approvalCard(data.ticket_id);
  } catch (error) {
    addMsg("agent", `工单处理失败：${error.message}`, statusTag("error"));
    buttons.forEach((button) => { button.disabled = false; });
  } finally {
    await refreshDashboard();
  }
}

async function send() {
  const text = input.value.trim();
  if (!text || sendBtn.disabled) return;
  input.value = "";
  addMsg("user", text);
  sendBtn.disabled = true;
  const pending = addMsg(
    "agent",
    "正在处理…",
    `<span class="typing">解析意图 → 风险闸门 → 工具执行</span>`
  );
  const bubble = pending.querySelector(".bubble");
  const meta = pending.querySelector(".meta");
  try {
    const data = await api("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        session_id: $("session").value.trim() || "default"
      })
    });
    bubble.textContent = data.reply || "操作已完成";
    meta.innerHTML = statusTag(data.status, data.path, data.agents);
    if (data.status === "need_approval" && data.ticket_id) approvalCard(data.ticket_id);
  } catch (error) {
    bubble.textContent = `请求失败：${error.message}`;
    meta.innerHTML = statusTag("error");
  } finally {
    sendBtn.disabled = false;
    input.focus();
    scrollChat();
    await refreshDashboard();
  }
}

async function loadHealth() {
  try {
    const data = await api("/health");
    $("model-badge").textContent =
      `多 Agent ${data.agent_count} · 知识库 ${data.knowledge_documents} 篇 · ` +
      `模型：${data.model} · 商品 ${data.sku_count} 种`;
    $("connection-dot").classList.add("online");
  } catch {
    $("model-badge").textContent = "服务未连接";
    $("connection-dot").classList.remove("online");
  }
}

async function loadAuth() {
  try {
    currentUser = await api("/auth/me");
    const badge = $("role-badge");
    badge.textContent = currentUser.display_name || "员工";
    badge.classList.toggle("supervisor", Boolean(currentUser.can_approve));
    return true;
  } catch (error) {
    if (!String(error.message).includes("登录已失效")) {
      $("role-badge").textContent = "身份获取失败";
    }
    return false;
  }
}

async function loadHistory() {
  const sid = $("session").value.trim() || "default";
  const requestId = ++historyRequest;
  chat.replaceChildren();
  try {
    const data = await api(`/history?session_id=${encodeURIComponent(sid)}`);
    if (requestId !== historyRequest) return;
    if (!data.history || !data.history.length) {
      addMsg(
        "agent",
        "你好，我是货物管理 Agent。可以让我查库存、入库、出库、调拨、盘点，或扫描临期与低库存风险。\n\n超过操作权限的请求会自动生成审批工单，不会直接改动库存。",
        ""
      );
    } else {
      data.history.forEach((item) => {
        addMsg("user", item.user);
        addMsg("agent", item.agent);
      });
    }
    if (data.pending_ticket) approvalCard(data.pending_ticket);
    scrollChat();
  } catch (error) {
    if (requestId !== historyRequest) return;
    addMsg("agent", `会话加载失败：${error.message}`, statusTag("error"));
  }
}

let sessionTimer = null;
$("session").addEventListener("input", () => {
  clearTimeout(sessionTimer);
  sessionTimer = setTimeout(loadHistory, 350);
});
$("new-session").onclick = () => {
  const existing = $("session").value.trim();
  const stamp = new Date().toISOString().slice(11, 19).replaceAll(":", "");
  $("session").value = existing ? `${existing}-${stamp}` : `web-${stamp}`;
  loadHistory();
};
$("refresh").onclick = () => refreshDashboard(true);
$("logout").onclick = async () => {
  $("logout").disabled = true;
  try {
    await fetch("/auth/logout", {method: "POST"});
  } finally {
    window.location.replace("/login");
  }
};
$("stock-filter").addEventListener("input", () => {
  if (dashboardData) renderInventory(dashboardData.rows);
});
document.querySelectorAll("[data-fill]").forEach((button) => {
  button.onclick = () => {
    input.value = button.dataset.fill;
    input.focus();
  };
});
sendBtn.onclick = send;
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.isComposing) send();
});

async function initialize() {
  loadHealth();
  const authenticated = await loadAuth();
  if (!authenticated) return;
  await loadHistory();
  await refreshDashboard(true);
  setInterval(() => refreshDashboard(false), 30000);
}

initialize();
</script>
</body>
</html>
````

### 19. `static/login.html`

密码登录页面（单文件，零外部依赖）　（238 行）

````html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>登录 · 货物管理 Agent</title>
<style>
  :root {
    --bg: #eef2f7;
    --panel: #ffffff;
    --panel-soft: #f8fafc;
    --border: #dfe6ef;
    --text: #172033;
    --muted: #667085;
    --accent: #175cd3;
    --danger: #b42318;
    --danger-soft: #feeceb;
    --shadow: 0 22px 60px rgba(34, 52, 84, .14);
  }
  * { box-sizing: border-box; }
  html, body { min-height: 100%; margin: 0; }
  body {
    min-height: 100vh;
    min-height: 100dvh;
    display: grid;
    place-items: center;
    padding: 24px;
    color: var(--text);
    background:
      radial-gradient(circle at 12% 8%, rgba(23, 92, 211, .14), transparent 30rem),
      linear-gradient(155deg, #f8fbff 0, var(--bg) 62%, #e8eef7 100%);
    font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
  }
  .login-card {
    width: min(430px, 100%);
    padding: 34px;
    border: 1px solid rgba(223, 230, 239, .95);
    border-radius: 22px;
    background: var(--panel);
    box-shadow: var(--shadow);
  }
  .brand { display: flex; align-items: center; gap: 13px; }
  .brand-mark {
    width: 44px; height: 44px;
    display: grid; place-items: center;
    border-radius: 14px;
    color: #fff; font-size: 19px; font-weight: 800;
    background: linear-gradient(145deg, #175cd3, #3b82f6);
    box-shadow: 0 9px 22px rgba(23, 92, 211, .25);
  }
  .brand h1 { margin: 0; font-size: 20px; font-weight: 750; }
  .brand p { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
  .intro {
    margin: 25px 0 18px;
    color: var(--muted);
    font-size: 13px;
    line-height: 1.7;
  }
  form { display: flex; flex-direction: column; gap: 12px; }
  .password-wrap { position: relative; }
  #password {
    width: 100%;
    height: 50px;
    padding: 0 74px 0 15px;
    border: 1px solid var(--border);
    border-radius: 11px;
    background: var(--panel);
    color: var(--text);
    font: inherit;
    font-size: 15px;
    outline: none;
    transition: border-color .15s, box-shadow .15s;
  }
  #password:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 4px rgba(23, 92, 211, .11);
  }
  #toggle-password {
    position: absolute;
    top: 50%; right: 9px;
    transform: translateY(-50%);
    border: 0;
    background: transparent;
    color: var(--accent);
    padding: 8px;
    font: inherit;
    font-size: 12px;
    cursor: pointer;
  }
  #caps-hint {
    display: none;
    margin-top: -4px;
    color: #b54708;
    font-size: 12px;
  }
  #error-message {
    display: none;
    padding: 10px 12px;
    border-radius: 9px;
    color: var(--danger);
    background: var(--danger-soft);
    font-size: 12px;
    line-height: 1.5;
  }
  #login-button {
    height: 48px;
    border: 0;
    border-radius: 11px;
    color: #fff;
    background: var(--accent);
    font: inherit;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    transition: background .15s, opacity .15s;
  }
  #login-button:hover:not(:disabled) { background: #1249a7; }
  #login-button:disabled { opacity: .6; cursor: wait; }
  .secure-note {
    margin-top: 18px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    color: var(--muted);
    font-size: 11px;
    line-height: 1.6;
    text-align: center;
  }
  @media (max-width: 520px) {
    body { padding: 14px; align-items: start; padding-top: 12vh; }
    .login-card { padding: 26px 22px; border-radius: 18px; }
  }
</style>
</head>
<body>
<main class="login-card">
  <div class="brand">
    <div class="brand-mark">货</div>
    <div>
      <h1>货物管理 Agent</h1>
      <p>库存 · 风险 · 审批一体化</p>
    </div>
  </div>
  <p class="intro">请输入登录密码。</p>
  <form id="login-form" novalidate>
    <div class="password-wrap">
      <label for="password" hidden>密码</label>
      <input id="password" name="password" type="password"
             placeholder="请输入密码" autocomplete="current-password" autofocus>
      <button id="toggle-password" type="button" aria-controls="password">显示</button>
    </div>
    <div id="caps-hint" role="status">Caps Lock 已开启</div>
    <div id="error-message" role="alert" aria-live="polite"></div>
    <button id="login-button" type="submit">登录</button>
  </form>
  <div class="secure-note">登录身份由服务器安全校验</div>
</main>
<script>
const form = document.getElementById("login-form");
const password = document.getElementById("password");
const toggle = document.getElementById("toggle-password");
const button = document.getElementById("login-button");
const errorMessage = document.getElementById("error-message");
const capsHint = document.getElementById("caps-hint");
let submitting = false;

function showError(message) {
  errorMessage.textContent = message;
  errorMessage.style.display = "block";
}

function clearError() {
  errorMessage.textContent = "";
  errorMessage.style.display = "none";
}

function updateCapsLock(event) {
  if (typeof event.getModifierState !== "function") return;
  capsHint.style.display = event.getModifierState("CapsLock") ? "block" : "none";
}

toggle.addEventListener("click", () => {
  const showing = password.type === "text";
  password.type = showing ? "password" : "text";
  toggle.textContent = showing ? "显示" : "隐藏";
  toggle.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
  password.focus();
});

password.addEventListener("keydown", updateCapsLock);
password.addEventListener("keyup", updateCapsLock);
password.addEventListener("input", clearError);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submitting) return;
  clearError();
  const value = password.value;
  if (!value) {
    showError("请输入密码");
    password.focus();
    return;
  }

  submitting = true;
  button.disabled = true;
  button.textContent = "登录中…";
  try {
    const response = await fetch("/auth/login", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({password: value})
    });
    const data = await response.json().catch(() => ({}));
    if (response.ok && data.status === "ok") {
      window.location.replace(data.redirect || "/");
      return;
    }
    if (response.status === 401) {
      showError("密码错误，请重试");
    } else if (response.status === 429) {
      showError("尝试次数过多，请稍后再试");
    } else {
      showError("登录失败，请稍后重试");
    }
    password.select();
  } catch {
    showError("网络异常，请稍后重试");
  } finally {
    submitting = false;
    button.disabled = false;
    button.textContent = "登录";
  }
});

window.addEventListener("load", () => password.focus());
</script>
</body>
</html>
````


## 工程配置

_依赖、环境变量样例、忽略规则_

### 20. `requirements.txt`

Python 依赖　（11 行）

````text
# Agent 层依赖
langchain>=1.0
langchain-openai>=1.0
python-dotenv>=1.0

# 数据层：PostgreSQL（DB_URL 未配置时不装也能跑，走内存版）
psycopg[binary,pool]>=3.2

# HTTP 入口
fastapi>=0.110
uvicorn[standard]>=0.27
````

### 21. `requirements-dev.txt`

测试依赖　（5 行）

````text
-r requirements.txt

# 测试与 HTTP 注入
pytest>=8.0
httpx>=0.27
````

### 22. `.env.example`

环境变量样例（DB_URL / LLM_* / 审计与快照）　（25 行）

````ini
# 数据层三选一（项目会自动加载根目录 .env）：
# 1. PostgreSQL（推荐，生产）：配置 DB_URL 即启用
DB_URL=postgresql://cargo:cargo123@localhost:5432/cargo
# 2. JSON 快照（单机）：不配 DB_URL 时生效
SNAPSHOT_PATH=
# 3. 纯内存（测试）：两个都不配

# LLM（可选，不配置全走规则快路径）
# DeepSeek V4.1 Flash（OpenAI 兼容接口）
DEEPSEEK_API_KEY=
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash

# Web 登录认证（必填，禁止使用弱默认值）
EMPLOYEE_PASSWORD=请设置员工密码
SUPERVISOR_PASSWORD=请设置主管密码
SESSION_SECRET=请设置至少32位随机字符串

# 生产环境可设为 production，强制 Session Cookie 使用 Secure
APP_ENV=development

# 可选：本地 RAG 知识库目录，默认使用项目根目录 knowledge/
KNOWLEDGE_PATH=knowledge

AUDIT_PATH=data/audit.jsonl
````

### 23. `.gitignore`

忽略规则　（17 行）

````text
__pycache__/
*.py[cod]
.venv/
.env
.env.local
.env.*
!.env.example
.idea/
.pytest_cache/
.mypy_cache/
.ruff_cache/
*.log
*.bundle
data/*.jsonl
data/snapshot*.json
work/
data/*.jsonl
````


## 测试

_领域、Agent 边界、持久化、并发、HTTP 与 PostgreSQL_

### 24. `tests/test_auth.py`

密码登录、Session、角色权限、CSRF 和限流　（244 行）

````python
"""密码登录、Session、权限和 CSRF 回归测试。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app
from cargo_agent_lc.auth import AuthConfig, AuthConfigurationError, SESSION_COOKIE


EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]
ORIGIN_HEADERS = {"Origin": "http://testserver"}


def login(client: TestClient, password: str):
    return client.post(
        "/auth/login",
        json={"password": password},
        headers=ORIGIN_HEADERS,
    )


class TestAuthentication(unittest.TestCase):
    def setUp(self) -> None:
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)

    def test_unauthenticated_dashboard_returns_401_json(self) -> None:
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {
            "status": "unauthorized",
            "reply": "请先登录",
        })

    def test_unauthenticated_home_redirects_to_login(self) -> None:
        response = self.client.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/login")

    def test_all_business_endpoints_require_login(self) -> None:
        get_paths = ["/history", "/stock", "/dashboard", "/tickets",
                     "/tools", "/agents", "/audit", "/knowledge/status",
                     "/knowledge/search?q=FEFO"]
        for path in get_paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["reply"], "请先登录")

        post_cases = [
            ("/chat", {"text": "查库存", "session_id": "unauth"}),
            ("/approve", {"ticket_id": "fake"}),
            ("/reject", {"ticket_id": "fake"}),
        ]
        for path, body in post_cases:
            with self.subTest(path=path):
                response = self.client.post(path, json=body, headers=ORIGIN_HEADERS)
                self.assertEqual(response.status_code, 401)

        self.assertEqual(
            self.client.get("/static/index.html", follow_redirects=False).status_code,
            303,
        )

    def test_wrong_password_is_uniform_and_sets_no_cookie(self) -> None:
        response = login(self.client, "definitely-wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reply"], "密码错误")
        self.assertNotIn(SESSION_COOKIE, response.cookies)
        self.assertNotIn("set-cookie", {key.lower() for key in response.headers})

    def test_malformed_login_does_not_echo_password(self) -> None:
        response = self.client.post(
            "/auth/login",
            json={"password": 123456789, "role": "supervisor"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reply"], "密码错误")
        self.assertNotIn("123456789", response.text)
        self.assertNotIn("supervisor", response.text.lower())

    def test_employee_login_and_me(self) -> None:
        response = login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["role"], "warehouse_keeper")
        self.assertEqual(me.json()["display_name"], "员工")
        self.assertFalse(me.json()["can_approve"])

    def test_supervisor_login_and_me(self) -> None:
        response = login(self.client, SUPERVISOR_PASSWORD)
        self.assertEqual(response.status_code, 200)
        me = self.client.get("/auth/me").json()
        self.assertEqual(me["role"], "supervisor")
        self.assertEqual(me["display_name"], "主管")
        self.assertTrue(me["can_approve"])

    def test_employee_cannot_approve_and_supervisor_can_continue(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        request = self.client.post(
            "/chat",
            json={"text": "从A仓调120箱牛奶到B仓", "session_id": "auth-approval"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(request.status_code, 200)
        ticket = request.json()["ticket_id"]

        denied = self.client.post(
            "/approve",
            json={"ticket_id": ticket},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["status"], "forbidden")

        self.client.post("/auth/logout", headers=ORIGIN_HEADERS,
                         follow_redirects=False)
        login(self.client, SUPERVISOR_PASSWORD)
        approved = self.client.post(
            "/approve",
            json={"ticket_id": ticket},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "ok")

    def test_identity_fields_in_body_are_rejected_and_cannot_escalate(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        injected_chat = self.client.post(
            "/chat",
            json={
                "text": "查一下A仓的牛奶库存",
                "session_id": "inject",
                "role": "supervisor",
                "operator": "forged",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(injected_chat.status_code, 422)

        injected_approve = self.client.post(
            "/approve",
            json={"ticket_id": "fake", "role": "supervisor", "approver": "forged"},
            headers=ORIGIN_HEADERS,
        )
        # 员工在进入请求体校验前就会被服务端角色拦截。
        self.assertEqual(injected_approve.status_code, 403)

        self.client.post("/auth/logout", headers=ORIGIN_HEADERS,
                         follow_redirects=False)
        login(self.client, SUPERVISOR_PASSWORD)
        supervisor_injected = self.client.post(
            "/approve",
            json={"ticket_id": "fake", "role": "warehouse_keeper", "approver": "forged"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(supervisor_injected.status_code, 422)

    def test_logout_invalidates_session(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        response = self.client.post(
            "/auth/logout", headers=ORIGIN_HEADERS, follow_redirects=False
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client.get("/dashboard").status_code, 401)

    def test_login_rate_limit_after_five_failures(self) -> None:
        for _ in range(5):
            self.assertEqual(
                login(self.client, "wrong-password").status_code,
                401,
            )
        limited = login(self.client, "wrong-password")
        self.assertEqual(limited.status_code, 429)
        self.assertNotIn("employee", limited.text.lower())
        self.assertNotIn("supervisor", limited.text.lower())

    def test_mutating_request_requires_same_origin(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        missing = self.client.post(
            "/chat",
            json={"text": "查一下A仓库存", "session_id": "csrf"},
        )
        self.assertEqual(missing.status_code, 403)
        cross_site = self.client.post(
            "/chat",
            json={"text": "查一下A仓库存", "session_id": "csrf"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(cross_site.status_code, 403)

    def test_health_login_page_and_socket_are_public(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/static/login.html").status_code, 200)

    def test_api_documentation_requires_login(self) -> None:
        docs = self.client.get("/docs", follow_redirects=False)
        self.assertEqual(docs.status_code, 303)
        self.assertEqual(docs.headers["location"], "/login")
        self.assertEqual(self.client.get("/openapi.json").status_code, 401)
        login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)

    def test_cookie_is_signed_and_contains_no_password(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        token = self.client.cookies.get(SESSION_COOKIE)
        self.assertTrue(token)
        self.assertNotIn(EMPLOYEE_PASSWORD, token)
        self.assertNotIn("password", token.lower())

    def test_missing_auth_configuration_has_clear_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(AuthConfigurationError) as context:
                AuthConfig.from_env()
        message = str(context.exception)
        self.assertIn("EMPLOYEE_PASSWORD", message)
        self.assertIn("SUPERVISOR_PASSWORD", message)
        self.assertIn("SESSION_SECRET", message)

    def test_secure_cookie_in_production_mode(self) -> None:
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            response = login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn("secure", response.headers["set-cookie"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
````

### 25. `tests/test_knowledge.py`

RAG 检索、知识 Agent 路由和 HTTP 权限　（132 行）

````python
"""本地 RAG 知识库检索、Agent 路由和 HTTP 权限测试。"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from cargo_agent_lc import CargoAgentLC, Store
from cargo_agent_lc.app import app
from cargo_agent_lc.knowledge import KnowledgeBase


ROOT = Path(__file__).resolve().parents[1]
ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]


class TestKnowledgeRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.knowledge = KnowledgeBase(ROOT / "knowledge")

    def test_knowledge_documents_are_indexed(self) -> None:
        status = self.knowledge.status()
        self.assertGreaterEqual(status["documents"], 4)
        self.assertGreaterEqual(status["chunks"], 10)
        self.assertIn("审批与安全规则.md", status["sources"])

    def test_chinese_question_returns_cited_chunks(self) -> None:
        hits = self.knowledge.search("库存不足怎么处理", top_k=3)
        self.assertTrue(hits)
        self.assertTrue(any("库存不足" in hit["text"] for hit in hits))
        self.assertTrue(all(hit["source"].endswith(".md") for hit in hits))

    def test_fefo_question_retrieves_rule(self) -> None:
        hits = self.knowledge.search("FEFO 是什么规则", top_k=3)
        self.assertTrue(hits)
        self.assertTrue(any("FEFO" in hit["text"] or "先到期先出" in hit["text"]
                            for hit in hits))

    def test_unknown_question_does_not_invent_answer(self) -> None:
        payload = self.knowledge.retrieval_payload(
            "量子传送机的维修步骤", top_k=3
        )
        self.assertEqual(payload["data"]["results"], [])
        self.assertIn("没有检索到", payload["data"]["answer"])


class TestKnowledgeAgent(unittest.TestCase):
    def test_knowledge_query_uses_knowledge_agent(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        result = agent.handle("库存不足怎么处理", "knowledge")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertEqual(result["path"], "multi_rule")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "knowledge_agent",
        ])
        self.assertIn("库存不足", result["reply"])
        self.assertIn("来源：", result["reply"])

    def test_fefo_question_is_classified_as_knowledge(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        result = agent.handle("FEFO是什么规则", "knowledge-fefo")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertIn("先到期先出", result["reply"])

    def test_approval_question_does_not_enter_transfer_flow(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        before = agent.store.snapshot()
        result = agent.handle("调拨需要哪些审批", "knowledge-approval")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertIn("审批", result["reply"])
        self.assertEqual(agent.store.snapshot(), before)


class TestKnowledgeHttp(unittest.TestCase):
    def setUp(self) -> None:
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")

    def tearDown(self) -> None:
        self.context.__exit__(None, None, None)

    def _login(self, password: str) -> None:
        response = self.client.post(
            "/auth/login", json={"password": password}, headers=ORIGIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)

    def test_knowledge_api_requires_login(self) -> None:
        self.assertEqual(
            self.client.get("/knowledge/status").status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/knowledge/search?q=FEFO").status_code,
            401,
        )

    def test_employee_can_search_but_cannot_reload(self) -> None:
        self._login(EMPLOYEE_PASSWORD)
        status = self.client.get("/knowledge/status")
        self.assertEqual(status.status_code, 200)
        self.assertGreaterEqual(status.json()["documents"], 4)
        search = self.client.get("/knowledge/search?q=FEFO&top_k=2")
        self.assertEqual(search.status_code, 200)
        self.assertTrue(search.json()["data"]["results"])
        self.assertEqual(
            self.client.post(
                "/knowledge/reload", headers=ORIGIN_HEADERS
            ).status_code,
            403,
        )

    def test_supervisor_can_reload(self) -> None:
        self._login(SUPERVISOR_PASSWORD)
        response = self.client.post(
            "/knowledge/reload", headers=ORIGIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["chunks"], 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
````

### 26. `tests/test_lc_flow.py`

领域行为 + agent 图离线验证（假模型）　（326 行）

````python
"""回归测试：领域行为（与手写版共用语义）+ LangChain agent 图本身的离线验证。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cargo_agent_lc import CargoAgentLC, Store  # noqa: E402
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402


class ScriptedModel(GenericFakeChatModel):
    """按脚本吐消息的假模型：离线验证 agent 图的 tool-calling 循环。"""

    def bind_tools(self, tools, **kwargs):
        return self


def make_agent(**kwargs) -> CargoAgentLC:
    model = kwargs.pop("model", None)
    return CargoAgentLC(store=Store(), model=model, audit_path=None, **kwargs)


class TestReadPath(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_query_stock(self) -> None:
        result = self.agent.handle("查一下A仓的牛奶还有多少", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["path"], "multi_rule")
        self.assertEqual(result["slots"]["sku"], "SKU-1001")
        self.assertIn("820", result["reply"])

    def test_alert_lists_expiring_batches(self) -> None:
        result = self.agent.handle("哪些货快过期了", "s")
        self.assertEqual(result["status"], "ok")
        self.assertIn("M2409", result["reply"])
        self.assertIn("Y2411", result["reply"])

    def test_seed_catalog_has_expanded_product_mix(self) -> None:
        self.assertEqual(len(self.agent.store.catalog), 1920)
        categories = {info.category for info in self.agent.store.catalog.values()}
        self.assertEqual(len(categories), 14)
        self.assertEqual(len(self.agent.store.lines()), 3960)
        self.assertEqual(sum(self.agent.store.snapshot().values()), 1_415_200)
        self.assertEqual(self.agent.store.find_sku("牛奶"), "SKU-1001")
        self.assertEqual(self.agent.store.find_sku("牛奶系列02"), "SKU-20000")

    def test_new_product_alias_is_queryable(self) -> None:
        result = self.agent.handle("查一下B仓的苏打饼干还有多少", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["slots"]["sku"], "SKU-1005")
        self.assertIn("160", result["reply"])

    def test_unknown_intent_without_model_asks_for_help(self) -> None:
        result = self.agent.handle("今天天气怎么样", "s")
        self.assertEqual(result["status"], "clarify")
        self.assertIn("查库存", result["reply"])


class TestWritePath(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_transfer_moves_stock_and_passes_verify(self) -> None:
        result = self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["verify"]["passed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 760)
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-B"), 180)

    def test_fefo_picks_earliest_expiry_first(self) -> None:
        result = self.agent.handle("从A仓调400箱牛奶到B仓", "s", role="supervisor")
        allocation = result["results"][0]["data"]["allocation"]
        self.assertEqual(allocation[0]["batch"], "M2409")
        self.assertEqual(allocation[0]["qty"], 320)
        self.assertEqual(allocation[1]["batch"], "M2410")
        self.assertEqual(allocation[1]["qty"], 80)

    def test_inbound_creates_batch(self) -> None:
        result = self.agent.handle("入库100箱洗衣液到A仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1004", "WH-A"), 250)

    def test_stocktake_without_count_returns_book_list(self) -> None:
        result = self.agent.handle("盘点A仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertIn("账面盘点清单", result["reply"])

    def test_stocktake_parses_count_and_different_counts_are_not_replayed(self) -> None:
        first = self.agent.handle("盘点A仓，牛奶实盘800箱", "s")
        self.assertEqual(first["status"], "ok")
        self.assertIn("盘亏", first["reply"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 800)

        second = self.agent.handle("盘点A仓，牛奶实盘790箱", "s")
        self.assertEqual(second["status"], "ok")
        self.assertFalse(second["replayed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 790)

    def test_large_stocktake_adjustment_requires_approval(self) -> None:
        result = self.agent.handle("盘点A仓，牛奶实盘1000箱", "s")
        self.assertEqual(result["status"], "need_approval")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

    def test_unknown_stock_query_does_not_silently_query_everything(self) -> None:
        result = self.agent.handle("查一下SKU-9999库存", "s")
        self.assertEqual(result["status"], "error")
        self.assertIn("无法识别商品", result["reply"])
        self.assertNotIn("SKU-1001", result["reply"])


class TestGuards(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_idempotent_replay_does_not_double_deduct(self) -> None:
        self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        before = self.agent.store.total("SKU-1001", "WH-A")
        replay = self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), before)

    def test_insufficient_stock_is_blocked_without_side_effect(self) -> None:
        before = self.agent.store.snapshot()
        result = self.agent.handle("从A仓出库900箱牛奶", "s")
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.agent.store.snapshot(), before)

    def test_same_warehouse_transfer_is_blocked(self) -> None:
        result = self.agent.handle("从A仓调10箱牛奶到A仓", "s")
        self.assertEqual(result["status"], "rejected")

    def test_overflow_requires_approval_then_runs(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s", role="warehouse_keeper")
        self.assertEqual(result["status"], "need_approval")
        ticket = result["ticket_id"]
        self.assertIsNotNone(ticket)
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

        done = self.agent.approve(ticket, approver="张主管", role="supervisor")
        self.assertEqual(done["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 220)
        self.assertEqual(done["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])

    def test_approval_does_not_rerun_when_stock_changed(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        ticket = result["ticket_id"]
        self.agent.handle("从A仓出库700箱牛奶", "other", role="admin")
        done = self.agent.approve(ticket, approver="张主管", role="supervisor")
        self.assertEqual(done["status"], "rejected")

    def test_non_privileged_role_cannot_approve(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        denied = self.agent.approve(result["ticket_id"], approver="小李", role="warehouse_keeper")
        self.assertEqual(denied["status"], "error")

    def test_reject_requires_permission_and_closes_only_once(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        ticket = result["ticket_id"]
        denied = self.agent.reject_ticket(ticket, "小李", "warehouse_keeper")
        self.assertEqual(denied["status"], "error")
        self.assertEqual(self.agent.store.get_ticket(ticket)["status"], "pending")

        rejected = self.agent.reject_ticket(ticket, "张主管", "supervisor")
        self.assertEqual(rejected["status"], "rejected")
        again = self.agent.reject_ticket(ticket, "张主管", "supervisor")
        self.assertEqual(again["status"], "error")

    def test_missing_slot_is_asked_then_merged(self) -> None:
        first = self.agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(first["status"], "clarify")
        self.assertIn("调出仓", first["reply"])
        second = self.agent.handle("从A仓", "s")
        self.assertEqual(second["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-B"), 180)

    def test_audit_trail_is_written(self) -> None:
        self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        events = [e["event"] for e in self.agent.audit.recent(20)]
        for expected in ("nlu", "risk", "tool_call", "verify"):
            self.assertIn(expected, events)


class TestLangChainAgentGraph(unittest.TestCase):
    """用脚本化假模型离线验证 create_agent 的 tool-calling 循环。"""

    def _scripted(self, *messages) -> ScriptedModel:
        return ScriptedModel(messages=iter(list(messages)))

    def test_agent_path_fills_missing_slot_and_executes(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "牛奶", "from_wh": "A仓", "to_wh": "B仓", "qty": 60},
                "id": "call_1",
            }]),
            AIMessage(content="已完成调拨。"),
        )
        agent = make_agent(model=model)
        # 规则解析缺「调出仓」→ 走 agent 图，由模型填参
        result = agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(result["path"], "multi_model")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])
        self.assertTrue(result["verify"]["passed"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 760)
        self.assertEqual(agent.store.total("SKU-1001", "WH-B"), 180)

    def test_agent_path_cannot_bypass_risk_gate(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "SKU-1001", "from_wh": "WH-A", "to_wh": "WH-A", "qty": 10},
                "id": "call_1",
            }]),
            AIMessage(content="完成。"),
        )
        agent = make_agent(model=model)
        result = agent.handle("从A仓调10箱牛奶到A仓", "s")
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)

    def test_agent_path_blocked_by_quota_creates_ticket(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "SKU-1001", "from_wh": "WH-A", "to_wh": "WH-B", "qty": 600},
                "id": "call_1",
            }]),
            AIMessage(content="已提交审批。"),
        )
        agent = make_agent(model=model)
        result = agent.handle("从A仓调600箱牛奶到B仓", "s", role="warehouse_keeper")
        self.assertEqual(result["status"], "need_approval")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)

    def test_model_outage_falls_back_to_rule_behaviour(self) -> None:
        class BrokenModel:
            def bind_tools(self, tools, **kwargs):
                raise RuntimeError("网关超时")

        agent = make_agent(model=BrokenModel())
        result = agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(result["status"], "clarify")
        self.assertIn("模型暂不可用", result["reply"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)


class TestMultiAgentBoundaries(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_query_only_uses_read_agent(self) -> None:
        result = self.agent.handle("查一下A仓的牛奶还有多少", "ma-query")
        self.assertEqual(result["architecture"], "multi_agent")
        self.assertEqual(result["agents"], ["orchestrator_agent", "inventory_query_agent"])
        self.assertNotIn("execution_service", result["agents"])
        self.assertTrue(all(event["trace_id"] == result["trace"][0]["trace_id"]
                            for event in result["trace"]))

    def test_transfer_uses_full_handoff_chain(self) -> None:
        result = self.agent.handle("从A仓调20箱牛奶到B仓", "ma-transfer")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])
        actions = [(event["agent"], event["action"]) for event in result["trace"]]
        self.assertIn(("warehouse_operations_agent", "proposal_created"), actions)
        self.assertIn(("risk_control_agent", "decision"), actions)
        self.assertIn(("execution_service", "execution_completed"), actions)

    def test_rejected_action_never_reaches_executor(self) -> None:
        result = self.agent.handle("从A仓调10箱牛奶到A仓", "ma-reject")
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("execution_service", result["agents"])

    def test_approval_action_never_reaches_executor_before_human_approval(self) -> None:
        result = self.agent.handle("从A仓调120箱牛奶到B仓", "ma-approval")
        self.assertEqual(result["status"], "need_approval")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

    def test_agent_permissions_match_work_allocation(self) -> None:
        catalog = self.agent.multi_agent.agent_catalog()
        self.assertFalse(catalog["inventory_query_agent"]["can_write"])
        self.assertFalse(catalog["warehouse_operations_agent"]["can_write"])
        self.assertFalse(catalog["risk_control_agent"]["can_write"])
        self.assertTrue(catalog["execution_service"]["can_write"])

    def test_model_tools_only_create_proposals(self) -> None:
        from cargo_agent_lc.multi_agent import build_resolution_tools

        session = self.agent.memory.get("ma-proposal")
        ctx = self.agent._ctx(session, "tester", "warehouse_keeper")
        tools = {tool.name: tool for tool in build_resolution_tools(ctx)}
        before = self.agent.store.total("SKU-1001", "WH-A")
        payload = json.loads(tools["create_transfer"].invoke({
            "sku": "牛奶", "from_wh": "A仓", "to_wh": "B仓", "qty": 10,
        }))
        self.assertEqual(payload["status"], "proposed")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), before)

    def test_agent_trace_is_written_to_audit(self) -> None:
        result = self.agent.handle("从A仓调5箱牛奶到B仓", "ma-audit")
        trace_events = [event for event in self.agent.audit.recent(50)
                        if event["event"] == "agent_trace"
                        and event["trace_id"] == result["trace"][0]["trace_id"]]
        self.assertEqual(len(trace_events), len(result["trace"]))

if __name__ == "__main__":
    unittest.main(verbosity=2)
````

### 27. `tests/test_optimizations.py`

持久化、内存上限、并发安全、HTTP 层　（276 行）

````python
"""优化项回归：快照持久化、内存上限、并发安全、HTTP 行为。

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc import config
from cargo_agent_lc.audit import AuditLog
from cargo_agent_lc.memory import SessionMemory
from cargo_agent_lc.store import Store

ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = "test-employee-password"


class TestSnapshotPersistence(unittest.TestCase):
    """重启不丢账：写操作后自动落盘，新实例加载后账实一致。"""

    def _make(self, path: Path) -> Store:
        return Store(snapshot_path=str(path))

    def test_round_trip_stock(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            s1 = self._make(path)
            s1.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                              qty=50, operator="t", idem_key="k1")
            before = s1.snapshot()

            s2 = self._make(path)  # 模拟重启：新实例加载同一快照
            self.assertEqual(s2.snapshot(), before)
            self.assertEqual(s2.total("SKU-1001", "WH-A"),
                             s1.total("SKU-1001", "WH-A"))

    def test_round_trip_tickets_and_orders(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            s1 = self._make(path)
            s1.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                              qty=10, operator="t", idem_key="k-t")
            tid = s1.create_ticket({"intent": "outbound", "slots": {}})
            s1.close_ticket(tid, "approved", "boss")
            s2 = self._make(path)
            self.assertIn(tid, s2.approvals)
            self.assertEqual(s2.approvals[tid]["status"], "approved")
            self.assertTrue(s2.orders)  # 单据也恢复了
            # 单据序列号继续递增，不回退到 0001
            self.assertEqual(s2.next_no("TR")[-4:], "0002")

    def test_no_snapshot_file_returns_false(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(snapshot_path=str(Path(td) / "none.json"))
            self.assertFalse(store.load_snapshot())

    def test_corrupt_snapshot_falls_back_to_seed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            path.write_text("{broken json", encoding="utf-8")
            store = Store(snapshot_path=str(path))
            self.assertGreater(store.total("SKU-1001", "WH-A"), 0)  # 种子数据可用

    def test_session_history_survives_restart(self):
        """会话历史随快照恢复：重启后 /history 仍有对话内容。"""
        from cargo_agent_lc.agent import CargoAgentLC
        with tempfile.TemporaryDirectory() as td:
            snap = str(Path(td) / "snap.json")
            a1 = CargoAgentLC(model=None, audit_path=None, snapshot_path=snap)
            a1.handle("从A仓调5箱牛奶到B仓", "sess-x")
            self.assertEqual(len(a1.memory.get("sess-x").history), 1)

            a2 = CargoAgentLC(model=None, audit_path=None, snapshot_path=snap)  # 模拟重启
            hist = a2.memory.get("sess-x")
            self.assertEqual(len(hist.history), 1)
            self.assertEqual(hist.history[0]["user"], "从A仓调5箱牛奶到B仓")
            # 幂等缓存也恢复了：重启后同一指令不会重复扣减
            replay = a2.handle("从A仓调5箱牛奶到B仓", "sess-x")
            self.assertEqual(replay["status"], "replayed")


class TestMemoryCaps(unittest.TestCase):
    """长期运行不泄漏：幂等缓存 FIFO、流水上限、会话 LRU。"""

    def test_idem_fifo_eviction(self):
        store = Store()
        with patch.object(config, "IDEM_MAX_ENTRIES", 5):
            for i in range(8):
                store.idem_put(f"k{i}", {"i": i})
        self.assertEqual(len(store.idem), 5)
        self.assertNotIn("k0", store.idem)  # 最旧的被淘汰
        self.assertIn("k7", store.idem)

    def test_moves_cap(self):
        store = Store()
        with patch.object(config, "MOVES_MAX_ENTRIES", 3):
            for i in range(6):
                store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                     qty=1 + i, operator="t", idem_key=f"m{i}")
        self.assertEqual(len(store.moves), 3)

    def test_sequence_survives_move_cap_and_restart(self):
        """流水淘汰旧记录后，重启也不能复用 move_id / order_no。"""
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            with patch.object(config, "MOVES_MAX_ENTRIES", 3):
                s1 = Store(snapshot_path=path)
                for i in range(8):
                    s1.apply_inbound(sku="SKU-1001", warehouse="WH-C", qty=1,
                                     operator="t", idem_key=f"s{i}")
                used_moves = {m.move_id for m in s1.moves}
                used_orders = set(s1.orders)
                s1.next_no("TR")  # 推进序列后再落盘
                s1.save_snapshot()

                s2 = Store(snapshot_path=path)
                order = s2.apply_outbound(sku="SKU-1001", warehouse="WH-C", qty=1,
                                          operator="t", idem_key="after-restart")
                self.assertNotIn(order["order_no"], used_orders)
                new_move = s2.moves[-1].move_id
                self.assertNotIn(new_move, used_moves)

    def test_session_lru(self):
        mem = SessionMemory(max_sessions=3)
        s1 = mem.get("a")
        for sid in ("b", "c", "d"):
            mem.get(sid)
        s1_again = mem.get("a")  # "a" 被淘汰后重建为新对象
        self.assertIsNot(s1, s1_again)
        self.assertEqual(s1_again.turns, 0)
        self.assertLessEqual(len(mem._sessions), 3)

    def test_lines_returns_copies(self):
        store = Store()
        line = store.lines("SKU-1001", "WH-A")[0]
        line.qty = 99999  # 锁外改副本，不该影响台账
        self.assertNotEqual(store.total("SKU-1001", "WH-A"), 99999)

    def test_memory_stocktake_never_creates_negative_batch(self):
        store = Store()
        store.apply_stocktake(warehouse="WH-A", sku="SKU-1001", counted_qty=100,
                              operator="t", idem_key="count")
        self.assertEqual(store.total("SKU-1001", "WH-A"), 100)
        self.assertTrue(all(line.qty >= 0 for line in store.lines("SKU-1001", "WH-A")))


class TestConcurrency(unittest.TestCase):
    """FastAPI 线程池并发下不出错、不丢事件。"""

    def test_audit_threaded_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "audit.jsonl"
            log = AuditLog(path, keep=1000)
            errors: list[Exception] = []

            def worker(n: int) -> None:
                try:
                    for i in range(10):
                        log.write("t", worker=n, i=i)
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(n,)) for n in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(log.tail), 100)
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 100)  # 文件行数 = 事件数，无交错损坏

    def test_concurrent_transfers_consistent(self):
        """并发调拨后总账守恒（store 锁的正确性回归）。"""
        store = Store()
        before = sum(store.snapshot().values())

        def worker(n: int) -> None:
            try:
                store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                     qty=2, operator="t", idem_key=f"c{n}")
            except Exception:
                pass  # 库存不足允许失败，总账仍应守恒

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(store.snapshot().values()), before)


class TestHttpLayer(unittest.TestCase):
    """HTTP 行为：幂等重放、历史接口、异常兜底。"""

    def setUp(self):
        import os
        self._old_audit = os.environ.get("AUDIT_PATH")
        os.environ["AUDIT_PATH"] = ""  # 测试不写文件
        from cargo_agent_lc import app as app_module
        self._app_module = app_module

    def tearDown(self):
        import os
        if self._old_audit is None:
            os.environ.pop("AUDIT_PATH", None)
        else:
            os.environ["AUDIT_PATH"] = self._old_audit

    def test_chat_replay_and_history(self):
        with TestClient(self._app()) as client:
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            body = {"text": "从A仓调5箱牛奶到B仓", "session_id": "http-test"}
            r1 = client.post("/chat", json=body, headers=ORIGIN_HEADERS).json()
            r2 = client.post("/chat", json=body, headers=ORIGIN_HEADERS).json()
            self.assertEqual(r1["status"], "ok")
            self.assertEqual(r2["status"], "replayed")

            hist = client.get("/history?session_id=http-test").json()
            self.assertGreaterEqual(len(hist["history"]), 2)
            self.assertEqual(hist["history"][0]["user"], "从A仓调5箱牛奶到B仓")

    def test_dashboard_aggregates_stock_risk_and_tickets(self):
        with TestClient(self._app()) as client:
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            data = client.get("/dashboard").json()
            self.assertEqual(data["summary"]["sku_count"], 1920)
            self.assertEqual(data["summary"]["category_count"], 14)
            self.assertGreater(data["summary"]["expiring_count"], 0)
            self.assertEqual(data["summary"]["pending_ticket_count"], 0)

            ticket = client.post("/chat", json={
                "text": "从A仓调600箱牛奶到B仓",
                "session_id": "dashboard-test",
            }, headers=ORIGIN_HEADERS).json()
            self.assertEqual(ticket["status"], "need_approval")
            updated = client.get("/dashboard").json()
            self.assertEqual(updated["summary"]["pending_ticket_count"], 1)
            self.assertEqual(updated["tickets"][0]["ticket_id"], ticket["ticket_id"])

    def _app(self):
        from cargo_agent_lc import app as app_module
        return app_module.app

    def test_unhandled_exception_returns_json(self):
        """制造一个路由内异常，确认返回结构化 JSON 而非 HTML 500。"""
        app = self._app()

        @app.get("/boom")
        def boom() -> None:
            raise RuntimeError("模拟崩溃")

        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/boom")
            self.assertEqual(resp.status_code, 500)
            data = resp.json()
            self.assertEqual(data["status"], "error")
            self.assertIn("RuntimeError", data["reply"])


if __name__ == "__main__":
    unittest.main()
````

### 28. `tests/test_direct_execution.py`

模块直接运行与编码兼容　（58 行）

````python
"""直接运行单个模块（在 IDE 里 Run 这个 .py）的回归测试。

背景：包内模块靠相对导入（`from . import config`）互相引用。一旦被当成脚本执行
（`python cargo_agent_lc/agent.py`），`__package__` 是空串，第一行相对导入立刻抛
`ImportError: attempted relative import with no known parent package`。
各模块顶部的 `if __package__ in (None, ""):` 引导块就是为这个场景补包上下文的，
这里用子进程把每个模块真跑一遍，防止有人加新模块时忘了加。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "cargo_agent_lc"
MODULES = ["__init__.py", "agent.py", "app.py", "audit.py", "config.py", "console.py",
           "auth.py", "knowledge.py", "llm_factory.py", "memory.py", "models.py",
           "multi_agent.py", "nlu.py",
           "pg_store.py", "risk.py", "store.py", "tools.py"]


def _run(module: str, cwd: Path, *, encoding: str | None = None) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    return subprocess.run(
        [sys.executable, str(PACKAGE / module)],
        cwd=str(cwd), capture_output=True, timeout=180, env=env,
    )


@pytest.mark.parametrize("module", MODULES)
def test_module_runs_as_script_from_project_root(module: str) -> None:
    proc = _run(module, ROOT)
    stderr = proc.stderr.decode("utf-8", "replace")
    assert "attempted relative import" not in stderr
    assert proc.returncode == 0, stderr[-2000:]


@pytest.mark.parametrize("module", ["agent.py", "tools.py"])
def test_module_runs_as_script_from_package_dir(module: str) -> None:
    # IDE 有时把工作目录设成脚本所在目录，这条路径也要走得通
    proc = _run(module, PACKAGE)
    stderr = proc.stderr.decode("utf-8", "replace")
    assert "attempted relative import" not in stderr
    assert proc.returncode == 0, stderr[-2000:]


def test_agent_module_runs_selfcheck() -> None:
    proc = _run("agent.py", ROOT, encoding="utf-8")
    out = proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
    assert proc.returncode == 0, out[-2000:]
    assert "规则快路径自检" in out
    assert "完整 6 场景演示" in out
````

### 29. `tests/test_pg_store.py`

PostgreSQL 数据层（库不可达时自动跳过）　（131 行）

````python
"""PostgreSQL 数据层回归。需要运行中的 PG：DB_URL 环境变量或默认 localhost。

    docker run -d --name cargo-pg -e POSTGRES_USER=cargo -e POSTGRES_PASSWORD=cargo123 \
        -e POSTGRES_DB=cargo -p 5432:5432 postgres:16-alpine
"""
from __future__ import annotations

import os
import threading
import unittest

DSN = os.getenv("DB_URL", "postgresql://cargo:cargo123@localhost:5432/cargo")


def _pg_available() -> bool:
    try:
        import psycopg
        with psycopg.connect(DSN, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@unittest.skipUnless(_pg_available(), f"PostgreSQL 不可达（{DSN}），跳过 PG 测试")
class TestPgStore(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from cargo_agent_lc.pg_store import PgStore
        self.store = PgStore(DSN)
        # 每个用例从干净种子开始（含主数据，_seed_if_empty 会全部重建）
        with self.store.pool.connection() as conn:
            conn.execute("TRUNCATE sku_catalog, stock_lines, orders, moves,"
                         " approvals, idem_cache, seq_counters, sessions")
        self.store._seed_if_empty(seed=True)

    def tearDown(self):
        self.store.close()

    def test_seed_and_totals(self):
        self.assertEqual(self.store.total("SKU-1001", "WH-A"), 820)
        self.assertEqual(len(self.store.catalog), 1920)
        self.assertEqual(len({info.category for info in self.store.catalog.values()}), 14)
        self.assertEqual(self.store.total("SKU-1005", "WH-B"), 160)

    def test_transfer_fefo_and_order_no(self):
        data = self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                         qty=50, operator="t", idem_key="k1")
        # M2409 (9 天到期) 先出
        self.assertEqual(data["allocation"][0]["batch"], "M2409")
        self.assertEqual(data["from_after"], 770)
        self.assertEqual(data["to_after"], 170)
        self.assertTrue(data["order_no"].startswith("TR"))
        # 单据号续接不重复
        data2 = self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                          qty=1, operator="t", idem_key="k2")
        self.assertNotEqual(data["order_no"], data2["order_no"])

    def test_insufficient_stock_no_partial_deduct(self):
        before = self.store.snapshot()
        with self.assertRaises(Exception):
            self.store.apply_transfer(sku="SKU-1001", from_wh="WH-C", to_wh="WH-A",
                                      qty=10, operator="t", idem_key="k3")
        self.assertEqual(self.store.snapshot(), before)

    def test_inbound_and_stocktake(self):
        self.store.apply_inbound(sku="SKU-1001", warehouse="WH-C", qty=200,
                                 operator="t", idem_key="k4")
        self.assertEqual(self.store.total("SKU-1001", "WH-C"), 200)
        # 盘亏：跨批次扣，不允许负数
        data = self.store.apply_stocktake(warehouse="WH-C", sku="SKU-1001",
                                          counted_qty=10, operator="t", idem_key="k5")
        self.assertEqual(data["diff"], -190)
        self.assertEqual(self.store.total("SKU-1001", "WH-C"), 10)
        min_qty = min(l.qty for l in self.store.lines("SKU-1001", "WH-C"))
        self.assertGreaterEqual(min_qty, 0)

    def test_ticket_lifecycle(self):
        tid = self.store.create_ticket({"intent": "outbound", "slots": {}})
        self.assertEqual(len(self.store.pending_tickets()), 1)
        self.store.close_ticket(tid, "approved", "boss")
        self.assertEqual(self.store.pending_tickets(), [])
        self.assertEqual(self.store.get_ticket(tid)["status"], "approved")

    def test_idem_roundtrip(self):
        self.store.idem_put("s:fpx", {"ts": 1.0, "order_no": "OB1",
                                      "payload": {"status": "done"}})
        cached = self.store.idem_get("s:fpx")
        self.assertEqual(cached["payload"]["status"], "done")
        self.assertIsNone(self.store.idem_get("s:other"))

    def test_concurrent_transfers_consistent(self):
        """多线程并发调拨：FOR UPDATE 行锁下不超卖、总账守恒。"""
        before = sum(self.store.snapshot().values())
        errors: list[Exception] = []

        def worker(n: int) -> None:
            try:
                self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                          qty=5, operator="t", idem_key=f"c{n}")
            except Exception as exc:
                if "Insufficient" not in type(exc).__name__:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sum(self.store.snapshot().values()), before)
        # 没有任何批次被扣成负数
        for line in self.store.lines("SKU-1001"):
            self.assertGreaterEqual(line.qty, 0)

    def test_session_roundtrip(self):
        from cargo_agent_lc.memory import SessionMemory
        mem1 = SessionMemory()
        self.store.attach_memory(mem1)
        s = mem1.get("pg-sess")
        s.touch("你好", "回复", "query_stock")
        self.store.autosave()

        mem2 = SessionMemory()
        self.store.attach_memory(mem2)
        restored = mem2.get("pg-sess")
        self.assertEqual(restored.turns, 1)
        self.assertEqual(restored.history[0]["user"], "你好")


if __name__ == "__main__":
    unittest.main()
````


## 验收程序

_独立运行的项目验收测试器_

### 30. `acceptance_test.py`

业务、Agent 边界与在线服务验收　（385 行）

````python
"""货物管理 Agent 项目验收测试器。

默认在隔离的内存库中验证核心业务，不会修改正在运行服务的库存；
如果检测到本地服务，还会自动执行只读及查询类 HTTP 验收。

    python acceptance_test.py
    python acceptance_test.py --require-live
    python acceptance_test.py --live-url http://127.0.0.1:8000
    python acceptance_test.py --offline-only --json-report report.json
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from cargo_agent_lc import CargoAgentLC, Store, harden_console
from cargo_agent_lc.seed_data import SEED_CATALOG, SEED_LINES


@dataclass
class CheckResult:
    name: str
    status: str
    elapsed_ms: float
    detail: str


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def fresh_agent() -> CargoAgentLC:
    """显式关闭真实模型，让验收测试稳定、离线、零费用。"""
    return CargoAgentLC(store=Store(), model=None, audit_path=None)


class AcceptanceTester:
    def __init__(self, live_url: str, require_live: bool) -> None:
        self.live_url = live_url.rstrip("/")
        self.require_live = require_live
        self.results: list[CheckResult] = []
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies)
        )

    # ------------------------------------------------------------------ 执行器
    def run_check(self, name: str, func: Callable[[], str]) -> None:
        started = time.perf_counter()
        try:
            detail = func()
            status = "PASS"
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            status = "FAIL"
        elapsed = (time.perf_counter() - started) * 1000
        result = CheckResult(name, status, round(elapsed, 1), detail)
        self.results.append(result)
        self._print_result(result)

    @staticmethod
    def _print_result(result: CheckResult) -> None:
        print(f"[{result.status:<4}] {result.name:<28} "
              f"{result.elapsed_ms:>8.1f} ms  {result.detail}")

    # ------------------------------------------------------------------ 业务测试
    def check_seed_integrity(self) -> str:
        store = Store()
        expected_qty = sum(line[3] for line in SEED_LINES)
        expected_categories = len({row[4] for row in SEED_CATALOG})
        require(len(store.catalog) == len(SEED_CATALOG),
                f"SKU 数不符：{len(store.catalog)} != {len(SEED_CATALOG)}")
        require(len(store.lines()) == len(SEED_LINES),
                f"批次数不符：{len(store.lines())} != {len(SEED_LINES)}")
        require(sum(store.snapshot().values()) == expected_qty,
                "库存总量与种子数据不一致")
        require(len({info.category for info in store.catalog.values()}) == expected_categories,
                "品类数量与种子数据不一致")
        return (f"{len(store.catalog)} SKU / {expected_categories} 品类 / "
                f"{len(store.lines())} 批次 / {expected_qty:,} 箱")

    def check_rule_query(self) -> str:
        agent = fresh_agent()
        result = agent.handle("查一下A仓的牛奶还有多少", "accept-query")
        require(result["status"] == "ok", result["reply"])
        require(result["path"] == "multi_rule", "标准查询没有走多 Agent 规则路径")
        require(result["agents"] == ["orchestrator_agent", "inventory_query_agent"],
                "查询请求的 Agent 分派不正确")
        require(result["slots"].get("sku") == "SKU-1001", "牛奶 SKU 识别错误")
        require("820" in result["reply"], "未返回 A 仓牛奶库存 820")
        return "规则解析、SKU 归一化和库存查询正确"

    def check_series_query(self) -> str:
        agent = fresh_agent()
        result = agent.handle("查一下A仓的牛奶系列02还有多少", "accept-series")
        require(result["status"] == "ok", result["reply"])
        require(result["slots"].get("sku") == "SKU-20000", "系列商品识别错误")
        require("系列02" in result["reply"], "回复中没有系列商品名称")
        return "扩展系列商品可被自然语言准确查询"

    def check_unknown_sku(self) -> str:
        agent = fresh_agent()
        result = agent.handle("查一下SKU-9999库存", "accept-unknown")
        require(result["status"] == "error", "未知 SKU 没有被拒绝")
        require("无法识别商品" in result["reply"], "未知 SKU 错误信息不明确")
        require("SKU-1001" not in result["reply"], "未知 SKU 错误地返回了全量库存")
        return "未知 SKU 被明确拒绝，没有静默查询全部库存"

    def check_risk_scan(self) -> str:
        agent = fresh_agent()
        started = time.perf_counter()
        result = agent.handle("哪些货快过期了", "accept-alert")
        elapsed = time.perf_counter() - started
        require(result["status"] == "ok", result["reply"])
        require("临期" in result["reply"] or "无临期" in result["reply"],
                "风险扫描没有返回有效结果")
        require(elapsed < 5, f"大库存风险扫描过慢：{elapsed:.2f}s")
        return f"临期风险扫描正常，耗时 {elapsed * 1000:.0f} ms"

    def check_transfer_and_verify(self) -> str:
        agent = fresh_agent()
        before_a = agent.store.total("SKU-1001", "WH-A")
        result = agent.handle("从A仓调20箱牛奶到B仓", "accept-transfer")
        require(result["status"] == "ok", result["reply"])
        require(result["verify"]["passed"], "调拨回读校验失败")
        require(agent.store.total("SKU-1001", "WH-A") == before_a - 20,
                "调出仓扣减不正确")
        return "调拨、FEFO、库存变更和回读校验通过"

    def check_same_warehouse_guard(self) -> str:
        agent = fresh_agent()
        before = agent.store.snapshot()
        result = agent.handle("从A仓调10箱牛奶到A仓", "accept-same-wh")
        require(result["status"] == "rejected", "同仓调拨没有被阻断")
        require(agent.store.snapshot() == before, "被阻断的操作产生了库存副作用")
        return "同仓调拨被风险闸门阻断，库存未变化"

    def check_idempotency(self) -> str:
        agent = fresh_agent()
        text = "从A仓调5箱牛奶到B仓"
        first = agent.handle(text, "accept-idem")
        after_first = agent.store.total("SKU-1001", "WH-A")
        second = agent.handle(text, "accept-idem")
        require(first["status"] == "ok", first["reply"])
        require(second["status"] == "replayed", "重复指令没有命中幂等缓存")
        require(agent.store.total("SKU-1001", "WH-A") == after_first,
                "重复指令造成了二次扣减")
        return "重复提交被识别为重放，库存未二次扣减"

    def check_approval_flow(self) -> str:
        agent = fresh_agent()
        before = agent.store.total("SKU-1001", "WH-A")
        requested = agent.handle("从A仓调120箱牛奶到B仓", "accept-approval")
        require(requested["status"] == "need_approval", "超配额请求没有生成工单")
        require(agent.store.total("SKU-1001", "WH-A") == before,
                "待审批请求提前修改了库存")
        ticket = requested["ticket_id"]
        approved = agent.approve(ticket, approver="验收主管", role="supervisor")
        require(approved["status"] == "ok", approved["reply"])
        require(agent.store.total("SKU-1001", "WH-A") == before - 120,
                "审批通过后没有正确执行")
        require(agent.store.get_ticket(ticket)["status"] == "approved",
                "工单状态不是 approved")
        require("execution_service" in approved["agents"],
                "审批后没有经过唯一执行服务")
        return f"工单 {ticket} 生成、审批和执行链路正确"

    def check_stocktake_guard(self) -> str:
        agent = fresh_agent()
        first = agent.handle("盘点A仓，牛奶实盘800箱", "accept-stocktake")
        require(first["status"] == "ok", first["reply"])
        require(agent.store.total("SKU-1001", "WH-A") == 800, "首次盘点结果不正确")
        second = agent.handle("盘点A仓，牛奶实盘790箱", "accept-stocktake")
        require(second["status"] == "ok", second["reply"])
        require(not second["replayed"], "不同实盘数量被误判为幂等重放")
        require(agent.store.total("SKU-1001", "WH-A") == 790, "第二次盘点结果不正确")
        return "实盘数量解析、盘亏调账和差异幂等正确"

    def check_snapshot_roundtrip(self) -> str:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snapshot.json"
            first = Store(snapshot_path=path)
            first.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                 qty=10, operator="acceptance", idem_key="accept")
            expected = first.snapshot()
            second = Store(snapshot_path=path)
            require(second.snapshot() == expected, "重启后库存快照不一致")
            return f"快照恢复成功，{len(expected)} 个库存组合一致"

    def check_audit_trail(self) -> str:
        agent = fresh_agent()
        agent.handle("从A仓调3箱牛奶到B仓", "accept-audit")
        events = {event["event"] for event in agent.audit.recent(30)}
        required = {"nlu", "risk", "verify", "tool_call"}
        require(required.issubset(events), f"审计事件缺失：{sorted(required - events)}")
        return "意图、风险、回读校验和工具调用均有审计记录"

    def check_multi_agent_controls(self) -> str:
        agent = fresh_agent()
        query = agent.handle("查一下A仓的牛奶还有多少", "accept-agents-query")
        knowledge = agent.handle("库存不足怎么处理", "accept-knowledge")
        write = agent.handle("从A仓调5箱牛奶到B仓", "accept-agents-write")
        require(query["agents"] == ["orchestrator_agent", "inventory_query_agent"],
                "查询 Agent 分派不正确")
        require(write["agents"] == [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ], "写入 Agent 分派不正确")
        catalog = agent.multi_agent.agent_catalog()
        require(not catalog["warehouse_operations_agent"]["can_write"],
                "提案 Agent 不应拥有写权限")
        require(catalog["execution_service"]["can_write"],
                "执行服务缺少写权限")
        require(knowledge["intent"] == "knowledge" and
                knowledge["agents"] == ["orchestrator_agent", "knowledge_agent"],
                "知识库问答路由不正确")
        return "查询、知识、提案、风控、执行权限隔离正确"

    # ------------------------------------------------------------------ HTTP 测试
    def _json_request(self, path: str, *, method: str = "GET",
                      body: dict | None = None) -> dict:
        data = None
        headers = {"Accept": "application/json", "Origin": self.live_url}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.live_url}{path}", data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=15) as response:
                require(response.status == 200, f"HTTP {response.status}")
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(
                f"{method} {path} 返回 HTTP {exc.code}: {detail}"
            ) from exc

    def check_live_service(self) -> str:
        health = self._json_request("/health")
        employee_password = os.getenv("EMPLOYEE_PASSWORD", "")
        require(employee_password, "运行中的服务验收缺少 EMPLOYEE_PASSWORD")
        login = self._json_request("/auth/login", method="POST", body={
            "password": employee_password,
        })
        require(login.get("role") == "warehouse_keeper", "员工密码登录角色不正确")
        me = self._json_request("/auth/me")
        require(me.get("role") == "warehouse_keeper", "/auth/me 角色不正确")
        agents = self._json_request("/agents")
        dashboard = self._json_request("/dashboard")
        knowledge = self._json_request("/knowledge/status")
        require(health.get("ok") is True, "健康检查未返回 ok")
        require(health.get("architecture") == "multi_agent",
                "在线服务不是多 Agent 架构")
        require(agents.get("count", 0) >= 6, "/agents 没有返回完整 Agent 注册表")
        require(dashboard.get("summary", {}).get("sku_count", 0) > 0,
                "工作台没有 SKU 数据")
        require(knowledge.get("documents", 0) >= 4, "知识库文档未加载")
        session_id = f"acceptance-{uuid.uuid4().hex[:10]}"
        chat = self._json_request("/chat", method="POST", body={
            "text": "查一下A仓的牛奶还有多少",
            "session_id": session_id,
        })
        require(chat.get("status") == "ok", chat.get("reply", "在线查询失败"))
        require(chat.get("slots", {}).get("sku") == "SKU-1001", "在线 SKU 识别错误")
        return (f"{health.get('model')} / {health.get('sku_count')} SKU / "
                f"{dashboard['summary']['total_qty']:,} 箱 / {me.get('display_name')} 登录")

    def run(self, *, offline_only: bool) -> int:
        started = time.perf_counter()
        print("货物管理 Agent 项目验收测试")
        print("=" * 88)

        checks = [
            ("库存种子完整性", self.check_seed_integrity),
            ("规则库存查询", self.check_rule_query),
            ("系列商品查询", self.check_series_query),
            ("未知 SKU 防护", self.check_unknown_sku),
            ("大库存风险扫描", self.check_risk_scan),
            ("调拨与回读校验", self.check_transfer_and_verify),
            ("同仓调拨阻断", self.check_same_warehouse_guard),
            ("重复提交幂等", self.check_idempotency),
            ("审批工单链路", self.check_approval_flow),
            ("盘点差异处理", self.check_stocktake_guard),
            ("快照持久化恢复", self.check_snapshot_roundtrip),
            ("审计日志完整性", self.check_audit_trail),
            ("多 Agent 权限边界", self.check_multi_agent_controls),
        ]
        for name, check in checks:
            self.run_check(name, check)

        if not offline_only:
            started_live = time.perf_counter()
            try:
                self.check_live_service()
            except urllib.error.HTTPError as exc:
                result = CheckResult(
                    "运行中服务验收", "FAIL",
                    round((time.perf_counter() - started_live) * 1000, 1),
                    f"服务返回 HTTP {exc.code}",
                )
                self.results.append(result)
                self._print_result(result)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                result = CheckResult(
                    "运行中服务验收", "FAIL" if self.require_live else "SKIP",
                    round((time.perf_counter() - started_live) * 1000, 1),
                    f"服务不可达：{exc}",
                )
                self.results.append(result)
                self._print_result(result)
            except Exception as exc:
                result = CheckResult(
                    "运行中服务验收", "FAIL",
                    round((time.perf_counter() - started_live) * 1000, 1),
                    f"{type(exc).__name__}: {exc}",
                )
                self.results.append(result)
                self._print_result(result)
            else:
                result = CheckResult(
                    "运行中服务验收", "PASS",
                    round((time.perf_counter() - started_live) * 1000, 1),
                    f"{self.live_url} 健康检查、工作台和自然语言查询均正常",
                )
                self.results.append(result)
                self._print_result(result)

        elapsed = time.perf_counter() - started
        passed = sum(result.status == "PASS" for result in self.results)
        failed = sum(result.status == "FAIL" for result in self.results)
        skipped = sum(result.status == "SKIP" for result in self.results)
        print("=" * 88)
        print(f"结果：{passed} 通过，{failed} 失败，{skipped} 跳过，"
              f"总耗时 {elapsed:.2f}s")
        print("验收结论：" + ("全部通过" if failed == 0 else "存在失败项"))
        return 0 if failed == 0 else 1

    def export_report(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "results": [asdict(result) for result in self.results],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="货物管理 Agent 项目验收测试器")
    parser.add_argument("--live-url", default="http://127.0.0.1:8000",
                        help="运行中服务的地址")
    parser.add_argument("--require-live", action="store_true",
                        help="服务不可达时判定为失败")
    parser.add_argument("--offline-only", action="store_true",
                        help="只运行隔离业务测试，不检查运行中的服务")
    parser.add_argument("--json-report", type=Path,
                        help="将详细结果写入 JSON 文件")
    return parser.parse_args()


def main() -> int:
    harden_console()
    args = parse_args()
    tester = AcceptanceTester(args.live_url, args.require_live)
    exit_code = tester.run(offline_only=args.offline_only)
    if args.json_report:
        tester.export_report(args.json_report)
        print(f"JSON 报告：{args.json_report}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
````


## 知识库

_本地 RAG 文档语料_

### 31. `knowledge/仓储操作规范.md`

库存查询、入出调盘和 FEFO 规则　（29 行）

````markdown
# 仓储操作规范

## 适用范围

本规范适用于库存查询、入库、出库、跨仓调拨、盘点和临期预警。所有库存数字以系统数据层返回结果为准，不使用模型推测的数字。

## 入库规则

入库必须提供商品、目标仓库和数量。系统自动生成批次时，默认保质期为 180 天。入库成功后生成入库单和库存流水，并回读目标仓库存。

## 出库规则

出库必须提供商品、仓库和数量。库存不足、数量非法或商品无法识别时，系统在写入前直接阻断。出库批次按 FEFO 选择，即先到期先出。

## 调拨规则

调拨必须提供商品、调出仓、调入仓和数量。调出仓和调入仓不能相同。库存不足时禁止执行。调拨过程中，调出仓扣减、调入仓增加，并验证批次分配合计等于调拨数量。

## FEFO 批次规则

FEFO 表示 First Expired, First Out。系统优先处理最早到期的库存批次。指定批次时只允许从该批次分配；未指定批次时按到期日、批次号排序。

## 盘点规则

盘点只提供仓库时返回账面清单，不修改库存。提供商品和实盘数量后才生成盘盈亏调整。盘亏按 FEFO 跨批次分摊，任何批次库存不得变为负数。

## 异常处理

无效 SKU、非法仓库、零数量、负数、同仓调拨和库存不足均属于硬阻断。被阻断的请求不会进入执行服务，不会产生库存、单据或流水副作用。
````

### 32. `knowledge/审批与安全规则.md`

角色、审批、幂等和安全边界　（25 行）

````markdown
# 审批与安全规则

## 角色权限

员工角色为 warehouse_keeper，可以执行普通业务操作，但没有审批权限。主管角色为 supervisor，可以审批和驳回工单。浏览器没有管理员登录入口。

## 超配额审批

单笔操作超过员工数量配额或货值阈值时，系统返回 need_approval 并创建审批工单。创建工单时不会修改库存，也不会提前生成执行结果。

## 审批复核

主管审批时，系统重新检查商品、数量、仓库和库存。创建工单时库存充足但审批时库存不足的，审批会被拒绝，工单状态变为 rejected。

## 模型安全边界

模型只能生成只读查询结果或 ActionProposal。模型不能直接调用库存写入方法，不能修改风险结论，也不能决定审批是否通过。

## 幂等规则

同一会话内，相同动作在 300 秒内重复提交会返回 replayed。幂等指纹包含商品、数量、来源仓、目标仓、批次、实盘数量和保质期。不同实盘数量或不同保质期不会被误判为同一动作。

## 同源请求

登录后的写请求必须来自同源 Origin。Session Cookie 使用 HttpOnly 和 SameSite=Lax。会话失效后，业务 API 返回 401，页面跳转登录页。
````

### 33. `knowledge/系统使用说明.md`

登录、业务操作和 trace 使用方式　（25 行）

````markdown
# 系统使用说明

## 登录方式

打开 /login，只输入密码。员工密码登录后显示“员工”，主管密码登录后显示“主管”。页面不提供角色下拉框，也不能手工选择管理员身份。

## 库存查询

可以直接询问某个仓库、商品或批次的库存，例如“查一下 A 仓的牛奶还有多少”。库存查询只读，不会触发风险审批。

## 调拨操作

标准表达为“从 A 仓调 20 箱牛奶到 B 仓”。系统会生成调拨提案，经过风控检查后执行。超过权限时生成审批工单。

## 盘点操作

输入“盘点 A 仓”只返回账面库存。输入“盘点 A 仓，牛奶实盘 800 箱”会生成盘点调整，并经过风险和审批检查。

## 会话与追踪

每次请求返回 trace_id、agents 和 trace。可以在前端看到“主管 → 仓储 → 风控 → 执行”等 Agent 链路。注销登录会删除 Session Cookie，之后访问业务 API 返回 401。

## 健康检查

/health 是匿名健康检查，返回模型名称、库存 SKU 数量和 Agent 数量。其他业务接口和 API 文档需要登录。
````

### 34. `knowledge/常见问题.md`

常见异常与规则问答　（21 行）

````markdown
# 常见问题

## 库存不足怎么办

库存不足时出库或调拨会在风险控制阶段被阻断，库存不会发生变动。可以降低操作数量，或改用库存充足的仓库。

## 为什么需要主管审批

当数量或货值超过员工权限时，系统不允许直接执行，而是创建待审批工单。主管审批前库存不会变化。

## 为什么重复提交没有再次扣减

系统在 300 秒幂等窗口内识别相同操作。命中幂等缓存时返回 replayed，原单据不会再次执行。

## 为什么模型不能直接改库存

模型只看到只读工具和提案工具。真正的库存写入由唯一执行服务完成，并再次经过风险检查和回读校验。

## 知识库没有答案怎么办

系统只回答检索到的文档内容，并返回来源文件。若没有足够相关资料，会明确提示知识库中未检索到内容，不编造政策。
````


## 附录：项目说明

_README 全文（安装、接口、上线 checklist）_

### 35. `README.md`

项目说明与使用方式　（287 行）

````markdown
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

浏览器登录只输入密码，角色完全由服务器判断，页面不提供角色切换或管理员入口：

- `EMPLOYEE_PASSWORD` 登录后显示“员工”，角色为 `warehouse_keeper`，不能审批。
- `SUPERVISOR_PASSWORD` 登录后显示“主管”，角色为 `supervisor`，可以审批和驳回。
- `SESSION_SECRET` 用于签名 Session Cookie，必须至少 32 个字符。

在 `.env` 中设置：

```dotenv
EMPLOYEE_PASSWORD=设置员工密码
SUPERVISOR_PASSWORD=设置主管密码
SESSION_SECRET=设置至少32位随机字符串
APP_ENV=development
```

缺少任何认证配置时服务会拒绝启动，不会使用弱默认密码。登录成功后设置
`cargo_session` Cookie，内容包含角色、创建时间和过期时间，不包含原始密码。
Cookie 使用 `HttpOnly` 和 `SameSite=Lax`，默认有效期 8 小时；HTTPS 或
`APP_ENV=production` 时自动启用 `Secure`。浏览器点击“退出登录”调用
`POST /auth/logout` 并删除 Session。

所有业务页面和 API 都要求登录。写请求还要求 `Origin` 与当前站点同源。
同一 IP 一分钟内连续失败 5 次后返回 HTTP 429，窗口过期后自动恢复。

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
| `/auth/login` | POST | 只接收密码，按服务器配置确定角色 |
| `/auth/me` | GET | 返回当前 Session 角色与过期时间 |
| `/auth/logout` | POST | 注销 Session 并跳转登录页 |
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
````

### 36. `MULTI_AGENT_DESIGN.md`

多 Agent 需求、权限与验收标准　（146 行）

````markdown
# 货物管理多 Agent 设计

## 1. 架构目标

将原有单 Agent 工具调用流程拆分为：

- 1 个主管 Agent
- 3 个业务 Agent
- 1 个确定性风险控制 Agent
- 1 个确定性执行与回读校验服务

模型负责理解用户语言、补全槽位和生成操作提案，不直接决定库存事实，
也不能直接修改库存。

## 2. 功能需求

| 编号 | 需求 |
|---|---|
| FR-01 | 识别查询、预警、入库、出库、调拨和盘点意图 |
| FR-02 | 合并会话上下文并补充缺失槽位 |
| FR-03 | 主管 Agent 将会话分派给对应业务 Agent |
| FR-04 | Agent 之间传递结构化 `ActionProposal`，不依赖自由文本 |
| FR-05 | 查询 Agent 只能使用只读工具 |
| FR-06 | 仓储 Agent 只能生成操作提案，不能执行库存变更 |
| FR-07 | 盘点 Agent 只能输出账面清单或生成盘点调整提案 |
| FR-08 | 所有写入提案必须经过风险控制 Agent |
| FR-09 | 超配额和超金额操作必须生成审批工单 |
| FR-10 | 人工审批后重新检查库存和风险条件 |
| FR-11 | 只有执行服务可以调用库存写入方法 |
| FR-12 | 写入成功后必须执行回读校验 |
| FR-13 | 每个请求记录 `trace_id`、Agent 交接和工具调用 |
| FR-14 | 模型不可用时规则路径仍可运行 |

## 3. 非功能需求

- 单次请求最多进行 3 次 Agent 转交。
- 单个 Agent 最多调用 8 次工具。
- 写操作必须在 5 秒内完成或明确返回失败。
- 同一会话内同一动作在 300 秒内只能执行一次。
- PostgreSQL 模式不得超卖，库存批次不得为负。
- Agent trace 和业务审计必须持久化。
- `/chat`、`/approve`、`/reject`、`/dashboard` 保持兼容。

## 4. Agent 权限边界

| Agent | 可读取 | 可生成提案 | 可写库存 | 可审批 |
|---|---:|---:|---:|---:|
| `orchestrator_agent` | 是 | 否 | 否 | 否 |
| `inventory_query_agent` | 是 | 否 | 否 | 否 |
| `knowledge_agent` | 是 | 否 | 否 | 否 |
| `warehouse_operations_agent` | 是 | 是 | 否 | 否 |
| `inventory_control_agent` | 是 | 是 | 否 | 否 |
| `risk_control_agent` | 是 | 否 | 否 | 否 |
| `execution_service` | 是 | 否 | 是 | 否 |

权限注册表可以通过 `GET /agents` 查询。

## 5. 业务硬约束

- 库存事实只来自 `Store` 或 PostgreSQL。
- 禁止无效 SKU、仓库、零数量和负数。
- 禁止同仓调拨。
- 禁止库存不足时出库或调拨。
- 禁止模型直接调用 `apply_*`。
- 禁止业务 Agent 绕过风险控制 Agent。
- 禁止未审批提案进入执行服务。
- 禁止审批时跳过库存与配额复核。
- 禁止执行后跳过回读校验。

## 5.1 Web 访问边界

- 浏览器只输入密码，角色由服务器根据环境变量配置判断。
- Session 使用 HMAC 签名，Cookie 只包含角色、创建时间和过期时间。
- `warehouse_keeper` 可以执行普通业务，但不能审批和驳回工单。
- `supervisor` 可以审批和驳回工单。
- 不提供管理员登录入口，浏览器也不能通过请求体伪造角色。
- 业务页面和 API 均要求登录，写请求还要求同源 `Origin`。

## 6. 工作分配

### Orchestrator Agent

负责意图路由、上下文合并、Agent 分派、转交次数控制和结果汇总；
不持有写工具，不生成风险结论。

### Inventory Query Agent

允许使用 `query_stock`、`stock_alert`，负责库存查询、临期预警和低库存扫描。

### Knowledge Agent

只读检索本地仓储制度、操作规范、审批规则和使用说明，回答时返回知识片段和来源文件；
不能调用库存写方法，也不能参与审批。

### Warehouse Operations Agent

负责把入库、出库和调拨需求转换成结构化提案；不执行库存写入。

### Inventory Control Agent

负责账面盘点清单和盘点调整提案；不直接调整库存。

### Risk Control Agent

使用确定性 `RiskGate` 判断 `ALLOW`、`NEED_APPROVAL` 或 `REJECT`，
创建审批工单，并在人工审批后再次核验。

### Execution Service

只接受风险控制 Agent 放行的 `ApprovedProposal`，调用原有
`_guarded_write` 完成事务、幂等和回读校验。

## 7. 数据契约

`ActionProposal` 包含：

- `proposal_id`
- `trace_id`
- `intent`
- `slots`
- `operator`
- `session_id`
- `role`
- `agent`

`RiskDecision` 包含：

- `decision`
- `reasons`
- `checks`
- `ticket_id`

每个 trace 事件包含序号、时间、来源 Agent、目标 Agent、动作、状态和详情。

## 8. 验收标准

1. 查询请求只经过主管和查询 Agent。
2. 写入请求经过主管、业务 Agent、风控和执行服务。
3. 被阻断或待审批的请求不进入执行服务。
4. 重复请求不重复扣减库存。
5. 人工审批后再次检查库存。
6. 审批通过只执行一次并完成回读校验。
7. 每个请求可以通过 `trace_id` 重建链路。
8. 模型无法绕过硬阻断。
9. 模型不可用时标准业务仍可完成。
10. 自动化测试和独立验收程序全部通过。
````

---
_文档正文 8,318 行，收录代码 7,885 行，由 `tools/build_source_bundle.py` 自动生成，请勿手工编辑。_
