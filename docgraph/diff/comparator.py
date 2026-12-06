"""Pixel-level PNG comparator with stdlib PNG codec and optional Pillow support."""

from __future__ import annotations

from pathlib import Path
import struct
from typing import Any
import zlib

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def write_png_rgba(
    path: Path | str,
    width: int,
    height: int,
    pixels: list[tuple[int, int, int, int]],
) -> Path:
    """Write a raw RGBA pixel buffer to a valid PNG file using stdlib zlib."""
    if len(pixels) != width * height:
        raise ValueError(f"Expected {width * height} pixels, got {len(pixels)}")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # Filter type None
        row_start = y * width
        for r, g, b, a in pixels[row_start : row_start + width]:
            raw_rows.extend((r & 0xFF, g & 0xFF, b & 0xFF, a & 0xFF))

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    png_bytes = _PNG_SIGNATURE + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    out.write_bytes(png_bytes)
    return out


def create_solid_png(
    path: Path | str,
    width: int = 32,
    height: int = 32,
    color: tuple[int, int, int, int] = (255, 255, 255, 255),
    patch: tuple[int, int, int, int, tuple[int, int, int, int]] | None = None,
) -> Path:
    """Generate a solid RGBA PNG with an optional colored rectangle patch."""
    try:
        from PIL import Image  # type: ignore[import-not-found]

        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGBA", (width, height), color)
        if patch is not None:
            px0, py0, px1, py1, pcolor = patch
            for y in range(max(0, py0), min(height, py1)):
                for x in range(max(0, px0), min(width, px1)):
                    img.putpixel((x, y), pcolor)
        img.save(out, format="PNG")
        return out
    except ImportError:
        pixels = [color] * (width * height)
        if patch is not None:
            px0, py0, px1, py1, pcolor = patch
            for y in range(max(0, py0), min(height, py1)):
                for x in range(max(0, px0), min(width, px1)):
                    pixels[y * width + x] = pcolor
        return write_png_rgba(path, width, height, pixels)


def read_png_rgba(path: Path | str) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Decode a PNG image into (width, height, list_of_RGBA_tuples)."""
    img_path = Path(path)
    if not img_path.is_file():
        raise FileNotFoundError(f"PNG image not found: '{path}'")

    try:
        from PIL import Image  # type: ignore[import-not-found]

        with Image.open(img_path) as im:
            rgba = im.convert("RGBA")
            w, h = rgba.size
            return w, h, list(rgba.getdata())
    except ImportError:
        pass

    data = img_path.read_bytes()
    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError(f"Invalid PNG signature in '{path}'")

    pos = len(_PNG_SIGNATURE)
    width = 0
    height = 0
    bit_depth = 8
    color_type = 6
    idat_parts: list[bytes] = []

    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", payload[:13])
        elif tag == b"IDAT":
            idat_parts.append(payload)
        elif tag == b"IEND":
            break

    if width <= 0 or height <= 0 or bit_depth != 8:
        raise ValueError(f"Unsupported PNG format ({width}x{height}, depth={bit_depth}) in '{path}'")

    channels_by_type = {0: 1, 2: 3, 4: 2, 6: 4}
    if color_type not in channels_by_type:
        raise ValueError(f"Unsupported PNG color type {color_type} in '{path}'")
    bpp = channels_by_type[color_type]
    stride = width * bpp

    raw = zlib.decompress(b"".join(idat_parts))
    prev_row = bytearray(stride)
    pixels: list[tuple[int, int, int, int]] = []
    offset = 0

    for _ in range(height):
        ftype = raw[offset]
        offset += 1
        scan = bytearray(raw[offset : offset + stride])
        offset += stride

        if ftype == 1:  # Sub
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                scan[i] = (scan[i] + prev_row[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up_left = prev_row[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth_predictor(left, prev_row[i], up_left)) & 0xFF

        for x in range(width):
            idx = x * bpp
            if color_type == 6:
                pixels.append((scan[idx], scan[idx + 1], scan[idx + 2], scan[idx + 3]))
            elif color_type == 2:
                pixels.append((scan[idx], scan[idx + 1], scan[idx + 2], 255))
            elif color_type == 4:
                g = scan[idx]
                pixels.append((g, g, g, scan[idx + 1]))
            else:
                g = scan[idx]
                pixels.append((g, g, g, 255))
        prev_row = scan

    return width, height, pixels


def compare_images(
    baseline: Path | str,
    current: Path | str,
    threshold: float = 0.1,
    *,
    diff_image_path: Path | str | None = None,
) -> dict[str, Any]:
    """Compare baseline vs current PNG images pixel-by-pixel and write a diff PNG."""
    base_path = Path(baseline)
    curr_path = Path(current)
    w1, h1, pix1 = read_png_rgba(base_path)
    w2, h2, pix2 = read_png_rgba(curr_path)

    out_w = max(w1, w2)
    out_h = max(h1, h2)
    total_pixels = out_w * out_h
    diff_pixels = 0
    diff_buf: list[tuple[int, int, int, int]] = []

    for y in range(out_h):
        for x in range(out_w):
            in1 = x < w1 and y < h1
            in2 = x < w2 and y < h2
            if in1 and in2:
                p1 = pix1[y * w1 + x]
                p2 = pix2[y * w2 + x]
                if p1 != p2:
                    diff_pixels += 1
                    diff_buf.append((239, 68, 68, 255))
                else:
                    diff_buf.append((p2[0] // 2, p2[1] // 2, p2[2] // 2, 255))
            else:
                diff_pixels += 1
                diff_buf.append((239, 68, 68, 255))

    diff_score = round(diff_pixels / total_pixels, 6) if total_pixels > 0 else 0.0
    passed = bool(diff_score <= float(threshold))

    if diff_image_path is None:
        out_diff = curr_path.with_name(f"{curr_path.stem}.diff.png")
    else:
        out_diff = Path(diff_image_path)
    write_png_rgba(out_diff, out_w, out_h, diff_buf)

    return {
        "diff_score": diff_score,
        "diff_pixels": diff_pixels,
        "total_pixels": total_pixels,
        "threshold": float(threshold),
        "passed": passed,
        "diff_image_path": str(out_diff),
    }
