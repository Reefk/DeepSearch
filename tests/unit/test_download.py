"""The model's download with byte progress (models/download.py): counting and the process's
messages. No network: ``snapshot_download`` and ``download_files`` are replaced."""

import json
from typing import Any

import pytest

from deepsearch.models import download
from deepsearch.models.download import REPORT_EVERY, Bytes, Tally
from deepsearch.models.registry import ModelError


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


# --- Bytes -------------------------------------------------------------------------------------


def test_shown_is_the_further_count_capped_at_the_total() -> None:
    assert Bytes(done=22, total=500, received=250).shown == 250  # Xet: received runs ahead
    assert Bytes(done=300, total=500, received=100).shown == 300
    assert Bytes(done=0, total=500, received=600).shown == 500  # never past the total
    assert Bytes(done=0, total=0).shown == 0  # all in the cache


# --- Tally -------------------------------------------------------------------------------------


def test_tally_reports_at_once_then_at_most_every_quarter_second() -> None:
    clock = Clock()
    reports: list[Bytes] = []
    tally = Tally(1000, reports.append, clock)

    tally.add(written=10)  # the first: reported at once
    tally.add(written=10)  # too soon
    clock.now += REPORT_EVERY
    tally.add(received=5)

    assert reports == [Bytes(10, 1000, 0), Bytes(20, 1000, 5)]


def test_tally_finish_always_reports_and_caps_written_at_the_total() -> None:
    reports: list[Bytes] = []
    tally = Tally(100, reports.append, Clock())

    tally.add(written=80)
    tally.add(written=80)  # too soon to report
    tally.finish()

    assert reports[-1] == Bytes(100, 100, 0)


def test_counting_bar_sorts_the_bars_by_kind_and_prints_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = Clock()
    reports: list[Bytes] = []
    tally = Tally(10_000, reports.append, clock)
    bar = tally.bar_class()

    files = bar(total=3, desc="Fetching 3 files")
    received = bar(total=None, unit="B", desc="Downloading bytes")
    written = bar(total=10_000, unit="B", desc="Reconstructing")
    files.update(1)  # a file count, not bytes
    received.update(400)
    clock.now += REPORT_EVERY
    written.update(1000)
    for each in (files, received, written):
        each.close()

    assert tally.now == Bytes(1000, 10_000, 400)
    assert reports == [Bytes(0, 10_000, 400), Bytes(1000, 10_000, 400)]
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


# --- download_files ----------------------------------------------------------------------------


class Planned:
    def __init__(self, size: int, will_download: bool) -> None:
        self.file_size = size
        self.will_download = will_download


def fake_hub(monkeypatch: pytest.MonkeyPatch, plan: list[Planned]) -> list[dict[str, Any]]:
    """``snapshot_download``: the dry run gives ``plan``; the download writes its bytes in two
    steps through the given bar. Returns the calls' keyword arguments."""
    import huggingface_hub

    calls: list[dict[str, Any]] = []

    def snapshot_download(repo: str, **kwargs: Any) -> Any:
        calls.append(kwargs)
        if kwargs.get("dry_run"):
            return plan
        bar = kwargs["tqdm_class"](total=None, unit="B", desc="Reconstructing")
        size = sum(item.file_size for item in plan if item.will_download)
        bar.update(size // 2)
        bar.update(size - size // 2)
        bar.close()
        return "folder"

    monkeypatch.setattr(huggingface_hub, "snapshot_download", snapshot_download)
    return calls


def test_download_files_reports_the_total_first_and_everything_at_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = fake_hub(monkeypatch, [Planned(600, True), Planned(400, True), Planned(50, False)])
    reports: list[Bytes] = []

    download.download_files("intfloat/multilingual-e5-small", "onnx/model.onnx", reports.append)

    assert reports[0] == Bytes(0, 1000, 0)  # what is in the cache already doesn't count
    assert reports[-1] == Bytes(1000, 1000, 0)
    assert [call.get("dry_run", False) for call in calls] == [True, False]
    assert calls[1]["revision"] == calls[0]["revision"]  # the pinned version, both times


def test_download_files_skips_the_download_when_all_is_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = fake_hub(monkeypatch, [Planned(600, False)])
    reports: list[Bytes] = []

    download.download_files("intfloat/multilingual-e5-small", "onnx/model.onnx", reports.append)

    assert len(calls) == 1  # the dry run only
    assert reports[-1] == Bytes(0, 0, 0)


def test_download_files_turns_any_failure_into_a_model_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import huggingface_hub

    def offline(repo: str, **kwargs: Any) -> Any:
        raise OSError("no internet")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", offline)

    with pytest.raises(ModelError, match="Could not download intfloat/multilingual-e5-small"):
        download.download_files("intfloat/multilingual-e5-small", "onnx/model.onnx")


# --- the download process ----------------------------------------------------------------------


def lines(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines()]


def test_main_writes_progress_then_done(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[tuple[str, str]] = []

    def fake(name: str, onnx_file: str, report: Any) -> None:
        asked.append((name, onnx_file))
        report(Bytes(5, 10, 7))

    monkeypatch.setattr(download, "download_files", fake)

    code = download.main(["--model", "some/model", "--onnx-file", "onnx/model.onnx"])

    assert code == 0
    assert asked == [("some/model", "onnx/model.onnx")]
    assert lines(capsys.readouterr().out) == [
        {"type": "progress", "done": 5, "total": 10, "received": 7},
        {"type": "done"},
    ]


def test_main_writes_failed_with_the_reason_in_ascii(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake(name: str, onnx_file: str, report: Any) -> None:
        raise ModelError("Could not download: אין חיבור")

    monkeypatch.setattr(download, "download_files", fake)

    code = download.main(["--model", "some/model", "--onnx-file", "onnx/model.onnx"])

    out = capsys.readouterr().out
    assert code == 1
    assert out.isascii()  # read by the app whatever the console's code page
    assert lines(out) == [{"type": "failed", "message": "Could not download: אין חיבור"}]


def test_command_runs_this_module_with_the_given_python() -> None:
    assert download.command("py", "some/model", "onnx/model.onnx") == [
        "py",
        "-m",
        "deepsearch.models.download",
        "--model",
        "some/model",
        "--onnx-file",
        "onnx/model.onnx",
    ]
