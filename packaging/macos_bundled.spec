# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the self-contained bundled Mac build: TPM-only,
no Setup tab, ships its own salmon binary + pre-baked GENCODE v46 human
salmon index + tx2gene cache so first launch needs no download at all.

This spec does NOT build those inputs itself — .github/workflows/build-macos.yml
must have already:
  1. Built a salmon-only micromamba env directly at
     /Applications/RNAseqTPM.app/Contents/Resources/salmon_env (built at
     its final absolute install path on purpose — see the workflow's
     comments on conda rpath relocatability).
  2. Used that same salmon binary to build a salmon index and a tx2gene
     parquet cache, staged under packaging/bundled_reference/.

Build with (after the two steps above):
    pyinstaller packaging/macos_bundled.spec --distpath dist/macos --workpath build/macos

Output: dist/macos/RNAseqTPM.app
"""

from pathlib import Path

project_root = Path(SPECPATH).parent
app_root = project_root / "rnaseq_app"
icon_path = app_root / "resources" / "icons" / "app_icon.icns"

APP_NAME = "RNAseqTPM"

# Built directly at its final /Applications install path by CI — see the
# module docstring above for why (conda env relocatability).
salmon_env_dir = Path(f"/Applications/{APP_NAME}.app/Contents/Resources/salmon_env")
bundled_reference_dir = project_root / "packaging" / "bundled_reference"
salmon_index_dir = bundled_reference_dir / "salmon_index"
tx2gene_path = bundled_reference_dir / "tx2gene_v46.parquet"

for required in (salmon_env_dir, salmon_index_dir, tx2gene_path):
    if not required.exists():
        raise SystemExit(
            f"macos_bundled.spec: missing required pre-baked input {required} — "
            "run the reference/env prebake steps in .github/workflows/build-macos.yml first."
        )

datas = [
    (str(salmon_env_dir), "salmon_env"),
    (str(salmon_index_dir), "salmon_index"),
    (str(tx2gene_path), "."),
]

a = Analysis(
    [str(app_root / "main_bundled.py")],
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
    name=APP_NAME,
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
    name=APP_NAME,
)

app = BUNDLE(
    coll,
    name=f"{APP_NAME}.app",
    icon=str(icon_path) if icon_path.exists() else None,
    bundle_identifier="com.cellentia.rnaseqtpm",
    info_plist={
        "NSHighResolutionCapable": True,
        "CFBundleShortVersionString": "0.1.0",
    },
)
