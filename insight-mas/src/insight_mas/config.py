from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


def discover_project_root() -> Path:
    cwd = Path.cwd().resolve()
    if (cwd / "config" / "catalog.json").exists():
        return cwd
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class RuntimeConfig:
    root_dir: Path
    catalog_path: Path
    demo_csv_path: Path
    query_database_url: str = field(repr=False)
    admin_database_url: str = field(repr=False)
    checkpoint_database_url: str = field(repr=False)
    checkpoint_backend: Literal["postgres", "memory", "none"] = "postgres"
    llm_model: str | None = None
    llm_api_key: str | None = field(default=None, repr=False)
    llm_base_url: str | None = None
    llm_timeout_s: float = 30.0
    max_rows: int = 100
    query_timeout_s: float = 2.0
    max_sql_length: int = 4000
    max_steps: int = 24
    max_repairs: int = 1
    max_agent_attempts: int = 2

    @classmethod
    def for_project(cls, root_dir: Path | None = None) -> RuntimeConfig:
        root = (root_dir or discover_project_root()).resolve()
        default_admin = (
            "postgresql://insight_admin:insight_admin@127.0.0.1:5432/insight_mas"
        )
        default_reader = (
            "postgresql://insight_reader:insight_reader@127.0.0.1:5432/insight_mas"
        )
        admin_url = os.getenv("INSIGHT_ADMIN_DATABASE_URL", default_admin)
        query_url = os.getenv("INSIGHT_DATABASE_URL", default_reader)
        checkpoint_url = os.getenv(
            "INSIGHT_CHECKPOINT_DATABASE_URL", admin_url
        )
        checkpoint_backend = os.getenv(
            "INSIGHT_CHECKPOINT_BACKEND", "postgres"
        ).strip().lower()
        if checkpoint_backend not in {"postgres", "memory", "none"}:
            checkpoint_backend = "postgres"
        llm_api_key = os.getenv("INSIGHT_LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
        llm_model = os.getenv("INSIGHT_LLM_MODEL") or None
        if llm_api_key and not llm_model:
            llm_model = "gpt-4o-mini"
        return cls(
            root_dir=root,
            catalog_path=root / "config" / "catalog.json",
            demo_csv_path=root / "data" / "sample" / "sales.csv",
            query_database_url=query_url,
            admin_database_url=admin_url,
            checkpoint_database_url=checkpoint_url,
            checkpoint_backend=checkpoint_backend,  # type: ignore[arg-type]
            llm_model=llm_model,
            llm_api_key=llm_api_key,
            llm_base_url=os.getenv("INSIGHT_LLM_BASE_URL") or None,
            llm_timeout_s=float(os.getenv("INSIGHT_LLM_TIMEOUT_S", "30")),
        )
