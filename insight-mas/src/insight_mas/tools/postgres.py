from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable

import psycopg
import sqlglot
from sqlglot import exp

from insight_mas.domain.errors import (
    AccessDeniedError,
    QueryExecutionError,
    QueryPolicyError,
    QueryTimeoutError,
)
from insight_mas.domain.models import QueryResult
from insight_mas.tools.sql_guard import SqlGuard


_ALLOWED_FUNCTIONS = frozenset(
    {
        "sum",
        "count",
        "avg",
        "min",
        "max",
        "to_char",
        "time_to_str",
        "coalesce",
        "round",
        "abs",
        "lower",
        "upper",
        "length",
        "substr",
        "substring",
        "date_trunc",
    }
)

_FORBIDDEN_NODE_NAMES = {
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "Command",
    "Transaction",
    "Commit",
    "Rollback",
    "Set",
    "Copy",
    "TruncateTable",
}
_FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in _FORBIDDEN_NODE_NAMES
    if hasattr(exp, name)
)


def _normalize_postgres_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


class PostgresSqlPolicy:
    """AST-level allowlist checks for tables, columns and functions."""

    @staticmethod
    def _function_name(node: exp.Func) -> str:
        if isinstance(node, exp.Anonymous):
            return (node.name or "").lower()
        try:
            return node.sql_name().lower()
        except Exception:
            return type(node).__name__.lower()

    def validate(self, sql: str, allowed_tables: dict[str, set[str]]) -> None:
        parse_sql = sql.replace("%s", "NULL")
        try:
            tree = sqlglot.parse_one(parse_sql, read="postgres")
        except Exception as exc:
            raise QueryPolicyError("查询语句无法通过 PostgreSQL 语法校验。") from exc
        if not isinstance(tree, (exp.Select, exp.Union)):
            raise QueryPolicyError("仅允许只读 SELECT 查询。")
        for node in tree.walk():
            if _FORBIDDEN_NODES and isinstance(node, _FORBIDDEN_NODES):
                raise QueryPolicyError("查询包含不允许的写操作或事务控制。")

        allowed_normalized = {
            table.lower(): {column.lower() for column in columns}
            for table, columns in allowed_tables.items()
        }
        cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
        for table in tree.find_all(exp.Table):
            table_name = (table.name or "").lower()
            schema_name = (table.db or "public").lower()
            if not table.db and table_name in cte_names:
                continue
            key = f"{schema_name}.{table_name}"
            if key not in allowed_normalized:
                raise QueryPolicyError("查询访问了未授权的数据表或系统对象。")

        allowed_columns: set[str] = set()
        for columns in allowed_normalized.values():
            allowed_columns.update(columns)
        aliases = {alias.alias.lower() for alias in tree.find_all(exp.Alias)}
        for column in tree.find_all(exp.Column):
            name = (column.name or "").lower()
            if name in allowed_columns:
                continue
            inside_select_alias = column.find_ancestor(exp.Alias) is not None
            if name in aliases and not inside_select_alias:
                continue
            else:
                raise QueryPolicyError("查询访问了未授权字段。")

        for star in tree.find_all(exp.Star):
            if not isinstance(star.parent, exp.Count):
                raise QueryPolicyError("不允许使用 SELECT *，请显式指定已授权字段。")

        for function in tree.find_all(exp.Func):
            function_name = self._function_name(function)
            if function_name not in _ALLOWED_FUNCTIONS:
                raise QueryPolicyError("查询使用了未授权的数据库函数。")


class ReadOnlyPostgresTool:
    """Executes parameterized read-only queries against PostgreSQL."""

    backend = "postgres"

    def __init__(
        self,
        dsn: str,
        guard: SqlGuard,
        policy: PostgresSqlPolicy | None = None,
        *,
        timeout_s: float = 2.0,
        max_rows: int = 100,
        connect_timeout_s: int = 3,
    ) -> None:
        self._dsn = dsn
        self.guard = guard
        self.policy = policy or PostgresSqlPolicy()
        self.timeout_s = timeout_s
        self.max_rows = max_rows
        self.connect_timeout_s = connect_timeout_s

    def execute(
        self,
        sql: str,
        params: Iterable[Any] = (),
        *,
        allowed_tables: dict[str, set[str]],
        max_rows: int | None = None,
        timeout_s: float | None = None,
    ) -> QueryResult:
        statement = self.guard.validate(sql)
        self.policy.validate(statement, allowed_tables)
        effective_max_rows = max_rows or self.max_rows
        effective_timeout = timeout_s if timeout_s is not None else self.timeout_s
        if effective_max_rows < 1 or effective_timeout <= 0:
            raise ValueError("row and time limits must be positive")
        timeout_ms = max(1, int(effective_timeout * 1000))

        started = time.perf_counter()
        connection: psycopg.Connection[Any] | None = None
        try:
            connection = psycopg.connect(
                self._dsn,
                connect_timeout=self.connect_timeout_s,
                autocommit=False,
            )
            connection.read_only = True
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (f"{timeout_ms}ms",),
                )
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true)",
                    (f"{min(timeout_ms, 1000)}ms",),
                )
                cursor.execute(statement, tuple(params))
                columns = [item.name for item in (cursor.description or [])]
                raw_rows = cursor.fetchmany(effective_max_rows + 1) if cursor.description else []
            connection.rollback()
            truncated = len(raw_rows) > effective_max_rows
            rows = [
                [_normalize_postgres_value(value) for value in row]
                for row in raw_rows[:effective_max_rows]
            ]
            duration_ms = (time.perf_counter() - started) * 1000.0
            return QueryResult(
                sql=statement,
                params=list(params),
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                duration_ms=round(duration_ms, 3),
            )
        except psycopg.errors.QueryCanceled as exc:
            raise QueryTimeoutError() from exc
        except (
            psycopg.errors.ReadOnlySqlTransaction,
            psycopg.errors.InsufficientPrivilege,
        ) as exc:
            raise AccessDeniedError(
                "当前只读账号无权访问所请求的数据表或字段。"
            ) from exc
        except psycopg.OperationalError as exc:
            raise QueryExecutionError(
                "PostgreSQL 暂时不可用，请稍后重试。",
                retryable=True,
            ) from exc
        except psycopg.ProgrammingError as exc:
            raise QueryExecutionError(
                "查询执行失败，请检查分析口径或联系管理员。"
            ) from exc
        except psycopg.Error as exc:
            raise QueryExecutionError(
                "查询执行失败，请检查分析口径或联系管理员。"
            ) from exc
        finally:
            if connection is not None:
                try:
                    connection.close()
                except psycopg.Error:
                    pass

