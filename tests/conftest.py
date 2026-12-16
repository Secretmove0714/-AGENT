"""测试环境认证配置。

这些是测试专用占位值，不是生产密码。应用本身没有弱默认密码。
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path


os.environ.setdefault("EMPLOYEE_PASSWORD", "test-employee-password")
os.environ.setdefault("SUPERVISOR_PASSWORD", "test-supervisor-password")
os.environ.setdefault(
    "APPROVER_REGISTRATION_CODE",
    "test-approver-registration-code",
)
os.environ.setdefault(
    "SESSION_SECRET",
    "test-session-secret-that-is-longer-than-32-characters",
)

_test_runtime_dir = Path(tempfile.mkdtemp(prefix="cargo-agent-tests-"))
os.environ["USER_DB_PATH"] = str(_test_runtime_dir / "users.sqlite3")
os.environ["AVATAR_DIR"] = str(_test_runtime_dir / "avatars")
os.environ.setdefault("AUDIT_PATH", "")
# 生产/CI 的 DB_URL 交给专门的 PostgreSQL 集成测试；常规 HTTP 测试使用隔离的
# 内存台账与临时 SQLite，避免持久库状态污染跨用例断言。
_pg_test_dsn = os.environ.pop("DB_URL", "").strip()
if _pg_test_dsn:
    os.environ["PG_TEST_DSN"] = _pg_test_dsn
atexit.register(shutil.rmtree, _test_runtime_dir, ignore_errors=True)
