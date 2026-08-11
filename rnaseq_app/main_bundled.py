"""Entry point for the self-contained bundled Mac build (packaging/macos_bundled.spec).
Opens the single-screen SimpleMainWindow instead of the full researcher-oriented
MainWindow used by main.py — see gui/simple_main_window.py."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from rnaseq_app.gui.simple_main_window import SimpleMainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("RNAseq TPM")
    window = SimpleMainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
