from importlib.util import find_spec
from pathlib import Path
import json
from PyInstaller.utils.win32.versioninfo import (VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct)
display = json.loads(Path("release-config.json").read_text("utf8"))["version"]
numbers = tuple(map(int,display.split("-")[0].split("."))) + ((1000 if "-rc." in display else 0)+int(display.split(".")[-1]) if "-" in display else 2000,)
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=63, flags=2 if "-" in display else 0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
    kids=[StringFileInfo([StringTable("080404B0", [
        StringStruct("CompanyName", "林琛"),
        StringStruct("FileDescription", "Codex Link Windows 伴侣"),
        StringStruct("FileVersion", display),
        StringStruct("OriginalFilename", "CodexLink.exe"),
        StringStruct("ProductName", "Codex Link"),
        StringStruct("ProductVersion", display),
    ])]), VarFileInfo([VarStruct("Translation", [2052,1200])])]
)
webhook=Path('build_deps/webview/__pyinstaller')
if not webhook.is_dir():webhook=Path(find_spec('webview').origin).parent/'__pyinstaller'
# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['CodexLink.pyw'],
    pathex=['build_deps'],
    binaries=[('mobile/linknet.exe','mobile')],
    datas=[('release-config.json','.'),('link09.ico', '.'),('panel.html','.')],
    hiddenimports=[],
    hookspath=[str(webhook)],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='CodexLink',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    version=info,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['link09.ico'],
)
