from __future__ import annotations

import math
from typing import Any


def format_number(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        return f"{value:,.2f}"
    return str(value)


def format_percent(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    return f"{float(value) * 100:.2f}%"


def escape_markdown_cell(value: Any) -> str:
    text = format_number(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
