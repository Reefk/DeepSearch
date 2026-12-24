"""The CLI's formatting helpers (cli/output.py)."""

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pytest
from rich.text import Text

from deepsearch.cli import output
from deepsearch.ingest.pipeline import IndexReport
from deepsearch.ingest.scanner import FoundFile, SkipReason
from deepsearch.search.results import FileHit
from deepsearch.store.catalog import FailedFile, FileStatus, IndexSummary
from deepsearch.store.maintenance import Compacted


def plain(lines: Sequence[Text]) -> list[str]:
    return [line.plain for line in lines]


@pytest.mark.parametrize(
    ("kind", "start", "end", "expected"),
    [
        ("page", 3, 3, "page 3"),
        ("page", 3, 4, "pages 3-4"),
        ("line", 10, 24, "lines 10-24"),
        ("paragraph", 2, 5, "paragraphs 2-5"),
        ("sheet", 1, 2, "sheets 1-2"),
        ("slide", 4, 4, "slide 4"),
        ("chapter", 1, 2, "chapter 1-2"),  # a kind without a plural keeps its name
    ],
)
def test_locator(kind: str, start: int, end: int, expected: str) -> None:
    assert output.locator(kind, start, end) == expected


def test_a_short_snippet_is_put_on_one_line() -> None:
    assert output.snippet("Tomato  soup\n\nwith\tbasil") == "Tomato soup with basil"


def test_a_long_snippet_is_cut_at_a_space() -> None:
    text = "word " * 100

    cut = output.snippet(text, limit=50)

    assert cut.endswith("word…")
    assert len(cut) <= 50


def test_a_snippet_of_one_very_long_word_is_cut_inside_it() -> None:
    cut = output.snippet("x" * 300, limit=50)

    assert cut == "x" * 49 + "…"


@pytest.mark.parametrize(
    ("n_bytes", "expected"),
    [
        (0, "0 bytes"),
        (999, "999 bytes"),
        (1000, "1.0 KB"),
        (1_536_000, "1.5 MB"),
        (999_950, "1.0 MB"),  # not "1000.0 KB"
        (650_000_000_000, "650.0 GB"),
        (2_500_000_000_000, "2.5 TB"),
    ],
)
def test_size(n_bytes: int, expected: str) -> None:
    assert output.size(n_bytes) == expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0.4, "0 s"), (59, "59 s"), (95, "1 min 35 s"), (3725, "1 h 2 min")],
)
def test_duration(seconds: float, expected: str) -> None:
    assert output.duration(seconds) == expected


def test_the_progress_line_escapes_and_shortens_the_file_name() -> None:
    report = IndexReport(found=1234, embedded=56, failed=2)
    bracketed = FoundFile(Path("C:/docs/report [final].pdf"), Path("C:/docs"), "pdf", 1, 1)
    long = FoundFile(Path("C:/docs/" + "n" * 80 + ".txt"), Path("C:/docs"), "txt", 1, 1)

    assert output.progress(bracketed.path, report) == (
        "1,234 files checked · 0 read · 56 embedded · 2 failed   [dim]report \\[final].pdf[/]"
    )
    assert "n" * 49 + "…[/]" in output.progress(long.path, report)


def test_the_index_report_shows_only_what_happened() -> None:
    report = IndexReport(
        found=10,
        unchanged=7,
        embedded=3,
        chunks=12,
        copies=1,
        skipped=Counter({SkipReason.HIDDEN: 2, SkipReason.UNSUPPORTED: 1}),
    )

    lines = plain(output.index_report(report, 95))

    assert lines == [
        "Done in 1 min 35 s: 10 files found.",
        "        3  embedded (12 chunks)",
        "        1  copies of other files (they share their chunks: nothing embedded)",
        "        7  unchanged",
        "Skipped: 2 hidden, 1 unsupported type.",
    ]


def test_the_index_report_says_how_much_of_long_files_waits_for_keyword_search() -> None:
    report = IndexReport(found=2, embedded=2, chunks=400, capped=1, keyword_only=19157, recapped=3)

    lines = plain(output.index_report(report, 1))

    assert lines[2:] == [
        "1 long file: only the first chunks are searched by meaning; 19,157 more chunks are kept "
        "for keyword search (`chunking.max_chunks_per_file`).",
        "The cap on chunks per file changed: 3 long files were read again.",
    ]


