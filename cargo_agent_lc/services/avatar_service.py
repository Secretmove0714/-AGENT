"""浏览器头像 Data URL 校验与安全图像解码。"""
from __future__ import annotations

import base64
import binascii

from ..image_safety import AVATAR_MAX_BYTES, sanitize_avatar_image

AVATAR_DATA_URL_MAX_LENGTH = 3_000_000


def decode_avatar_data_url(data_url: str | None) -> tuple[bytes, str] | None:
    """验证 Data URL、大小、真实签名，并完整解码/清除元数据。"""
    if not data_url:
        return None
    if len(data_url) > AVATAR_DATA_URL_MAX_LENGTH:
        raise ValueError("头像文件不能超过 2 MB")
    try:
        header, payload = data_url.split(",", 1)
    except ValueError as exc:
        raise ValueError("头像数据格式不正确") from exc
    if not header.startswith("data:image/") or not header.endswith(";base64"):
        raise ValueError("头像仅支持 JPG、PNG 或 WebP")
    declared_type = header[5:-7].lower()
    try:
        image_bytes = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("头像数据格式不正确") from exc
    if not image_bytes:
        raise ValueError("头像文件为空")
    if len(image_bytes) > AVATAR_MAX_BYTES:
        raise ValueError("头像文件不能超过 2 MB")

    is_jpeg = image_bytes.startswith(b"\xff\xd8\xff")
    is_png = image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = (
        len(image_bytes) >= 12
        and image_bytes[:4] == b"RIFF"
        and image_bytes[8:12] == b"WEBP"
    )
    signatures = {
        "image/jpeg": (is_jpeg, "jpg"),
        "image/png": (is_png, "png"),
        "image/webp": (is_webp, "webp"),
    }
    valid, extension = signatures.get(declared_type, (False, ""))
    if not valid:
        raise ValueError("头像仅支持 JPG、PNG 或 WebP，且文件内容必须匹配格式")
    return sanitize_avatar_image(image_bytes, extension), extension
