"""Native packaging and architecture checks on disposable GitHub runners."""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def call(*args, cwd="."):
    subprocess.run(args, cwd=cwd, check=True)


def single(pattern):
    items = list(Path(".").glob(pattern))
    if len(items) != 1:
        raise ValueError("Expected one package")
    return items[0]


def verify_pe(path, machine):
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("Missing DOS header")
        f.seek(60)
        f.seek(int.from_bytes(f.read(4), "little"))
        if f.read(6) != b"PE\0\0" + machine.to_bytes(2, "little"):
            raise ValueError("Incorrect PE architecture")


def windows(x86):
    if x86:
        call(sys.executable, "res/inline-sciter.py")
        manifest = Path("Cargo.toml")
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace('branch = "dyn"', 'branch = "dyn_x86"'),
            encoding="utf-8",
        )
        call("cargo", "update", "-p", "sciter-rs", "--precise", "674e07d3066ca9a92ced3816203ab6b652629d1e")
        call("cargo", "build", "--locked", "--features", "inline,vram,hwcodec", "--release", "--bins")
        src = Path("Release").resolve()
        shutil.copy2("target/release/rustdesk.exe", src / "rustdesk.exe")
        verify_pe(src / "sciter.dll", 0x14C)
    else:
        call(
            sys.executable,
            "build.py",
            "--portable",
            "--flutter",
            "--skip-portable-pack",
            "--hwcodec",
            "--vram",
        )
        src = single("flutter/build/windows/**/runner/Release/rustdesk.exe").resolve().parent
        resource = next(Path("flutter/build/windows").rglob("Runner.res"), None)
        if resource:
            shutil.copy2(resource, "libs/portable/Runner.res")
    machine = 0x14C if x86 else 0x8664
    verify_pe(src / "rustdesk.exe", machine)
    call(
        sys.executable,
        "generate.py",
        "-f",
        str(src),
        "-o",
        ".",
        "-e",
        str(src / "rustdesk.exe"),
        cwd="libs/portable",
    )
    result = Path("target/release/rustdesk-portable-packer.exe")
    verify_pe(result, machine)
    return result


def android():
    app = Path("flutter/android/app")
    gradle = app / "build.gradle"
    text = gradle.read_text(encoding="utf-8")
    if "signingConfig signingConfigs.release" not in text:
        raise ValueError("Unknown signing layout")
    gradle.write_text(
        text.replace("signingConfig signingConfigs.release", "signingConfig signingConfigs.debug"),
        encoding="utf-8",
    )
    call("bash", "flutter/ndk_arm64.sh")
    libs = app / "src/main/jniLibs/arm64-v8a"
    libs.mkdir(parents=True, exist_ok=True)
    shutil.copy2("target/aarch64-linux-android/release/liblibrustdesk.so", libs / "librustdesk.so")
    ndk = Path(os.environ["ANDROID_NDK_HOME"])
    shutil.copy2(
        ndk / "toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so",
        libs,
    )
    call(
        "flutter",
        "build",
        "apk",
        "--release",
        "--target-platform",
        "android-arm64",
        "--split-per-abi",
        cwd="flutter",
    )
    apk = Path("flutter/build/app/outputs/flutter-apk/app-arm64-v8a-release.apk")
    with zipfile.ZipFile(apk) as package:
        if package.testzip() or "lib/arm64-v8a/librustdesk.so" not in package.namelist():
            raise ValueError("Invalid Android package")
    return apk


def linux():
    call(sys.executable, "build.py", "--flutter", "--hwcodec", "--unix-file-copy-paste")
    deb = single("rustdesk-*.deb")
    if subprocess.check_output(["dpkg-deb", "-f", deb, "Architecture"]).strip() != b"amd64":
        raise ValueError("Incorrect DEB architecture")
    return deb


if __name__ == "__main__":
    target = sys.argv[1]
    if target in ("windows", "windows-x86"):
        package = windows(target == "windows-x86")
    elif target == "android":
        package = android()
    elif target == "linux":
        package = linux()
    else:
        raise ValueError("Unknown target")
    shutil.copyfile(package, Path(os.environ["PRIVATE_DIR"]) / "client.bin")
