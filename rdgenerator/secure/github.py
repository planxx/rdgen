"""Only dispatch the sealed workflow. GitHub receives no plaintext client preferences."""

import tempfile
import zipfile
import zlib
from urllib.parse import urlsplit

import requests
from cryptography.exceptions import InvalidTag
from django.conf import settings

from . import github_app
from .packages import ORIGINAL, artifact, describe
from .seal import MAX_IMAGE, open_image, seal_request

WORKFLOW = "intel-mac-dmg.yml"
ARTIFACT = "client-sealed-macos"
PAYLOAD = "installer.enc"
MAX_ARCHIVE = MAX_IMAGE + 1024 * 1024


class BuildError(Exception):
    """Fixed public message. Never include response bodies or pre-signed URLs."""


def _api(method, path, *, payload=None, redirect=False):
    url = f"https://api.github.com/repos/{settings.RDGEN_REPO}/actions/{path}"
    app = bool(settings.RDGEN_APP_ID)
    if app and method != "GET" and settings.RDGEN_APP_ACCESS != "write":
        raise BuildError("此服务仅允许读取构建任务。")
    try:
        # Only repeat read requests on a definite authentication failure. Never replay a dispatch.
        for attempt in range(2):
            token = github_app.access_token() if app else settings.GHBEARER
            headers = github_app.headers(token)
            call = github_app.request if app else requests.request
            with call(method, url, headers=headers, json=payload, timeout=(8, 25), allow_redirects=False) as response:
                if app and response.status_code == 401:
                    github_app.invalidate(token)
                    if method == "GET" and not attempt:
                        continue
                if redirect and response.status_code == 302:
                    return response.headers.get("Location", "")
                if not redirect and response.status_code == 200:
                    content = response.json()
                    if isinstance(content, dict):
                        return content
                raise BuildError(f"GitHub 请求未成功（HTTP {response.status_code}），请检查任务和 Actions 权限。")
    except github_app.AppError as exc:
        raise BuildError(str(exc)) from None
    except (requests.RequestException, ValueError):
        raise BuildError(
            "GitHub 响应异常。提交结果不确定时，请先在 Actions 查看任务，避免重复提交。"
        ) from None


def dispatch(fields, artwork=None):
    request_id, sealed = seal_request(fields, settings.RDGEN_BUILD_KEY, settings.RDGEN_REPO, artwork)
    data = _api(
        "POST",
        f"workflows/{WORKFLOW}/dispatches",
        payload={
            "ref": "master",
            "inputs": {"encrypted_request": sealed},
        },
    )
    run_id = data.get("workflow_run_id")
    if type(run_id) is not int or not 0 < run_id < 2**63:
        raise BuildError("未取得 GitHub 任务编号，请先查看 Actions 再决定是否重新提交。")
    return request_id, run_id


def status(run_id):
    info = _api("GET", f"runs/{run_id}")
    if (
        info.get("id") != run_id
        or info.get("event") != "workflow_dispatch"
        or info.get("head_branch") != "master"
        or info.get("path") != f".github/workflows/{WORKFLOW}"
    ):
        raise BuildError("任务来源不匹配。")
    return info.get("conclusion") or info.get("status") or "unknown"


def _archive_to_file(url, out):
    # Do not forward the GitHub API authorization header to the storage service.
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.port not in (None, 443)
        or not (parsed.hostname or "").endswith((".blob.core.windows.net", ".githubusercontent.com"))
    ):
        raise BuildError("GitHub 返回了非预期的下载地址。")
    with requests.Session() as client:
        client.trust_env = False  # also disables automatic .netrc credentials
        with client.get(url, stream=True, allow_redirects=False, timeout=(10, 90)) as response:
            if response.status_code != 200:
                raise BuildError("安装包下载未完成，请重新获取。")
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if out.tell() + len(chunk) > MAX_ARCHIVE:
                    raise BuildError("安装包超过大小限制。")
                out.write(chunk)
    out.seek(0)


def available(run_id):
    artifacts = _api("GET", f"runs/{run_id}/artifacts?per_page=100").get("artifacts", [])
    return {a.get("name") for a in artifacts if not a.get("expired")}


def download(job, variant=None):
    run_id = job.github_run_id
    try:
        chosen, _, _, outputs = describe(job.status)
    except ValueError:
        raise BuildError("任务格式无效。") from None
    target = variant or chosen
    if target not in outputs:
        raise BuildError("此构建未选择这个安装包。")
    state = status(run_id)
    if state != "success" and not (
        len(outputs) > 1 and state in ("in_progress", "failure", "cancelled", "timed_out")
    ):
        raise BuildError("此任务尚未成功完成。")
    name = artifact(job.status, target)
    filename = "installer.dmg.enc" if job.status == ORIGINAL else PAYLOAD
    artifacts = _api("GET", f"runs/{run_id}/artifacts?per_page=100").get("artifacts", [])
    matches = [a for a in artifacts if a.get("name") == name and not a.get("expired")]
    if len(matches) != 1 or type(matches[0].get("id")) is not int:
        raise BuildError("加密安装包不存在或已过期。请检查 GitHub 任务。")
    url = _api("GET", f"artifacts/{matches[0]['id']}/zip", redirect=True)
    try:
        with tempfile.TemporaryFile() as archive:
            _archive_to_file(url, archive)
            with zipfile.ZipFile(archive) as zf:
                if zf.namelist() != [filename]:
                    raise BuildError("压缩包内容不符合预期。")
                member = zf.getinfo(filename)
                if member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise BuildError("不支持的压缩格式。")
                with zf.open(member) as stream:
                    return open_image(
                        stream,
                        member.file_size,
                        settings.RDGEN_BUILD_KEY,
                        settings.RDGEN_REPO,
                        job.uuid,
                        run_id,
                        target,
                    )
    except (
        InvalidTag,
        ValueError,
        OSError,
        EOFError,
        RuntimeError,
        zlib.error,
        zipfile.BadZipFile,
        requests.RequestException,
    ):
        raise BuildError("下载或解密校验失败。请检查密钥和任务编号，未返回任何安装包内容。") from None
