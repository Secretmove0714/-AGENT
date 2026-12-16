"""头像安全解码、像素上限、EXIF 清除与重新编码。

已安装 Pillow 时使用完整解码和无元数据重编码；未安装时仍内置严格 PNG 解码器
（校验块 CRC、像素尺寸、完整解压和行过滤），对含元数据的 PNG 重新打包。
JPEG/WebP 的完整解码依赖 Pillow，缺失时拒绝上传而不是信任声明 MIME。
"""
from __future__ import annotations

import io
import struct
import zlib

AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_MAX_SIDE = 4096
AVATAR_MAX_PIXELS = 16_000_000
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_ALLOWED_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_ALLOWED_DEPTHS = {
    0: {1, 2, 4, 8, 16},
    2: {8, 16},
    3: {1, 2, 4, 8},
    4: {8, 16},
    6: {8, 16},
}


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _paeth(left: int, above: int, upper_left: int) -> int:
    estimate = left + above - upper_left
    pa = abs(estimate - left)
    pb = abs(estimate - above)
    pc = abs(estimate - upper_left)
    if pa <= pb and pa <= pc:
        return left
    if pb <= pc:
        return above
    return upper_left


def _unfilter_png_rows(
    raw: bytes,
    *,
    height: int,
    row_bytes: int,
    bytes_per_pixel: int,
) -> bytes:
    expected = height * (row_bytes + 1)
    if len(raw) != expected:
        raise ValueError("PNG 像素数据长度不匹配")
    output = bytearray()
    previous = bytearray(row_bytes)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        row = bytearray(raw[offset:offset + row_bytes])
        offset += row_bytes
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for index in range(row_bytes):
                left = row[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                row[index] = (row[index] + left) & 0xFF
        elif filter_type == 2:
            for index in range(row_bytes):
                row[index] = (row[index] + previous[index]) & 0xFF
        elif filter_type == 3:
            for index in range(row_bytes):
                left = row[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                row[index] = (row[index] + ((left + previous[index]) // 2)) & 0xFF
        elif filter_type == 4:
            for index in range(row_bytes):
                left = row[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                upper_left = (
                    previous[index - bytes_per_pixel]
                    if index >= bytes_per_pixel else 0
                )
                row[index] = (
                    row[index] + _paeth(left, previous[index], upper_left)
                ) & 0xFF
        else:
            raise ValueError("PNG 包含未知行过滤类型")
        output.extend(row)
        previous = row
    return bytes(output)


def sanitize_png(image_bytes: bytes) -> bytes:
    if not image_bytes.startswith(_PNG_SIGNATURE):
        raise ValueError("PNG 文件头不匹配")
    offset = len(_PNG_SIGNATURE)
    chunks: list[tuple[bytes, bytes]] = []
    while offset + 12 <= len(image_bytes):
        length = struct.unpack(">I", image_bytes[offset:offset + 4])[0]
        if length > AVATAR_MAX_BYTES:
            raise ValueError("PNG 数据块过大")
        end = offset + 12 + length
        if end > len(image_bytes):
            raise ValueError("PNG 数据被截断")
        kind = image_bytes[offset + 4:offset + 8]
        data = image_bytes[offset + 8:offset + 8 + length]
        recorded_crc = struct.unpack(">I", image_bytes[offset + 8 + length:end])[0]
        calculated_crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        if recorded_crc != calculated_crc:
            raise ValueError("PNG 数据块校验失败")
        chunks.append((kind, data))
        offset = end
        if kind == b"IEND":
            break
    if offset != len(image_bytes):
        raise ValueError("PNG 文件包含尾随数据")
    if not chunks or chunks[0][0] != b"IHDR" or chunks[-1][0] != b"IEND":
        raise ValueError("PNG 缺少必要数据块")
    if len(chunks[0][1]) != 13:
        raise ValueError("PNG 尺寸头不合法")
    width, height, bit_depth, color_type, compression, filter_method, interlace = (
        struct.unpack(">IIBBBBB", chunks[0][1])
    )
    if not (1 <= width <= AVATAR_MAX_SIDE and 1 <= height <= AVATAR_MAX_SIDE):
        raise ValueError("头像尺寸超出限制")
    if width * height > AVATAR_MAX_PIXELS:
        raise ValueError("头像像素总数超出限制")
    if color_type not in _ALLOWED_PNG_CHANNELS or bit_depth not in _ALLOWED_DEPTHS[color_type]:
        raise ValueError("PNG 颜色格式不受支持")
    if compression != 0 or filter_method != 0 or interlace != 0:
        raise ValueError("PNG 压缩或隔行格式不受支持")

    critical_types = {b"IHDR", b"PLTE", b"IDAT", b"IEND"}
    allowed_types = critical_types | {b"tRNS"}
    idat_data = bytearray()
    first_idat_seen = False
    idat_closed = False
    palette_seen = False
    for kind, data in chunks[1:-1]:
        if kind == b"IDAT":
            if idat_closed:
                raise ValueError("PNG IDAT 数据块不连续")
            first_idat_seen = True
            idat_data.extend(data)
            continue
        if first_idat_seen:
            idat_closed = True
        if kind == b"PLTE":
            palette_seen = True
        # 其他辅助块（EXIF、文本、时间、APNG 帧等）在重编码时全部丢弃。
        if kind and not (65 <= kind[0] <= 90 or 97 <= kind[0] <= 122):
            raise ValueError("PNG 数据块类型不合法")
    if not first_idat_seen:
        raise ValueError("PNG 缺少像素数据")
    if color_type == 3 and not palette_seen:
        raise ValueError("索引色 PNG 缺少调色板")

    channels = _ALLOWED_PNG_CHANNELS[color_type]
    bits_per_pixel = channels * bit_depth
    row_bytes = (width * bits_per_pixel + 7) // 8
    bpp = max(1, (bits_per_pixel + 7) // 8)
    expected_size = height * (row_bytes + 1)
    decompressor = zlib.decompressobj()
    try:
        raw = decompressor.decompress(bytes(idat_data), expected_size + 1)
    except zlib.error as exc:
        raise ValueError("PNG 像素压缩数据损坏") from exc
    if len(raw) > expected_size:
        raise ValueError("PNG 解压后像素数据超出声明尺寸")
    tail = decompressor.flush()
    if tail or not decompressor.eof or len(raw) + len(tail) != expected_size:
        raise ValueError("PNG 解压后像素数据长度不匹配")
    unfiltered = _unfilter_png_rows(
        raw,
        height=height,
        row_bytes=row_bytes,
        bytes_per_pixel=bpp,
    )

    # 已是仅含必要块的静态 PNG：完整解码校验已通过，原样保留以兼容历史头像哈希。
    has_auxiliary = any(kind not in allowed_types for kind, _ in chunks)
    if not has_auxiliary and len([kind for kind, _ in chunks if kind == b"IDAT"]) == 1:
        return image_bytes

    encoded_rows = bytearray()
    stride = row_bytes
    for row_index in range(height):
        encoded_rows.append(0)
        start = row_index * stride
        encoded_rows.extend(unfiltered[start:start + stride])
    rebuilt: list[bytes] = [_png_chunk(b"IHDR", chunks[0][1])]
    for kind, data in chunks[1:-1]:
        if kind in {b"PLTE", b"tRNS"}:
            rebuilt.append(_png_chunk(kind, data))
    rebuilt.append(_png_chunk(b"IDAT", zlib.compress(bytes(encoded_rows), 9)))
    rebuilt.append(_png_chunk(b"IEND", b""))
    return _PNG_SIGNATURE + b"".join(rebuilt)


def sanitize_with_pillow(image_bytes: bytes, extension: str) -> bytes:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise ValueError("服务器缺少安全图像解码依赖，暂不能处理该格式") from exc
    Image.MAX_IMAGE_PIXELS = AVATAR_MAX_PIXELS
    try:
        with Image.open(io.BytesIO(image_bytes)) as probe:
            detected = (probe.format or "").upper()
            expected = {"jpg": {"JPEG"}, "png": {"PNG"}, "webp": {"WEBP"}}[extension]
            if detected not in expected:
                raise ValueError("图像实际格式与声明不一致")
            width, height = probe.size
            if (
                not (1 <= width <= AVATAR_MAX_SIDE and 1 <= height <= AVATAR_MAX_SIDE)
                or width * height > AVATAR_MAX_PIXELS
            ):
                raise ValueError("头像像素尺寸超出限制")
            probe.verify()
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.load()
            if extension == "jpg":
                if image.mode in {"RGBA", "LA"}:
                    background = Image.new("RGB", image.size, (255, 255, 255))
                    alpha = image.getchannel("A")
                    background.paste(image.convert("RGB"), mask=alpha)
                    image = background
                else:
                    image = image.convert("RGB")
                output = io.BytesIO()
                image.save(output, format="JPEG", quality=90, optimize=True)
            elif extension == "png":
                image = image.convert("RGBA") if image.mode == "P" else image
                output = io.BytesIO()
                image.save(output, format="PNG", optimize=True)
            else:
                image = image.convert("RGBA")
                output = io.BytesIO()
                image.save(output, format="WEBP", quality=90, method=6)
            result = output.getvalue()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError("图像解码失败或文件已损坏") from exc
    except Exception as exc:
        if type(exc).__name__ == "DecompressionBombError":
            raise ValueError("头像像素尺寸超出限制") from exc
        raise ValueError("图像解码失败") from exc
    if not result or len(result) > AVATAR_MAX_BYTES:
        raise ValueError("处理后的头像文件不能超过 2 MB")
    return result


def sanitize_avatar_image(image_bytes: bytes, extension: str) -> bytes:
    """完整解码并清除元数据。PNG 在无 Pillow 时走内置严格解码器。"""
    if extension == "png":
        try:
            import PIL  # noqa: F401

            return sanitize_png(image_bytes)
        except ImportError:
            return sanitize_png(image_bytes)
    if not image_bytes or len(image_bytes) > AVATAR_MAX_BYTES:
        raise ValueError("头像文件不能超过 2 MB")
    return sanitize_with_pillow(image_bytes, extension)