def test_the_index_report_says_when_big_files_text_was_cut() -> None:
    report = IndexReport(found=1, embedded=1, chunks=200, text_cut=1, text_recapped=2)

    lines = plain(output.index_report(report, 1))

    assert lines[2:] == [
        "1 very big file: only the first part of the text is stored for keyword search "
        "(`chunking.max_text_mb_per_file`).",
        "The cap on stored text per file changed: 2 big files were read again.",
    ]


def test_stats_split_the_chunks_of_long_files() -> None:
    summary = IndexSummary(
        files={**dict.fromkeys(FileStatus, 0), FileStatus.INDEXED: 2},
        chunks=19557,
        indexed_bytes=0,
        last_indexed_at=None,
        failed=[],
        keyword_only=19157,
    )

    lines = plain(
        output.stats(
            summary,
            None,
            db_path=Path("C:/data/deepsearch.db"),
            db_bytes=4096,
            vectors_path=Path("C:/data/vectors.usearch"),
            vectors_bytes=None,
        )
    )

    assert lines[4] == (
        "Chunks        19,557: 400 searched by meaning, 19,157 from long files kept for keyword "
        "search"
    )


def test_the_index_report_warns_about_redone_repaired_and_unreachable() -> None:
    report = IndexReport(
        found=5,
        embedded=5,
        redo_all="the model or chunk settings changed (embed_dims)",
        repaired=2,
        stale_vectors=3,
        missing_roots=[Path("E:/backup")],
    )

    lines = plain(output.index_report(report, 1))

    assert lines[2:] == [
        "Every file was embedded again: the model or chunk settings changed (embed_dims).",
        "Repaired after an interrupted run: 2 files redone, 3 leftover vectors removed.",
        f"Couldn't reach {Path('E:/backup')}: its files were left in the index as they were.",
    ]


def test_no_results() -> None:
    assert plain(output.hits([])) == ["No results."]


def test_a_hit_shows_name_place_score_path_and_snippet() -> None:
    hit = FileHit("C:/docs/policy.pdf", 0.8712, 7, "page", 2, 3, "Policy  HI-4410-2025\ncovers")

    assert plain(output.hits([hit])) == [
        " 1. policy.pdf  pages 2-3  0.87",
        "    C:/docs/policy.pdf",
        "    Policy HI-4410-2025 covers",
    ]


def test_a_hit_lists_its_copies_and_counts_the_rest() -> None:
    copies = tuple(f"D:/backup {n}/policy.pdf" for n in range(1, 6))
    hit = FileHit("C:/docs/policy.pdf", 0.8712, 7, "page", 2, 3, "covers", also_at=copies)

    assert plain(output.hits([hit])) == [
        " 1. policy.pdf  pages 2-3  0.87",
        "    C:/docs/policy.pdf",
        "    also at D:/backup 1/policy.pdf",
        "    also at D:/backup 2/policy.pdf",
        "    also at D:/backup 3/policy.pdf",
        "    and 2 more copies",
        "    covers",
    ]


def test_stats_say_how_many_files_are_copies() -> None:
    summary = IndexSummary(
        files={**dict.fromkeys(FileStatus, 0), FileStatus.INDEXED: 3},
        chunks=40,
        indexed_bytes=0,
        last_indexed_at=None,
        failed=[],
        copies=1,
    )

    lines = plain(
        output.stats(
            summary,
            None,
            db_path=Path("C:/data/deepsearch.db"),
            db_bytes=4096,
            vectors_path=Path("C:/data/vectors.usearch"),
            vectors_bytes=None,
        )
    )

    assert (
        lines[4] == "Chunks        40  (1 indexed file is a copy of another and shares its chunks)"
    )


def test_stats_say_how_many_failed_files_are_listed() -> None:
    summary = IndexSummary(
        files={**dict.fromkeys(FileStatus, 0), FileStatus.FAILED: 25},
        chunks=0,
        indexed_bytes=0,
        last_indexed_at=None,
        failed=[FailedFile("C:/a.docx", "broken")],
    )

    lines = plain(
        output.stats(
            summary,
            None,
            db_path=Path("C:/data/deepsearch.db"),
            db_bytes=4096,
            vectors_path=Path("C:/data/vectors.usearch"),
            vectors_bytes=None,
        )
    )

    assert lines[2] == "Model         none yet"
    assert lines[6] == "Last indexed  never"
    assert lines[7:] == ["Failed files (first 1 of 25):", "  C:/a.docx  broken"]


