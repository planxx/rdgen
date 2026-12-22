"""Private, per-run ciphertext storage. This module requires no network access."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from django.conf import settings

from .packages import describe
from .seal import MAX_IMAGE, open_image

DAYS = (0, 7, 30, 90, 180, 365)
HEX = re.compile(r"[0-9a-f]{64}")
FAILED = "本地归档校验失败，未返回文件。请检查归档、数据库和构建密钥。"


class ArchiveError(Exception):
    """Only fixed diagnostics suitable for the authenticated UI."""


def require(value, message=FAILED):
    if not value:
        raise ArchiveError(message)


def root():
    return Path(settings.DATABASES["default"]["NAME"]).parent / "archive"


def private(path, directory=False):
    s = path.lstat()
    kind = stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1
    require(kind and s.st_uid == os.geteuid() and not s.st_mode & 0o077)
    return s


def directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    private(path, True)
    return path


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def lock(folder, wait=True):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def write_json(path, data):
    raw = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
    require(len(raw) <= 1048576)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".tmp-", delete=False) as tmp:
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
            fsync_dir(path.parent)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def read_json(path):
    require(0 < private(path).st_size <= 1048576)
    data = json.loads(path.read_bytes())
    require(isinstance(data, dict))
    return data


def enabled():
    return (root() / "catalog.json").is_file()


def catalog():
    private(root(), True)
    config = read_json(root() / "catalog.json")
    require(config["schema"] == 1 and config["repo"] == settings.RDGEN_REPO)
    require(type(config["after"]) is int and config["after"] >= 0 and isinstance(config["pinned"], dict))
    return config


def initialize(after, pinned):
    base = directory(root())
    with lock(base):
        directory(base / "packages")
        directory(base / "staging")
        config = {"schema": 1, "repo": settings.RDGEN_REPO, "after": after, "pinned": pinned}
        if enabled():
            require(catalog() == config, "已有归档目录的导入清单不同，已停止。")
        else:
            require(not any((base / "packages").iterdir()), "发现没有索引的归档，请先恢复索引。")
            write_json(base / "retention.json", {"days": 0})
            write_json(base / "catalog.json", config)
    return config


def retention():
    data = read_json(root() / "retention.json")
    days = data["days"]
    require(type(days) is int and days in DAYS)
    return days


def set_retention(days):
    require(type(days) is int and days in DAYS, "保留期限无效。")
    catalog()
    with lock(root()):
        write_json(root() / "retention.json", {"days": days})


def run_dir(job, create=False):
    run = job.github_run_id
    require(type(run) is int and 0 < run < 2**63 and HEX.fullmatch(job.uuid))
    base = root() / "packages"
    private(base, True)
    path = base / str(run)
    if create:
        directory(path)
    elif os.path.lexists(path):
        private(path, True)
    return path


def folder(job, target):
    require(target in describe(job.status)[3] and re.fullmatch(r"[a-z0-9-]+", target))
    return run_dir(job) / target


def pin(config, job, target):
    group = config["pinned"].get(str(job.github_run_id))
    if group is None:
        return None
    require(target in group)
    return group[target]


def record(job, target, config=None):
    """Validate the receipt. A download additionally authenticates every byte."""
    config = config or catalog()
    path = folder(job, target)
    if not os.path.lexists(path):
        return None
    private(path, True)
    meta = read_json(path / "receipt.json")
    require(meta["run"] == job.github_run_id and meta["target"] == target and meta["request"] == job.uuid)
    require(HEX.fullmatch(meta["sha256"]) and type(meta["saved"]) is int and meta["saved"] > 0)
    require(type(meta["size"]) is int and 0 < meta["size"] <= MAX_IMAGE)
    require(private(path / "installer.enc").st_size == meta["size"] + 28)
    expected = pin(config, job, target)
    if expected:
        require(meta["sha256"] == expected["sha256"] and meta["artifact"] == expected["id"])
    return {**meta, "pinned": expected is not None}


def inventory(job, config=None):
    if not enabled():
        return {}
    config = config or catalog()
    result = {}
    for target in describe(job.status)[3]:
        try:
            item = record(job, target, config)
        except (ArchiveError, OSError, ValueError, TypeError, KeyError):
            item = {"damaged": True}
        if item:
            result[target] = item
    return result


def verified_image(job, target, path, expected=None):
    size = private(path).st_size
    with path.open("rb") as stream:
        image = open_image(stream, size, settings.RDGEN_BUILD_KEY, settings.RDGEN_REPO,
                           job.uuid, job.github_run_id, target)
    try:
        digest = hashlib.file_digest(image, "sha256").hexdigest()
        require(not expected or digest == expected, "安装包 SHA-256 与验收记录不符。")
        image.seek(0)
        return image, digest
    except BaseException:
        image.close()
        raise


def download(job, target):
    """Return None only for a cache miss. Fail closed on a corrupt local copy."""
    try:
        if not enabled():
            return None
        meta = record(job, target)
        if meta is None:
            return None
        path = folder(job, target) / "installer.enc"
        return verified_image(job, target, path, meta["sha256"])[0]
    except (InvalidTag, OSError, ValueError, TypeError, KeyError, ArchiveError):
        raise ArchiveError(FAILED) from None


def publish(job, target, staging, item, config):
    encrypted = staging / "installer.enc"
    expected = pin(config, job, target)
    image, digest = verified_image(job, target, encrypted, expected["sha256"] if expected else None)
    image.close()
    receipt = {
        "run": job.github_run_id, "target": target, "request": job.uuid,
        "sha256": digest, "size": encrypted.stat().st_size - 28,
        "saved": int(time.time()), "artifact": item["id"],
    }
    write_json(staging / "receipt.json", receipt)
    destination = folder(job, target)
    with lock(root()):
        require(not os.path.lexists(destination), "已有本地副本，未覆盖。")
        require(not os.path.lexists(destination.with_suffix(".removed")), "此副本已由管理员移除。")
        os.rename(staging, destination)
        fsync_dir(destination.parent)
        fsync_dir(staging.parent)


def remove(job, target, digest=None, *, automatic=False):
    """A deletion marker prevents the next timer tick from restoring a deleted file."""
    with lock(root()):
        meta = record(job, target)
        require(meta, "本地副本不存在。")
        if automatic:
            days = retention()
            if meta["pinned"] or not days or meta["saved"] + days * 86400 > time.time():
                return False
        else:
            require(digest == meta["sha256"], "安装包已变化，请刷新后再确认。")
        loc = folder(job, target)
        write_json(loc.with_suffix(".removed"), {"time": int(time.time()), "auto": automatic})
        trash = directory(root() / "staging") / ("delete-" + os.urandom(16).hex())
        os.rename(loc, trash)
        fsync_dir(loc.parent)
        fsync_dir(trash.parent)
        shutil.rmtree(trash)
        return True
