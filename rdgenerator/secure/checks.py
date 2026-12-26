"""Offline tests. Use manage.py test rdgenerator.secure.checks with intel_settings."""

import base64
import io
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
import zipfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.exceptions import InvalidTag
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from rdgenerator.models import GithubRun

from . import art, github
from .client import CATALOG, DEFAULTS, OPTIONS, PERMISSIONS, PINS, TARGETS, apply_config, validate
from .forms import IntelForm
from .packages import OUTPUTS
from .seal import open_image, seal_request

REPO = "sample/rdgen"
RUN_ID = 123456
FIELDS = dict(
    DEFAULTS,
    app_name="PrivateClient",
    platform="macos",
    auto_close="Y",
    lan_discovery="N",
    id_server="id.example.test:21116",
    public_key=base64.b64encode(bytes(range(32))).decode(),
    api_server="https://api.example.test",
    relay_server="relay.example.test:21117",
    language="zh-cn",
    view_style="adaptive",
    image_quality="low",
    direction="incoming",
    clipboard="N",
    file_transfer="N",
    idle_minutes="15",
    default_settings="enable-abr=Y;show-remote-cursor=Y",
    override_settings="theme=light;enable-lan-discovery=N;show-quality-monitor=Y",
)
MARKER = b"simulated private disk image; not an actual Mac build"


