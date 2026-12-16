from __future__ import annotations

import os
import unittest

from insight_mas.config import RuntimeConfig
from insight_mas.domain.errors import (
    AccessDeniedError,
    QueryPolicyError,
    QueryTimeoutError,
)
from insight_mas.domain.models import Principal
from insight_mas.tools.catalog import CatalogTool
from insight_mas.tools.postgres import (
    PostgresSqlPolicy,
    ReadOnlyPostgresTool,
)
from insight_mas.tools.sql_guard import SqlGuard
from tests.support import PROJECT_ROOT


class _NoopGuard:
    def validate(self, sql: str) -> str:
        return sql.strip()


class _NoopPolicy:
    def validate(self, sql: str, allowed_tables: dict[str, set[str]]) -> None:
        return None


class PostgresSqlPolicyTests(unittest.TestCase):
    allowed = {
        "public.sales": {
            "order_id",
            "order_date",
            "region",
            "category",
            "channel",
            "revenue",
            "quantity",
        }
    }

    def test_guard_accepts_postgresql_select_and_cte(self) -> None:
        guard = SqlGuard()
        self.assertIn(
            "SELECT",
            guard.validate('SELECT "region" FROM "public"."sales"'),
        )
        cte = (
            'WITH totals AS (SELECT "region", SUM("revenue") AS v '
            'FROM "public"."sales" GROUP BY "region") '
            "SELECT region, v FROM totals"
        )
        self.assertTrue(guard.validate(cte).startswith("WITH"))

    def test_guard_rejects_write_metadata_comments_and_batches(self) -> None:
        guard = SqlGuard()
        rejected = [
            'DELETE FROM "public"."sales"',
            'UPDATE "public"."sales" SET "revenue" = 0',
            'SELECT 1; DROP TABLE "public"."sales"',
            'SELECT "region" FROM "public"."sales" -- ignore',
            'SELECT "region" FROM "public"."sales" /* comment */',
            'SET statement_timeout = 0',
            'COPY "public"."sales" TO PROGRAM \'cmd\'',
            'SELECT * FROM "pg_catalog"."pg_user"',
            'VACUUM "public"."sales"',
        ]
        for sql in rejected:
            with self.subTest(sql=sql), self.assertRaises(QueryPolicyError):
                guard.validate(sql)

    def test_policy_accepts_parameterized_compiled_query(self) -> None:
        policy = PostgresSqlPolicy()
        sql = (
            'SELECT to_char("order_date", \'YYYY-MM\') AS "month", '
            'SUM("revenue") AS "sales_amount" '
            'FROM "public"."sales" '
            'WHERE "order_date" BETWEEN %s AND %s '
            'GROUP BY to_char("order_date", \'YYYY-MM\') '
            'ORDER BY "month" ASC'
        )
        policy.validate(sql, self.allowed)

    def test_policy_rejects_dml_inside_cte(self) -> None:
        sql = (
            'WITH x AS (DELETE FROM "public"."sales" RETURNING *) '
            'SELECT "region" FROM x'
        )
        with self.assertRaises(QueryPolicyError):
            PostgresSqlPolicy().validate(sql, self.allowed)

    def test_policy_enforces_schema_table_and_column_allowlists(self) -> None:
        policy = PostgresSqlPolicy()
        rejected = [
            'SELECT "region" FROM "other"."sales"',
            'SELECT "region" FROM "public"."secrets"',
            'SELECT "cost" AS "cost" FROM "public"."sales"',
            'SELECT * FROM "public"."sales"',
            'SELECT "region" FROM "public"."sales", "pg_catalog"."pg_user"',
        ]
        for sql in rejected:
            with self.subTest(sql=sql), self.assertRaises(QueryPolicyError):
                policy.validate(sql, self.allowed)

    def test_policy_blocks_unknown_or_dangerous_functions(self) -> None:
        policy = PostgresSqlPolicy()
        rejected = [
            "SELECT pg_sleep(5)",
            "SELECT pg_read_file('/etc/passwd')",
            "SELECT dblink('host=evil', 'select 1')",
            "SELECT current_setting('server_version')",
        ]
        for sql in rejected:
            with self.subTest(sql=sql), self.assertRaises(QueryPolicyError):
                policy.validate(sql, self.allowed)

    def test_role_visible_tables_never_include_cost(self) -> None:
        config = RuntimeConfig.for_project(PROJECT_ROOT)
        catalog = CatalogTool(config.catalog_path, config.root_dir)
        dataset = catalog.get_dataset("sales_demo")
        analyst = catalog.allowed_tables(
            dataset, Principal(user_id="a", roles=["analyst"])
        )
        finance = catalog.allowed_tables(
            dataset, Principal(user_id="f", roles=["finance"])
        )
        self.assertNotIn("cost", analyst["public.sales"])
        self.assertIn("revenue", analyst["public.sales"])
        self.assertIn("cost", finance["public.sales"])


class PostgresIntegrationTests(unittest.TestCase):
    """Runs only when a real PostgreSQL test database is configured."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.dsn = os.getenv("INSIGHT_TEST_DATABASE_URL")
        if not cls.dsn:
            raise unittest.SkipTest(
                "INSIGHT_TEST_DATABASE_URL is not configured"
            )
        cls.allowed = PostgresSqlPolicyTests.allowed

    def test_readonly_executor_returns_aggregates_and_truncates(self) -> None:
        tool = ReadOnlyPostgresTool(self.dsn, SqlGuard())
        sql = (
            'SELECT "region" AS "region", SUM("revenue") AS "sales_amount" '
            'FROM "public"."sales" GROUP BY "region" '
            'ORDER BY "sales_amount" DESC'
        )
        result = tool.execute(sql, allowed_tables=self.allowed)
        self.assertEqual(result.columns, ["region", "sales_amount"])
        self.assertEqual(result.row_count, 4)
        self.assertFalse(result.truncated)
        self.assertEqual(str(result.rows[0][0]), "华东")

        limited = tool.execute(
            sql, allowed_tables=self.allowed, max_rows=2
        )
        self.assertEqual(limited.row_count, 2)
        self.assertTrue(limited.truncated)

    def test_database_transaction_blocks_writes_even_without_policy(self) -> None:
        tool = ReadOnlyPostgresTool(
            self.dsn,
            _NoopGuard(),  # type: ignore[arg-type]
            _NoopPolicy(),  # type: ignore[arg-type]
        )
        with self.assertRaises(AccessDeniedError):
            tool.execute(
                'DELETE FROM "public"."sales"',
                allowed_tables=self.allowed,
            )

    def test_statement_timeout_is_enforced(self) -> None:
        tool = ReadOnlyPostgresTool(
            self.dsn,
            _NoopGuard(),  # type: ignore[arg-type]
            _NoopPolicy(),  # type: ignore[arg-type]
        )
        with self.assertRaises(QueryTimeoutError):
            tool.execute(
                "SELECT pg_sleep(1)",
                allowed_tables=self.allowed,
                timeout_s=0.05,
            )


if __name__ == "__main__":
    unittest.main()

