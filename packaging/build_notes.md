# Building RNAseqApp

Both builds are unsigned in this version — no Apple Developer account
($99/yr) or Windows code-signing certificate has been set up yet. That
means first-run security warnings, which is a one-time click-through, not
a bug.

## Windows

```
cd rnaseq_app
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pyinstaller packaging\windows.spec --distpath dist\windows --workpath build\windows
```

Output: `dist\windows\RNAseqApp\RNAseqApp.exe`

**First run on a user's machine:** Windows SmartScreen will show "Windows
protected your PC" because the exe is unsigned and has no reputation yet.
Tell users: click **More info** → **Run anyway**. This only happens once
per machine per build.

## Mac

```
cd rnaseq_app
.venv/bin/pip install -e ".[dev]"
.venv/bin/pyinstaller packaging/macos.spec --distpath dist/macos --workpath build/macos
```

Output: `dist/macos/RNAseqApp.app`

**First run on a user's machine:** Gatekeeper will refuse to open an
unsigned .app downloaded from the internet ("cannot be opened because the
developer cannot be verified"). Tell users: right-click the app → **Open**
→ confirm **Open** in the dialog (NOT double-click, which just shows the
same refusal again). This only happens once per machine per build.

## Known scope for this pass

- No code signing / notarization yet (tracked as future work).
- No installer wrapper (Inno Setup for Windows) yet — ship the raw
  `RNAseqApp/` folder directly on Windows.
- Reference files (GENCODE transcriptome/GTF, HISAT2 index) are NOT
  bundled in this (full-featured) build — they're downloaded on first run
  via the Setup tab, matching the app's own reference-file cache location
  outside any OneDrive/iCloud-synced folder (see core/paths.py).

## Mac: self-contained "RNAseq TPM" bundled build

A separate, TPM-only variant exists specifically to be handed to
non-technical colleagues as a double-click installer, with no Setup tab
and no first-run download — the salmon binary, a pre-baked GENCODE v46
human salmon index, and the tx2gene cache all ship inside the `.pkg`.
Apple Silicon only. See `.claude/plans` or ask — the short version:

- Entry point: `rnaseq_app/main_bundled.py` (not `main.py`) →
  `gui/simple_main_window.py` (not `gui/main_window.py`).
- Bootstrap: `core/bundled_resources.py` symlinks the bundled
  `salmon_index/`/`tx2gene_v46.parquet` into the exact paths
  `BuildSalmonIndex`/`BuildTx2Gene` in `core/steps_tpm.py` already check
  via `is_done()`, so those two steps are always pre-satisfied.
- `core/local_runner.py`'s `LocalRunner(isolate_shell=True)` runs bash
  with `--noprofile --norc` so a researcher's own shell-installed salmon
  can't shadow the bundled one via PATH.
- **This build cannot be produced on Windows or without a Mac.** It's
  built entirely by `.github/workflows/build-macos.yml` on a GitHub
  Actions `macos-14` (Apple Silicon) runner: creates a salmon-only
  micromamba env directly at its final `/Applications/RNAseqTPM.app/...`
  install path (sidesteps conda's rpath-relocatability problem — see the
  workflow's comments), builds the salmon index + tx2gene cache with that
  same binary, ad-hoc codesigns everything (PyInstaller's automatic
  `codesign --deep` does not sign files placed via `datas=` under
  `Contents/Resources`), runs `packaging/macos_bundled.spec`, smoke-tests
  the frozen app's salmon+index+tx2gene against a synthetic FASTQ pair
  (`packaging/smoke_test_bundled.py`), then `pkgbuild`s a `.pkg`.
- Push to `master`/`main` (or trigger manually via *Actions → Build macOS
  bundled app → Run workflow*) and download the `RNAseqTPM-pkg` artifact
  from the finished run. Expect the `.app` to land somewhere in the
  **2.5–5GB** range (unmeasured until a build actually runs — check the
  "Report bundle size" step's log).
- **Before handing this to anyone else**, install the downloaded `.pkg`
  on one real Mac yourself first and run a real paired-FASTQ sample
  through it — the CI smoke test proves the toolchain works, not that the
  Gatekeeper/quarantine experience for a browser-downloaded file behaves
  as expected on every macOS version.
- First-run Gatekeeper click-through (unsigned build, same as the
  full-featured app): **System Settings → Privacy & Security → "Open
  Anyway"** after the first blocked attempt (older macOS: right-click the
  app → Open). The exact path has drifted across macOS versions, so
  confirm current wording before writing end-user instructions.
