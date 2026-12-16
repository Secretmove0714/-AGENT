"""HTTP 层共享异常。"""
from __future__ import annotations


class AuthenticationRequired(Exception):
    pass


class PermissionDenied(Exception):
    def __init__(self, reply: str = "无审批权限"):
        super().__init__(reply)
        self.reply = reply


class OriginRejected(Exception):
    pass


class LoginRateLimited(Exception):
    pass


class QuotaExceeded(Exception):
    def __init__(self, retry_after: int = 60):
        super().__init__("访问配额已用完")
        self.retry_after = max(1, int(retry_after))
