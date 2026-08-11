import gzip

from rnaseq_app.core.steps_coverage import MIN_TRANSCRIPT_LENGTH, build_coverage_bed
from rnaseq_app.core.steps_gene_coverage import (
    GeneNotFoundError,
    _select_longest_transcript_per_gene,
    _write_gene_bed,
)


def _write_knowngene_line(name, chrom, strand, tx_start, tx_end, exon_starts, exon_ends, protein_id="P1"):
    return "\t".join(
        [
            name,
            chrom,
            strand,
            str(tx_start),
            str(tx_end),
            str(tx_start),
            str(tx_end),
            str(len(exon_starts)),
            ",".join(str(x) for x in exon_starts) + ",",
            ",".join(str(x) for x in exon_ends) + ",",
            protein_id,
        ]
    )


def test_build_coverage_bed_filters_short_transcripts_and_caps_count(tmp_path):
    knowngene_gz = tmp_path / "knownGene.txt.gz"
    lines = [
        # short transcript, should be filtered out (<= MIN_TRANSCRIPT_LENGTH)
        _write_knowngene_line("NM_short", "chr1", "+", 1000, 1000 + MIN_TRANSCRIPT_LENGTH - 1, [1000], [1000 + MIN_TRANSCRIPT_LENGTH - 1]),
        # long transcript, should be kept
        _write_knowngene_line("NM_long", "chr1", "+", 2000, 2000 + MIN_TRANSCRIPT_LENGTH + 500, [2000, 2100], [2050, 2000 + MIN_TRANSCRIPT_LENGTH + 500]),
    ]
    with gzip.open(knowngene_gz, "wt") as fh:
        fh.write("\n".join(lines) + "\n")

    out_bed = tmp_path / "out.bed"
    n = build_coverage_bed(knowngene_gz, out_bed)

    assert n == 1
    content = out_bed.read_text().strip()
    fields = content.split("\t")
    assert fields[0] == "1"  # "chr" prefix stripped
    assert fields[3] == "NM_long"


def test_build_coverage_bed_caps_at_max_transcripts(tmp_path):
    knowngene_gz = tmp_path / "knownGene.txt.gz"
    lines = [
        _write_knowngene_line(f"NM_{i}", "chr1", "+", i * 10000, i * 10000 + MIN_TRANSCRIPT_LENGTH + 1, [i * 10000], [i * 10000 + MIN_TRANSCRIPT_LENGTH + 1])
        for i in range(1500)
    ]
    with gzip.open(knowngene_gz, "wt") as fh:
        fh.write("\n".join(lines) + "\n")

    out_bed = tmp_path / "out.bed"
    n = build_coverage_bed(knowngene_gz, out_bed)
    assert n == 1000


def test_select_longest_transcript_per_gene_picks_max_length():
    transcripts = [
        {"gene": "TP53", "name": "NM_1", "chrom": "chr17", "strand": "+", "tx_start": 100, "tx_end": 200, "tx_len": 100, "exon_starts": [100], "exon_ends": [200]},
        {"gene": "TP53", "name": "NM_2", "chrom": "chr17", "strand": "+", "tx_start": 100, "tx_end": 500, "tx_len": 400, "exon_starts": [100], "exon_ends": [500]},
    ]
    selected = _select_longest_transcript_per_gene(transcripts, ["TP53"])
    assert len(selected) == 1
    assert selected[0]["name"] == "NM_2"


def test_select_longest_transcript_raises_on_missing_gene():
    transcripts = [
        {"gene": "TP53", "name": "NM_1", "chrom": "chr17", "strand": "+", "tx_start": 100, "tx_end": 200, "tx_len": 100, "exon_starts": [100], "exon_ends": [200]},
    ]
    try:
        _select_longest_transcript_per_gene(transcripts, ["TP53", "NOTAGENE"])
        assert False, "expected GeneNotFoundError"
    except GeneNotFoundError as exc:
        assert exc.missing_genes == ["NOTAGENE"]


def test_write_gene_bed_strips_chr_prefix(tmp_path):
    selected = [
        {"gene": "TP53", "chrom": "chr17", "strand": "-", "tx_start": 100, "tx_end": 300, "exon_starts": [100, 200], "exon_ends": [150, 300]},
    ]
    out_bed = tmp_path / "genes.bed"
    _write_gene_bed(selected, out_bed)
    fields = out_bed.read_text().strip().split("\t")
    assert fields[0] == "17"
    assert fields[3] == "TP53"
    assert fields[9] == "2"  # exon count
