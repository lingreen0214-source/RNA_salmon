import gzip

import rnaseq_app.setup.reference_download as reference_download
from rnaseq_app.setup.reference_download import ReferenceFile, ensure_reference_file


def _fake_gzip_download(tmp_path):
    """Returns a download_file stand-in that writes a valid gzip file
    instead of hitting the network."""

    def _download(url, dest, on_progress=None, timeout=30):
        with gzip.open(dest, "wt") as fh:
            fh.write("fake reference content")
        return dest

    return _download


def test_ensure_reference_file_downloads_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(reference_download, "download_file", _fake_gzip_download(tmp_path))
    ref = ReferenceFile("Fake ref", "http://example.invalid/fake.gz", "fake.gz", reference_download.verify_gzip, "testing")

    dest = ensure_reference_file(ref, tmp_path)
    assert dest.exists()
    assert dest.name == "fake.gz"


def test_ensure_reference_file_skips_download_if_already_valid(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        reference_download,
        "download_file",
        lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(AssertionError("should not download")),
    )
    dest = tmp_path / "fake.gz"
    with gzip.open(dest, "wt") as fh:
        fh.write("already here")

    ref = ReferenceFile("Fake ref", "http://example.invalid/fake.gz", "fake.gz", reference_download.verify_gzip, "testing")
    result = ensure_reference_file(ref, tmp_path)
    assert result == dest
    assert calls == []


def test_ensure_reference_file_raises_on_failed_integrity_check(tmp_path, monkeypatch):
    def _download_bad(url, dest, on_progress=None, timeout=30):
        dest.write_bytes(b"not gzip at all")
        return dest

    monkeypatch.setattr(reference_download, "download_file", _download_bad)
    ref = ReferenceFile("Fake ref", "http://example.invalid/fake.gz", "fake.gz", reference_download.verify_gzip, "testing")

    try:
        ensure_reference_file(ref, tmp_path)
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass
