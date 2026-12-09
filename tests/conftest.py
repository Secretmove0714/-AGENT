"""测试环境认证配置。

这些是测试专用占位值，不是生产密码。应用本身没有弱默认密码。
"""
from __future__ import annotations

import os


os.environ.setdefault("EMPLOYEE_PASSWORD", "test-employee-password")
os.environ.setdefault("SUPERVISOR_PASSWORD", "test-supervisor-password")
os.environ.setdefault(
    "SESSION_SECRET",
    "test-session-secret-that-is-longer-than-32-characters",
)
