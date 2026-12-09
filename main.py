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
