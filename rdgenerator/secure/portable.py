"""Native packaging and architecture checks on disposable GitHub runners."""

import hashlib
import mmap
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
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


# RustDesk 1.5.5 .github/workflows/flutter-build.yml, Windows x64 only.
# Keep all driver files byte-identical, including the catalog and the INF.
PRINTER_DIR = Path("drivers/RustDeskPrinterDriver")
PRINTER_ADAPTER = Path("printer_driver_adapter.dll")
PRINTER_DRIVER = "rustdesk_printer_driver_v4-1.4"
PRINTER_ASSETS = {
    PRINTER_DRIVER: "c4cf4d3b48c4d9079b243edc43bb1db03b076282bc259c9f49883e9db20fa8b5",
    PRINTER_ADAPTER.stem: "e90e5d52c8807b4c6293c78a52479338715e0bf396b1b34802777b8c452e6781",
}


def printer_payload():
    # Retain the pinned inputs only in the private directory for this job.
    files = {}
    for asset, digest in PRINTER_ASSETS.items():
        archive = Path(os.environ["PRIVATE_DIR"]) / (asset + ".zip")
        if not archive.exists():
            call(
                "curl.exe", "--fail", "--silent", "--show-error", "--location",
                "--proto", "=https", "--proto-redir", "=https", "--retry", "3",
                "--max-time", "120", "--output", str(archive),
                "https://github.com/rustdesk/hbb_common/releases/download/driver/" + archive.name,
            )
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            raise ValueError("Windows printer asset checksum mismatch")
        with zipfile.ZipFile(archive) as source:
            if asset == PRINTER_DRIVER:
                for name in (
                    "RustDeskPrinterDriver.inf", "rustdeskprinterdriver.cat",
                    "RustDeskPrinterDriver.gpd", "RustDeskPrinterDriver-manifest.ini",
                    "RustDeskPrinterDriverRenderFilter-PipelineConfig.xml",
                    "RustDeskPrinterDriverRenderFilter.dll",
                ):
                    files[PRINTER_DIR / name] = source.read(asset + "/" + name)
            else:
                files[PRINTER_ADAPTER] = source.read(PRINTER_ADAPTER.name)
    return files


def stage_printer(src, files):
    (src / PRINTER_DIR).mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        (src / path).write_bytes(data)
        if path.suffix == ".dll":
            verify_pe(src / path, 0x8664)


def check_printer_exe(package, files):
    # libs/portable/generate.py encodes length-prefixed paths and Brotli bytes.
    import brotli

    with package.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as exe:
        for path, data in files.items():
            name = os.path.join(".", str(path)).encode("utf-8")
            tag = len(name).to_bytes(4, "big") + name
            offset = exe.find(tag)
            if offset < 0:
                raise ValueError("Printer file missing from portable EXE")
            offset += len(tag)
            size = int.from_bytes(exe[offset : offset + 4], "big")
            if not 0 < size <= 2**21 or brotli.decompress(exe[offset + 4 : offset + 4 + size]) != data:
                raise ValueError("Incorrect printer file in portable EXE")


def check_printer_msi(package, files):
    # Python 3.12 on the Windows runner. Open the completed MSI read-only.
    import msilib

    db = msilib.OpenDatabase(str(package.resolve()), msilib.MSIDBOPEN_READONLY)

    def query(sql):
        view = db.OpenView(sql)
        try:
            view.Execute(None)
            while row := view.Fetch():
                yield row
        finally:
            view.Close()

    try:
        dirs = {
            r.GetString(1): (r.GetString(2), r.GetString(3))
            for r in query("SELECT `Directory`, `Directory_Parent`, `DefaultDir` FROM `Directory`")
        }
        components = {
            r.GetString(1): r.GetString(2)
            for r in query("SELECT `Component`, `Directory_` FROM `Component`")
        }
        missing = {path.name.lower(): path for path in files}
        for row in query("SELECT `FileName`, `Component_`, `FileSize` FROM `File`"):
            name = row.GetString(1).split("|")[-1].lower()
            if name not in missing:
                continue
            path = missing[name]
            directory = components[row.GetString(2)]
            for part in reversed(path.parent.parts):
                directory, default = dirs[directory]
                if default.split(":")[0].split("|")[-1].lower() != part.lower():
                    raise ValueError("Incorrect printer directory in MSI")
            if directory != "INSTALLFOLDER_INNER" or row.GetInteger(3) != len(files[path]):
                raise ValueError("Incorrect printer component in MSI")
            del missing[name]
        if missing:
            raise ValueError("Printer file missing from MSI")
    finally:
        db.Close()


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
        printer = printer_payload()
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
        stage_printer(src, printer)
        resource = next(Path("flutter/build/windows").rglob("Runner.res"), None)
        if resource:
            shutil.copy2(resource, "libs/portable/Runner.res")
    machine = 0x14C if x86 else 0x8664
    verify_pe(src / "rustdesk.exe", machine)
    exe = src / (os.environ["APP_NAME"] + ".exe")
    if exe.name.lower() != "rustdesk.exe":
        (src / "rustdesk.exe").rename(exe)
    call(
        sys.executable,
        "generate.py",
        "-f",
        str(src),
        "-o",
        ".",
        "-e",
        str(exe),
        cwd="libs/portable",
    )
    result = Path("target/release/rustdesk-portable-packer.exe")
    verify_pe(result, machine)
    if not x86:
        check_printer_exe(result, printer)
    return result


