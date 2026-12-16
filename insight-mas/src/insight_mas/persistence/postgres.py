from __future__ import annotations

import re
import threading
from typing import Any, Protocol

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert
from sqlalchemy.engine import Engine

from insight_mas.domain.models import TaskState


_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


class TaskStore(Protocol):
    def save_task(self, state: TaskState) -> None: ...

    def get_task(self, task_id: str) -> TaskState | None: ...

    def list_tasks(
        self, session_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]: ...

    def healthcheck(self) -> bool: ...

    def close(self) -> None: ...


class NoopTaskStore:
    def save_task(self, state: TaskState) -> None:
        return None

    def get_task(self, task_id: str) -> TaskState | None:
        return None

    def list_tasks(
        self, session_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        return []

    def healthcheck(self) -> bool:
        return True

    def close(self) -> None:
        return None


class InMemoryTaskStore:
    """Thread-safe task store used by tests and local dependency injection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskState] = {}

    def save_task(self, state: TaskState) -> None:
        with self._lock:
            self._tasks[state.task_id] = state.model_copy(deep=True)

    def get_task(self, task_id: str) -> TaskState | None:
        with self._lock:
            state = self._tasks.get(task_id)
            return state.model_copy(deep=True) if state else None

    def list_tasks(
        self, session_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        with self._lock:
            states = sorted(
                self._tasks.values(),
                key=lambda item: item.created_at,
                reverse=True,
            )
        if session_id is not None:
            states = [
                state for state in states if state.session_id == session_id
            ]
        return [
            {
                "task_id": state.task_id,
                "session_id": state.session_id,
                "question": state.question,
                "status": state.status.value,
                "created_at": state.created_at,
                "updated_at": state.updated_at,
            }
            for state in states[:limit]
        ]

    def healthcheck(self) -> bool:
        return True

    def close(self) -> None:
        return None


class PostgresTaskStore:
    """Stores full TaskState snapshots in PostgreSQL with SQLAlchemy."""

    def __init__(
        self,
        database_url: str,
        *,
        schema_name: str = "insight_app",
        engine: Engine | None = None,
    ) -> None:
        if not _IDENTIFIER.fullmatch(schema_name):
            raise ValueError("invalid persistence schema name")
        self.schema_name = schema_name
        self._engine = engine or create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            connect_args={"connect_timeout": 5},
        )
        metadata = MetaData()
        self._table = Table(
            "task_runs",
            metadata,
            Column("task_id", String(64), primary_key=True),
            Column("session_id", String(80), nullable=False, index=True),
            Column("user_id", String(128), nullable=False),
            Column("roles", JSONB, nullable=False),
            Column("question", Text, nullable=False),
            Column("status", String(32), nullable=False),
            Column("report_markdown", Text, nullable=True),
            Column("state", JSONB, nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False),
            Column("updated_at", DateTime(timezone=True), nullable=False),
            schema=schema_name,
        )
        self._metadata = metadata

    def ensure_schema(self) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(f'CREATE SCHEMA IF NOT EXISTS "{self.schema_name}"')
            )
        self._metadata.create_all(self._engine, checkfirst=True)

    def save_task(self, state: TaskState) -> None:
        payload = state.model_dump(mode="json")
        values = {
            "task_id": state.task_id,
            "session_id": state.session_id,
            "user_id": state.principal.user_id,
            "roles": list(state.principal.roles),
            "question": state.question,
            "status": state.status.value,
            "report_markdown": (
                state.report.markdown if state.report is not None else None
            ),
            "state": payload,
            "created_at": state.created_at,
            "updated_at": state.updated_at,
        }
        statement = pg_insert(self._table).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[self._table.c.task_id],
            set_={
                "status": statement.excluded.status,
                "report_markdown": statement.excluded.report_markdown,
                "state": statement.excluded.state,
                "updated_at": statement.excluded.updated_at,
            },
        )
        with self._engine.begin() as connection:
            connection.execute(statement)

    def get_task(self, task_id: str) -> TaskState | None:
        statement = select(self._table.c.state).where(
            self._table.c.task_id == task_id
        )
        with self._engine.connect() as connection:
            payload = connection.execute(statement).scalar_one_or_none()
        return TaskState.model_validate(payload) if payload else None

    def list_tasks(
        self, session_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        statement = select(
            self._table.c.task_id,
            self._table.c.session_id,
            self._table.c.question,
            self._table.c.status,
            self._table.c.created_at,
            self._table.c.updated_at,
        ).order_by(self._table.c.created_at.desc())
        if session_id is not None:
            statement = statement.where(
                self._table.c.session_id == session_id
            )
        statement = statement.limit(max(1, min(limit, 100)))
        with self._engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows]

    def healthcheck(self) -> bool:
        try:
            with self._engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def close(self) -> None:
        self._engine.dispose()

