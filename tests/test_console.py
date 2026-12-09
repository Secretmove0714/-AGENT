"""控制台编码回归测试。

背景：Windows 终端默认 GBK，源码字符串或模型输出里只要混进一个 GBK 编不出来的
字符（✓ ✗ ¥ emoji），print 就抛 UnicodeEncodeError 把整个进程打断。这组测试把
「源码保持 GBK 可编码」+「运行时兜底降级」两个约束钉死，防止以后再漏。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from cargo_agent_lc import harden_console

ROOT = Path(__file__).resolve().parents[1]
SOURCES = sorted(ROOT.joinpath("cargo_agent_lc").rglob("*.py")) + [ROOT / "main.py"]


def _gbk_safe(char: str) -> bool:
    try:
        char.encode("gbk")
    except UnicodeEncodeError:
        return False
    return True


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_source_files_are_gbk_encodable(path: Path) -> None:
    offenders = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        bad = sorted({"U+%04X" % ord(ch) for ch in line if not _gbk_safe(ch)})
        if bad:
            offenders.append(f"  {path.name}:{lineno} -> {', '.join(bad)}")
    assert not offenders, "这些行含 GBK 编不出来的字符（打印即崩）：\n" + "\n".join(offenders)


def test_harden_console_degrades_unencodable_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="gbk", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", stream)

    harden_console()
    print("检查 ✓ 金额 ￥100 🚚")  # ✓ 和 🚚 会被降级，"￥100" 应原样保留
    stream.flush()

    text = raw.getvalue().decode("gbk")
    assert "?" in text
    assert "￥100" in text


def test_harden_console_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="gbk", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", stream)

    harden_console()
    harden_console()
    print("√ 未发生二次扣减")
    stream.flush()

    assert "未发生二次扣减" in raw.getvalue().decode("gbk")
