from __future__ import annotations

from insight_mas.domain.models import IDENTIFIER_PATTERN


def quote_identifier(identifier: str) -> str:
    """Quote a validated SQL identifier for PostgreSQL."""
    if not IDENTIFIER_PATTERN.fullmatch(identifier):
        raise ValueError(f"unsafe SQL identifier: {identifier!r}")
    return f'"{identifier}"'