def test_the_profile_shows_each_stage_with_its_share_and_the_speed() -> None:
    report = IndexReport(chunks=30, stage_seconds={"scan": 1.0, "embed": 6.0, "db_write": 3.0})

    lines = plain(output.profile(report))

    assert lines[0] == "Time per stage:"
    assert any(line.startswith("  embed") and "60.0 %" in line for line in lines)
    assert any(line.startswith("  scan") and "10.0 %" in line for line in lines)
    assert any(line.startswith("  total") and "10.00 s" in line for line in lines)
    assert lines[-1] == "30 chunks embedded, 5.00 chunks/s while embedding."


def test_the_profile_of_a_run_that_embedded_nothing_has_no_speed() -> None:
    lines = plain(output.profile(IndexReport()))

    assert any("0.0 %" in line for line in lines)  # no division by zero
    assert lines[-1] == "0 chunks embedded, - chunks/s while embedding."


def test_compact_is_suggested_only_when_much_of_the_database_is_free() -> None:
    assert output.compact_hint(9_000_000, 20_000_000) == []  # under 10 MB
    assert output.compact_hint(12_000_000, 60_000_000) == []  # under a quarter of the file

    (line,) = plain(output.compact_hint(38_000_000, 68_000_000))

    assert line == (
        "38.0 MB of the database (68.0 MB) is free space: run `deepsearch compact` to give it "
        "back to the disk."
    )


def test_compacted_shows_the_size_before_and_after() -> None:
    (line,) = plain(output.compacted(Compacted(68_100_000, 30_200_000)))

    assert line == "Compacted: 68.1 MB -> 30.2 MB (37.9 MB given back)."


def test_a_hit_marks_the_query_words_in_its_snippet() -> None:
    hit = FileHit("C:/docs/invoice.txt", 0.5, 7, "line", 1, 1, "Invoice INV-2024-11 for the order")

    (_, _, line) = output.hits([hit], "inv 2024")

    assert line.plain == "    Invoice INV-2024-11 for the order"
    marked = [line.plain[span.start : span.end] for span in line.spans]
    assert marked == ["INV-2024-11"]
    assert all(span.style == output.MARK_STYLE for span in line.spans)


def test_a_hybrid_hit_says_which_searches_found_it() -> None:
    hit = FileHit("C:/a.txt", 0.03, 1, "line", 1, 1, "text", matched_by=("meaning", "words"))

    assert plain(output.hits([hit]))[0] == " 1. a.txt  line 1  0.03  meaning + words"


def test_a_file_found_by_name_only_has_no_snippet() -> None:
    hit = FileHit("C:/photos/beach_2024.jpg", 1.5, 0, "name", 0, 0, "", matched_by=("name",))

    assert plain(output.hits([hit], "beach")) == [
        " 1. beach_2024.jpg  name only  1.50  name",
        "    C:/photos/beach_2024.jpg",
    ]


def test_stats_count_the_files_kept_by_name_only() -> None:
    summary = IndexSummary(
        files={**dict.fromkeys(FileStatus, 0), FileStatus.INDEXED: 3, FileStatus.NAME_ONLY: 3911},
        chunks=40,
        indexed_bytes=0,
        last_indexed_at=None,
        failed=[],
    )

    lines = plain(
        output.stats(
            summary,
            None,
            db_path=Path("C:/data/deepsearch.db"),
            db_bytes=4096,
            vectors_path=Path("C:/data/vectors.usearch"),
            vectors_bytes=None,
        )
    )

    assert lines[3] == (
        "Files         3 indexed · 0 waiting · 0 with no text · 0 failed · 3,911 by name only"
    )


# --- eval compare ---


def test_comparison_shows_the_range_and_flags_a_change_that_may_be_noise() -> None:
    from deepsearch.eval.compare import Change, Interval

    changes = [
        Change("all", "ndcg_10", 0.80, 0.85, Interval(0.02, 0.08, 64)),
        Change("all", "recall_10", 0.90, 0.91, Interval(-0.01, 0.03, 64)),
        Change("all", "mrr_10", 0.70, 0.70, Interval(0.0, 0.0, 64)),
    ]

    lines = [line.plain for line in output.comparison(changes, ("a", "b"), ((1, 2), (1, 2)))]

    ndcg, recall, mrr = (
        next(text for text in lines if label in text)
        for label in ("nDCG@10", "Recall@10", "MRR@10")
    )
    assert ndcg.endswith("+0.050  [+0.020, +0.080]")  # away from 0: no note
    assert recall.endswith("[-0.010, +0.030]  may be noise")
    assert mrr.endswith("+0.000  [+0.000, +0.000]")  # no change: nothing to flag
    assert any("paired bootstrap" in line for line in lines)
