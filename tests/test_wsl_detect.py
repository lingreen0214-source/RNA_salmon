"""Regression test for a real bug found during manual GUI verification:
wsl.exe emits UTF-16LE *without* a BOM when its stdout is piped (as
subprocess.run does), so BOM-only sniffing silently misread 'Ubuntu' as
absent even though it was installed and running.
"""

from rnaseq_app.core.wsl_detect import _decode_wsl_output


def _utf16le_no_bom(text: str) -> bytes:
    return text.encode("utf-16-le")


def _utf16le_with_bom(text: str) -> bytes:
    return b"\xff\xfe" + text.encode("utf-16-le")


def test_decodes_utf16le_without_bom():
    raw = _utf16le_no_bom("  NAME      STATE      VERSION\n* Ubuntu    Stopped    2\n")
    decoded = _decode_wsl_output(raw)
    assert "Ubuntu" in decoded


def test_decodes_utf16le_with_bom():
    raw = _utf16le_with_bom("  NAME      STATE      VERSION\n* Ubuntu    Stopped    2\n")
    decoded = _decode_wsl_output(raw)
    assert "Ubuntu" in decoded


def test_decodes_plain_utf8():
    raw = "NAME  STATE  VERSION\n* Ubuntu  Running  2\n".encode("utf-8")
    decoded = _decode_wsl_output(raw)
    assert "Ubuntu" in decoded


def test_real_captured_bytes_from_this_machine():
    # Captured verbatim from `wsl.exe -l -v` via subprocess.run on the dev
    # machine this app was built on — the exact bytes that exposed the bug.
    raw = (
        b" \x00 \x00N\x00A\x00M\x00E\x00 \x00 \x00 \x00 \x00 \x00 \x00S\x00T\x00A"
        b"\x00T\x00E\x00 \x00 \x00 \x00 \x00 \x00 \x00 \x00 \x00 \x00 \x00V\x00E"
        b"\x00R\x00S\x00I\x00O\x00N\x00\r\x00\n\x00*\x00 \x00U\x00b\x00u\x00n"
        b"\x00t\x00u\x00 \x00 \x00 \x00 \x00S\x00t\x00o\x00p\x00p\x00e\x00d\x00 "
        b"\x00 \x00 \x00 \x00 \x00 \x00 \x00 \x00 \x002\x00\r\x00\n\x00"
    )
    decoded = _decode_wsl_output(raw)
    assert "Ubuntu" in decoded
    assert "Stopped" in decoded
