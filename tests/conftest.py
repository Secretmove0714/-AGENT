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
atexit.register(shutil.rmtree, _test_runtime_dir, ignore_errors=True)
