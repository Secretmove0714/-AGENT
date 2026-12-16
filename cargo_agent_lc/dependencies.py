"""FastAPI 共享依赖：服务端身份、同源校验与请求级状态访问。"""
from __future__ import annotations

from fastapi import Depends, Request

from .auth import SESSION_COOKIE, AuthManager, Identity
from .errors import AuthenticationRequired, OriginRejected, PermissionDenied
from .network import origin_is_same_site


def auth_from(request: Request) -> AuthManager:
    return request.app.state.auth


def optional_identity(request: Request) -> Identity | None:
    return auth_from(request).read_session(request.cookies.get(SESSION_COOKIE))


def require_identity(request: Request) -> Identity:
    identity = optional_identity(request)
    if identity is None:
        raise AuthenticationRequired()
    return identity


def require_supervisor(
    identity: Identity = Depends(require_identity),
) -> Identity:
    if not identity.can_approve:
        raise PermissionDenied()
    return identity


def validate_origin(request: Request) -> None:
    """Cookie 认证写请求必须来自同源浏览器；代理头仅在可信代理时生效。"""
    if not origin_is_same_site(request):
        raise OriginRejected()
