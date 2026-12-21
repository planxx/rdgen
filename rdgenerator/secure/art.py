"""Short-lived, authenticated ciphertext for optional brand artwork. No public media tree."""

import base64
import hashlib
import json
import os
import re
import secrets
import struct
import time
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.http import FileResponse, Http404
from django.views.decorators.http import require_GET

TTL = 6 * 3600
MAX_SIZE = 2 * 1024 * 1024
AAD = b"rdgen/art/v1"


def _directory():
    directory = Path(settings.DATABASES["default"]["NAME"]).parent / "sealed-art"
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


def _png(file, square):
    if file.size > MAX_SIZE:
        raise ValueError("每张 PNG 不得超过 2 MiB。")
    data = file.read(MAX_SIZE + 1)
    if len(data) < 45 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("请上传有效的 PNG。")
    w, h = struct.unpack(">II", data[16:24])
    if not 0 < w <= 2048 or not 0 < h <= 2048 or (square and w != h):
        raise ValueError("PNG 边长上限为 2048 像素，应用图标需为正方形。")
    pos = 8
    result = bytearray(data[:8])
    seen = False
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos : pos + 4], "big")
        end = pos + size + 12
        tag = data[pos + 4 : pos + 8]
        if end > len(data) or zlib.crc32(data[pos + 4 : end - 4]) != int.from_bytes(
            data[end - 4 : end], "big"
        ):
            break
        if tag in (b"IHDR", b"PLTE", b"IDAT", b"tRNS", b"IEND"):
            result += data[pos:end]
        if tag == b"IDAT":
            seen = True
        if tag == b"IEND" and seen and end == len(data) and size == 0:
            return base64.b64encode(result).decode("ascii")
        pos = end
    raise ValueError("PNG 文件不完整或校验失败。")


def clean():
    root = _directory()
    now = time.time()
    for file in root.glob("*.enc"):
        try:
            if file.stat().st_mtime + TTL < now:
                file.unlink(missing_ok=True)
        except FileNotFoundError:
            pass


def prepare(files, target):
    if not files:
        return None
    if set(files) - {"iconfile", "logofile"}:
        raise ValueError("请选择应用图标或标志图片。")
    if "logofile" in files and target == "windows-x86":
        raise ValueError("32 位 Windows 使用原生图标，不支持 Flutter 标志。")
    data = {k.removesuffix("file"): _png(f, k == "iconfile") for k, f in files.items()}
    token = secrets.token_hex(32)
    key, nonce = os.urandom(32), os.urandom(12)
    clean()
    with _path(token).open("xb") as out:
        out.write(nonce + AESGCM(key).encrypt(nonce, json.dumps(data).encode(), AAD))
    return {
        "url": "https://" + settings.ALLOWED_HOSTS[0] + "/build-assets/",
        "token": token,
        "key": key.hex(),
    }


def _path(token):
    return _directory() / (hashlib.sha256(token.encode("ascii")).hexdigest() + ".enc")


@require_GET
def ciphertext(request):
    match = re.fullmatch(r"Bearer ([0-9a-f]{64})", request.headers.get("Authorization", ""))
    if not match:
        raise Http404
    path = _path(match[1])
    try:
        if path.stat().st_mtime + TTL < time.time():
            path.unlink(missing_ok=True)
            raise Http404
        response = FileResponse(path.open("rb"), content_type="application/octet-stream")
        response["Cache-Control"] = "private, no-store"
        return response
    except FileNotFoundError:
        raise Http404 from None
