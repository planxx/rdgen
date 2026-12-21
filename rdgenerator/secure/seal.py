"""Authenticated requests to the platform job and authenticated packages back to Django."""

import base64
import json
import os
import re
import tempfile
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .client import validate

CONFIG_SIZE = 16384
MAX_IMAGE = 512 * 1024 * 1024


def _material(secret, repo, salt, purpose):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", secret) or len(salt) != 32:
        raise ValueError("Invalid RDGEN_BUILD_KEY or request identifier")
    domain = f"rdgen/intel/v1/{repo.lower()}/{purpose}".encode("ascii")
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=domain).derive(bytes.fromhex(secret))
    return key, domain


def seal_request(fields, secret, repo, artwork=None):
    validate(fields)
    doc = json.dumps(
        {"issued": int(time.time()), "fields": fields, "art": artwork}, separators=(",", ":")
    ).encode()
    if len(doc) > CONFIG_SIZE:
        raise ValueError("配置过长，请缩短高级设置。")
    salt, nonce = os.urandom(32), os.urandom(12)
    key, domain = _material(secret, repo, salt, "request")
    encrypted = AESGCM(key).encrypt(nonce, doc.ljust(CONFIG_SIZE), domain)
    value = base64.urlsafe_b64encode(salt + nonce + encrypted).decode().rstrip("=")
    return salt.hex(), "v1." + value


def open_image(stream, size, secret, repo, request_id, run_id, target="macos"):
    """Verify before returning anything to the browser. Never publish a partial result."""
    if not 28 < size <= MAX_IMAGE + 28 or not re.fullmatch(r"[1-9][0-9]{0,18}", str(run_id)):
        raise ValueError("Unexpected DMG envelope")
    key, domain = _material(
        secret,
        repo,
        bytes.fromhex(request_id),
        f"dmg/{run_id}" if target == "macos" else f"package/{target}/{run_id}",
    )
    nonce = stream.read(12)
    if len(nonce) != 12:
        raise ValueError("Incomplete envelope")
    ctx = Cipher(algorithms.AES(key), modes.GCM(nonce)).decryptor()
    ctx.authenticate_additional_data(domain)
    # Unlinked, user-only temporary file. Django FileResponse closes it after sending.
    out = tempfile.TemporaryFile(mode="w+b")  # noqa: SIM115 - ownership transfers to FileResponse
    try:
        remaining = size - 28
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("Incomplete image")
            out.write(ctx.update(chunk))
            remaining -= len(chunk)
        tag = stream.read(16)
        if len(tag) != 16 or stream.read(1):
            raise ValueError("Unexpected image length")
        out.write(ctx.finalize_with_tag(tag))
        out.seek(0)
        return out
    except BaseException:
        out.close()
        raise
