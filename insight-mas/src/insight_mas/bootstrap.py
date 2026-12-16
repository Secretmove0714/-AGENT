from __future__ import annotations

import csv
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from insight_mas.agents.analytics import AnalyticsAgent
from insight_mas.agents.base import BaseAgent
from insight_mas.agents.llm_planner import (
    LangChainPlannerAgent,
    build_chat_model,
)
from insight_mas.agents.query import QueryAgent
from insight_mas.agents.reporter import ReporterAgent
from insight_mas.agents.reviewer import ReviewerAgent
from insight_mas.agents.steward import DataStewardAgent
from insight_mas.agents.visualization import VisualizationAgent
from insight_mas.config import RuntimeConfig
from insight_mas.orchestration.orchestrator import (
    Orchestrator,
    OrchestratorLimits,
)
from insight_mas.persistence.postgres import (
    NoopTaskStore,
    PostgresTaskStore,
    TaskStore,
)
from insight_mas.tools.analytics import SafeAnalyticsTool
from insight_mas.tools.catalog import CatalogTool
from insight_mas.tools.postgres import ReadOnlyPostgresTool
from insight_mas.tools.sql_compiler import SqlCompiler
from insight_mas.tools.sql_guard import SqlGuard


_UNSET = object()


@dataclass
class ApplicationRuntime:
    config: RuntimeConfig
    catalog: CatalogTool
    orchestrator: Orchestrator
    dataset_rows: int
    health_probe: Callable[[], bool]

    @property
    def checkpoint_backend(self) -> str:
        return self.config.checkpoint_backend

    def healthcheck(self) -> bool:
        try:
            return bool(self.health_probe())
        except Exception:
            return False

    def close(self) -> None:
        self.orchestrator.close()


def _read_sample_rows(csv_path: Path | str) -> list[tuple[object, ...]]:
    source = Path(csv_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"sample CSV not found: {source}")
    rows: list[tuple[object, ...]] = []
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                (
                    int(row["order_id"]),
                    row["order_date"],
                    row["region"],
                    row["category"],
                    row["channel"],
                    float(row["revenue"]),
                    int(row["quantity"]),
                    float(row["cost"]),
                )
            )
    return rows


