"""直接运行单个模块（在 IDE 里 Run 这个 .py）的回归测试。

背景：包内模块靠相对导入（`from . import config`）互相引用。一旦被当成脚本执行
（`python cargo_agent_lc/agent.py`），`__package__` 是空串，第一行相对导入立刻抛
`ImportError: attempted relative import with no known parent package`。
各模块顶部的 `if __package__ in (None, ""):` 引导块就是为这个场景补包上下文的，
这里用子进程把每个模块真跑一遍，防止有人加新模块时忘了加。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "cargo_agent_lc"
MODULES = ["__init__.py", "agent.py", "app.py", "audit.py", "config.py", "console.py",
           "auth.py", "knowledge.py", "llm_factory.py", "memory.py", "models.py",
           "multi_agent.py", "nlu.py",
           "pg_store.py", "risk.py", "store.py", "tools.py", "user_store.py"]


def _run(module: str, cwd: Path, *, encoding: str | None = None) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    return subprocess.run(
        [sys.executable, str(PACKAGE / module)],
        cwd=str(cwd), capture_output=True, timeout=180, env=env,
    )


@pytest.mark.parametrize("module", MODULES)
def test_module_runs_as_script_from_project_root(module: str) -> None:
    proc = _run(module, ROOT)
    stderr = proc.stderr.decode("utf-8", "replace")
    assert "attempted relative import" not in stderr
    assert proc.returncode == 0, stderr[-2000:]


@pytest.mark.parametrize("module", ["agent.py", "tools.py"])
def test_module_runs_as_script_from_package_dir(module: str) -> None:
    # IDE 有时把工作目录设成脚本所在目录，这条路径也要走得通
    proc = _run(module, PACKAGE)
    stderr = proc.stderr.decode("utf-8", "replace")
    assert "attempted relative import" not in stderr
    assert proc.returncode == 0, stderr[-2000:]


def test_agent_module_runs_selfcheck() -> None:
    proc = _run("agent.py", ROOT, encoding="utf-8")
    out = proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
    assert proc.returncode == 0, out[-2000:]
    assert "规则快路径自检" in out
    assert "完整 6 场景演示" in out
