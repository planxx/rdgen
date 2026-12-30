"""Independent offline checks with RustDesk's harvest code, wixl, and CPython for Windows.
Never run the resulting package or load the remote-printing libraries.
"""
import hashlib
import ntpath
import os
from pathlib import Path, PureWindowsPath
import runpy
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
P = runpy.run_path(str(BASE/'rdgenerator/secure/portable.py'))
ROOT = BASE / "scratch"
SOURCE = BASE / "source"
os.environ["PRIVATE_DIR"] = str(ROOT)


def build():
    import shutil

    # Same release URL, bytes and validation. The executable name on Linux is curl.
    def download(cmd, *args):
        assert cmd == "curl.exe" and args[-1].startswith(
            "https://github.com/rustdesk/hbb_common/releases/download/driver/")
        subprocess.run(["curl", *args], check=True)

    P["printer_payload"].__globals__["call"] = download
    files = P['printer_payload']()
    assert len(files) == 7
    dist = Path('dist')
    P['stage_printer'](dist, files)
    prep = runpy.run_path(str(SOURCE/'res/msi/preprocess.py'))
    gen = runpy.run_path(str(SOURCE/'libs/portable/generate.py'))
    lines = ['<Files>', '</Files>']
    assert prep['insert_components_between_tags'](lines, 0, 'DemoClient', str(dist))
    components = ET.fromstring(''.join(lines))
    harvested = {}
    for component in components:
        src = Path(component.find("File").get("Source"))
        path = Path(component.get("Subdirectory", ".")) / src.name
        harvested[path] = src.read_bytes()
    assert harvested == files
    print("HARVEST PASS 7/7")
    inventory = gen['generate_md5_table'](str(dist.resolve()), 11)
    windows = {n.replace('/', chr(92)): v for n, v in inventory.items()}
    blob = Path("fixture.bin")
    gen['write_blob'](windows, str(blob), r'.\DemoClient.exe')
    check = P['check_printer_exe']
    os_module = check.__globals__['os']
    try:
        check.__globals__['os'] = type("Windows", (), {"path":ntpath})
        check(blob, {PureWindowsPath(k):v for k,v in files.items()})
    finally:
        check.__globals__['os'] = os_module
    print("BROTLI PASS 7/7")
    root = ET.Element('Wix', xmlns="http://schemas.microsoft.com/wix/2006/wi")
    product = ET.SubElement(root, 'Product', Name='DemoClient', Language='1033',
                            Version='1.5.5', Manufacturer='Example', Id=str(uuid.uuid4()),
                            UpgradeCode=str(uuid.uuid4()))
    ET.SubElement(product, 'Package', InstallerVersion='500', Compressed='yes', InstallScope='perMachine')
    ET.SubElement(product, 'Media', Id='1', Cabinet='cab1.cab', EmbedCab='yes')
    parent = ET.SubElement(product, 'Directory', Id='TARGETDIR', Name='SourceDir')
    pf = ET.SubElement(parent, 'Directory', Id='ProgramFiles64Folder')
    top = ET.SubElement(pf, 'Directory', Id='INSTALLFOLDER_INNER', Name='DemoClient')
    dirs = {Path('.'): top}
    feature = ET.SubElement(product, 'Feature', Id='Application', Title='Demo', Level='1')
    for i, path in enumerate(harvested):
        folder = Path('.')
        for part in path.parent.parts:
            if folder / part not in dirs:
                dirs[folder / part] = ET.SubElement(dirs[folder], 'Directory', Id='dir'+str(len(dirs)), Name=part)
            folder /= part
        cid = "Component" + str(i)
        component = ET.SubElement(dirs[folder], 'Component', Id=cid, Guid=str(uuid.uuid4()), Win64='yes')
        ET.SubElement(component, 'File', Id="File"+str(i), Source=(dist / path).as_posix(), KeyPath="yes")
        ET.SubElement(feature, 'ComponentRef', Id=cid)
    ET.ElementTree(root).write('fixture.wxs', encoding='UTF-8', xml_declaration=True)
    subprocess.run(['wixl','-a','x64','-o','fixture.msi','fixture.wxs'], check=True)
    output = Path('unpacked')
    assert not output.exists()
    subprocess.run(['msiextract','-C',str(output),'fixture.msi'], check=True)
    adapter, = output.rglob('printer_driver_adapter.dll')
    for path, data in files.items():
        assert (adapter.parent/path).read_bytes() == data
        print("MSI EXTRACT PASS", path, hashlib.sha256(data).hexdigest()[:12])
    assert set(p for p in output.rglob('*') if p.is_file()) == {adapter.parent/p for p in files}
    print("MSI FILES PASS 7/7")
    shutil.rmtree(output)


def windows():
    # Windows CPython and its unmodified _msi module, running on Wine.
    files = P['printer_payload']()
    assert len(files) == 7
    package = Path("fixture.msi")
    checker = P['check_printer_msi']
    checker(package, files)
    print('MSILIB PASS: 7/7 directories and sizes')
    for path in files:
        bad = dict(files)
        bad[path] += b"!"
        try:
            checker(package, bad)
        except ValueError as exc:
            assert str(exc) == "Incorrect printer component in MSI"
        else:
            raise AssertionError("Incorrect size accepted")
    print("MSILIB NEGATIVE PASS 7/7")


if __name__ == '__main__':
    ROOT.mkdir(exist_ok=True)
    os.chdir(ROOT)
    if sys.platform == 'win32':
        windows()
    else:
        build()
