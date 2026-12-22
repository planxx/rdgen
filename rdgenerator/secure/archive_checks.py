"""Archival integration tests with synthetic AES-GCM packages. No remote requests."""
import hashlib
import io
import os
import secrets
import tempfile
import time
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from rdgenerator.models import GithubRun

from . import archive as vault, archive_worker as worker, github
from .packages import OUTPUTS, PREFIX, PREVIOUS
from .seal import _material


@override_settings(RDGEN_BUILD_KEY=secrets.token_hex(32), RDGEN_REPO="example/project")
class ArchiveTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "archive"
        self.enterContext(patch.object(vault, "root", return_value=self.root))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.admin = get_user_model().objects.create_superuser(username="operator")
        self.client.force_login(self.admin)
        self.pinned = {}
        self.artifacts = {}
        self.data = {}
        self.clear = {}
        self.api = self.enterContext(patch.object(github, "_api", side_effect=self.fake))
        self.download = self.enterContext(patch.object(github, "_archive_to_file", side_effect=self.send))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch.object(worker.time, "sleep"))

    def fake(self, method, path, **options):
        self.assertEqual(method, "GET")
        i = int(path.split("/")[1])
        if path.startswith("artifacts/"):
            self.assertTrue(options["redirect"])
            return i
        if path.endswith("per_page=100"):
            return {"artifacts": self.artifacts[i]}
        return {"event": "workflow_dispatch", "head_branch": "master", "id": i,
                "path": ".github/workflows/intel-mac-dmg.yml", "conclusion": "success"}

    def send(self, i, out):
        out.write(self.data[i])
        out.seek(0)

    def fixture(self, platform="windows-x86", initial=True):
        run = 120000 + len(self.artifacts)
        salt = secrets.token_hex(32)
        marker = PREVIOUS if platform == "macos" else PREFIX
        GithubRun.objects.create(uuid=salt, status=f"{marker}{platform}:1.5.5:Sample", github_run_id=run)
        job = GithubRun.objects.get(github_run_id=run)
        items = self.artifacts[run] = []
        pins = {}
        for target, suffix in OUTPUTS[platform].items():
            purpose = (f"dmg/{run}" if target == "macos" else f"package/{target}/{run}")
            key, aad = _material(settings.RDGEN_BUILD_KEY, settings.RDGEN_REPO, bytes.fromhex(salt), purpose)
            nonce = os.urandom(12)
            plain = self.clear[run, target] = b"SYNTHETIC-PRIVATE-" + os.urandom(5000)
            payload = nonce + AESGCM(key).encrypt(nonce, plain, aad)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr("installer.enc", payload)
            uid = 233 + len(self.data)
            content = self.data[uid] = buf.getvalue()
            digest = "sha256:" + hashlib.sha256(content).hexdigest()
            pins[target] = {"sha256": hashlib.sha256(plain).hexdigest(), "id": uid, "commit": "a"*40,
                            "digest": digest, "bytes": len(content)}
            items.append({"id": uid, "name": "client-sealed-" + target, "size_in_bytes": len(content),
                          "expired": False, "digest": digest})
        if initial:
            self.pinned[str(run)] = pins
        return job

    def initial(self, platform="windows-x86"):
        job = self.fixture(platform)
        vault.initialize(job.pk, self.pinned)
        self.assertEqual(worker.sync(initial=True), 0)
        return job

    def test_old_and_new_jobs_all_output_formats_without_github(self):
        jobs = [self.fixture(p) for p in OUTPUTS]
        vault.initialize(jobs[-1].pk, self.pinned)
        self.assertEqual(worker.sync(initial=True), 0)
        self.assertEqual(worker.sync(initial=True), 0)
        self.assertEqual(self.download.call_count, 19)
        self.assertEqual(vault.retention(), 0)
        paths = list(self.root.rglob("installer.enc"))
        self.assertEqual(len(paths), 19)
        for path in paths:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(b"SYNTHETIC-PRIVATE", path.read_bytes())
        self.assertEqual(list((self.root / "staging").iterdir()), [])
        self.api.reset_mock()
        self.api.side_effect = AssertionError("no GitHub")
        self.assertEqual(worker.verify(), (19, 19))
        page = self.client.get("/archive/", secure=True)
        self.assertEqual(page.context_data["count"], 19)
        self.assertContains(page, "长期保护")
        for job in jobs:
            run = job.github_run_id
            url = f"/jobs/{run}/"
            self.assertContains(self.client.get(url, secure=True), "已归档")
            for target, suffix in OUTPUTS[job.status.split(":")[1]].items():
                view = self.client.get(url + f"download/{target}/", secure=True)
                self.assertEqual(view.status_code, 200)
                self.assertEqual(view["Content-Disposition"], f'attachment; filename="Sample{suffix}"')
                self.assertEqual(b"".join(view.streaming_content), self.clear[run, target])
                self.assertIn("no-store", view["Cache-Control"])
                view.close()
        self.api.assert_not_called()

    def test_retry_after_network_error_without_duplicate(self):
        job = self.fixture("android")
        vault.initialize(job.pk, self.pinned)
        first = self.artifacts[job.github_run_id][0]["id"]
        def flaky(i, out):
            if i == first:
                raise github.BuildError("private")
            return self.send(i, out)
        self.download.side_effect = flaky
        self.assertEqual(worker.sync(initial=True), 1)
        self.assertEqual(len(vault.inventory(job)), 2)
        self.assertEqual(len(list(self.root.rglob("installer.enc"))), 2)
        self.download.side_effect = self.send
        self.download.reset_mock()
        self.assertEqual(worker.sync(initial=True), 0)
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(worker.verify(), (3, 3))

    def test_wrong_hash_and_wrong_artifact_never_committed(self):
        job = self.fixture("windows")
        pins = self.pinned[str(job.github_run_id)]
        pins["windows"]["id"] += 1
        pins["windows-msi"]["sha256"] = "0" * 64
        vault.initialize(job.pk, self.pinned)
        self.assertEqual(worker.sync(initial=True), 2)
        self.assertEqual(len(list(self.root.rglob("installer.enc"))), 0)

    def test_bad_zip_digest(self):
        job = self.fixture()
        vault.initialize(job.pk, self.pinned)
        self.data[233] = self.data[233][:-1] + b"Z"
        self.assertEqual(worker.sync(initial=True), 1)
        self.assertFalse(vault.inventory(job))

    def test_timer_cleanup_skips_initial_and_does_not_restore(self):
        original = self.initial()
        job = self.fixture(initial=False)
        self.assertEqual(worker.sync(), 0)
        self.assertEqual(worker.verify(), (2, 2))
        future = time.time() + 365 * 86400
        with patch.object(vault.time, "time", return_value=future):
            self.assertFalse(worker.sync())
            self.assertEqual(worker.verify(), (2, 2))
            vault.set_retention(30)
            self.assertFalse(vault.remove(original, "windows-x86", automatic=True))
            self.assertFalse(worker.sync())
            self.assertFalse(worker.sync())
            self.assertFalse(vault.inventory(job))
            self.assertEqual(len(vault.inventory(original)), 1)
            self.assertEqual(self.download.call_count, 2)

    def test_corruption_never_serves_bytes_or_falls_back(self):
        job = self.initial()
        path = vault.folder(job, "windows-x86") / "installer.enc"
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(vault.ArchiveError):
            vault.download(job, "windows-x86")
        self.api.reset_mock()
        page = self.client.get(f"/jobs/{job.github_run_id}/download/", secure=True)
        self.assertEqual(page.status_code, 502)
        self.assertNotIn("Content-Disposition", page)
        self.api.assert_not_called()
        self.assertEqual(worker.verify(), (0, 1))

    def test_permissions_delete_confirm_csrf_and_tombstone(self):
        job = self.initial()
        run = job.github_run_id
        url = f"/archive/{run}/windows-x86/remove/"
        user = get_user_model().objects.create_user("reader", is_staff=True)
        for login in (None, user):
            c = Client()
            if login:
                c.force_login(login)
            for route in ("/archive/", f"/jobs/{run}/download/", url):
                self.assertEqual(c.get(route, secure=True).status_code, 302)
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.admin)
        self.assertEqual(c.post(url, {}, secure=True).status_code, 403)
        self.assertEqual(c.post("/archive/retention/", {"days": 30}, secure=True).status_code, 403)
        self.assertEqual(self.client.get(url, secure=True).status_code, 405)
        self.assertEqual(self.client.post(url, {"confirm": run}, secure=True).status_code, 400)
        digest = vault.record(job, "windows-x86")["sha256"]
        for i in [run+1,run]:
            result = self.client.post(url, {"confirm":i,"sha256":digest}, secure=True)
            self.assertEqual(result.status_code, 302 if i == run else 400)
        self.assertFalse(vault.inventory(job))
        self.assertEqual(worker.sync(initial=True), 0)
        self.assertFalse(vault.inventory(job))
        self.assertEqual(self.download.call_count, 1)
        self.assertTrue(GithubRun.objects.filter(pk=job.pk).exists())

    def test_bad_policy_and_lookup(self):
        self.initial()
        for payload in [{"days":"7"}, {"days":"-1","confirm":"yes"}, {"days":"5","confirm":"yes"}]:
            self.assertEqual(self.client.post("/archive/retention/",payload,secure=True).status_code,400)
        self.assertEqual(vault.retention(),0)
        self.assertEqual(self.client.post("/archive/retention/",{"days":30,"confirm":"yes"},secure=True).status_code,302)
        self.assertEqual(vault.retention(),30)
        self.assertEqual(self.client.get("/archive/?q=Sample",secure=True).context_data["count"],1)
        self.assertEqual(self.client.get("/archive/?q=abc",secure=True).context_data["count"],0)
        self.assertEqual(self.client.get("/jobs/120000/download/not-real/",secure=True).status_code,404)

    def test_partial_remote_and_lock(self):
        job = self.initial("android")
        self.assertEqual(len(vault.inventory(job)),3)
        fresh = self.fixture("android", initial=False)
        item=self.artifacts[fresh.github_run_id].pop()
        self.assertEqual(worker.sync(),0)
        self.assertEqual(len(vault.inventory(fresh)),2)
        self.artifacts[fresh.github_run_id].append(item)
        with patch.object(vault.time, "time", return_value=time.time()+600):
            self.assertEqual(worker.sync(),0)
        self.assertEqual(len(vault.inventory(fresh)),3)
        with vault.lock(self.root/"staging"):
            with self.assertRaises(BlockingIOError):
                worker.sync()
