"""控制台输出兜底。

Windows 终端默认用 GBK（cp936）编码 stdout/stderr，只要 print 到 GBK 编不出来的
字符（勾叉符号、货币符号、emoji、模型原文、用户输入原样回显），Python 会直接抛
UnicodeEncodeError 把整个进程打断——表现就是演示跑到一半突然崩掉，或者 uvicorn
日志里冒出 `'gbk' codec can't encode character`。

`harden_console()` 把编不出来的字符降级成 `?`，让输出永远不致命；在 UTF-8 终端上
它是无操作。入口脚本（main.py / run_server.py / app.py）启动时调用一次即可。
"""
from __future__ import annotations

import sys


def harden_console() -> None:
    """把 stdout/stderr 的错误处理策略改成 replace（幂等，可重复调用）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            # 一些被 IDE / 测试框架重定向过的流没有 reconfigure，或已关闭，忽略即可
            pass
