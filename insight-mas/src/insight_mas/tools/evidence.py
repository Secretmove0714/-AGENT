from __future__ import annotations

import hashlib
import json
from typing import Any

from insight_mas.domain.models import AgentRole, Evidence, EvidenceKind


def build_evidence(
    evidence_id: str,
    kind: EvidenceKind,
    *,
    title: str,
    source: str,
    generated_by: AgentRole,
    sql: str | None = None,
    params: list[Any] | None = None,
    columns: list[str] | None = None,
    rows: list[list[Any]] | None = None,
    details: dict[str, Any] | None = None,
) -> Evidence:
    resolved_columns = columns or []
    resolved_rows = rows or []
    resolved_params = params or []
    payload = {
        "evidence_id": evidence_id,
        "kind": kind.value,
        "source": source,
        "sql": sql,
        "params": resolved_params,
        "columns": resolved_columns,
        "rows": resolved_rows,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return Evidence(
        evidence_id=evidence_id,
        kind=kind,
        title=title,
        source=source,
        generated_by=generated_by,
        sql=sql,
        params=resolved_params,
        columns=resolved_columns,
        rows=resolved_rows,
        row_count=len(resolved_rows),
        digest=digest,
        details=details or {},
    )

