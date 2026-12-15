"""The indexing benchmark script's own logic (the timing runs with a real model are by hand)."""

import json
import os
from pathlib import Path

import pytest
from bench_indexing import (
    Latency,
    Result,
    edit_one_file,
    latency,
    markdown,
    memory_of,
    own_bytes_written,
    own_peak_memory,
    read_queries,
)


def test_latency_gives_the_median_the_slow_end_and_the_share_with_results() -> None:
    searches = [(float(ms), ms % 4) for ms in range(1, 101)]  # 1 .. 100 ms; every 4th finds none

    result = latency(searches)

    assert result.searches == 100
    assert result.p50_ms == 50.5
    assert result.p95_ms == 95.0
    assert result.with_results == 0.75


def test_no_searches_give_zeros_not_an_error() -> None:
    assert latency([]) == Latency()


def test_the_2x_rule_uses_the_second_half_of_indexing() -> None:
    result = Result(name="x", model="m")
    result.while_indexing = Latency(10, 5.0, 10.0)  # early searches on an empty index: quick
    result.second_half = Latency(5, 30.0, 90.0)
    result.idle = Latency(20, 20.0, 40.0)

    assert result.p95_ratio == pytest.approx(2.25)
    assert "NOT met" in markdown(result)


def test_the_table_says_met_within_2x() -> None:
    result = Result(name="x", model="m")
    result.second_half = Latency(5, 30.0, 60.0)
    result.idle = Latency(20, 20.0, 40.0)

    assert "1.50x (rule: within 2x, met)" in markdown(result)


def test_queries_are_read_from_every_file(tmp_path: Path) -> None:
    first, second = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    first.write_text(json.dumps({"id": "q1", "query": "lease"}) + "\n\n", encoding="utf-8")
    second.write_text(json.dumps({"id": "q2", "query": "חוזה"}) + "\n", encoding="utf-8")

    assert read_queries([first, second]) == ["lease", "חוזה"]


def test_no_queries_at_all_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")

    with pytest.raises(ValueError, match="no queries"):
        read_queries([empty])


def test_one_edit_adds_a_line_to_the_first_text_file_only(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    first, other = tmp_path / "a.txt", tmp_path / "b" / "c.txt"
    first.write_text("one", encoding="utf-8")
    other.write_text("two", encoding="utf-8")

    edited = edit_one_file(tmp_path)

    assert edited == first
    assert first.read_text(encoding="utf-8").startswith("one\n")
    assert other.read_text(encoding="utf-8") == "two"


def test_this_process_can_be_measured(tmp_path: Path) -> None:
    before = own_bytes_written()
    with (tmp_path / "data.bin").open("wb") as file:
        file.write(os.urandom(1 << 20))
        file.flush()
        os.fsync(file.fileno())

    assert own_peak_memory() > 0
    assert memory_of(os.getpid()) > 0
    assert own_bytes_written() >= before


def test_a_process_that_is_gone_uses_no_memory() -> None:
    assert memory_of(2**22 + 7) == 0  # far above any real process id here
