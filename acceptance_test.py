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
