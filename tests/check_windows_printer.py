"""Windows packaging fixture. No client, credentials, driver installation or uploads."""
import ctypes as ct
import msilib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path("../tools/rdgenerator/secure").resolve()))
import portable


def cabinet(package, target):
    api = ct.WinDLL("msi")
    db, view, row = ct.c_uint(), ct.c_uint(), ct.c_uint()

    def ok(status):
        if status:
            raise OSError(status, "Reading the embedded cabinet")

    try:
        ok(api.MsiOpenDatabaseW(str(package.resolve()), None, ct.byref(db)))
        sql = "SELECT `Data` FROM `_Streams` WHERE `Name`='cab1.cab'"
        ok(api.MsiDatabaseOpenViewW(db, sql, ct.byref(view)))
        ok(api.MsiViewExecute(view, 0))
        ok(api.MsiViewFetch(view, ct.byref(row)))
        buffer = ct.create_string_buffer(65536)
        with target.open("xb") as out:
            while True:
                size = ct.c_uint(len(buffer))
                ok(api.MsiRecordReadStream(row, 1, buffer, ct.byref(size)))
                if not size.value:
                    break
                out.write(buffer.raw[:size.value])
    finally:
        for handle in (row, view, db):
            if handle.value:
                api.MsiCloseHandle(handle)


def read_table(db, table, columns):
    sql = "SELECT " + ", ".join("`"+k+"`" for k in columns) + " FROM `" + table + "`"
    view = db.OpenView(sql)
    try:
        view.Execute(None)
        rows = {}
        while rec := view.Fetch():
            rows[rec.GetString(1)] = tuple(rec.GetString(i) for i in range(2, len(columns)+1))
        return rows
    finally:
        view.Close()


def verify(package, root):
    db = msilib.OpenDatabase(str(package.resolve()), msilib.MSIDBOPEN_READONLY)
    try:
        files = read_table(db, "File", ["File", "FileName", "Component_"])
        actions = read_table(db, "CustomAction", ["Action", "Target"])
        cond = read_table(db, "InstallExecuteSequence", ["Action", "Condition"])
        product = read_table(db, "Property", ["Property", "Value"])
        assert "PRINTER" in cond["InstallPrinter"][0]
        assert actions["InstallPrinter"][0] == "InstallPrinter"
        assert actions["InstallPrinter.SetParam"][0] == "[ProductName]|[INSTALLFOLDER_INNER]"
        assert product["ProductName"][0] == os.environ["APP_NAME"]
        print("MSI PASS: branded ProductName, PRINTER condition and installer action")
    finally:
        db.Close()
    archive = root / "fixture.cab"
    cabinet(package, archive)
    dest = root / "cabinet"
    dest.mkdir()
    subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/expand.exe"),
                    str(archive), "-F:*", str(dest)], check=True)
    by_name = {name.split("|")[-1].lower(): file_id for file_id,(name,_) in files.items()}
    expected = portable.printer_payload()
    assert len(expected) == 7
    for path, data in expected.items():
        key = by_name[path.name.lower()]
        assert (dest/key).read_bytes() == data, path
        print("CAB PASS", path, len(data))
    print("MSI PASS: 7/7 exact assets from its embedded CAB")


def check():
    os.environ["APP_NAME"] = "DemoClient"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.environ["PRIVATE_DIR"] = tmp
        execute = portable.call

        def use_fixture(*args, **kw):
            # The no-op app is the only replacement. Run both real packers.
            if args[:2] == (sys.executable, "build.py"):
                return
            return execute(*args, **kw)

        portable.call = use_fixture
        exe = portable.windows(False)
        print("EXE PASS: x64 and 7/7 exact files after decompression", exe.stat().st_size)
        package = portable.msi()
        verify(package, root)
        inf = Path("flutter/build/windows/x64/runner/Release/drivers/RustDeskPrinterDriver/RustDeskPrinterDriver.inf")
        inf.unlink()
        try:
            portable.msi()
        except FileNotFoundError as exc:
            assert Path(exc.filename).resolve() == inf.resolve()
        else:
            raise AssertionError("MSI packaging accepted a missing INF")
        print("NEGATIVE PASS: a missing INF blocks repackaging")
        print("WINDOWS PRINTER FIXTURE PASS")


if __name__ == "__main__":
    check()
