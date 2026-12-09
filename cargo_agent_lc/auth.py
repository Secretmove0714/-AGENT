"""密码认证、签名 Session 和登录失败限流。

密码只在环境变量中配置。Session Cookie 使用 HMAC 签名，载荷只包含角色、
创建时间和过期时间，不保存密码或用户输入。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass


SESSION_COOKIE = "cargo_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
LOGIN_WINDOW_SECONDS = 60
LOGIN_MAX_FAILURES = 5
VALID_ROLES = {"warehouse_keeper", "supervisor"}
ROLE_DISPLAY_NAMES = {
    "warehouse_keeper": "员工",
    "supervisor": "主管",
}


class AuthConfigurationError(RuntimeError):
    """认证环境变量缺失或不合法。"""


@dataclass(frozen=True)
class Identity:
    role: str
    created_at: int
    expires_at: int

    @property
    def display_name(self) -> str:
        return ROLE_DISPLAY_NAMES[self.role]

    @property
    def can_approve(self) -> bool:
        return self.role == "supervisor"


@dataclass(frozen=True)
class AuthConfig:
    employee_password: str
    supervisor_password: str
    session_secret: str

    @classmethod
    def from_env(cls) -> "AuthConfig":
        values = {
            "EMPLOYEE_PASSWORD": os.getenv("EMPLOYEE_PASSWORD", ""),
            "SUPERVISOR_PASSWORD": os.getenv("SUPERVISOR_PASSWORD", ""),
            "SESSION_SECRET": os.getenv("SESSION_SECRET", ""),
        }
        missing = [name for name, value in values.items() if not value.strip()]
        if missing:
            raise AuthConfigurationError(
                "认证配置缺失：" + "、".join(missing) +
                "。请在 .env 或进程环境中设置，禁止使用默认密码。"
            )
        if len(values["SESSION_SECRET"]) < 32:
            raise AuthConfigurationError(
                "SESSION_SECRET 长度不足：至少需要 32 个字符。"
            )
        if secrets.compare_digest(
            values["EMPLOYEE_PASSWORD"], values["SUPERVISOR_PASSWORD"]
        ):
            raise AuthConfigurationError(
                "EMPLOYEE_PASSWORD 与 SUPERVISOR_PASSWORD 不能相同。"
            )
        return cls(
            employee_password=values["EMPLOYEE_PASSWORD"],
            supervisor_password=values["SUPERVISOR_PASSWORD"],
            session_secret=values["SESSION_SECRET"],
        )


class LoginRateLimiter:
    """按客户端 IP 记录失败次数，窗口过期后自动恢复。"""

    def __init__(self, limit: int = LOGIN_MAX_FAILURES,
                 window_seconds: int = LOGIN_WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, client_ip: str, now: float) -> deque[float]:
        failures = self._failures.get(client_ip)
        if failures is None:
            failures = deque()
            self._failures[client_ip] = failures
        cutoff = now - self.window_seconds
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures

    def is_limited(self, client_ip: str) -> bool:
        now = time.time()
        with self._lock:
            return len(self._prune(client_ip, now)) >= self.limit

    def record_failure(self, client_ip: str) -> None:
        now = time.time()
        with self._lock:
            self._prune(client_ip, now).append(now)

    def clear(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)


class AuthManager:
    def __init__(self, config: AuthConfig):
        self.config = config
        self.rate_limiter = LoginRateLimiter()

    @classmethod
    def from_env(cls) -> "AuthManager":
        return cls(AuthConfig.from_env())

    def authenticate(self, password: str) -> Identity | None:
        """两个密码始终都参与比较，避免通过耗时差异推测角色。"""
        employee_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.employee_password.encode("utf-8")
        )
        supervisor_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.supervisor_password.encode("utf-8")
        )
        if employee_match:
            return self._new_identity("warehouse_keeper")
        if supervisor_match:
            return self._new_identity("supervisor")
        return None

    @staticmethod
    def _new_identity(role: str) -> Identity:
        now = int(time.time())
        return Identity(
            role=role,
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
        )

    def issue_session(self, identity: Identity) -> str:
        payload = {
            "role": identity.role,
            "iat": identity.created_at,
            "exp": identity.expires_at,
        }
        payload_bytes = json.dumps(
            payload, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        payload_token = self._b64encode(payload_bytes)
        signature = hmac.new(
            self.config.session_secret.encode("utf-8"),
            payload_token.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{payload_token}.{self._b64encode(signature)}"

    def read_session(self, token: str | None) -> Identity | None:
        if not token or len(token) > 2048 or "." not in token:
            return None
        try:
            payload_token, signature_token = token.split(".", 1)
            expected = hmac.new(
                self.config.session_secret.encode("utf-8"),
                payload_token.encode("ascii"),
                hashlib.sha256,
            ).digest()
            supplied = self._b64decode(signature_token)
            if not secrets.compare_digest(expected, supplied):
                return None
            payload = json.loads(self._b64decode(payload_token).decode("utf-8"))
            role = str(payload["role"])
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
        except (ValueError, TypeError, KeyError, UnicodeDecodeError, json.JSONDecodeError):
            return None

        now = int(time.time())
        if role not in VALID_ROLES:
            return None
        if issued_at <= 0 or expires_at <= issued_at:
            return None
        if expires_at - issued_at > SESSION_TTL_SECONDS + 60:
            return None
        if issued_at > now + 60 or expires_at <= now:
            return None
        return Identity(role=role, created_at=issued_at, expires_at=expires_at)

    @staticmethod
    def cookie_secure(request_scheme: str) -> bool:
        app_env = os.getenv("APP_ENV", "").strip().lower()
        return request_scheme == "https" or app_env in {"prod", "production"}

    @staticmethod
    def _b64encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    @staticmethod
    def _b64decode(value: str) -> bytes:
        padding = "=" * (-len(value) % 4)
        return base64.urlsafe_b64decode(value + padding)
