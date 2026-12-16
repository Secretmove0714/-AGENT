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
from .authorization import unauthorized_warehouses
from .models import Decision, Intent, ParsedIntent, RiskCheck, RiskDecision
from .store import WAREHOUSES, Store

WRITE_INTENTS = {Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND, Intent.STOCKTAKE}


class RiskGate:
    def __init__(self, store: Store):
        self.store = store

    # ------------------------------------------------------------------ 前置
    def precheck(
        self,
        parsed: ParsedIntent,
        role: str = config.DEFAULT_ROLE,
        allowed_warehouses: tuple[str, ...] | None = None,
    ) -> RiskDecision:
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

        denied = unauthorized_warehouses(
            allowed_warehouses, intent, slots
        )
        if denied:
            add(
                "仓库授权",
                False,
                "block",
                "无权访问仓库：" + "、".join(denied),
            )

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

        if denied:
            decision = Decision.FORBIDDEN
        elif hard_block:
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
