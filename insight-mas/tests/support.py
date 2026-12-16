from __future__ import annotations

import csv
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable

from langgraph.checkpoint.memory import MemorySaver

from insight_mas.bootstrap import ApplicationRuntime, build_runtime
from insight_mas.config import RuntimeConfig
from insight_mas.domain.models import QueryResult
from insight_mas.orchestration.orchestrator import Orchestrator
from insight_mas.persistence.postgres import InMemoryTaskStore
from insight_mas.tools.postgres import PostgresSqlPolicy
from insight_mas.tools.sql_guard import SqlGuard


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PostgresTestDouble:
    """Test-only executor using SQLite as a relational double for PostgreSQL.

    Production code never imports SQLite. This double still runs the real
    PostgreSQL SQL guard, AST table/column policy and compiled SQL semantics.
    """

    backend = "postgres"

    def __init__(self, csv_path: Path | str) -> None:
        self.csv_path = Path(csv_path).resolve()
        self._guard = SqlGuard()
        self._policy = PostgresSqlPolicy()
        self._connection = sqlite3.connect(":memory:", check_same_thread=False)
        self._connection.execute("ATTACH DATABASE ':memory:' AS public")
        self._connection.create_function("to_char", 2, self._to_char)
        self._connection.execute(
            """
            CREATE TABLE public.sales (
                order_id INTEGER PRIMARY KEY,
                order_date TEXT NOT NULL,
                region TEXT NOT NULL,
                category TEXT NOT NULL,
                channel TEXT NOT NULL,
                revenue REAL NOT NULL,
                quantity INTEGER NOT NULL,
                cost REAL NOT NULL
            )
            """
        )
        rows: list[tuple[Any, ...]] = []
        with self.csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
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
        self._connection.executemany(
            "INSERT INTO public.sales VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        self._connection.commit()
        self.row_count = len(rows)

    @staticmethod
    def _to_char(value: Any, pattern: str) -> str | None:
        if value is None:
            return None
        text = str(value)
        if pattern == "YYYY-MM":
            return text[:7]
        return text

    def execute(
        self,
        sql: str,
        params: Iterable[Any] = (),
        *,
        allowed_tables: dict[str, set[str]],
        max_rows: int | None = None,
        timeout_s: float | None = None,
    ) -> QueryResult:
        del timeout_s
        statement = self._guard.validate(sql)
        self._policy.validate(statement, allowed_tables)
        effective_max_rows = max_rows or 100
        sqlite_sql = statement.replace("%s", "?")
        started = time.perf_counter()
        cursor = self._connection.execute(sqlite_sql, tuple(params))
        columns = [item[0] for item in (cursor.description or [])]
        raw_rows = (
            cursor.fetchmany(effective_max_rows + 1) if cursor.description else []
        )
        truncated = len(raw_rows) > effective_max_rows
        rows = [list(row) for row in raw_rows[:effective_max_rows]]
        return QueryResult(
            sql=statement,
            params=list(params),
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )

    def close(self) -> None:
        self._connection.close()


def clone_demo_project(root: Path) -> RuntimeConfig:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "data" / "sample").mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        PROJECT_ROOT / "config" / "catalog.json",
        root / "config" / "catalog.json",
    )
    shutil.copy2(
        PROJECT_ROOT / "data" / "sample" / "sales.csv",
        root / "data" / "sample" / "sales.csv",
    )
    return RuntimeConfig.for_project(root)


def build_test_runtime(
    config: RuntimeConfig | None = None,
) -> tuple[ApplicationRuntime, PostgresTestDouble]:
    runtime_config = config or RuntimeConfig.for_project(PROJECT_ROOT)
    executor = PostgresTestDouble(runtime_config.demo_csv_path)
    runtime = build_runtime(
        runtime_config,
        executor=executor,
        task_store=InMemoryTaskStore(),
        checkpointer=MemorySaver(),
        resource_closers=[executor.close],
        dataset_rows=executor.row_count,
        health_probe=lambda: True,
    )
    return runtime, executor


def build_test_orchestrator(config: RuntimeConfig) -> Orchestrator:
    runtime, _executor = build_test_runtime(config)
    return runtime.orchestrator


class DemoProjectMixin:
    temp_dir: tempfile.TemporaryDirectory[str]
    config: RuntimeConfig
    runtime: ApplicationRuntime
    executor: PostgresTestDouble
    orchestrator: Orchestrator

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="insight-mas-test-")
        root = Path(cls.temp_dir.name) / "workspace"
        cls.config = clone_demo_project(root)
        cls.runtime, cls.executor = build_test_runtime(cls.config)
        cls.orchestrator = cls.runtime.orchestrator

    @classmethod
    def tearDownClass(cls) -> None:
        cls.runtime.close()
        cls.temp_dir.cleanup()

