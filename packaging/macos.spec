# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Mac build. Produces a .app bundle (unsigned —
see build_notes.md for the Gatekeeper click-through users will need until
the app is code-signed/notarized in a later pass).

Build with:
    pyinstaller packaging/macos.spec --distpath dist/macos --workpath build/macos

Output: dist/macos/RNAseqApp.app
"""

from pathlib import Path

project_root = Path(SPECPATH).parent
app_root = project_root / "rnaseq_app"
icon_path = app_root / "resources" / "icons" / "app_icon.icns"

datas = [
    (str(app_root / "setup" / "environment.yml"), "rnaseq_app/setup"),
]

a = Analysis(
    [str(app_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RNAseqApp",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="RNAseqApp",
)

app = BUNDLE(
    coll,
    name="RNAseqApp.app",
    icon=str(icon_path) if icon_path.exists() else None,
    bundle_identifier="com.cellentia.rnaseqapp",
    info_plist={
        "NSHighResolutionCapable": True,
        "CFBundleShortVersionString": "0.1.0",
    },
)
