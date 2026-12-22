"""仓库级授权：服务端统一判定请求涉及的仓库集合。"""
from __future__ import annotations

from collections.abc import Iterable

from .models import Intent
from .store import WAREHOUSES


class ApproverAssignmentError(ValueError):
    """指定审批人不满足工单仓库范围或上下文字段不完整。"""


def prepare_ticket_assignment(
    requested: dict | None,
    intent: Intent | str,
    slots: dict,
) -> dict:
    """生成写入工单的审批分配元数据。

    requested 只能由服务端根据 approver_id 查库构造，不能直接来自浏览器。
    """
    if not requested:
        return {
            "assignment_mode": "any",
            "assigned_approver_id": None,
            "assigned_approver_name": None,
            "assigned_at": None,
            "assigned_by_id": None,
        }
    approver_id = str(requested.get("user_id") or "").strip()
    approver_name = str(requested.get("nickname") or "").strip()
    if not approver_id or not approver_name:
        raise ApproverAssignmentError("指定审批人信息不完整")
    scope = requested.get("warehouses")
    required = required_warehouses(intent, slots)
    if scope is not None:
        allowed = {str(item) for item in scope}
        denied = tuple(item for item in required if item not in allowed)
        if denied:
            raise ApproverAssignmentError(
                "指定审批人无权审批仓库：" + "、".join(denied)
            )
    return {
        "assignment_mode": "designated",
        "assigned_approver_id": approver_id,
        "assigned_approver_name": approver_name,
        "assigned_at": None,
        "assigned_by_id": requested.get("assigned_by_id"),
    }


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
