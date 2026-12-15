"""The vector index's changes file (store/delta.py, ADR-003 amendment of 2026-12-15)."""

from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store import delta
from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import Precision, VectorIndex, VectorIndexError, load_index

DIMS = 16


def unit_rows(count: int, seed: int) -> npt.NDArray[np.float32]:
    rows = np.random.default_rng(seed).normal(size=(count, DIMS)).astype(np.float32)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


@pytest.fixture(params=["int8", "float16"])
def precision(request: pytest.FixtureRequest) -> Precision:
    return request.param


@pytest.fixture
def saved(tmp_path: Path, precision: Precision) -> tuple[Path, ExactIndex]:
    """An index of chunks 1..10 saved to a file, and the same index in memory."""
    index = ExactIndex(DIMS, precision)
    index.add(range(1, 11), unit_rows(10, seed=1))
    path = tmp_path / "vectors.index"
    index.save(path)
    return path, index


def change(path: Path, index: VectorIndex, seed: int = 2) -> None:
    """Chunks 3 and 4 removed, 5 replaced and 11 added: saved as one append."""
    index.remove([3, 4])
    index.add([5, 11], unit_rows(2, seed))
    delta.append(delta.delta_path(path), index, added=[5, 11], removed=[3, 4])


def same(a: VectorIndex, b: VectorIndex) -> bool:
    ids = sorted(a.chunk_ids())
    return ids == sorted(b.chunk_ids()) and np.array_equal(a.vectors(ids), b.vectors(ids))


