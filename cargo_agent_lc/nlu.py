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
