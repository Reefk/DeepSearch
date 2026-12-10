"""The count-only scan's arithmetic (the scan itself runs by hand, on real folders)."""

import json

import pytest
from scan_text import FileCount, Scan, parse_speeds, summarize

from deepsearch.ingest.scanner import SkipReason


def file(chunks: int, content: str, ext: str = "pdf") -> FileCount:
    return FileCount(
        ext, chunks, tokens=chunks * 300, text_bytes=chunks * 1000, content_hash=content
    )


def test_totals_duplicates_and_caps() -> None:
    found = Scan(files=[file(10, "a"), file(10, "a", "md"), file(250, "b"), file(60, "c")])
    found.empty["pdf"] = 2
    found.skipped[SkipReason.TOO_LARGE] = 1

    summary = summarize(found, speeds={"laptop": 0.5}, tokens_per_chunk=400)

    assert summary["files_with_text"] == 4
    assert summary["chunks"] == 330
    assert summary["files_without_text"] == {"pdf": 2}
    assert summary["skipped"] == {"too large": 1}
    assert summary["duplicates"] == {"files": 1, "chunks": 10}  # the second "a"
    assert summary["caps"]["48"] == {"files_over": 2, "chunks_in_them": 310, "chunks_saved": 214}
    assert summary["caps"]["200"] == {"files_over": 1, "chunks_in_them": 250, "chunks_saved": 50}
    assert summary["by_type"]["md"] == {"files": 1, "chunks": 10, "text_mb": 0.0}
    assert summary["vectors_mb"] == round(330 * 512 / 1e6, 1)
    assert summary["largest_files_chunks"][:2] == [250, 60]
    # 330 chunks at 0.5/s = 0.18 h; by tokens 330 * 300 / 400 = 247.5 full chunks = 0.14 h
    assert summary["hours_to_index"]["laptop"] == {"every_chunk_full_size": 0.2, "by_tokens": 0.1}


def test_the_summary_holds_numbers_only() -> None:
    summary = summarize(Scan(files=[file(3, "secret-hash")]), speeds={}, tokens_per_chunk=400)
    assert "secret-hash" not in json.dumps(summary)  # no hashes, names or text leave the scan


def test_speeds_are_label_equals_chunks_per_second() -> None:
    assert parse_speeds(["laptop = today=0.31", "ci=2"]) == {"laptop = today": 0.31, "ci": 2.0}
    for bad in ["0.31", "laptop=0", "=1"]:
        with pytest.raises(ValueError, match=r"write|speed"):
            parse_speeds([bad])
