"""The app benchmark's report (the timing runs start the packaged app, by hand)."""

from bench_app import Round, summary
from bench_indexing import Latency


def a_round(start: float, p95: float, memory: float) -> Round:
    return Round(start_s=start, all_files=Latency(10, 100.0, p95), app_mb=memory)


def test_the_report_shows_the_middle_round_and_the_range() -> None:
    rounds = [a_round(9.0, 300.0, 900), a_round(3.0, 200.0, 1100), a_round(4.0, 250.0, 1000)]

    rows = dict(summary(rounds))

    assert rows["Later starts, until the window shows"] == "4.0 s (3.0-9.0)"
    assert rows["Search, all files"] == "p50 100 ms, p95 250 ms (200-300)"


def test_memory_is_the_largest_seen_not_the_middle() -> None:
    rows = dict(summary([a_round(1.0, 1.0, 900), a_round(1.0, 1.0, 1100), a_round(1.0, 1.0, 1000)]))

    assert rows["Memory, app"] == "1100 MB"
