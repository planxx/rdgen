"""Fetch only already-encrypted packages for tasks registered on this server."""
import argparse
import hashlib
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from requests import RequestException

from . import archive, github
from .archive import require
from .packages import ORIGINAL, PREFIX, artifact, describe
from .seal import MAX_IMAGE

MIB = 1024 * 1024
TERMINAL = ("failure", "cancelled", "timed_out", "skipped", "stale", "startup_failure", "neutral")


def lookup(run):
    from rdgenerator.models import GithubRun

    matches = list(GithubRun.objects.filter(github_run_id=run)[:2])
    require(len(matches) == 1, "站点找不到唯一的本地任务记录。")
    return matches[0]


def check_job(job, config):
    outputs = describe(job.status)[3]
    pins = config["pinned"].get(str(job.github_run_id))
    if pins is not None:
        require(set(pins) == set(outputs), "任务的架构清单与导入记录不一致。")
    return outputs


def retrieve(job, target, item, config):
    pinned = archive.pin(config, job, target)
    run = job.github_run_id
    size = item.get("size_in_bytes")
    require(type(item["id"]) is int and item["id"] > 0 and type(size) is int and 28 < size <= github.MAX_ARCHIVE)
    source = item.get("workflow_run") or {}
    require(source.get("id", run) == run and source.get("head_branch", "master") == "master")
    digest = item.get("digest")
    if pinned:
        require(item["id"] == pinned["id"] and size == pinned["bytes"], "原始产物编号或大小已变化。")
        require(source.get("head_sha", pinned["commit"]) == pinned["commit"])
        require(not digest or digest == pinned["digest"])
        digest = pinned["digest"]
    if digest:
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", digest))
    staging = archive.directory(archive.root() / "staging")
    require(shutil.disk_usage(staging).free >= size * 2 + 256 * MIB, "归档磁盘空间不足。")
    require(shutil.disk_usage(tempfile.gettempdir()).free >= size + 128 * MIB, "临时目录空间不足。")
    work = Path(tempfile.mkdtemp(prefix="load-", dir=staging))
    try:
        url = github._api("GET", f"artifacts/{item['id']}/zip", redirect=True)
        name = "installer.dmg.enc" if job.status == ORIGINAL else github.PAYLOAD
        with tempfile.TemporaryFile(dir=work) as stream:
            github._archive_to_file(url, stream)
            require(stream.seek(0, 2) == size, "下载长度与 GitHub 记录不一致。")
            stream.seek(0)
            if digest:
                require("sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                        "压缩包摘要与 GitHub 记录不一致。")
            stream.seek(0)
            with zipfile.ZipFile(stream) as bundle:
                require(bundle.namelist() == [name])
                entry = bundle.getinfo(name)
                require(28 < entry.file_size <= MAX_IMAGE + 28)
                require(entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
                with bundle.open(entry) as src, (work / "installer.enc").open("xb") as out:
                    os.fchmod(out.fileno(), 0o600)
                    shutil.copyfileobj(src, out, MIB)
                    require(out.tell() == entry.file_size)
                    out.flush()
                    os.fsync(out.fileno())
        archive.publish(job, target, work, item, config)
    finally:
        if work.exists():
            shutil.rmtree(work)


def ensure(job, target, item, config):
    for attempt in range(3):
        try:
            retrieve(job, target, item, config)
            return
        except (github.BuildError, RequestException):
            if attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


def fail(run, target, exc):
    kind = type(exc).__name__
    if isinstance(exc, archive.ArchiveError):
        kind = str(exc)
    print(f"#{run} {target} 未完成 · {kind}", flush=True)


def sync_job(job, config, *, initial=False):
    run = job.github_run_id
    outputs = check_job(job, config)
    path = archive.run_dir(job, True)
    pending = []
    failures = 0
    for target in outputs:
        loc = archive.folder(job, target)
        if os.path.lexists(loc):
            try:
                meta = archive.record(job, target, config)
                require(meta)
                if not initial and not meta["pinned"] and archive.retention():
                    if archive.remove(job, target, automatic=True):
                        print(f"#{run} {target} 已按保留规则移除本地副本。", flush=True)
            except Exception as exc:
                fail(run, target, exc)
                failures += 1
        elif not os.path.lexists(loc.with_suffix(".removed")):
            pending.append(target)
    if not pending:
        return failures
    retry = path / "next.json"
    if not initial and retry.exists() and archive.read_json(retry)["at"] > time.time():
        return failures
    state = github.status(run)
    if initial:
        require(state == "success", "指定任务的 GitHub 状态异常。")
    if state not in ("success", "in_progress", *TERMINAL):
        return failures
    listing = github._api("GET", f"runs/{run}/artifacts?per_page=100")
    items = listing["artifacts"]
    require(len(items) == listing.get("total_count", len(items)), "产物列表不完整。")
    missing = False
    for target in pending:
        matches = [x for x in items if not x.get("expired") and x.get("name") == artifact(job.status, target)]
        if not matches and not initial:
            missing = True
            continue
        try:
            require(len(matches) == 1, "产物缺失、已过期或重名。")
            ensure(job, target, matches[0], config)
            print(f"#{run} {target} · 密文已归档", flush=True)
        except Exception as exc:
            fail(run, target, exc)
            failures += 1
    if not initial and missing and state != "in_progress" and not failures:
        # Avoid polling old failed / expired runs every few minutes.
        now = int(time.time())
        first = archive.read_json(retry)["first"] if retry.exists() else now
        backoff = 300 if now - first < 3600 else 21600 if now - first < 7 * 86400 else 604800
        archive.write_json(retry, {"first": first, "at": now + backoff})
        if state == "success":
            print(f"#{run} 有安装包尚不可用，等待下次检查。", flush=True)
    return failures


def cleanup_staging():
    with archive.lock(archive.root()):
        for part in (archive.root() / "staging").iterdir():
            if re.fullmatch(r"(load-[a-z0-9_]{8}|delete-[0-9a-f]{32})", part.name):
                archive.private(part, True)
                shutil.rmtree(part)


def sync(*, initial=False):
    from rdgenerator.models import GithubRun

    cfg = archive.catalog()
    failures = 0
    with archive.lock(archive.root() / "staging", wait=False):
        cleanup_staging()
        if initial:
            runs = [int(k) for k in cfg["pinned"]]
        else:
            # Include new jobs even if the web process died immediately after saving the row.
            # Release the database cursor before making potentially slow HTTP calls.
            runs = list(GithubRun.objects.filter(
                pk__gt=cfg["after"], github_run_id__gt=0, status__startswith=PREFIX
            ).order_by("-id").values_list("github_run_id", flat=True))
        for run in runs:
            try:
                failures += sync_job(lookup(run), cfg, initial=initial)
            except Exception as exc:
                fail(run, "任务", exc)
                failures += 1
        archive.write_json(archive.root() / ("import.json" if initial else "last.json"),
                           {"time": int(time.time()), "errors": failures})
    return failures


def verify(pinned_only=False):
    cfg = archive.catalog()
    passed = total = 0
    if pinned_only:
        runs = [int(k) for k in cfg["pinned"]]
    else:
        runs = sorted({int(k) for k in cfg["pinned"]} |
                      {int(p.name) for p in (archive.root() / "packages").iterdir() if p.name.isdecimal()})
    for run in runs:
        job = lookup(run)
        outputs = check_job(job, cfg)
        for target in outputs:
            if not archive.pin(cfg, job, target) and not os.path.lexists(archive.folder(job, target)):
                continue
            total += 1
            try:
                image = archive.download(job, target)
                require(image is not None, "没有本地副本。")
                with image:
                    info = archive.record(job, target, cfg)
                    print(f"#{run} {target} · OK · {info['size']/MIB:.2f} MiB · {info['sha256'][:12]}", flush=True)
                passed += 1
            except Exception as exc:
                fail(run, target, exc)
    print(f"本地解密与 SHA-256 复核 {passed}/{total}", flush=True)
    return passed, total


def main():
    import django

    os.umask(0o077)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rdgen.intel_settings")
    django.setup()
    parser = argparse.ArgumentParser(description="RDGen archive worker")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        passed, total = verify()
        return int(passed != total)
    return int(bool(sync()))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BlockingIOError:
        print("已有归档任务运行中。")
    except Exception as exc:
        print("归档服务异常。", type(exc).__name__)
        sys.exit(1)
