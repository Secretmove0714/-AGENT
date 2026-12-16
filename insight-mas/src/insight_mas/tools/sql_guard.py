from __future__ import annotations

import re

from insight_mas.domain.errors import QueryPolicyError


_LEADING_READ = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)
_FORBIDDEN_KEYWORDS = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|MERGE|TRUNCATE|"
    r"COPY|CALL|DO|SET|RESET|DISCARD|LISTEN|NOTIFY|UNLISTEN|LOCK|"
    r"VACUUM|ANALYZE|CLUSTER|REINDEX|REFRESH|CHECKPOINT|"
    r"TRIGGER|GRANT|REVOKE|COMMENT|SECURITY|IMPORT|REASSIGN|"
    r"PREPARE|EXECUTE|DEALLOCATE|LOAD|"
    r"LOAD_EXTENSION|WRITEFILE|READFILE|EDIT"
    r")\b",
    re.IGNORECASE,
)
_SYSTEM_OBJECTS = re.compile(
    r"\b(pg_catalog|information_schema|pg_toast|pg_temp|pg_[a-z_]+)\b",
    re.IGNORECASE,
)


class SqlGuard:
    """Rejects non-read and high-risk statements before PostgreSQL execution."""

    def __init__(self, max_sql_length: int = 4000) -> None:
        if max_sql_length < 64:
            raise ValueError("max_sql_length is too small")
        self.max_sql_length = max_sql_length

    def validate(self, sql: str) -> str:
        if not isinstance(sql, str):
            raise QueryPolicyError("只允许提交文本形式的只读查询。")
        statement = sql.strip()
        if not statement:
            raise QueryPolicyError("查询语句不能为空。")
        if len(statement) > self.max_sql_length:
            raise QueryPolicyError("查询语句长度超过限制。")
        if "\x00" in statement:
            raise QueryPolicyError("查询语句包含非法字符。")
        if any(marker in statement for marker in ("--", "/*", "*/", ";")):
            raise QueryPolicyError("查询语句不得包含注释或多条语句。")
        if not _LEADING_READ.match(statement):
            raise QueryPolicyError("仅允许单条 SELECT 或以 WITH 开头的只读查询。")
        forbidden = _FORBIDDEN_KEYWORDS.search(statement)
        if forbidden:
            raise QueryPolicyError("查询包含不允许的写操作或高风险管理指令。")
        if _SYSTEM_OBJECTS.search(statement):
            raise QueryPolicyError("查询不得访问数据库系统元数据。")
        return statement

