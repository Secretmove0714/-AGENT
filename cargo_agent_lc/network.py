"""代理感知的客户端地址与同源判断。

只有直连对端属于显式配置的 TRUSTED_PROXIES 时，才解析 X-Forwarded-*。
默认不信任任何代理头，避免客户端伪造来源绕过限流或 Origin 校验。
"""
from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

from fastapi import Request


Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _trusted_networks() -> tuple[Network, ...]:
    raw = os.getenv("TRUSTED_PROXIES", "")
    networks: list[Network] = []
    for part in raw.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            networks.append(ipaddress.ip_network(text, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _is_trusted(address: str, networks: tuple[Network, ...]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def direct_peer(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def client_ip(request: Request) -> str:
    peer = direct_peer(request)
    networks = _trusted_networks()
    if not networks or not _is_trusted(peer, networks):
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    chain = [item.strip() for item in forwarded.split(",") if item.strip()]
    # 从最近一跳向客户端方向回溯，取第一个不受信任的地址。
    for address in reversed(chain):
        if not _is_trusted(address, networks):
            return address
    return chain[0] if chain else peer


def external_scheme(request: Request) -> str:
    peer = direct_peer(request)
    if _is_trusted(peer, _trusted_networks()):
        forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        if forwarded in {"http", "https"}:
            return forwarded
    return request.url.scheme


def external_host(request: Request) -> str:
    peer = direct_peer(request)
    if _is_trusted(peer, _trusted_networks()):
        forwarded = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
        if forwarded:
            return forwarded.lower()
    return request.url.netloc.lower()


def origin_is_same_site(request: Request) -> bool:
    origin = request.headers.get("origin", "").strip()
    if not origin:
        return False
    parsed = urlsplit(origin)
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        return False
    return (
        parsed.scheme.lower() == external_scheme(request).lower()
        and parsed.netloc.lower() == external_host(request)
    )
