"""生成全量源码合集：把项目所有代码汇总到一个 Markdown 文档里。

用法：
    python tools/build_source_bundle.py            # 输出到 FULL_SOURCE.md
    python tools/build_source_bundle.py --out X.md

设计说明：
- 文件清单显式声明（不靠遍历），保证收录顺序是「阅读顺序」而不是文件系统顺序。
- 统一用 4 个反引号做代码围栏：前端 JS 里有模板字符串，3 个反引号会被截断。
- 运行时产物（data/*.jsonl、snapshot.json、__pycache__）不收录，它们不是代码。
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (分组标题, 分组说明, [(相对路径, 一句话说明)])
SECTIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("入口层", "两个启动入口：命令行演示与 HTTP 服务", [
        ("main.py", "CLI 入口：6 个演示场景 + 交互对话"),
        ("run_server.py", "uvicorn 启动器，支持 --host / --port / --reload"),
    ]),
    ("配置与领域模型", "零依赖的词汇表与全部业务阈值", [
        ("cargo_agent_lc/config.py", "安全库存、角色配额、效期窗口、内存上限"),
        ("cargo_agent_lc/models.py", "Intent / StockLine / ParsedIntent / RiskDecision 等"),
        ("cargo_agent_lc/seed_data.py", "多品类演示商品与大规模库存种子"),
    ]),
    ("数据层", "库存台账的两个实现：内存版与 PostgreSQL 版，接口完全一致", [
        ("cargo_agent_lc/store.py", "内存台账 + JSON 快照，锁内完成校验与扣减"),
        ("cargo_agent_lc/pg_store.py", "PostgreSQL 台账，行锁事务 + 原子序列号"),
    ]),
    ("能力层", "6 个 LangChain 工具与唯一写入咽喉", [
        ("cargo_agent_lc/tools.py", "@tool 定义 + _guarded_write（幂等/闸门/回读）"),
    ]),
    ("编排层", "主管分派 → 业务提案 → 风控 → 执行 → 渲染", [
        ("cargo_agent_lc/risk.py", "三层前置闸门 + 执行后回读校验"),
        ("cargo_agent_lc/nlu.py", "规则意图分类与槽位抽取（不调模型）"),
        ("cargo_agent_lc/memory.py", "会话态、待补槽位、幂等指纹，LRU 淘汰"),
        ("cargo_agent_lc/knowledge.py", "本地 RAG 文档切分、BM25 检索和来源引用"),
        ("cargo_agent_lc/multi_agent.py", "多 Agent 注册、权限、提案、风控与 trace"),
        ("cargo_agent_lc/agent.py", "多 Agent 入口、结果渲染、审批续跑"),
    ]),
    ("接入层", "HTTP 协议转换与 Web 前端", [
        ("cargo_agent_lc/__init__.py", "包导出"),
        ("cargo_agent_lc/auth.py", "密码登录、签名 Session、角色和失败限流"),
        ("cargo_agent_lc/app.py", "FastAPI 认证路由、业务 API 和全局异常兜底"),
        ("static/index.html", "Web 聊天前端（单文件，零外部依赖）"),
        ("static/login.html", "密码登录页面（单文件，零外部依赖）"),
    ]),
    ("工程配置", "依赖、环境变量样例、忽略规则", [
        ("requirements.txt", "Python 依赖"),
        ("requirements-dev.txt", "测试依赖"),
        (".env.example", "环境变量样例（DB_URL / LLM_* / 审计与快照）"),
        (".gitignore", "忽略规则"),
    ]),
    ("测试", "领域、Agent 边界、持久化、并发、HTTP 与 PostgreSQL", [
        ("tests/test_auth.py", "密码登录、Session、角色权限、CSRF 和限流"),
        ("tests/test_knowledge.py", "RAG 检索、知识 Agent 路由和 HTTP 权限"),
        ("tests/test_lc_flow.py", "领域行为 + agent 图离线验证（假模型）"),
        ("tests/test_optimizations.py", "持久化、内存上限、并发安全、HTTP 层"),
        ("tests/test_direct_execution.py", "模块直接运行与编码兼容"),
        ("tests/test_pg_store.py", "PostgreSQL 数据层（库不可达时自动跳过）"),
    ]),
    ("验收程序", "独立运行的项目验收测试器", [
        ("acceptance_test.py", "业务、Agent 边界与在线服务验收"),
    ]),
    ("知识库", "本地 RAG 文档语料", [
        ("knowledge/仓储操作规范.md", "库存查询、入出调盘和 FEFO 规则"),
        ("knowledge/审批与安全规则.md", "角色、审批、幂等和安全边界"),
        ("knowledge/系统使用说明.md", "登录、业务操作和 trace 使用方式"),
        ("knowledge/常见问题.md", "常见异常与规则问答"),
    ]),
    ("附录：项目说明", "README 全文（安装、接口、上线 checklist）", [
        ("README.md", "项目说明与使用方式"),
        ("MULTI_AGENT_DESIGN.md", "多 Agent 需求、权限与验收标准"),
    ]),
]

LANG = {
    ".py": "python",
    ".html": "html",
    ".md": "markdown",
    ".txt": "text",
    ".example": "ini",
    ".gitignore": "text",
}


def lang_of(path: Path) -> str:
    if path.name in {".env.example", ".gitignore"}:
        return "ini" if path.name == ".env.example" else "text"
    return LANG.get(path.suffix, "text")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成全量源码合集")
    parser.add_argument("--out", default="FULL_SOURCE.md", help="输出文件名（相对项目根目录）")
    args = parser.parse_args()

    out_path = ROOT / args.out
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # 先把内容全部读进内存，才能算总行数、生成索引
    blocks: list[dict] = []
    total_lines = 0
    missing: list[str] = []
    for title, desc, files in SECTIONS:
        for rel, purpose in files:
            path = ROOT / rel
            if not path.exists():
                missing.append(rel)
                continue
            text = path.read_text(encoding="utf-8").rstrip("\n")
            lines = text.count("\n") + 1
            total_lines += lines
            blocks.append({"section": title, "section_desc": desc, "rel": rel,
                           "purpose": purpose, "text": text, "lines": lines,
                           "lang": lang_of(path)})
    if missing:
        raise SystemExit(f"以下文件不存在，请检查清单：{missing}")

    # 编号：分组用小标题，文件累计编号
    index = 0
    for b in blocks:
        index += 1
        b["no"] = index

    lines: list[str] = []
    lines.append("# 货物管理多 Agent · 全量源码合集")
    lines.append("")
    lines.append(f"> 生成时间：{now}　|　文件 {len(blocks)} 个　|　代码 {total_lines:,} 行")
    lines.append(">")
    lines.append("> 本文档按「阅读顺序」而非目录顺序编排：先看入口，再看配置与模型，")
    lines.append("> 然后数据层、能力层、编排层、接入层，最后是工程配置与测试。")
    lines.append(">")
    lines.append("> 不收录运行时产物（`data/audit.jsonl`、`data/snapshot.json`、`__pycache__`），")
    lines.append("> 它们不是代码。逐模块讲解见 `CODE_GUIDE.md`。")
    lines.append("")

    # 目录
    lines.append("## 目录")
    lines.append("")
    current = None
    for b in blocks:
        if b["section"] != current:
            current = b["section"]
            lines.append("")
            lines.append(f"**{current}** — {b['section_desc']}")
            lines.append("")
        lines.append(f"- `{b['no']:02d}` {b['rel']} — {b['purpose']}")
    lines.append("")

    # 文件索引表
    lines.append("## 文件索引")
    lines.append("")
    lines.append("| # | 文件 | 行数 | 说明 |")
    lines.append("|---|---|---|---|")
    for b in blocks:
        lines.append(f"| {b['no']:02d} | `{b['rel']}` | {b['lines']} | {b['purpose']} |")
    lines.append(f"| | **合计** | **{total_lines:,}** | {len(blocks)} 个文件 |")
    lines.append("")

    # 正文
    current = None
    for b in blocks:
        if b["section"] != current:
            current = b["section"]
            lines.append("")
            lines.append(f"## {current}")
            lines.append("")
            lines.append(f"_{b['section_desc']}_")
            lines.append("")
        lines.append(f"### {b['no']:02d}. `{b['rel']}`")
        lines.append("")
        lines.append(f"{b['purpose']}　（{b['lines']} 行）")
        lines.append("")
        lines.append(f"````{b['lang']}")
        lines.append(b["text"])
        lines.append("````")
        lines.append("")

    lines.append("---")
    lines.append("")
    doc_text = "\n".join(lines)
    doc_lines = doc_text.count("\n") + 1
    doc_text += (f"_文档正文 {doc_lines:,} 行，收录代码 {total_lines:,} 行，"
                 "由 `tools/build_source_bundle.py` 自动生成，请勿手工编辑。_\n")

    out_path.write_text(doc_text, encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024
    print(f"已生成：{out_path}")
    print(f"文件 {len(blocks)} 个，代码 {total_lines:,} 行，文档 {size_kb:.1f} KB")


if __name__ == "__main__":
    main()
