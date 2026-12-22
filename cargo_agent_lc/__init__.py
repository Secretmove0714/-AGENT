"""货物管理 Agent（LangChain 版）——领域层复用，Agent 层基于 LangChain 1.x。"""
# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .agent import CargoAgentLC
from .console import harden_console
from .llm_factory import build_chat_model
from .models import Intent
from .multi_agent import MultiAgentOrchestrator
from .store import Store, WAREHOUSES

__all__ = [
    "CargoAgentLC",
    "Store",
    "WAREHOUSES",
    "Intent",
    "MultiAgentOrchestrator",
    "build_chat_model",
    "harden_console",
]
__version__ = "0.11.0"
