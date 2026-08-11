# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows build. --onedir style (COLLECT), not
--onefile: onedir starts faster and is less likely to get flagged by
antivirus heuristics than a self-extracting single exe.

Build with:
    pyinstaller packaging/windows.spec --distpath dist/windows --workpath build/windows

Output: dist/windows/RNAseqApp/RNAseqApp.exe
"""

from pathlib import Path

project_root = Path(SPECPATH).parent
app_root = project_root / "rnaseq_app"
icon_path = app_root / "resources" / "icons" / "app_icon.ico"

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
    icon=str(icon_path) if icon_path.exists() else None,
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
