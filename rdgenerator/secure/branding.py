"""Apply only typed values to literal tokens. No shell interpolation of form data."""

import os
import subprocess
import sys
from pathlib import Path


def brand(d, app, replace):
    target = d["platform"]
    flutter = target != "windows-x86"
    desktop = "flutter/lib/desktop/pages/"
    mobile = "flutter/lib/mobile/pages/"
    sciter = "src/ui/index.tis"
    home = desktop + "desktop_home_page.dart"

    def optional(name, old, new):
        file = Path(name)
        if file.is_file() and old in file.read_text(encoding="utf-8"):
            replace(name, old, new)
            return 1
        return 0

    if target == "android":
        if d["android_id"]:
            replace(
                "flutter/android/app/build.gradle",
                'applicationId "com.carriez.flutter_hbb"',
                'applicationId "' + d["android_id"] + '"',
            )
        replace(
            "flutter/android/app/src/main/AndroidManifest.xml",
            'android:label="RustDesk"',
            f'android:label="{app}"',
        )
    if target == "linux" and app != "RustDesk":
        replace("res/rustdesk.desktop", "Name=RustDesk", "Name=" + app)
    if target == "windows" and app != "RustDesk":
        replace("flutter/windows/runner/Runner.rc", '"RustDesk"', f'"{app}"')
        optional("flutter/windows/runner/Runner.rc", '"RustDesk Remote Desktop"', f'"{app} Remote Desktop"')
    if d["company"]:
        changed = 0
        for name in [
            desktop + "desktop_setting_page.dart",
            sciter,
            "flutter/macos/Runner/Configs/AppInfo.xcconfig",
            "flutter/windows/runner/Runner.rc",
        ]:
            changed += optional(name, "Purslane Tech Pte. Ltd.", d["company"])
        if target == "android":
            replace(
                mobile + "settings_page.dart",
                "title: Text(translate('About RustDesk')),",
                "title: Text(translate('About RustDesk') + ' · " + d["company"] + "'),",
            )
        if not changed:
            raise ValueError("公司名称未写入。")
    if d["download_url"]:
        path = mobile + "connection_page.dart" if target == "android" else home if flutter else sciter
        replace(path, "https://rustdesk.com/download", d["download_url"])
    if d["site_url"]:
        base = d["site_url"].rstrip("/")
        changed = 0
        for name in [desktop + "desktop_setting_page.dart", mobile + "settings_page.dart", sciter]:
            for end in ("'", '"', "/'", "/privacy.html"):
                changed += optional(name, "https://rustdesk.com" + end, base + end)
        if not changed:
            raise ValueError("网站链接未写入。")
    if d["no_update"] == "Y":
        if not flutter:
            replace(sciter, "tmp = handler.get_software_update_url();", 'tmp = "";')
        elif target == "android":
            replace(mobile + "connection_page.dart", "return updateUrl.isEmpty", "return true")
        else:
            replace(home, "updateUrl.isNotEmpty", "false")

    def patch(name, values):
        script = Path(__file__).with_name(name + ".py")
        if not script.is_file():
            script = Path(__file__).resolve().parents[2] / ".github/patches" / script.name
        subprocess.run(
            [sys.executable, "-I", str(script)], env={**os.environ, **values}, check=True, capture_output=True
        )

    if d["x_offline"] == "Y":
        patch("xoffline", {})
    colors = {k: d[k] for k in ("themeColor", "themeSurfaceLight", "themeSurfaceDark", "themeMeColor")}
    if any(colors.values()):
        patch("themeColors", colors)
    work = Path(__file__).resolve().parent / "private"
    if (work / "icon.png").is_file() or (work / "logo.png").is_file():
        artwork(work, target)


def artwork(work, target):
    from PIL import Image

    if (work / "logo.png").is_file():
        with Image.open(work / "logo.png", formats=["PNG"]) as logo:
            logo.convert("RGBA").save("flutter/assets/logo.png")
    if not (work / "icon.png").is_file():
        return
    with Image.open(work / "icon.png", formats=["PNG"]) as raw:
        if raw.width != raw.height or raw.width > 2048:
            raise ValueError()
        src = raw.convert("RGBA")

    def png(path, size):
        src.resize((size, size), Image.Resampling.LANCZOS).save(path, format="PNG")

    png("res/icon.png", 256)
    png("res/mac-icon.png", 512)
    png("flutter/assets/icon.png", 96)
    for size, path in [(32, "32x32"), (64, "64x64"), (128, "128x128"), (256, "128x128@2x")]:
        png("res/" + path + ".png", size)
    if target.startswith("macos"):
        src.resize((1024, 1024)).save("flutter/macos/Runner/AppIcon.icns", format="ICNS")
    if target.startswith("windows"):
        for path in ("res/icon.ico", "res/tray-icon.ico", "flutter/windows/runner/resources/app_icon.ico"):
            src.resize((256, 256)).save(path, format="ICO")
    if target == "android":
        for dpi, size in zip(("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"), (48, 72, 96, 144, 192)):
            for f in Path("flutter/android/app/src/main/res/mipmap-" + dpi).glob("ic_launcher*.png"):
                png(f, round(size * 2.25) if "foreground" in f.name else size)
