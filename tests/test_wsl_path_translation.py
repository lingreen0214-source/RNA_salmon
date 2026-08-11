from rnaseq_app.core.wsl_runner import winpath_to_wsl


def test_simple_drive_path():
    assert winpath_to_wsl(r"C:\Users\user\Desktop") == "/mnt/c/Users/user/Desktop"


def test_path_with_spaces_and_parens():
    # The real working directory this app was built against.
    win_path = r"C:\Users\user\OneDrive - Cellentia\Attachments 1\RNAseq\CTC_RNA_seq"
    assert winpath_to_wsl(win_path) == (
        "/mnt/c/Users/user/OneDrive - Cellentia/Attachments 1/RNAseq/CTC_RNA_seq"
    )


def test_lowercases_drive_letter():
    assert winpath_to_wsl(r"D:\data\sample.fastq.gz") == "/mnt/d/data/sample.fastq.gz"


def test_trailing_filename_preserved():
    win_path = r"C:\Users\user\reference\gencode.v46.transcripts.fa.gz"
    assert winpath_to_wsl(win_path) == "/mnt/c/Users/user/reference/gencode.v46.transcripts.fa.gz"


def test_posix_style_path_passthrough():
    assert winpath_to_wsl("/mnt/c/already/posix") == "/mnt/c/already/posix"