def seed_demo_database(config: RuntimeConfig, *, reset: bool = False) -> int:
    """Create the sample table in PostgreSQL and upsert the sample CSV rows."""
    catalog = CatalogTool(config.catalog_path, config.root_dir)
    dataset = catalog.spec.datasets[0]
    schema_name = dataset.schema_name
    table_name = dataset.tables[0].name
    rows = _read_sample_rows(config.demo_csv_path)
    qualified = f'"{schema_name}"."{table_name}"'

    create_table_sql = f"""
    CREATE TABLE IF NOT EXISTS {qualified} (
        order_id BIGINT PRIMARY KEY,
        order_date DATE NOT NULL,
        region TEXT NOT NULL,
        category TEXT NOT NULL,
        channel TEXT NOT NULL,
        revenue NUMERIC(14, 2) NOT NULL,
        quantity INTEGER NOT NULL,
        cost NUMERIC(14, 2) NOT NULL
    )
    """
    upsert_sql = f"""
    INSERT INTO {qualified} (
        order_id, order_date, region, category, channel,
        revenue, quantity, cost
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (order_id) DO UPDATE SET
        order_date = EXCLUDED.order_date,
        region = EXCLUDED.region,
        category = EXCLUDED.category,
        channel = EXCLUDED.channel,
        revenue = EXCLUDED.revenue,
        quantity = EXCLUDED.quantity,
        cost = EXCLUDED.cost
    """
    with psycopg.connect(config.admin_database_url, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
            cursor.execute(create_table_sql)
            if reset:
                cursor.execute(f"TRUNCATE TABLE {qualified}")
            cursor.executemany(upsert_sql, rows)
        connection.commit()
    return len(rows)


def check_postgres_connection(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=3) as connection:
            connection.read_only = True
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = 2000")
                cursor.execute("SELECT 1")
                cursor.fetchone()
            connection.rollback()
        return True
    except Exception:
        return False


def _count_dataset_rows(
    config: RuntimeConfig, catalog: CatalogTool
) -> int:
    dataset = catalog.spec.datasets[0]
    table = dataset.tables[0].name
    qualified = f'"{dataset.schema_name}"."{table}"'
    with psycopg.connect(config.query_database_url, connect_timeout=5) as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = 3000")
            cursor.execute(f"SELECT COUNT(*) FROM {qualified}")
            row = cursor.fetchone()
        connection.rollback()
    return int(row[0]) if row else 0


def _build_default_checkpointer(
    config: RuntimeConfig,
) -> tuple[Any | None, list[Callable[[], None]]]:
    backend = config.checkpoint_backend
    if backend == "none":
        return None, []
    if backend == "memory":
        return MemorySaver(), []
    connection = psycopg.Connection.connect(
        config.checkpoint_database_url,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
    )
    saver = PostgresSaver(connection)
    saver.setup()
    return saver, [connection.close]


def build_runtime(
    config: RuntimeConfig,
    *,
    executor: Any | None = None,
    task_store: TaskStore | None = None,
    checkpointer: Any = _UNSET,
    resource_closers: Iterable[Callable[[], None]] = (),
    planner: BaseAgent | None = None,
    dataset_rows: int | None = None,
    health_probe: Callable[[], bool] | None = None,
) -> ApplicationRuntime:
    """Compose the LangGraph + PostgreSQL application runtime."""
    catalog = CatalogTool(config.catalog_path, config.root_dir)
    closers = list(resource_closers)
    runtime_task_store: TaskStore
    if task_store is not None:
        runtime_task_store = task_store
    elif executor is None:
        runtime_task_store = PostgresTaskStore(config.admin_database_url)
        runtime_task_store.ensure_schema()
        closers.append(runtime_task_store.close)
    else:
        runtime_task_store = NoopTaskStore()

    runtime_executor = executor or ReadOnlyPostgresTool(
        config.query_database_url,
        SqlGuard(config.max_sql_length),
        timeout_s=config.query_timeout_s,
        max_rows=config.max_rows,
    )
    runtime_planner = planner or LangChainPlannerAgent(
        catalog,
        model=build_chat_model(config),
    )
    runtime_checkpointer = checkpointer
    if runtime_checkpointer is _UNSET:
        runtime_checkpointer, checkpoint_closers = _build_default_checkpointer(
            config
        )
        closers.extend(checkpoint_closers)

    analytics_tool = SafeAnalyticsTool()
    orchestrator = Orchestrator(
        planner=runtime_planner,
        steward=DataStewardAgent(catalog),
        query=QueryAgent(
            catalog,
            runtime_executor,
            SqlCompiler(),
            max_rows=config.max_rows,
        ),
        analytics=AnalyticsAgent(analytics_tool),
        visualization=VisualizationAgent(analytics_tool),
        reviewer=ReviewerAgent(),
        reporter=ReporterAgent(),
        limits=OrchestratorLimits(
            max_steps=config.max_steps,
            max_repairs=config.max_repairs,
            max_agent_attempts=config.max_agent_attempts,
        ),
        task_store=runtime_task_store,
        checkpointer=runtime_checkpointer,
        resource_closers=closers,
    )
    rows = (
        dataset_rows
        if dataset_rows is not None
        else _count_dataset_rows(config, catalog)
    )
    probe = health_probe or (
        lambda: check_postgres_connection(config.query_database_url)
        and runtime_task_store.healthcheck()
    )
    return ApplicationRuntime(
        config=config,
        catalog=catalog,
        orchestrator=orchestrator,
        dataset_rows=rows,
        health_probe=probe,
    )


def build_demo_orchestrator(config: RuntimeConfig) -> Orchestrator:
    return build_runtime(config).orchestrator

