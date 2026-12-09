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
