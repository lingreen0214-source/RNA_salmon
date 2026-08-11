import gzip
import tarfile

from rnaseq_app.core.downloads import verify_gzip, verify_tar_gz


def test_verify_gzip_accepts_valid_file(tmp_path):
    path = tmp_path / "ok.gz"
    with gzip.open(path, "wt") as fh:
        fh.write("hello")
    assert verify_gzip(path) is True


def test_verify_gzip_rejects_corrupt_file(tmp_path):
    path = tmp_path / "bad.gz"
    path.write_bytes(b"not actually gzip data")
    assert verify_gzip(path) is False


def test_verify_tar_gz_accepts_valid_file(tmp_path):
    member_path = tmp_path / "member.txt"
    member_path.write_text("hi")
    tar_path = tmp_path / "ok.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(member_path, arcname="member.txt")
    assert verify_tar_gz(tar_path) is True


def test_verify_tar_gz_rejects_corrupt_file(tmp_path):
    path = tmp_path / "bad.tar.gz"
    path.write_bytes(b"definitely not a tarball")
    assert verify_tar_gz(path) is False
