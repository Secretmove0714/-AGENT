"""仓库级授权：服务端统一判定请求涉及的仓库集合。"""
from __future__ import annotations

from collections.abc import Iterable

from .models import Intent
from .store import WAREHOUSES


def normalize_scope(
    warehouses: Iterable[str] | None,
) -> tuple[str, ...] | None:
    """None 表示未启用仓库范围的演示兼容模式；空元组表示无仓库权限。"""
    if warehouses is None:
        return None
    selected = {str(item).strip().upper() for item in warehouses}
    return tuple(
        warehouse for warehouse in WAREHOUSES if warehouse in selected
    )


def warehouse_allowed(
    scope: tuple[str, ...] | None,
    warehouse: str | None,
) -> bool:
    if warehouse is None or scope is None:
        return True
    return warehouse in scope


def required_warehouses(
    intent: Intent | str,
    slots: dict,
) -> tuple[str, ...]:
    intent_value = intent.value if isinstance(intent, Intent) else str(intent)
    candidates: list[str] = []
    if intent_value == Intent.TRANSFER.value:
        candidates.extend([slots.get("from_wh"), slots.get("to_wh")])
    elif intent_value in {
        Intent.OUTBOUND.value,
        Intent.INBOUND.value,
        Intent.STOCKTAKE.value,
        Intent.QUERY_STOCK.value,
    }:
        wh = slots.get("warehouse")
        if wh:
            candidates.append(wh)
    elif intent_value == Intent.ALERT.value and slots.get("warehouse"):
        candidates.append(slots.get("warehouse"))
    result: list[str] = []
    for warehouse in candidates:
        text = str(warehouse or "").strip().upper()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def unauthorized_warehouses(
    scope: tuple[str, ...] | None,
    intent: Intent | str,
    slots: dict,
) -> tuple[str, ...]:
    if scope is None:
        return ()
    return tuple(
        warehouse
        for warehouse in required_warehouses(intent, slots)
        if warehouse not in scope
    )


def scope_display(scope: tuple[str, ...] | None) -> str:
    if scope is None:
        return "全部仓库（演示兼容）"
    if not scope:
        return "未分配仓库"
    return "、".join(scope)
