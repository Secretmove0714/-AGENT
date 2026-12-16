from __future__ import annotations

import math
from decimal import Decimal
from typing import Any


class SafeAnalyticsTool:
    """Allow-listed arithmetic over bounded query results; never uses eval/exec."""

    @staticmethod
    def numeric(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(
            value, (int, float, Decimal)
        ):
            raise ValueError("expected a numeric value")
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("numeric value must be finite")
        return result

    @classmethod
    def compute_shares(
        cls, rows: list[list[Any]], column_index: int
    ) -> tuple[int | float, list[float]]:
        raw_values = [row[column_index] for row in rows]
        for value in raw_values:
            cls.numeric(value)
        if all(isinstance(value, int) and not isinstance(value, bool) for value in raw_values):
            total: int | float = sum(raw_values)
        else:
            total = sum(float(value) for value in raw_values)
        if math.isclose(total, 0.0, abs_tol=1e-12):
            raise ValueError("cannot calculate shares when the total is zero")
        return total, [float(value) / float(total) for value in raw_values]

