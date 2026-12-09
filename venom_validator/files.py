"""Uploaded files as the rules see them, plus the small amount of image sniffing the
`image`, `mimes` and `dimensions` rules need. No Pillow: PNG, GIF, JPEG, BMP and WebP
headers are read by hand, which covers what browsers upload.
"""

from __future__ import annotations

import mimetypes
import os
import re
import shutil
import struct
import uuid
from pathlib import Path
from typing import Any

IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/bmp", "image/svg+xml", "image/webp"}


class UploadedFile:
    """A file from a multipart form: `request.file('avatar')`."""

    def __init__(this, filename: str, content: bytes = b"", contentType: str | None = None,
                 path: str | os.PathLike | None = None, error: int | None = None) -> None:
        this.filename = filename or ""
        this._content = content
        this.path = Path(path) if path is not None else None
        this.contentType = contentType or mimetypes.guess_type(this.filename)[0] or "application/octet-stream"
        this.error = error or 0

    # Laravel's names ------------------------------------------------------------------------------

    def getClientOriginalName(this) -> str:
        return this.filename

    def getClientOriginalExtension(this) -> str:
        return Path(this.filename).suffix.lstrip(".").lower()

    def extension(this) -> str:
        return this.guessExtension() or this.getClientOriginalExtension()

    def guessExtension(this) -> str:
        sniffed = sniffMime(this.content())
        if sniffed:
            return MIME_EXTENSIONS.get(sniffed, "")
        guessed = mimetypes.guess_extension(this.getMimeType()) or ""
        return guessed.lstrip(".")

    def getClientMimeType(this) -> str:
        return this.contentType

    def getMimeType(this) -> str:
        return sniffMime(this.content()) or this.contentType

    def getSize(this) -> int:
        if this.path is not None and not this._content:
            return this.path.stat().st_size
        return len(this._content)

    def isValid(this) -> bool:
        return this.error == 0 and (bool(this._content) or (this.path is not None and this.path.exists()))

    def content(this) -> bytes:
        if not this._content and this.path is not None and this.path.exists():
            this._content = this.path.read_bytes()
        return this._content

    def get(this) -> bytes:
        return this.content()

    def hashName(this, path: str | None = None) -> str:
        name = f"{uuid.uuid4().hex}.{this.extension() or 'bin'}"
        return f"{path.rstrip('/')}/{name}" if path else name

    def storeAs(this, folder: str | os.PathLike, name: str) -> str:
        target = Path(folder) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if this.path is not None and not this._content:
            shutil.copyfile(this.path, target)
        else:
            target.write_bytes(this.content())
        return str(target)

    def store(this, folder: str | os.PathLike) -> str:
        return this.storeAs(folder, this.hashName())

    def dimensions(this) -> tuple[int, int] | None:
        return imageDimensions(this.content())

    def __repr__(this) -> str:
        return f"UploadedFile({this.filename!r}, {this.getSize()} bytes, {this.getMimeType()})"


def isUploadedFile(value: Any) -> bool:
    return isinstance(value, UploadedFile) or all(hasattr(value, name) for name in ("getSize", "getMimeType", "getClientOriginalName"))


def fileSizeKilobytes(value: Any) -> float:
    return value.getSize() / 1024


MIME_EXTENSIONS = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/bmp": "bmp", "image/webp": "webp",
    "image/svg+xml": "svg", "application/pdf": "pdf", "application/zip": "zip", "application/gzip": "gz",
    "text/plain": "txt", "application/json": "json",
}

EXTENSION_MIMES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "bmp": "image/bmp",
    "webp": "image/webp", "svg": "image/svg+xml", "pdf": "application/pdf", "zip": "application/zip",
    "gz": "application/gzip", "txt": "text/plain", "json": "application/json", "csv": "text/csv",
    "doc": "application/msword", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "mp4": "video/mp4", "mp3": "audio/mpeg", "mov": "video/quicktime", "avi": "video/x-msvideo",
}


def sniffMime(content: bytes) -> str | None:
    head = content[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"BM"):
        return "image/bmp"
    if head.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF"):
        return "application/pdf"
    if head.startswith(b"PK\x03\x04"):
        return "application/zip"
    if head.startswith(b"\x1f\x8b"):
        return "application/gzip"
    stripped = content[:512].lstrip()
    if stripped.startswith(b"<?xml") and b"<svg" in content[:4096] or stripped.startswith(b"<svg"):
        return "image/svg+xml"
    return None


def imageDimensions(content: bytes) -> tuple[int, int] | None:
    mime = sniffMime(content)
    try:
        if mime == "image/png" and len(content) >= 24:
            width, height = struct.unpack(">II", content[16:24])
            return width, height
        if mime == "image/gif" and len(content) >= 10:
            width, height = struct.unpack("<HH", content[6:10])
            return width, height
        if mime == "image/bmp" and len(content) >= 26:
            width, height = struct.unpack("<ii", content[18:26])
            return abs(width), abs(height)
        if mime == "image/webp" and len(content) >= 30:
            chunk = content[12:16]
            if chunk == b"VP8 ":
                width, height = struct.unpack("<HH", content[26:30])
                return width & 0x3FFF, height & 0x3FFF
            if chunk == b"VP8L":
                bits = struct.unpack("<I", content[21:25])[0]
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            if chunk == b"VP8X":
                width = int.from_bytes(content[24:27], "little") + 1
                height = int.from_bytes(content[27:30], "little") + 1
                return width, height
        if mime == "image/jpeg":
            return _jpegDimensions(content)
        if mime == "image/svg+xml":
            return _svgDimensions(content)
    except (struct.error, ValueError):
        return None
    return None


def _jpegDimensions(content: bytes) -> tuple[int, int] | None:
    position = 2
    length = len(content)
    while position + 9 < length:
        if content[position] != 0xFF:
            position += 1
            continue
        marker = content[position + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            position += 2
            continue
        segmentLength = struct.unpack(">H", content[position + 2:position + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height, width = struct.unpack(">HH", content[position + 5:position + 9])
            return width, height
        position += 2 + segmentLength
    return None


def _svgDimensions(content: bytes) -> tuple[int, int] | None:
    text = content[:4096].decode("utf-8", "ignore")
    width = re.search(r'<svg[^>]*\swidth="(\d+)', text)
    height = re.search(r'<svg[^>]*\sheight="(\d+)', text)
    if width and height:
        return int(width.group(1)), int(height.group(1))
    box = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"', text)
    if box:
        return int(float(box.group(1))), int(float(box.group(2)))
    return None
