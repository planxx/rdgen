"""Repository-scoped, short-lived GitHub App credentials for the secure site."""
import base64
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings

API = "https://api.github.com"
REFRESH = 300
_lock = threading.Lock()
_cached = None


class AppError(Exception):
    """Safe to display. Never include request headers, keys, or response bodies."""


def headers(token):
    return {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
    }


def request(method, url, **kwargs):
    # No .netrc substitution, inherited proxies or redirects on authenticated calls.
    with requests.Session() as session:
        session.trust_env = False
        return session.request(method, url, **kwargs)


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def assertion(issuer, pem):
    key = serialization.load_pem_private_key(pem, password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise AppError("无法使用 GitHub App 私钥。")
    now = int(time.time())
    claims = {"iat": now - 60, "exp": now + 300, "iss": issuer}
    data = _b64(b'{"alg":"RS256","typ":"JWT"}') + b"." + _b64(json.dumps(claims).encode())
    sig = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return (data + b"." + _b64(sig)).decode("ascii")


def exchange(method, path, auth, body=None):
    try:
        with request(method, API + path, headers=headers(auth), json=body, timeout=(6, 15),
                     allow_redirects=False) as response:
            if response.status_code != (201 if method == "POST" else 200):
                raise AppError(f"GitHub App 请求失败（HTTP {response.status_code}），请检查安装、权限和系统时间。")
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            return data
    except (requests.RequestException, ValueError):
        raise AppError("GitHub App 暂时不可用，请检查网络和 GitHub 服务。") from None


def issue(jwt, installation, repo, access):
    name = repo.split("/")[1]
    if access not in ("read", "write") or not re.fullmatch(r"[1-9][0-9]{0,18}", str(installation)):
        raise AppError("GitHub App 配置无效。")
    data = exchange("POST", f"/app/installations/{installation}/access_tokens", jwt, {
        "repositories": [name], "permissions": {"actions": access},
    })
    token = data["token"]
    expires = datetime.fromisoformat(data["expires_at"])
    perms = data["permissions"]
    if (not isinstance(token, str) or not re.fullmatch(r"[!-~]{20,16384}", token)
            or expires.tzinfo is None or expires.timestamp() <= time.time() + REFRESH
            or perms.get("actions") != access or perms.get("metadata", "read") != "read"
            or set(perms) - {"actions", "metadata"}):
        raise AppError("GitHub App 令牌有效期或权限异常。")
    if "repositories" in data:
        names = [x["full_name"].casefold() for x in data["repositories"]]
        if names != [repo.casefold()]:
            raise AppError("GitHub App 的授权仓库不匹配。")
    return token, expires.timestamp()


def _pem():
    path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "rdgen-app.pem"
    with path.open("rb") as f:
        data = f.read(16385)
    if not 512 <= len(data) <= 16384:
        raise AppError("GitHub App 私钥文件大小异常。")
    return data


def invalidate(token):
    global _cached
    with _lock:
        if _cached and _cached[1] == token:
            _cached = None


def access_token():
    global _cached
    config = (os.getpid(), settings.RDGEN_APP_ID, settings.RDGEN_APP_INSTALLATION,
              settings.RDGEN_REPO, settings.RDGEN_APP_ACCESS)
    with _lock:
        if _cached and _cached[0] == config and time.time() + REFRESH < _cached[2]:
            return _cached[1]
        try:
            jwt = assertion(config[1], _pem())
            token, expires = issue(jwt, *config[2:])
        except AppError:
            raise
        except Exception:
            raise AppError("无法获取 GitHub App 令牌，请检查服务私钥和应用配置。") from None
        _cached = config, token, expires
        return token
