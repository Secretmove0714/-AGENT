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
