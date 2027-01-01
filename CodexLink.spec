from importlib.util import find_spec
from pathlib import Path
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
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['link09.ico'],
)
