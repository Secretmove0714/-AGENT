from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from insight_mas.bootstrap import build_runtime, seed_demo_database
from insight_mas.config import RuntimeConfig
from insight_mas.domain.models import Principal, TaskStatus


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="insight-mas",
        description="受控的多智能体数据分析助手（演示脚手架）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    ask = subparsers.add_parser("ask", help="提交一个自然语言分析问题")
    ask.add_argument("question", help="要分析的问题")
    ask.add_argument("--user", default="demo-analyst", help="用户标识")
    ask.add_argument(
        "--role",
        action="append",
        dest="roles",
        default=None,
        help="角色，可重复传入；默认 analyst",
    )
    ask.add_argument("--session-id", default=None, help="会话标识")
    ask.add_argument("--json", action="store_true", help="输出完整 TaskState JSON")
    ask.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="项目根目录；默认自动发现",
    )

    serve = subparsers.add_parser("serve", help="启动 FastAPI Web 工作台")
    serve.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    serve.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    serve.add_argument(
        "--reload",
        action="store_true",
        help="开发模式：源码变更后自动重载",
    )
    serve.add_argument(
        "--seed-demo",
        action="store_true",
        help="启动前将 data/sample/sales.csv 写入 PostgreSQL 演示表",
    )
    serve.add_argument(
        "--seed-reset",
        action="store_true",
        help="配合 --seed-demo：先清空演示表再导入",
    )
    serve.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="项目根目录；默认自动发现",
    )
    seed = subparsers.add_parser(
        "seed-db", help="创建 PostgreSQL 演示表并导入 sample CSV"
    )
    seed.add_argument(
        "--reset",
        action="store_true",
        help="清空演示表后重新导入",
    )
    seed.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="项目根目录；默认自动发现",
    )
    return parser


def _serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        sys.stderr.write("缺少 Uvicorn，请安装项目依赖。\n")
        return 2
    if args.project_root is not None:
        os.environ["INSIGHT_MAS_PROJECT_ROOT"] = str(args.project_root.resolve())
    if args.seed_demo:
        config = RuntimeConfig.for_project(args.project_root)
        try:
            count = seed_demo_database(config, reset=args.seed_reset)
        except Exception as exc:
            sys.stderr.write(
                f"无法初始化 PostgreSQL 演示数据：{type(exc).__name__}\n"
            )
            return 2
        sys.stdout.write(f"已向 PostgreSQL 导入 {count} 行演示数据。\n")
    sys.stdout.write(f"Insight MAS Web 工作台：http://{args.host}:{args.port}\n")
    uvicorn.run(
        "insight_mas.web.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    if args.command == "seed-db":
        config = RuntimeConfig.for_project(args.project_root)
        try:
            count = seed_demo_database(config, reset=args.reset)
        except Exception as exc:
            sys.stderr.write(
                f"无法初始化 PostgreSQL 演示数据：{type(exc).__name__}\n"
            )
            return 2
        sys.stdout.write(f"已向 PostgreSQL 导入 {count} 行演示数据。\n")
        return 0
    if args.command != "ask":  # pragma: no cover - argparse enforces this
        parser.error("unsupported command")
    if not args.question.strip():
        parser.error("question must not be blank")

    config = RuntimeConfig.for_project(args.project_root)
    try:
        runtime = build_runtime(config)
    except Exception as exc:
        sys.stderr.write(
            "无法初始化 PostgreSQL / LangGraph 运行时，"
            f"请检查数据库配置与演示数据：{type(exc).__name__}\n"
        )
        return 2
    principal = Principal(
        user_id=args.user,
        roles=args.roles or ["analyst"],
    )
    try:
        state = runtime.orchestrator.run(
            args.question,
            principal,
            session_id=args.session_id,
        )
    finally:
        runtime.close()

    if args.json:
        sys.stdout.write(state.model_dump_json(indent=2) + "\n")
    elif state.status == TaskStatus.COMPLETED and state.report is not None:
        sys.stdout.write(state.report.markdown)
    elif state.status == TaskStatus.NEEDS_CLARIFICATION and state.clarification is not None:
        sys.stdout.write(f"需要补充信息：{state.clarification.question}\n")
    else:
        error = state.error
        code = error.code if error else "UNKNOWN_ERROR"
        message = error.message if error else "分析未能完成。"
        sys.stderr.write(f"分析未能完成（{code}）：{message}\n")

    return 0 if state.status in {TaskStatus.COMPLETED, TaskStatus.NEEDS_CLARIFICATION} else 1


if __name__ == "__main__":
    raise SystemExit(main())