def zipped(data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(github.PAYLOAD, data)
    return out.getvalue()


def response(value):
    result = MagicMock(status_code=200)
    result.json.return_value = value
    result.__enter__.return_value = result
    return result


@override_settings(
    RDGEN_REPO=REPO,
    RDGEN_BUILD_KEY=secrets.token_hex(32),
    GHBEARER="github_pat_" + secrets.token_hex(24),
)
class PrivateBuildTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="operator")
        self.client.force_login(self.admin)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "rdgen-intel"
        self.work.mkdir()
        self.event = self.root / "event.json"
        self.key = settings.RDGEN_BUILD_KEY
        for name in (
            "runner.mjs",
            "outputs.json",
            "client.py",
            "catalog.py",
            "branding.py",
        ):
            shutil.copy(Path(__file__).with_name(name), self.work / name)
        # Only replace build.py and DMG packaging on Linux. Real validation, source patch,
        # Node encryption, Python decryption and HTTP download views are exercised.
        cfg = self.root / "libs/hbb_common/src/config.rs"
        cfg.parent.mkdir(parents=True)
        tables = (
            "DEFAULT_SETTINGS",
            "OVERWRITE_SETTINGS",
            "BUILTIN_SETTINGS",
            "HARD_SETTINGS",
            "DEFAULT_LOCAL_SETTINGS",
            "OVERWRITE_LOCAL_SETTINGS",
            "DEFAULT_DISPLAY_SETTINGS",
            "OVERWRITE_DISPLAY_SETTINGS",
        )
        cfg.write_text(
            "\n".join(
                f"pub static ref {t}: RwLock<HashMap<String, String>> = Default::default();" for t in tables
            )
            + '\npub static ref PROD_RENDEZVOUS_SERVER: RwLock<String> = RwLock::new("".to_owned());\n'
            'pub const RENDEZVOUS_SERVERS: &[&str] = &["rs-ny.rustdesk.com"];\n'
            'pub const RS_PUB_KEY: &str = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw=";\n'
            'pub const RENDEZVOUS_PORT: i32 = 21116;\npub const RELAY_PORT: i32 = 21117;\n'
            'pub const WS_RENDEZVOUS_PORT: i32 = 21118;\npub const WS_RELAY_PORT: i32 = 21119;\n'
        )
        (self.root / "src").mkdir()
        (self.root / "src/common.rs").write_text(
            'let s0 = get_custom_rendezvous_server(custom);\n    if !s0.is_empty() {\n    }\n'
            '    "https://admin.rustdesk.com".to_owned()\n'
        )
        (self.root / "src/rendezvous_mediator.rs").write_text(
            'let mut relay_server = Config::get_option("relay-server");\n'
            'if relay_server.is_empty() { relay_server = provided_by_rendezvous_server; }\n'
        )
        (self.root / "build.py").write_text(
            'import os\nassert "RDGEN_BUILD_KEY" not in os.environ\n'
            'print(open("libs/hbb_common/src/config.rs").read())\n'
        )
        self.plain = MARKER + secrets.token_bytes(1024 * 1024 + 15)
        (self.root / "fake.bin").write_bytes(self.plain)
        (self.work / "package.sh").write_text(
            'set -eu\necho "$APP_NAME" >&2\ncp fake.bin "$PRIVATE_DIR/client.dmg"\n'
        )

    def run_step(self, step, token, *, key=None, ok=True, target="macos", ver="1.5.5"):
        self.event.write_text(json.dumps({"inputs": {"encrypted_request": token}}))
        env = {
            "PATH": os.environ["PATH"],
            "RUNNER_TEMP": str(self.root),
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_RUN_ID": str(RUN_ID),
            "GITHUB_REF": "refs/heads/master",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_EVENT_PATH": str(self.event),
        }
        env.update(
            RDGEN_TARGET=target,
            RDGEN_REF=PINS[ver],
            GITHUB_OUTPUT=str(self.root / "outputs"),
        )
        if step in ("unlock", "plan"):
            env["RDGEN_BUILD_KEY"] = self.key if key is None else key
        p = subprocess.run(
            ["node", str(self.work / "runner.mjs"), step],
            cwd=self.root,
            env=env,
            check=False,
            capture_output=True,
            timeout=20,
        )
        logs = p.stdout + p.stderr
        for value in (
            self.key,
            token,
            FIELDS["app_name"],
            FIELDS["id_server"],
            FIELDS["public_key"],
            FIELDS["api_server"],
        ):
            self.assertNotIn(value.encode(), logs)
        self.assertEqual(p.returncode == 0, ok, logs[:150])

    def make_image(self, token):
        self.run_step("unlock", token)
        self.run_step("build", token)
        self.assertFalse((self.work / "job.keys").exists())
        self.assertFalse((self.work / "private").exists())
        data = (self.work / github.PAYLOAD).read_bytes()
        self.assertNotIn(MARKER, data)
        return data

    def test_admin_permissions_and_fallbacks(self):
        for url in ("/", "/jobs/123456/", "/jobs/123456/download/"):
            self.assertEqual(Client().get(url, secure=True).status_code, 302)
        self.assertEqual(self.client.get("/", secure=False).status_code, 301)
        self.assertContains(self.client.get("/", secure=True), "加密并提交构建")
        self.assertEqual(self.client.get("/api/generate", secure=True).status_code, 404)
        self.assertEqual(self.client.get("/jobs/123456/download/", secure=True).status_code, 404)
        other = get_user_model().objects.create_user(username="not-an-admin", is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get("/", secure=True).status_code, 302)

    def test_real_login_and_logout(self):
        self.client.logout()
        password = secrets.token_urlsafe(24)
        self.admin.set_password(password)
        self.admin.save()
        page = self.client.post(
            "/login/",
            {"username": self.admin.username, "password": password, "next": "/"},
            secure=True,
        )
        self.assertEqual(page.status_code, 302)
        self.assertTrue(self.client.cookies[settings.SESSION_COOKIE_NAME]["secure"])
        resp = self.client.get("/", secure=True)
        self.assertContains(resp, "加密并提交构建")
        self.assertNotContains(resp, settings.RDGEN_BUILD_KEY)
        self.assertNotContains(resp, settings.GHBEARER)
        response = self.client.post("/logout/", secure=True)
        self.assertRedirects(response, "/login/", fetch_redirect_response=False)
        login = self.client.get(response.url, secure=True)
        self.assertContains(login, 'id="login-form"')
        self.assertNotContains(login, "重新登录")
        self.assertFalse(login.wsgi_request.user.is_authenticated)
        self.assertRedirects(
            self.client.get("/", secure=True),
            "/login/?next=/",
            fetch_redirect_response=False,
        )

    def test_logout_requires_post_and_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.admin)
        self.assertEqual(c.get("/logout/", secure=True).status_code, 405)
        self.assertEqual(c.post("/logout/", secure=True).status_code, 403)
        self.assertEqual(c.get("/", secure=True).status_code, 200)
        response = c.post(
            "/logout/",
            {"next": "https://other.example.test/"},
            secure=True,
            HTTP_ORIGIN="https://testserver",
            HTTP_X_CSRFTOKEN=c.cookies[settings.CSRF_COOKIE_NAME].value,
        )
        self.assertRedirects(response, "/login/", fetch_redirect_response=False)

    def test_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.admin)
        self.assertEqual(c.post("/", FIELDS, secure=True).status_code, 403)
        c.get("/", secure=True)
        with patch.object(github, "dispatch", return_value=(secrets.token_hex(32), RUN_ID)):
            r = c.post(
                "/",
                FIELDS,
                secure=True,
                HTTP_ORIGIN="https://testserver",
                HTTP_X_CSRFTOKEN=c.cookies[settings.CSRF_COOKIE_NAME].value,
            )
        self.assertEqual(r.status_code, 302)

    def test_reference_initials(self):
        form = IntelForm()
        for f in form.fields.values():
            choices = dict(getattr(f, "choices", []))
            self.assertNotIn("keep", choices)
            if set(choices) == {"Y", "N"}:
                self.assertEqual(set(choices.values()), {"允许", "禁止"})
        self.assertEqual(form.initial["platform"], "windows")
        self.assertEqual(form.initial["version"], "1.5.5")
        self.assertEqual(form.initial["app_name"], "")
        self.assertEqual(form.initial["theme"], "system")
        self.assertEqual(form.initial["view_style"], "original")
        self.assertEqual(form.initial["image_quality"], "balanced")
        self.assertEqual(form.initial["language"], "default")
        self.assertEqual(dict(form.fields["no_update"].choices)["N"], "允许")
        self.assertEqual(dict(form.fields["disable_settings"].choices)["N"], "允许")
        self.assertEqual(dict(form.fields["disable_installation"].choices)["N"], "允许")
        page = self.client.get("/", secure=True)
        self.assertNotContains(page, '<option value="keep"')
        self.assertContains(page, "Fix connection delay when using third-party API")
        self.assertNotContains(page, 'name="delayFix"')
        self.assertNotContains(page, "沿用客户端设置")
        with self.assertRaises(ValueError):
            validate({"delayFix": "Y"})

    def test_new_profile_defaults_are_editable_and_never_forced(self):
        rules = (
            "enable-udp-punch=Y\nenable-webrtc=Y\n"
            "allow-websocket=N\nshow-quality-monitor=Y\ntemporary-password-length=8"
        )
        page = self.client.get("/", secure=True)
        initial = page.context_data["form"].initial
        self.assertEqual(initial["default_settings"], rules)
        self.assertEqual(initial["override_settings"], "")
        self.assertContains(page, rules)
        self.assertContains(page, 'id="fill-defaults"')
        expected = {
            "LOCAL_SETTINGS": {"enable-udp-punch": "Y", "enable-webrtc": "Y"},
            "DISPLAY_SETTINGS": {"show_quality_monitor": "Y"},
            "SETTINGS": {"allow-websocket": "N", "temporary-password-length": "8"},
        }
        for target in TARGETS:
            for version in PINS:
                _, maps = validate(dict(initial, platform=target, version=version))
                self.assertEqual(maps["DEFAULT_LOCAL_SETTINGS"], expected["LOCAL_SETTINGS"])
                for group, items in expected.items():
                    for key, value in items.items():
                        self.assertEqual(maps["DEFAULT_" + group][key], value)
                        self.assertNotIn(key, maps.get("OVERWRITE_" + group, {}))
        choices = IntelForm(dict(initial, language="en", theme="dark"))
        self.assertTrue(choices.is_valid(), choices.errors)
        self.assertEqual(choices.cleaned_data["default_settings"], rules)
        self.assertEqual(
            validate(choices.cleaned_data)[1]["DEFAULT_LOCAL_SETTINGS"],
            dict(expected["LOCAL_SETTINGS"], lang="en", theme="dark"),
        )
        edited = IntelForm(dict(initial, default_settings="enable-webrtc=N"))
        self.assertTrue(edited.is_valid(), edited.errors)
        self.assertEqual(validate(edited.cleaned_data)[1]["DEFAULT_LOCAL_SETTINGS"], {"enable-webrtc": "N"})
        cleared = IntelForm(dict(initial, default_settings=""))
        self.assertTrue(cleared.is_valid(), cleared.errors)
        self.assertEqual(validate(cleared.cleaned_data)[1], validate({})[1])
        bad = self.client.post("/", dict(initial, default_settings="temporary-password-length=7"), secure=True)
        self.assertTrue(bad.context_data["form"].errors)
        self.assertContains(bad, "temporary-password-length=7")
        self.assertNotContains(bad, rules)

    def test_compiled_policy(self):
        app, profile = validate({})
        self.assertEqual(app, "RustDesk")
        self.assertEqual(profile["DEFAULT_SETTINGS"], {"verification-method": "use-both-passwords"})
        expected = {
            "approve-mode": "password-click",
            "direct-server": "N",
            "enable-lan-discovery": "Y",
            "allow-auto-disconnect": "N",
            "access-mode": "custom",
            "allow-remove-wallpaper": "Y",
        }
        expected.update({k: "N" if f == "remote_config" else "Y" for f, k in PERMISSIONS.items()})
        self.assertEqual(profile["OVERWRITE_SETTINGS"], expected)
        self.assertEqual(len(PERMISSIONS), 12)
        self.assertNotIn("HARD_SETTINGS", profile)
        for target in TARGETS:
            profile = validate({"platform": target})[1]["OVERWRITE_SETTINGS"]
            for k in ("enable-block-input", "enable-remote-printer"):
                self.assertEqual(k in profile, target.startswith("windows"))
            self.assertEqual(
                "allow-remove-wallpaper" in profile,
                target in ("linux", "windows", "windows-x86"),
            )
            self.assertEqual(profile["allow-remote-config-modification"], "N")
        for preset, choice in [("full", "Y"), ("view", "N")]:
            profile = validate({"permission_mode": preset})[1]["OVERWRITE_SETTINGS"]
            self.assertTrue(all(profile[k] == choice for k in PERMISSIONS.values()))

    def test_explicit_choices_and_stale_forms(self):
        data = dict(
            DEFAULTS,
            disable_installation="Y",
            disable_settings="Y",
            wallpaper="N",
            auto_close="Y",
            idle_minutes="19",
            terminal="N",
            direct_ip="Y",
            lan_discovery="N",
        )
        form = IntelForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        compiled = validate(form.cleaned_data)[1]
        self.assertEqual(
            compiled["HARD_SETTINGS"],
            {"disable-settings": "Y", "disable-installation": "Y"},
        )
        rules = compiled["OVERWRITE_SETTINGS"]
        for key, value in [
            ("auto-disconnect-timeout", "19"),
            ("allow-auto-disconnect", "Y"),
            ("enable-terminal", "N"),
            ("allow-remove-wallpaper", "N"),
            ("direct-server", "Y"),
            ("enable-lan-discovery", "N"),
        ]:
            self.assertEqual(rules[key], value)
        self.assertFalse(IntelForm(dict(data, idle_minutes="0")).is_valid())
        self.assertFalse(IntelForm(dict(data, permission_mode="keep")).is_valid())
        self.assertFalse(IntelForm(dict(data, keyboard="keep")).is_valid())
        self.assertFalse(IntelForm(dict(DEFAULTS, default_settings="enable-terminal=N")).is_valid())
        self.assertFalse(IntelForm(dict(DEFAULTS, override_settings="enable_keyboard=N")).is_valid())

    def test_validation(self):
        self.assertEqual(set(DEFAULTS), set(IntelForm().fields))
        self.assertEqual(len(CATALOG), 150)
        self.assertGreater(len(OPTIONS), 120)
        for name, field in IntelForm().fields.items():
            for value, _ in getattr(field, "choices", ()):
                data = dict(DEFAULTS, platform="windows")
                data[name] = value
                form = IntelForm(data)
                self.assertTrue(form.is_valid(), (name, value, form.errors))
        for invalid in (
            {"app_name": "bad/path"},
            {"config_name": "../bad"},
            {"config_name": "bad\r\nname"},
            {"idle_minutes": "65536"},
            {"public_key": "private"},
            {"id_server": "id.example.test"},
            {"api_server": "https://user:pass@example.test"},
            {"override_settings": "password=invalid"},
            {"platform": "macos", "default_settings": "allow-remove-wallpaper=Y"},
            {"default_settings": "theme=dark;theme=light"},
            {"keyboard": "true"},
            {"override_settings": "theme=$(invalid)"},
            {"foo": "invalid"},
        ):
            with self.assertRaises(ValueError):
                validate(invalid)

    def test_network_fields_use_embedded_endpoints_not_preferences(self):
        for platform in TARGETS:
            for direction in ("both", "incoming", "outgoing"):
                _, maps = validate(dict(FIELDS, platform=platform, direction=direction))
                for table in ("DEFAULT_SETTINGS", "OVERWRITE_SETTINGS"):
                    self.assertFalse({"custom-rendezvous-server", "key", "api-server", "relay-server"} & maps[table].keys())
                self.assertNotIn("hide-server-settings", maps["BUILTIN_SETTINGS"])
                self.assertNotIn("hide-network-settings", maps["BUILTIN_SETTINGS"])

    def test_embedded_custom_ports_and_announced_relay(self):
        fields = dict(FIELDS, id_server="id.example.test", server_port="23116", api_server=FIELDS["api_server"] + "/",
                      app_name="RustDesk", relay_server="", direction="both")
        mediator = self.root / "src/rendezvous_mediator.rs"
        original = mediator.read_bytes()
        with chdir(self.root):
            apply_config(fields)
        self.assertEqual(mediator.read_bytes(), original)
        cfg = (self.root / "libs/hbb_common/src/config.rs").read_text()
        self.assertIn('&["id.example.test"]', cfg)
        self.assertIn('"id.example.test:23116"', cfg)
        self.assertIn(f'RS_PUB_KEY: &str = "{FIELDS["public_key"]}";', cfg)
        for n, name in enumerate(("RENDEZVOUS", "RELAY", "WS_RENDEZVOUS", "WS_RELAY")):
            self.assertIn(f"{name}_PORT: i32 = {23116+n};", cfg)
        common = (self.root / "src/common.rs").read_text()
        self.assertIn('"https://api.example.test".to_owned()', common)
        self.assertIn('s0 != "id.example.test:23116"', common)

    def test_bad_server_block_is_rejected_before_patch(self):
        for bad in ({"server_port": "21119"}, {"id_server": "test:65533"}, {"id_server": "test:2"},
                    {"id_server": "test\nabc"}, {"default_settings": "relay-server=other.test:21117"}):
            with self.assertRaises(ValueError):
                validate({**FIELDS, **bad})
        cfg = self.root / "libs/hbb_common/src/config.rs"
        original = cfg.read_bytes()
        (self.root / "src/common.rs").write_text("unexpected API layout")
        with chdir(self.root), self.assertRaises(ValueError):
            apply_config(FIELDS)
        self.assertEqual(cfg.read_bytes(), original)

    def test_catalog(self):
        for target in TARGETS:
            for version in PINS:
                _app, maps = validate(
                    {"platform": target, "version": version, "language": "zh-cn", "app_name": "Example"}
                )
                self.assertIn("zh-cn", str(maps))
                self.assertEqual(maps["BUILTIN_SETTINGS"]["hide-powered-by-me"], "Y")
        for field in [
            "hide-tray",
            "password",
            "allow-hide-cm",
            "allow-drm-capture",
            "default-connect-password",
        ]:
            with self.assertRaises(ValueError):
                validate({"default_settings": field + "=Y"})
        for target in ["windows", "windows-x86", "linux"]:
            self.assertEqual(
                validate({"platform": target, "wallpaper": "Y"})[1]["OVERWRITE_SETTINGS"][
                    "allow-remove-wallpaper"
                ],
                "Y",
            )
        with self.assertRaises(ValueError):
            validate({"platform": "macos", "override_settings": "allow-remove-wallpaper=Y"})
        with self.assertRaises(ValueError):
            validate(
                {
                    "platform": "windows",
                    "wallpaper": "N",
                    "override_settings": "allow-remove-wallpaper=Y",
                }
            )

    def test_upstream_package_names(self):
        formats = {
            "windows": [".exe", ".msi"],
            "windows-x86": [".exe"],
            "macos": ["-x86_64.dmg", "-aarch64.dmg"],
            "android": ["-aarch64.apk", "-x86_64.apk", "-armv7.apk"],
            "linux": [
                f"-{arch}.{extension}"
                for arch in ("x86_64", "aarch64")
                for extension in ("deb", "rpm", "AppImage", "flatpak")
            ]
            + ["-suse-x86_64.rpm", "-suse-aarch64.rpm", "-x86_64.pkg.tar.zst"],
        }
        self.assertEqual(formats.keys(), OUTPUTS.keys())
        for platform, suffixes in formats.items():
            self.assertCountEqual(OUTPUTS[platform].values(), suffixes)

    def test_download_headers_and_preview(self):
        preview = self.client.get("/", secure=True).context_data["ui"]["download_suffixes"]
        self.assertEqual(preview, {key: list(files.values()) for key, files in OUTPUTS.items()})
        run = RUN_ID
        for config, app, stem in (
            ("Office_1", "Demo", "Office_1"),
            ("", "Demo", "Demo"),
            ("", "", "RustDesk"),
        ):
            for platform, files in OUTPUTS.items():
                run += 1
                form = dict(DEFAULTS, platform=platform, config_name=config, app_name=app)
                with patch.object(github, "dispatch", return_value=(secrets.token_hex(32), run)):
                    start = self.client.post("/", form, secure=True)
                    self.assertEqual(start.url, f"/jobs/{run}/")
                with (
                    patch.object(github, "status", return_value="success"),
                    patch.object(
                        github,
                        "available",
                        return_value={"client-sealed-" + k for k in files},
                    ),
                ):
                    page = self.client.get(start.url, secure=True)
                self.assertContains(page, f"#{run}")
                for variant, suffix in files.items():
                    name = stem + suffix
                    self.assertContains(page, name)
                    selected = variant if len(files) > 1 else None
                    url = start.url + "download/" + (selected + "/" if selected else "")
                    self.assertContains(page, url)
                    with patch.object(github, "download", return_value=io.BytesIO(MARKER)) as download:
                        result = self.client.get(url, secure=True)
                    job, actual = download.call_args.args
                    self.assertEqual((job.github_run_id, actual), (run, selected))
                    self.assertEqual(result["Content-Disposition"], f'attachment; filename="{name}"')
                    self.assertEqual(b"".join(result.streaming_content), MARKER)
                    result.close()
                self.assertEqual(
                    self.client.get(start.url + "download/invalid/", secure=True).status_code,
                    404,
                )

    def test_old_one_file_linux(self):
        GithubRun.objects.create(uuid="a" * 64, status="sealed-v2:linux:1.5.5:Demo", github_run_id=RUN_ID)
        with (
            patch.object(github, "status", return_value="success"),
            patch.object(github, "available", return_value={"client-sealed-linux"}),
        ):
            r = self.client.get(f"/jobs/{RUN_ID}/", secure=True)
        self.assertContains(r, "Demo-x86_64.deb")
        self.assertNotContains(r, "部分完成")
        self.assertNotContains(r, ".rpm")

    def test_partial_linux_delivery(self):
        GithubRun.objects.create(uuid="a" * 64, status="sealed-v3:linux:1.5.5:Demo", github_run_id=RUN_ID)
        names = {
            "client-sealed-linux",
            "client-sealed-linux-arm64-suse",
            "client-sealed-windows",
        }
        for state in ("in_progress", "failure"):
            with (
                patch.object(github, "status", return_value=state),
                patch.object(github, "available", return_value=names),
            ):
                r = self.client.get(f"/jobs/{RUN_ID}/", secure=True)
            self.assertContains(r, "2 / 11")
            self.assertContains(r, "Demo-suse-aarch64.rpm")
            self.assertContains(r, "Demo-x86_64.deb")
            self.assertContains(r, "正在构建" if state == "in_progress" else "部分完成")
            self.assertNotContains(r, "download/linux-arm64-rpm/")
            self.assertNotContains(r, ".exe")
            self.assertEqual(
                self.client.get(f"/jobs/{RUN_ID}/download/windows/", secure=True).status_code,
                404,
            )

    def test_android_abis_and_windows_x86(self):
        (self.work / "portable.py").write_text(
            "import os,sys,pathlib\n"
            '(pathlib.Path(os.environ["PRIVATE_DIR"])/"client.bin").write_bytes(sys.argv[1].encode())\n'
        )
        manifest = self.root / "flutter/android/app/src/main/AndroidManifest.xml"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('android:label="RustDesk"')
        config = self.root / "libs/hbb_common/src/config.rs"
        original = config.read_bytes()
        for platform in ("android", "windows-x86"):
            salt, token = seal_request(dict(DEFAULTS, platform=platform), self.key, REPO)
            for variant in OUTPUTS[platform]:
                config.write_bytes(original)
                self.run_step("unlock", token, target=variant)
                self.run_step("build", token, target=variant)
                blob = self.work / github.PAYLOAD
                data = blob.read_bytes()
                blob.unlink()
                with open_image(io.BytesIO(data), len(data), self.key, REPO, salt, RUN_ID, variant) as f:
                    self.assertEqual(f.read(), variant.encode())

    def test_all_build_plans_and_linux_repackaging(self):
        (self.work / "portable.py").write_text(
            'import os,shutil,sys\nshutil.copyfile("fake.bin",os.path.join(os.environ["PRIVATE_DIR"],"client.msi" if sys.argv[1]=="windows-msi" else "client.bin"))\n'
        )
        (self.work / "linux.py").write_text(
            'import os,sys,pathlib\nd=pathlib.Path(os.environ["PRIVATE_DIR"])\n'
            'data=(d/"input.deb").read_bytes()\nassert data==pathlib.Path("fake.bin").read_bytes()\n'
            '(d/"client.bin").write_bytes(data+sys.argv[2].encode())\n'
        )
        for platform, expected in OUTPUTS.items():
            salt, token = seal_request(dict(DEFAULTS, platform=platform), self.key, REPO)
            self.run_step("plan", token)
            plan = dict(line.split("=", 1) for line in (self.root / "outputs").read_text().splitlines())
            builds = json.loads(plan["matrix"])["include"]
            extra = json.loads(plan["packages"])["include"]
            bridges = json.loads(plan["bridges"])["include"]
            self.assertEqual(
                [m["platform"] for m in bridges],
                list(dict.fromkeys(m["bridgeId"] for m in builds)),
            )
            generated = [job["platform"] for job in builds + extra]
            if platform == "windows":
                generated.append("windows-msi")
            self.assertCountEqual(generated, expected)
            if platform != "linux":
                continue
            self.assertEqual([b["os"] for b in builds], ["ubuntu-22.04", "ubuntu-22.04-arm"])
            blob = self.work / github.PAYLOAD
            deliveries = {}
            config = self.root / "libs/hbb_common/src/config.rs"
            original = config.read_bytes()
            (self.work / "input").mkdir()
            for job in builds + extra:
                config.write_bytes(original)  # each runner gets its own checkout
                target = job["platform"]
                if "source" in job:
                    (self.work / "input" / github.PAYLOAD).write_bytes(deliveries[job["source"]])
                self.run_step("unlock", token, target=target)
                self.run_step("build", token, target=target)
                payload = deliveries[target] = blob.read_bytes()
                blob.unlink()
                with open_image(
                    io.BytesIO(payload),
                    len(payload),
                    self.key,
                    REPO,
                    salt,
                    RUN_ID,
                    target,
                ) as f:
                    self.assertEqual(f.read(), self.plain + job.get("format", "").encode())
                self.assertNotIn(MARKER, payload)
            (self.work / "input" / github.PAYLOAD).write_bytes(deliveries["linux"])
            self.run_step("unlock", token, target="linux-arm64-suse")
            self.run_step("build", token, target="linux-arm64-suse", ok=False)
            self.assertFalse(blob.exists())

    def test_original_intel_download(self):
        GithubRun.objects.create(uuid="a" * 64, status="intel-sealed-v1", github_run_id=RUN_ID)
        with patch.object(github, "download", return_value=io.BytesIO(MARKER)):
            response = self.client.get(f"/jobs/{RUN_ID}/download/", secure=True)
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="Intel-Mac-x86_64.dmg"',
        )
        response.close()

    def test_non_mac_archive(self):
        (self.work / "portable.py").write_text(
            'import os,shutil,sys\nshutil.copyfile("fake.bin",os.path.join(os.environ["PRIVATE_DIR"],"client.msi" if sys.argv[1]=="windows-msi" else "client.bin"))\n'
        )
        fields = dict(DEFAULTS, platform="windows", version="1.5.3", wallpaper="Y")
        salt, token = seal_request(fields, self.key, REPO)
        self.run_step("plan", token)
        outputs = (self.root / "outputs").read_text()
        self.assertIn("platform=windows", outputs)
        self.assertIn(PINS["1.5.3"], outputs)
        self.assertFalse((self.work / "job.keys").exists())
        self.run_step("unlock", token, ok=False)
        self.run_step("unlock", token, target="windows", ver="1.5.3")
        self.run_step("build", token, target="windows", ver="1.5.3")
        blob = (self.work / github.PAYLOAD).read_bytes()
        with open_image(io.BytesIO(blob), len(blob), self.key, REPO, salt, RUN_ID, "windows") as f:
            self.assertEqual(f.read(), self.plain)
        msi = (self.work / "msi" / github.PAYLOAD).read_bytes()
        with open_image(io.BytesIO(msi), len(msi), self.key, REPO, salt, RUN_ID, "windows-msi") as f:
            self.assertEqual(f.read(), self.plain)
        with self.assertRaises(InvalidTag):
            open_image(io.BytesIO(blob), len(blob), self.key, REPO, salt, RUN_ID, "linux")

    def test_macos_pair(self):
        salt, token = seal_request(dict(DEFAULTS, platform="macos"), self.key, REPO)
        self.run_step("plan", token)
        opts = dict(line.split("=", 1) for line in (self.root / "outputs").read_text().splitlines())
        jobs = json.loads(opts["matrix"])["include"]
        self.assertEqual(
            [(j["platform"], j["os"]) for j in jobs],
            [("macos", "macos-26-intel"), ("macos-arm64", "macos-26")],
        )
        mac = self.root / "flutter/macos"
        project = mac / "Runner.xcodeproj/project.pbxproj"
        project.parent.mkdir(parents=True)
        (mac / "Podfile").write_text("platform :osx, '10.14'\n")
        project.write_text("MACOSX_DEPLOYMENT_TARGET = 10.14;\n" * 2)
        (self.root / "Cargo.toml").write_text('osx_minimum_system_version = "10.14"\n')
        build_script = (
            "# MACOSX_DEPLOYMENT_TARGET=10.14 cargo build\n"
            "import os, sys\n"
            "arm = os.environ['RDGEN_TARGET'] == 'macos-arm64'\n"
            "assert ('--screencapturekit' in sys.argv) == arm\n"
        )
        cfg = self.root / "libs/hbb_common/src/config.rs"
        original = cfg.read_bytes()
        packages = {}
        for target, version in (("macos", "10.14"), ("macos-arm64", "12.3")):
            cfg.write_bytes(original)
            (self.root / "build.py").write_text(build_script)
            self.run_step("unlock", token, target=target)
            self.run_step("build", token, target=target)
            self.assertIn(
                f"MACOSX_DEPLOYMENT_TARGET={version} ",
                (self.root / "build.py").read_text(),
            )
            self.assertEqual((mac / "Podfile").read_text().strip(), f"platform :osx, '{version}'")
            self.assertEqual(project.read_text().count(f"MACOSX_DEPLOYMENT_TARGET = {version};"), 2)
            self.assertIn(
                f'osx_minimum_system_version = "{version}"',
                (self.root / "Cargo.toml").read_text(),
            )
            artifact = self.work / github.PAYLOAD
            data = artifact.read_bytes()
            artifact.unlink()
            packages[target] = data
            with open_image(io.BytesIO(data), len(data), self.key, REPO, salt, RUN_ID, target) as f:
                self.assertEqual(f.read(), self.plain)
        data = packages["macos-arm64"]
        with self.assertRaises(InvalidTag):
            open_image(io.BytesIO(data), len(data), self.key, REPO, salt, RUN_ID)
        GithubRun.objects.create(uuid=salt, status="sealed-v2:macos:1.5.5:Test", github_run_id=RUN_ID)
        with (
            patch.object(github, "status", return_value="success"),
            patch.object(
                github,
                "available",
                return_value={"client-sealed-" + k for k in packages},
            ),
        ):
            page = self.client.get("/jobs/123456/", secure=True)
            self.assertContains(page, "构建成功")
            self.assertContains(page, "/download/macos/")
            self.assertContains(page, "/download/macos-arm64/")
        with (
            patch.object(github, "status", return_value="failure"),
            patch.object(github, "available", return_value={"client-sealed-macos-arm64"}),
        ):
            page = self.client.get("/jobs/123456/", secure=True)
            self.assertContains(page, "/download/macos-arm64/")
            self.assertNotContains(page, "/download/macos/")
            self.assertContains(page, "Test-aarch64.dmg")
            self.assertNotContains(page, "Test-x86_64.dmg")
            self.assertEqual(
                self.client.get("/jobs/123456/download/linux/", secure=True).status_code,
                404,
            )

    def test_protected_art(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from django.core.files.uploadedfile import SimpleUploadedFile

        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with patch.object(art, "_directory", return_value=self.root):
            with self.assertRaises(ValueError):
                art.prepare({"iconfile": SimpleUploadedFile("bad.png", png[:-1])}, "windows")
            desc = art.prepare({"iconfile": SimpleUploadedFile("ok.png", png)}, "windows")
            remote = Client()
            self.assertEqual(remote.get("/build-assets/", secure=True).status_code, 404)
            kw = {"secure": True, "HTTP_AUTHORIZATION": "Bearer " + desc["token"]}
            r = remote.get("/build-assets/", **kw)
            self.assertEqual(r.status_code, 200)
            data = b"".join(r.streaming_content)
            self.assertNotIn(png, data)
            plain = AESGCM(bytes.fromhex(desc["key"])).decrypt(data[:12], data[12:], art.AAD)
            self.assertEqual(base64.b64decode(json.loads(plain)["icon"]), png)
            with patch("time.time", return_value=time.time() + art.TTL + 30):
                self.assertEqual(remote.get("/build-assets/", **kw).status_code, 404)

    def test_request_rejection(self):
        _, token = seal_request(FIELDS, self.key, REPO)
        self.assertNotEqual(token, seal_request(FIELDS, self.key, REPO)[1])
        self.assertEqual(len(token), len(seal_request(DEFAULTS, self.key, REPO)[1]))
        wrong = token[:200] + ("a" if token[200] != "a" else "b") + token[201:]
        with patch("time.time", return_value=time.time() - 22000):
            expired = seal_request(FIELDS, self.key, REPO)[1]
        for bad in (
            wrong,
            token[:-1],
            "SAMPLE_INVALID_INPUT_DO_NOT_ECHO",
            expired,
            seal_request(FIELDS, self.key, "different/repo")[1],
        ):
            self.run_step("unlock", bad, ok=False)
        for key in (secrets.token_hex(32), "", "bad-key"):
            self.run_step("unlock", token, key=key, ok=False)
        self.assertFalse((self.work / "job.keys").exists())

    def test_no_unverified_plaintext(self):
        salt, token = seal_request(dict(FIELDS, app_name="RustDesk"), self.key, REPO)
        data = self.make_image(token)
        broken = data[:23] + bytes([data[23] ^ 1]) + data[24:]
        for payload, key, run, request in [
            (broken, self.key, RUN_ID, salt),
            (data[:-1], self.key, RUN_ID, salt),
            (data, self.key, RUN_ID + 1, salt),
            (data, secrets.token_hex(32), RUN_ID, salt),
            (data, self.key, RUN_ID, secrets.token_hex(32)),
        ]:
            with self.assertRaises((InvalidTag, ValueError)):
                open_image(io.BytesIO(payload), len(payload), key, REPO, request, run)

    @patch("rdgenerator.secure.github.requests.request")
    def test_django_to_runner_and_back(self, api):
        api.return_value = response({"workflow_run_id": RUN_ID})
        data = dict(FIELDS, app_name="RustDesk")
        start = self.client.post("/", data, secure=True)
        self.assertEqual(start.status_code, 302)
        self.assertEqual(start.url, "/jobs/123456/")
        self.assertEqual(GithubRun.objects.count(), 1)
        wire = api.call_args.kwargs["json"]
        self.assertEqual(set(wire["inputs"]), {"encrypted_request"})
        for hidden in [data[k] for k in ("id_server", "public_key", "api_server", "relay_server")]:
            self.assertNotIn(hidden, json.dumps(wire))
        encrypted = self.make_image(wire["inputs"]["encrypted_request"])
        patched = (self.root / "libs/hbb_common/src/config.rs").read_text()
        self.assertIn('"relay.example.test:21117"', (self.root / "src/rendezvous_mediator.rs").read_text())
        for option in ("custom-rendezvous-server", "api-server", "relay-server", "key"):
            self.assertNotIn(f'("{option}".to_owned()', patched)
        builtins = next(line for line in patched.splitlines() if "ref BUILTIN_SETTINGS:" in line)
        self.assertIn('("hide-powered-by-me".to_owned(), "Y".to_owned())', builtins)
        for name in (
            "id.example.test",
            "zh-cn",
            "image_quality",
            "theme",
            "show_remote_cursor",
            "conn-type",
        ):
            self.assertIn(name, patched)
        success = response(
            {
                "id": RUN_ID,
                "path": ".github/workflows/intel-mac-dmg.yml",
                "event": "workflow_dispatch",
                "head_branch": "master",
                "conclusion": "success",
            }
        )
        listing = response(
            {
                "artifacts": [
                    {"name": "bridge-artifact", "id": 10},
                    {"name": github.ARTIFACT, "id": 11, "expired": False},
                ]
            }
        )
        storage = response(None)
        storage.status_code = 302
        storage.headers = {"Location": "https://sample.blob.core.windows.net/objects/dummy"}
        api.side_effect = [
            success,
            listing,
            success,
            listing,
            storage,
            success,
            listing,
            storage,
        ]
        self.assertContains(self.client.get(start.url, secure=True), "下载 Intel · x86_64 DMG")
        with patch("rdgenerator.secure.github.requests.Session") as session:
            storage_client = session.return_value.__enter__.return_value
            result = storage_client.get.return_value.__enter__.return_value
            result.status_code = 200
            result.iter_content.return_value = [zipped(encrypted)]
            r = self.client.get(start.url + "download/", secure=True)
            self.assertEqual(r.status_code, 200)
            self.assertIn("no-store", r["Cache-Control"])
            self.assertEqual(r["Content-Disposition"], 'attachment; filename="RustDesk-x86_64.dmg"')
            self.assertEqual(b"".join(r.streaming_content), self.plain)
            self.assertNotIn("headers", storage_client.get.call_args.kwargs)
            self.assertFalse(storage_client.get.call_args.kwargs["allow_redirects"])
            result.iter_content.return_value = [zipped(encrypted[:-1])]
            r = self.client.get(start.url + "download/", secure=True)
            self.assertEqual(r.status_code, 502)
            self.assertNotIn(MARKER, r.content)

    def test_github_fails_closed(self):
        for url in (
            "https://example.test",
            "http://example.blob.core.windows.net",
            "https://githubusercontent.com.evil.test",
        ):
            with self.assertRaises(github.BuildError):
                github._archive_to_file(url, io.BytesIO())
        with patch.object(github, "_api", return_value={}):
            with self.assertRaises(github.BuildError):
                github.dispatch(DEFAULTS)
            with self.assertRaises(github.BuildError):
                github.status(RUN_ID)
