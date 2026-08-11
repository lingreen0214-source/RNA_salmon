from pathlib import Path

from rnaseq_app.core.sample_pairing import pair_fastq_files


def test_pairs_simple_illumina_naming():
    files = [
        "PatientX_S01_L001_R1_001.fastq.gz",
        "PatientX_S01_L001_R2_001.fastq.gz",
        "PatientY_S02_L001_R1_001.fastq.gz",
        "PatientY_S02_L001_R2_001.fastq.gz",
    ]
    result = pair_fastq_files(files)
    assert len(result.pairs) == 2
    assert not result.unmatched
    assert not result.ambiguous
    assert not result.unrecognized
    labels = {p.label for p in result.pairs}
    assert labels == {"PatientX_S01_L001", "PatientY_S02_L001"}


def test_pairs_without_001_suffix():
    files = ["CRC-14-12_R1.fastq.gz", "CRC-14-12_R2.fastq.gz"]
    result = pair_fastq_files(files)
    assert len(result.pairs) == 1
    assert result.pairs[0].r1.name == "CRC-14-12_R1.fastq.gz"
    assert result.pairs[0].r2.name == "CRC-14-12_R2.fastq.gz"


def test_default_label_extracts_sample_number():
    files = [
        "Cellentia_Sample_11_S87_L004_R1_001.fastq.gz",
        "Cellentia_Sample_11_S87_L004_R2_001.fastq.gz",
    ]
    result = pair_fastq_files(files)
    assert result.pairs[0].label == "Sample_11"


def test_handles_paths_with_spaces():
    base = Path("C:/Users/user/OneDrive - Cellentia/Attachments 1/RNAseq/CTC_RNA_seq")
    files = [
        base / "Cellentia_Sample_16_S86_L004_R1_001.fastq.gz",
        base / "Cellentia_Sample_16_S86_L004_R2_001.fastq.gz",
    ]
    result = pair_fastq_files(files)
    assert len(result.pairs) == 1
    assert result.pairs[0].r1.parent == base


def test_unmatched_single_read():
    files = ["Orphan_S01_L001_R1_001.fastq.gz"]
    result = pair_fastq_files(files)
    assert not result.pairs
    assert "Orphan_S01_L001_001" in result.unmatched


def test_ambiguous_duplicate_files_flagged_not_guessed():
    files = [
        "Sample_A_R1_001.fastq.gz",
        "Sample_A_R1_001.fastq.gz",  # dropped twice by accident
        "Sample_A_R2_001.fastq.gz",
    ]
    result = pair_fastq_files(files)
    assert not result.pairs
    assert "Sample_A_001" in result.ambiguous


def test_unrecognized_non_fastq_file():
    files = ["notes.txt", "Sample_A_R1_001.fastq.gz", "Sample_A_R2_001.fastq.gz"]
    result = pair_fastq_files(files)
    assert len(result.pairs) == 1
    assert Path("notes.txt") in result.unrecognized


def test_fq_gz_extension_supported():
    files = ["Sample_B_R1_001.fq.gz", "Sample_B_R2_001.fq.gz"]
    result = pair_fastq_files(files)
    assert len(result.pairs) == 1