def msi():
    # Use the same unpacked application as the EXE, never the portable wrapper.
    name = os.environ["APP_NAME"]
    src = single(f"flutter/build/windows/**/runner/Release/{name}.exe").resolve()
    verify_pe(src, 0x8664)
    printer = printer_payload()
    if any((src.parent / path).read_bytes() != data for path, data in printer.items()):
        raise ValueError("Printer files changed before MSI packaging")
    version = tomllib.loads(Path("Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
    numeric = re.match(r"\d+\.\d+\.\d+", version).group()
    work = Path("res/msi")
    call(
        sys.executable,
        "preprocess.py",
        "--app-name",
        name,
        "--arp",
        "-d",
        str(src.parent),
        "--version",
        numeric,
        cwd=work,
    )
    call("nuget", "restore", "msi.sln", "-NonInteractive", cwd=work)
    call(
        "msbuild",
        "msi.sln",
        "-p:Configuration=Release",
        "-p:Platform=x64",
        "/p:TargetVersion=Windows10",
        cwd=work,
    )
    package = single("res/msi/Package/bin/*/Release/en-us/Package.msi")
    with package.open("rb") as f:
        if f.read(8) != bytes.fromhex("d0cf11e0a1b11ae1"):
            raise ValueError("Missing MSI compound document")
    check_printer_msi(package, printer)
    return package


# ABI, cargo target, NDK library directory, RustDesk script, Flutter target, ELF e_machine.
ANDROID = {
    "android": ("arm64-v8a", "aarch64-linux-android", "aarch64-linux-android", "arm64", "android-arm64", 183),
    "android-x64": ("x86_64", "x86_64-linux-android", "x86_64-linux-android", "x64", "android-x64", 62),
    "android-armv7": (
        "armeabi-v7a",
        "armv7-linux-androideabi",
        "arm-linux-androideabi",
        "arm",
        "android-arm",
        40,
    ),
}


def verify_elf(stream, machine):
    header = stream.read(20)
    if (
        header[:4] != b"\x7fELF"
        or header[4:6] != bytes((1 if machine == 40 else 2, 1))
        or int.from_bytes(header[18:20], "little") != machine
    ):
        raise ValueError("Wrong ELF architecture")


# Scope failover to the disposable Android build. This also covers Flutter's
# included Gradle project, which declares its own settings-level repositories.
CENTRAL_MIRROR = '''import org.gradle.api.artifacts.repositories.MavenArtifactRepository
def routeCentral = { repos ->
    repos.withType(MavenArtifactRepository).all { repo ->
        if (repo.url?.toString()?.replaceAll('/+$', '') in
                ['https://repo.maven.apache.org/maven2', 'https://repo1.maven.org/maven2']) {
            repo.setUrl('https://maven-central.storage-download.googleapis.com/maven2/')
        }
    }
}
gradle.beforeSettings { settings ->
    routeCentral(settings.pluginManagement.repositories)
    routeCentral(settings.dependencyResolutionManagement.repositories)
}
gradle.allprojects { project ->
    routeCentral(project.buildscript.repositories)
    routeCentral(project.repositories)
}
'''


def flutter_apk(platform):
    command = ['flutter', 'build', 'apk', '--release', '--target-platform', platform, '--split-per-abi']
    with tempfile.TemporaryDirectory(prefix='apk-gradle-') as home, tempfile.TemporaryFile() as log:
        env = dict(os.environ, GRADLE_USER_HOME=home)
        result = subprocess.run(command, cwd='flutter', env=env, check=False, stdout=log, stderr=subprocess.STDOUT)
        if not result.returncode:
            return
        # Keep private logs off the CI console. Retry only a Maven Central 429.
        log.seek(max(0, log.tell() - 524288))
        if not re.search(
            rb'https://(?:repo\.maven\.apache\.org|repo1\.maven\.org)/maven2/[^\r\n]*status code 429\b',
            log.read(),
        ):
            result.check_returncode()
        init = Path(home) / 'init.d'
        init.mkdir(exist_ok=True)
        (init / 'central.gradle').write_text(CENTRAL_MIRROR, encoding='utf-8')
        subprocess.run(command, cwd='flutter', env=env, check=True)


def android(target):
    abi, triple, runtime, script, flutter, machine = ANDROID[target]
    app = Path("flutter/android/app")
    gradle = app / "build.gradle"
    text = gradle.read_text(encoding="utf-8")
    if "signingConfig signingConfigs.release" not in text:
        raise ValueError("Unknown signing layout")
    gradle.write_text(
        text.replace("signingConfig signingConfigs.release", "signingConfig signingConfigs.debug"),
        encoding="utf-8",
    )
    # Match the upstream Android release build. The default 1 GiB heap
    # can run out during R8 and the release lint tasks on a clean runner.
    properties = app.parent / "gradle.properties"
    properties.write_text(
        properties.read_text(encoding="utf-8").replace("org.gradle.jvmargs=-Xmx1024M", "org.gradle.jvmargs=-Xmx2g"),
        encoding="utf-8",
    )
    # cargo-ndk 3.1.2 configures the linker but these scripts don't pass
    # --bindgen. Use the Android NDK headers for target bindings.
    # All pinned ndk_*.sh scripts target API 21. ARMv7 has three different
    # spellings for the Cargo target, Clang target and sysroot directory.
    sysroot = Path(os.environ["ANDROID_NDK_HOME"]) / "toolchains/llvm/prebuilt/linux-x86_64/sysroot"
    include = sysroot / "usr/include"
    clang = "armv7a-linux-androideabi" if abi == "armeabi-v7a" else triple
    if not (include / "stdint.h").is_file() or not (include / runtime / "asm").is_dir():
        raise ValueError("Missing target headers in Android NDK")
    env = os.environ.copy()
    env["BINDGEN_EXTRA_CLANG_ARGS_" + triple.replace("-", "_")] = shlex.join(
        [
            f"--target={clang}21", f"--sysroot={sysroot}",
            "-isystem", str(include / runtime), "-isystem", str(include),
        ]
    )
    subprocess.run(["bash", f"flutter/ndk_{script}.sh"], env=env, check=True)
    libs = app / "src/main/jniLibs" / abi
    libs.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path("target") / triple / "release/liblibrustdesk.so", libs / "librustdesk.so")
    shutil.copy2(sysroot / "usr/lib" / runtime / "libc++_shared.so", libs)
    flutter_apk(flutter)
    apk = Path(f"flutter/build/app/outputs/flutter-apk/app-{abi}-release.apk")
    with zipfile.ZipFile(apk) as package:
        if package.testzip() or "AndroidManifest.xml" not in package.namelist():
            raise ValueError("Invalid Android package")
        for lib in ("librustdesk.so", "libc++_shared.so", "libflutter.so"):
            with package.open(f"lib/{abi}/{lib}") as f:
                verify_elf(f, machine)
    return apk


def linux(arm):
    # Package payloads must remain readable when installed for a non-root user.
    # The job's private staging directory itself remains mode 0700.
    os.umask(0o022)
    machine, deb_arch, bundle = ("aarch64", "arm64", "arm64") if arm else ("x86_64", "amd64", "x64")
    if platform.machine() != machine:
        raise ValueError("Wrong Linux runner")
    os.environ["DEB_ARCH"] = deb_arch
    if arm:
        script = Path("build.py")
        text = script.read_text()
        for original, replacement in [
            ("build/linux/x64/release/", "build/linux/arm64/release/"),
            ("flutter build linux --release", "flutter-elinux build linux --release"),
        ]:
            if original not in text:
                raise ValueError("Unknown Flutter build layout")
            text = text.replace(original, replacement)
        script.write_text(text)
    call(sys.executable, "build.py", "--flutter", "--hwcodec", "--unix-file-copy-paste")
    deb = single("rustdesk-*.deb")
    if subprocess.check_output(["dpkg-deb", "-f", deb, "Architecture"]).strip() != deb_arch.encode():
        raise ValueError("Incorrect DEB architecture")
    root = Path(f"flutter/build/linux/{bundle}/release/bundle")
    for binary in ("rustdesk", "lib/librustdesk.so"):
        with (root / binary).open("rb") as f:
            verify_elf(f, 183 if arm else 62)
    # The upstream AppImage and Flatpak recipes both consume data.tar.xz.
    staging = Path(os.environ["PRIVATE_DIR"]) / "deb"
    call("dpkg-deb", "-R", deb, staging)
    final = staging.with_suffix(".deb")
    call("dpkg-deb", "--root-owner-group", "-Zxz", "-b", staging, final)
    return final


if __name__ == "__main__":
    target = sys.argv[1]
    if target in ("windows", "windows-x86"):
        package = windows(target == "windows-x86")
    elif target == "windows-msi":
        package = msi()
    elif target in ANDROID:
        package = android(target)
    elif target in ("linux", "linux-arm64"):
        package = linux(target == "linux-arm64")
    else:
        raise ValueError("Unknown target")
    shutil.copyfile(
        package, Path(os.environ["PRIVATE_DIR"]) / ("client.msi" if target == "windows-msi" else "client.bin")
    )
