"""One public filename per authenticated artifact. Never accept a name from the URL."""

import json
import re
from pathlib import Path

# Keep the order and spelling from rdgenerator.views._expected_files_for_platform.
# The sealed site does not load the legacy server or its optional dependencies.
OUTPUTS = json.loads(Path(__file__).with_name("outputs.json").read_text(encoding="utf-8"))
ORIGINAL = "intel-sealed-v1"
PREVIOUS = "sealed-v2:"
PREFIX = "sealed-v3:"
SUMMARY = {
    "windows": ("Windows · 64 位", "EXE 和 MSI"),
    "windows-x86": ("Windows · 32 位", "EXE"),
    "linux": ("Linux · x86_64 和 ARM64", "11 份安装包"),
    "android": ("Android · ARM64、x86_64 和 ARMv7", "3 份 APK"),
    "macos": ("macOS · Intel 和 Apple 芯片", "2 份 DMG"),
}
CAPTIONS = {
    "macos": "Intel · x86_64 DMG",
    "macos-arm64": "Apple 芯片 · ARM64 DMG",
    "windows": "64 位 EXE",
    "windows-msi": "64 位 MSI",
    "windows-x86": "32 位 EXE",
    "android": "ARM64 APK",
    "android-x64": "x86_64 APK",
    "android-armv7": "ARMv7 APK",
}


def caption(variant, suffix):
    if variant in CAPTIONS:
        return CAPTIONS[variant]
    arch, ext = suffix[1:].split(".", 1)
    name = {"pkg.tar.zst": "Arch Linux", "AppImage": "AppImage", "flatpak": "Flatpak"}.get(ext, ext.upper())
    if arch.startswith("suse-"):
        arch = arch[5:]
        name = "SUSE RPM"
    return f"{arch} · {name}"


def describe(status):
    if status == ORIGINAL:
        return "macos", "1.5.5", "Intel-Mac", {"macos": OUTPUTS["macos"]["macos"]}
    parts = status.split(":")
    if (
        len(parts) != 4
        or parts[0] + ":" not in (PREVIOUS, PREFIX)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", parts[3])
    ):
        raise ValueError("Unknown job")
    prefix, target, version, name = parts
    if target == "macos-arm64" and prefix + ":" == PREVIOUS:
        return target, version, name, {target: OUTPUTS["macos"][target]}
    if target not in OUTPUTS:
        raise ValueError("Unknown platform")
    outputs = OUTPUTS[target]
    if prefix + ":" == PREVIOUS and target != "macos":
        outputs = {target: outputs[target]}
    return target, version, name, outputs


def artifact(status, variant):
    return "intel-dmg-sealed" if status == ORIGINAL else "client-sealed-" + variant
