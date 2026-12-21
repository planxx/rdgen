"""Repackage one verified Linux DEB in an isolated Actions job using RustDesk recipes."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portable import call, single, verify_elf


def extract(deb, arch, out):
    # Do not run package maintainer scripts or execute a file from the payload.
    expected = "arm64" if arch == "aarch64" else "amd64"
    for field, value in (("Architecture", expected), ("Package", "rustdesk")):
        if subprocess.check_output(["dpkg-deb", "-f", deb, field], text=True).strip() != value:
            raise ValueError("Unexpected DEB metadata")
    call("dpkg-deb", "-x", deb, out)
    bundle = out / "usr/share/rustdesk"
    for binary in ("rustdesk", "lib/librustdesk.so"):
        with (bundle / binary).open("rb") as f:
            verify_elf(f, 183 if arch == "aarch64" else 62)
    return bundle


def recipe_tree(root, bundle, arch):
    # RPM and PKGBUILD expect the original Flutter bundle, not a nested DEB.
    flavor = "arm64" if arch == "aarch64" else "x64"
    tree = Path("packaging").resolve()
    target = tree / "flutter/build/linux" / flavor / "release/bundle"
    target.parent.mkdir(parents=True)
    shutil.copytree(bundle, target, symlinks=True)
    # Reinstall the native service and desktop entries from the matching recipes.
    if (target / "files").is_dir():
        shutil.rmtree(target / "files")
    drm = root / "usr/lib/rustdesk"
    if drm.is_dir():
        shutil.copytree(drm, tree / "third_party/libdrmtap/build-pkg", symlinks=True)
    res = tree / "res"
    res.mkdir()
    for name in (
        "rustdesk.service",
        "PKGBUILD",
        "pacman_install",
        "rpm-flutter.spec",
        "rpm-flutter-suse.spec",
    ):
        shutil.copyfile(Path("res") / name, res / name)
    for desktop in ("rustdesk.desktop", "rustdesk-link.desktop"):
        shutil.copyfile(root / "usr/share/applications" / desktop, res / desktop)
    icons = root / "usr/share/icons/hicolor"
    shutil.copyfile(icons / "256x256/apps/rustdesk.png", res / "128x128@2x.png")
    shutil.copyfile(icons / "scalable/apps/rustdesk.svg", res / "scalable.svg")
    return tree


def rpm(tree, arch, suse):
    spec = tree / "res" / ("rpm-flutter-suse.spec" if suse else "rpm-flutter.spec")
    if arch == "aarch64":
        spec.write_text(spec.read_text().replace("linux/x64/", "linux/arm64/"))
    top = tree / "rpmbuild"
    os.environ["HBB"] = str(tree)
    call("rpmbuild", "--define", f"_topdir {top}", "--target", arch, "-bb", spec)
    package = single(f"packaging/rpmbuild/RPMS/{arch}/rustdesk-*.rpm")
    if subprocess.check_output(["rpm", "-qp", "--qf", "%{ARCH}", package], text=True) != arch:
        raise ValueError("Wrong RPM architecture")
    listing = subprocess.check_output(["rpm", "-qlp", package], text=True).splitlines()
    if "/usr/share/rustdesk/rustdesk" not in listing:
        raise ValueError("Missing RPM content")
    return package


def arch_linux(tree):
    # Only the package staging directory is mounted. No token, job keys, or network.
    call(
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-e",
        "HOME=/tmp",
        "-e",
        "HBB=/work",
        "-e",
        "FLUTTER=1",
        "-v",
        f"{tree}:/work",
        "-w",
        "/work/res",
        "archlinux/archlinux:base-devel",
        "makepkg",
        "--nodeps",
        "--noconfirm",
        "--force",
    )
    # Modern makepkg also emits rustdesk-debug. Keep the sole main package
    # for the numbered RustDesk versions, then check its internal identity.
    package = single("packaging/res/rustdesk-[0-9]*-x86_64.pkg.tar.zst")
    listing = subprocess.check_output(["tar", "--zstd", "-tf", package], text=True).splitlines()
    required = {".PKGINFO", "usr/share/rustdesk/rustdesk", "usr/share/rustdesk/lib/librustdesk.so"}
    if not required.issubset(listing):
        raise ValueError("Invalid Arch package contents")
    info = subprocess.check_output(["tar", "--zstd", "-xOf", package, ".PKGINFO"], text=True)
    for key, expected in (("pkgname", "rustdesk"), ("arch", "x86_64")):
        if re.findall(rf"^{key} = (.+)$", info, re.MULTILINE) != [expected]:
            raise ValueError("Invalid Arch package identity")
    return package


def appimage(deb, root, arch):
    from PIL import Image

    here = Path("appimage")
    shutil.copyfile(deb, here / "rustdesk.deb")
    icons = root / "usr/share/icons/hicolor"
    shutil.copyfile(icons / "scalable/apps/rustdesk.svg", "res/scalable.svg")
    with Image.open(icons / "256x256/apps/rustdesk.png") as image:
        for size in (32, 64, 128):
            image.resize((size, size)).save(f"res/{size}x{size}.png")
    recipe = here / f"AppImageBuilder-{arch}.yml"
    # Keep upstream's binary paths, but use the configured display name.
    recipe.write_text(
        recipe.read_text().replace("    name: rustdesk\n", f'    name: "{os.environ["APP_NAME"]}"\n')
    )
    call("bash", "build-apprun.sh", arch, cwd=here)
    builder = Path(os.environ["RUNNER_TEMP"]) / "appimage-venv/bin/appimage-builder"
    call("sudo", "-n", str(builder), "--skip-tests", "--recipe", recipe.name, cwd=here)
    call("cmp", "AppDir/AppRun", f"appimage-build/AppRun/v2.0.0/AppRun-Release-{arch}", cwd=here)
    image = single(f"appimage/*-{arch}.AppImage")
    with image.open("rb") as f:
        verify_elf(f, 183 if arch == "aarch64" else 62)
        f.seek(8)
        if f.read(3) != b"AI\x02":
            raise ValueError("Invalid AppImage")
    return image


def flatpak(deb, arch):
    here = Path("flatpak")
    shutil.copyfile(deb, here / "rustdesk.deb")
    manifest = here / "rustdesk.json"
    cfg = json.loads(manifest.read_text())
    app = os.environ["APP_NAME"]
    if app.lower() != "rustdesk":
        old = cfg["id"]
        cfg["id"] = f"com.{app}.{app}"
        meta = here / f"{old}.metainfo.xml"
        updated = here / (cfg["id"] + ".metainfo.xml")
        updated.write_text(
            meta.read_text().replace(old, cfg["id"]).replace("<name>RustDesk</name>", f"<name>{app}</name>")
        )
        for src in cfg["modules"][-1]["sources"]:
            if src["path"] == meta.name:
                src["path"] = updated.name
        manifest.write_text(json.dumps(cfg))
    call(
        "flatpak-builder",
        "--user",
        "--install-deps-from=flathub",
        "-y",
        "--force-clean",
        "--repo=repo",
        "./build",
        "./rustdesk.json",
        cwd=here,
    )
    call("flatpak", "build-bundle", "--arch=" + arch, "./repo", "client.flatpak", cfg["id"], cwd=here)
    # Import into a fresh local repository and verify the exact ref and binary.
    call("ostree", "--repo=verify", "init", "--mode=archive-z2", cwd=here)
    call("flatpak", "build-import-bundle", "verify", "client.flatpak", cwd=here)
    call(
        "ostree",
        "--repo=verify",
        "ls",
        f"app/{cfg['id']}/{arch}/master",
        "/files/share/rustdesk/rustdesk",
        cwd=here,
    )
    return here / "client.flatpak"


def main(source, kind):
    os.umask(0o022)
    arch = {"linux": "x86_64", "linux-arm64": "aarch64"}[source]
    if kind != "appimage" and platform.machine() != arch:
        raise ValueError("Unexpected packaging runner")
    private = Path(os.environ["PRIVATE_DIR"])
    deb, root = private / "input.deb", private / "extracted"
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,39}", os.environ["APP_NAME"]):
        raise ValueError("Invalid application name")
    bundle = extract(deb, arch, root)
    if kind == "appimage":
        package = appimage(deb, root, arch)
    elif kind == "flatpak":
        package = flatpak(deb, arch)
    elif kind in ("rpm", "suse"):
        package = rpm(recipe_tree(root, bundle, arch), arch, kind == "suse")
    elif kind == "arch" and arch == "x86_64":
        package = arch_linux(recipe_tree(root, bundle, arch))
    else:
        raise ValueError("Unsupported Linux format")
    shutil.copyfile(package, private / "client.bin")


if __name__ == "__main__":
    main(*sys.argv[1:])
