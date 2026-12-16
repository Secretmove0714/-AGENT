from __future__ import annotations

import os
import unittest
from dataclasses import replace
from uuid import uuid4

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver

from insight_mas.bootstrap import build_runtime, seed_demo_database
from insight_mas.config import RuntimeConfig
from insight_mas.domain.models import (
    EvidenceKind,
    Principal,
    TaskState,
    TaskStatus,
)
from insight_mas.persistence.postgres import PostgresTaskStore
from tests.support import PROJECT_ROOT


_ADMIN_DSN = os.getenv("INSIGHT_TEST_ADMIN_DATABASE_URL")
_READER_DSN = os.getenv("INSIGHT_TEST_DATABASE_URL")


@unittest.skipUnless(
    _ADMIN_DSN and _READER_DSN,
    "PostgreSQL integration URLs are not configured",
)
class PostgresPersistenceIntegrationTests(unittest.TestCase):
    admin_dsn = _ADMIN_DSN or ""
    reader_dsn = _READER_DSN or ""

    def test_task_store_roundtrip(self) -> None:
        store = PostgresTaskStore(self.admin_dsn)
        store.ensure_schema()
        task_id = f"task-it-{uuid4().hex[:10]}"
        state = TaskState(
            task_id=task_id,
            session_id="session-it",
            question="集成测试问题",
            principal=Principal(user_id="it-user", roles=["analyst"]),
            status=TaskStatus.COMPLETED,
        )
        try:
            store.save_task(state)
            loaded = store.get_task(task_id)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.question, state.question)
            self.assertEqual(loaded.status, TaskStatus.COMPLETED)
            listed = store.list_tasks("session-it", limit=10)
            self.assertTrue(any(item["task_id"] == task_id for item in listed))
            self.assertTrue(store.healthcheck())
        finally:
            with psycopg.connect(self.admin_dsn, autocommit=True) as connection:
                connection.execute(
                    "DELETE FROM insight_app.task_runs WHERE task_id = %s",
                    (task_id,),
                )
            store.close()

    def test_langgraph_runtime_with_real_postgres_and_checkpointer(self) -> None:
        config = replace(
            RuntimeConfig.for_project(PROJECT_ROOT),
            query_database_url=self.reader_dsn,
            admin_database_url=self.admin_dsn,
            checkpoint_database_url=self.admin_dsn,
            checkpoint_backend="postgres",
            llm_api_key=None,
            llm_model=None,
            llm_base_url=None,
        )
        seeded = seed_demo_database(config, reset=True)
        self.assertEqual(seeded, 36)
        runtime = build_runtime(config)
        try:
            self.assertIsInstance(
                runtime.orchestrator.checkpointer, PostgresSaver
            )
            state = runtime.orchestrator.run(
                "2025 年各月销售额趋势",
                Principal(user_id="it-user", roles=["analyst"]),
            )
            self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
            query_evidence = next(
                item
                for item in state.evidence
                if item.kind == EvidenceKind.QUERY_RESULT
            )
            self.assertEqual(query_evidence.row_count, 12)
            self.assertTrue(
                query_evidence.source.startswith("postgresql:")
            )
            stored = runtime.orchestrator.task_store.get_task(state.task_id)
            self.assertIsNotNone(stored)
            self.assertEqual(stored.status, TaskStatus.COMPLETED)
        finally:
            runtime.close()


if __name__ == "__main__":
    unittest.main()