def test_adds_and_removals_survive_a_reload(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    change(path, index)

    reloaded, replayed = delta.open_index(path, dims=DIMS)

    assert same(reloaded, index)  # exactly the same numbers, not just close
    assert 3 not in reloaded and 11 in reloaded
    assert replayed.end == replayed.size == delta.delta_path(path).stat().st_size


def test_the_index_file_itself_is_not_written(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    before = path.read_bytes()

    change(path, index)

    assert path.read_bytes() == before


def test_appends_add_up_in_order(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    change(path, index)
    index.remove([11])  # added by the first append, removed by the second
    delta.append(delta.delta_path(path), index, added=[], removed=[11])
    index.add([3], unit_rows(1, seed=3))  # removed by the first, back in the third
    delta.append(delta.delta_path(path), index, added=[3], removed=[])

    assert same(delta.open_index(path, dims=DIMS)[0], index)


def test_replaying_twice_changes_nothing(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    change(path, index)
    reloaded, _ = delta.open_index(path, dims=DIMS)

    delta.replay(delta.delta_path(path), reloaded)

    assert same(reloaded, index)


def test_replaying_on_an_index_that_holds_the_changes_changes_nothing(
    saved: tuple[Path, ExactIndex],
) -> None:
    """A crash after a merge wrote the whole index, before the changes file was deleted."""
    path, index = saved
    change(path, index)
    index.save(path)  # the merge

    assert same(delta.open_index(path, dims=DIMS)[0], index)


def test_a_record_cut_short_is_ignored(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    change(path, index)
    good = delta.delta_path(path).stat().st_size
    before_last = load_index(path, dims=DIMS)
    delta.replay(delta.delta_path(path), before_last)
    index.add([12], unit_rows(1, seed=4))
    delta.append(delta.delta_path(path), index, added=[12], removed=[])
    with delta.delta_path(path).open("r+b") as file:
        file.truncate(good + 20)  # the crash: the last record only partly written

    reloaded, replayed = delta.open_index(path, dims=DIMS)

    assert same(reloaded, before_last)
    assert 12 not in reloaded
    assert (replayed.end, replayed.size) == (good, good + 20)


def test_a_damaged_record_is_ignored_with_everything_after_it(
    saved: tuple[Path, ExactIndex],
) -> None:
    path, index = saved
    expected = load_index(path, dims=DIMS)
    change(path, index)
    data = bytearray(delta.delta_path(path).read_bytes())
    data[-1] ^= 0xFF  # one byte of the last vector changed
    delta.delta_path(path).write_bytes(bytes(data))

    reloaded, _ = delta.open_index(path, dims=DIMS)

    expected.remove([3, 4])  # the removals are a record of their own, before the vectors
    assert same(reloaded, expected)


def test_the_next_append_cuts_off_a_record_cut_short(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    change(path, index)
    with delta.delta_path(path).open("ab") as file:
        file.write(b"\x40\x00\x00\x00 half a record")

    index.add([12], unit_rows(1, seed=5))
    delta.append(delta.delta_path(path), index, added=[12], removed=[])

    reloaded, replayed = delta.open_index(path, dims=DIMS)
    assert same(reloaded, index)
    assert replayed.end == replayed.size


def test_an_append_with_no_changes_writes_nothing(tmp_path: Path) -> None:
    index = ExactIndex(DIMS)

    assert delta.append(tmp_path / "v.delta", index, added=[], removed=[]) == 0
    assert not (tmp_path / "v.delta").exists()


def test_no_changes_file_replays_nothing(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved

    reloaded, replayed = delta.open_index(path, dims=DIMS)

    assert same(reloaded, index)
    assert replayed == delta.Replayed(0, 0)


def test_a_changes_file_of_other_vectors_is_refused(saved: tuple[Path, ExactIndex]) -> None:
    path, _ = saved
    other = ExactIndex(DIMS * 2)
    other.add([1], np.eye(1, DIMS * 2, dtype=np.float32))
    delta.append(delta.delta_path(path), other, added=[1], removed=[])

    with pytest.raises(VectorIndexError, match="another size or precision"):
        delta.open_index(path, dims=DIMS)


def test_a_file_that_is_not_a_changes_file_is_refused(saved: tuple[Path, ExactIndex]) -> None:
    path, _ = saved
    delta.delta_path(path).write_bytes(b"something else entirely, long enough for a header")

    with pytest.raises(VectorIndexError, match="not a vector changes file"):
        delta.open_index(path, dims=DIMS)


def test_the_file_records_when_it_was_started(saved: tuple[Path, ExactIndex]) -> None:
    path, index = saved
    index.remove([1])
    delta.append(delta.delta_path(path), index, added=[], removed=[1], clock=lambda: 1000.0)
    index.remove([2])
    delta.append(delta.delta_path(path), index, added=[], removed=[2], clock=lambda: 2000.0)

    assert delta.created_at(delta.delta_path(path)) == 1000.0
    assert delta.created_at(path) is None  # not a changes file
    assert delta.created_at(path.with_name("missing")) is None


def test_a_merge_is_due_when_the_changes_pass_a_share_of_the_index(
    saved: tuple[Path, ExactIndex],
) -> None:
    path, index = saved
    settings = VectorIndexSettings(delta_merge_percent=50, delta_merge_hours=24)
    assert not delta.merge_due(path, settings)  # no changes file

    change(path, index)
    share = delta.delta_path(path).stat().st_size / path.stat().st_size * 100
    below = VectorIndexSettings(delta_merge_percent=share + 1)
    above = VectorIndexSettings(delta_merge_percent=share - 1)

    assert not delta.merge_due(path, below)
    assert delta.merge_due(path, above)


def test_a_merge_is_due_once_the_changes_file_is_old_enough(
    saved: tuple[Path, ExactIndex],
) -> None:
    path, index = saved
    index.remove([1])
    delta.append(delta.delta_path(path), index, added=[], removed=[1], clock=lambda: 0.0)
    settings = VectorIndexSettings(delta_merge_percent=100, delta_merge_hours=24)

    assert not delta.merge_due(path, settings, clock=lambda: 23.9 * 3600)
    assert delta.merge_due(path, settings, clock=lambda: 24.1 * 3600)


def test_discard_deletes_the_file_and_accepts_none(tmp_path: Path) -> None:
    path = tmp_path / "v.delta"
    path.write_bytes(b"x")

    delta.discard(path)
    delta.discard(path)  # already gone: nothing to do

    assert not path.exists()


def test_a_changed_chunk_costs_about_half_a_kilobyte_at_384_numbers(tmp_path: Path) -> None:
    """The size the plan promised (int8, the default): id, scale and codes, plus a share of the
    record header, for each changed passage."""
    dims = 384
    index = ExactIndex(dims)
    rows = np.random.default_rng(6).normal(size=(100, dims)).astype(np.float32)
    index.add(range(100), rows / np.linalg.norm(rows, axis=1, keepdims=True))
    path = tmp_path / "v.delta"
    delta.append(path, index, added=[0], removed=[])  # the header

    written = delta.append(path, index, added=list(range(100)), removed=list(range(100, 200)))

    assert 384 + 8 + 4 + 8 < written / 100 < 450
