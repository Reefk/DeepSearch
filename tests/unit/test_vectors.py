"""What every vector index must do (exact and HNSW alike, each with 2- and 1-byte numbers), and
how the kind is chosen.

The tests specific to one kind are in ``test_exact.py`` and ``test_hnsw.py``.
"""

import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from pydantic import ValidationError
from usearch_check import require_usearch

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store import vectors
from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import (
    Neighbour,
    VectorIndex,
    VectorIndexError,
    load_index,
    new_index,
    usearch_problem,
)

DIMS = 16
Rows = npt.NDArray[np.float32]


def unit_vectors(n: int, dims: int = DIMS, seed: int = 0) -> Rows:
    rows = np.random.default_rng(seed).standard_normal((n, dims))
    return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)


@pytest.fixture(params=["exact-float16", "exact-int8", "hnsw-float16"])
def kind(request: pytest.FixtureRequest) -> str:
    """The kind of index and the precision of its numbers."""
    if str(request.param).startswith("hnsw"):
        require_usearch()
    return str(request.param)


def make(kind: str, dims: int = DIMS) -> VectorIndex:
    name, precision = kind.split("-")
    settings = VectorIndexSettings(kind=name, precision=precision)  # pyright: ignore[reportArgumentType]
    return new_index(dims, settings)


def rounding(kind: str) -> float:
    """How far a stored number may be from the one added: float16 keeps ~3 decimal places; int8
    moves a number by at most 1/254 of the vector's largest."""
    return 2e-3 if kind.endswith("float16") else 5e-3


def filled(kind: str, n: int = 100, first_id: int = 1) -> tuple[VectorIndex, list[int], Rows]:
    index = make(kind)
    ids = list(range(first_id, first_id + n))
    rows = unit_vectors(n)
    index.add(ids, rows)
    return index, ids, rows


# --- The interface, for both kinds ---


def test_a_new_index_is_empty(kind: str) -> None:
    index = make(kind)
    assert index.dims == DIMS
    assert len(index) == 0
    assert index.chunk_ids() == []
    assert index.unused_slots == 0


def test_search_finds_the_nearest_chunks_best_first_with_their_scores(kind: str) -> None:
    index, ids, rows = filled(kind, 200, first_id=1000)
    query = rows[7]

    hits = index.search(query, 5)

    # The true order of what the index holds: rounding can swap two close neighbours.
    exact = np.argsort(-(index.vectors(ids) @ query))[:5]
    assert [hit.chunk_id for hit in hits] == [ids[i] for i in exact]
    assert hits[0].chunk_id == 1007
    assert hits[0].score == pytest.approx(1, abs=rounding(kind))
    for hit in hits:  # scores are the inner products, up to the stored numbers' rounding
        expected = float(rows[hit.chunk_id - 1000] @ query)
        assert hit.score == pytest.approx(expected, abs=rounding(kind))
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)
    assert all(isinstance(hit, Neighbour) for hit in hits)


def test_every_vector_can_be_found_after_adding_and_rebuilding(kind: str) -> None:
    """usearch's parallel add can leave a vector that no search reaches (usearch issue #735).
    Measured before the fix: 1,951 of 2,000 builds of these 200 vectors lost at least one."""
    index, ids, rows = filled(kind, 200, first_id=1000)

    for current in (index, index.rebuilt()):
        found = [current.search(vector, 1)[0].chunk_id for vector in rows]
        assert found == ids


def test_asking_for_more_than_there_is_returns_everything(kind: str) -> None:
    index, ids, rows = filled(kind, 3)
    assert sorted(hit.chunk_id for hit in index.search(rows[0], 10)) == ids
    assert make(kind).search(rows[0], 10) == []


def test_adding_a_chunk_again_replaces_its_vector(kind: str) -> None:
    """After a crash a file is embedded again, while the saved index may still hold its vectors."""
    index, _, rows = filled(kind, 2)

    index.add([1], rows[1:2])

    assert len(index) == 2
    np.testing.assert_allclose(index.vectors([1])[0], rows[1], atol=rounding(kind))


def test_removed_chunks_are_never_found(kind: str) -> None:
    index, _, rows = filled(kind, 50)

    assert index.remove([3, 4, 999]) == 2  # 999 was never added: ignored
    assert index.remove([3]) == 0

    assert len(index) == 48
    assert 3 not in index
    assert 5 in index
    assert {hit.chunk_id for hit in index.search(rows[2], 50)}.isdisjoint({3, 4})


def test_a_rebuild_keeps_every_vector_and_no_unused_space(kind: str) -> None:
    index, ids, _ = filled(kind, 100)
    index.remove(ids[:40])
    index.add([500, 501], unit_vectors(2, seed=1))

    fresh = index.rebuilt()

    assert fresh.unused_slots == 0
    assert sorted(fresh.chunk_ids()) == sorted(index.chunk_ids())
    kept = index.chunk_ids()
    np.testing.assert_array_equal(fresh.vectors(kept), index.vectors(kept))


def test_vectors_are_read_back_as_stored(kind: str) -> None:
    """The vectors live only in the index (D1): reading them back is what a rebuild needs."""
    index, _, rows = filled(kind, 20)

    back = index.vectors([5, 1])

    assert back.dtype == np.float32
    np.testing.assert_allclose(back, rows[[4, 0]], atol=rounding(kind))
    assert index.vectors([]).shape == (0, DIMS)
    with pytest.raises(VectorIndexError, match=r"chunk ids \[77\]"):
        index.vectors([1, 77])


def test_save_and_load_in_a_folder_with_hebrew_letters(kind: str, tmp_path: Path) -> None:
    """usearch's own file functions fail on such paths on Windows; ours don't use them."""
    index, ids, rows = filled(kind, 100)
    path = tmp_path / "תיקייה" / "vectors.usearch"  # the folder doesn't exist yet

    index.save(path)
    loaded = load_index(path, dims=DIMS)

    assert type(loaded) is type(index)  # the file decides the kind
    assert loaded.precision == index.precision  # and the precision
    assert sorted(loaded.chunk_ids()) == ids
    assert loaded.search(rows[9], 5) == index.search(rows[9], 5)
    assert [p.name for p in path.parent.iterdir()] == ["vectors.usearch"]


def test_a_failed_save_keeps_the_old_file(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(kind, 10)
    old.save(path)
    new, _, _ = filled(kind, 30, first_id=100)

    def fail(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        new.save(path)

    assert len(load_index(path, dims=DIMS)) == 10
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]  # no temporary file left


def test_saving_waits_while_a_search_reads_the_file(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows the rename is refused while another handle has the file open."""
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_WAIT", 0.05)
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(kind, 10)
    old.save(path)
    new, _, _ = filled(kind, 30, first_id=100)

    reader = path.open("rb")  # a search loading the index
    timer = threading.Timer(0.3, reader.close)
    timer.start()
    try:
        new.save(path)
    finally:
        timer.join()

    assert len(load_index(path, dims=DIMS)) == 30


def test_saving_tries_again_when_the_file_is_in_use(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_WAIT", 0)
    rename = Path.replace
    tries: list[Path] = []

    def busy_twice(self: Path, target: Path) -> Path:
        tries.append(self)
        if len(tries) <= 2:
            raise PermissionError("in use by another process")
        return rename(self, target)

    monkeypatch.setattr(Path, "replace", busy_twice)
    index, _, _ = filled(kind, 10)

    index.save(tmp_path / "vectors.usearch")

    assert len(tries) == 3
    assert len(load_index(tmp_path / "vectors.usearch", dims=DIMS)) == 10


def test_saving_gives_up_when_the_file_stays_in_use(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_WAIT", 0)
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_TRIES", 3)
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(kind, 10)
    old.save(path)
    tries: list[Path] = []

    def always_busy(self: Path, target: Path) -> Path:
        tries.append(self)
        raise PermissionError("in use by another process")

    monkeypatch.setattr(Path, "replace", always_busy)
    new, _, _ = filled(kind, 30, first_id=100)
    with pytest.raises(PermissionError):
        new.save(path)

    assert len(tries) == 3
    assert len(load_index(path, dims=DIMS)) == 10  # the old index is kept
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]


def test_a_temporary_file_left_by_a_crash_is_overwritten(kind: str, tmp_path: Path) -> None:
    (tmp_path / "vectors.usearch.tmp").write_bytes(b"half of an index")
    index, _, _ = filled(kind, 10)

    index.save(tmp_path / "vectors.usearch")

    assert len(load_index(tmp_path / "vectors.usearch", dims=DIMS)) == 10
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]


def test_an_index_for_another_vector_size_is_refused(kind: str, tmp_path: Path) -> None:
    """A model with another vector size can't use the old vectors: everything is embedded again."""
    filled(kind, 5)[0].save(tmp_path / "vectors.usearch")

    with pytest.raises(VectorIndexError, match="size 16, but the model makes 384"):
        load_index(tmp_path / "vectors.usearch", dims=384)


@pytest.mark.parametrize(
    ("ids", "rows", "message"),
    [
        ([1, 2], unit_vectors(2, dims=8), r"shape \(n, 16\)"),
        ([1, 2, 3], unit_vectors(2), "3 chunk ids for 2 vectors"),
        ([1, 1], unit_vectors(2), "twice"),
        ([-1], unit_vectors(1), "negative"),
        ([[1], [2]], unit_vectors(2), "flat list"),
        ([1], np.full((1, DIMS), np.nan, dtype=np.float32), "NaN"),
        ([1], 2 * unit_vectors(1), "length 1"),
    ],
)
def test_bad_input_to_add_is_refused(kind: str, ids: list[int], rows: Rows, message: str) -> None:
    index = make(kind)
    with pytest.raises(ValueError, match=message):
        index.add(ids, rows)
    assert len(index) == 0


def test_adding_nothing_does_nothing(kind: str) -> None:
    index = make(kind)
    index.add([], np.zeros((0, DIMS), dtype=np.float32))
    assert len(index) == 0


def test_bad_input_to_search_is_refused(kind: str) -> None:
    index, _, rows = filled(kind, 5)
    with pytest.raises(ValueError, match=r"shape \(16,\)"):
        index.search(rows[:2], 3)
    with pytest.raises(ValueError, match="k must be at least 1"):
        index.search(rows[0], 0)


def test_dims_must_be_positive(kind: str) -> None:
    with pytest.raises(ValueError, match="dims"):
        make(kind, dims=0)


@pytest.mark.parametrize("value", ["1", 1.0, -1, None])
def test_only_chunk_ids_can_be_in_the_index(kind: str, value: object) -> None:
    index, _, _ = filled(kind, 3)
    assert value not in index


# --- Choosing the kind ---


@pytest.fixture
def usearch_blocked(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Act as if Windows Smart App Control blocked usearch."""
    problem = "DLL load failed while importing compiled: An Application Control policy has blocked"
    monkeypatch.setattr(vectors, "usearch_problem", lambda: problem)
    yield problem


def test_the_default_kind_is_exact_even_when_usearch_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vectors, "usearch_problem", lambda: None)
    assert isinstance(new_index(DIMS), ExactIndex)


def test_the_default_kind_works_when_usearch_is_blocked(usearch_blocked: str) -> None:
    assert isinstance(new_index(DIMS), ExactIndex)


def test_hnsw_is_used_when_asked_for() -> None:
    require_usearch()
    from deepsearch.store.hnsw import HnswIndex

    assert isinstance(new_index(DIMS, VectorIndexSettings(kind="hnsw")), HnswIndex)


def test_the_default_precision_is_int8_and_float16_can_be_asked_for() -> None:
    """ADR-011 amendment (2026-12-10): 1-byte numbers lost nothing on the evaluation set."""
    assert new_index(DIMS).precision == "int8"
    assert new_index(DIMS, VectorIndexSettings(precision="float16")).precision == "float16"


def test_hnsw_stores_float16_even_when_int8_is_asked_for() -> None:
    require_usearch()

    assert (
        new_index(DIMS, VectorIndexSettings(kind="hnsw", precision="int8")).precision == "float16"
    )


def test_exact_is_used_when_asked_for_even_with_usearch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vectors, "usearch_problem", lambda: None)
    assert isinstance(new_index(DIMS, VectorIndexSettings(kind="exact")), ExactIndex)


def test_hnsw_without_usearch_gives_a_clear_error(usearch_blocked: str) -> None:
    with pytest.raises(VectorIndexError, match="Set it to 'exact'"):
        new_index(DIMS, VectorIndexSettings(kind="hnsw"))


def test_an_hnsw_file_without_usearch_gives_a_clear_error(
    usearch_blocked: str, tmp_path: Path
) -> None:
    path = tmp_path / "vectors.usearch"
    path.write_bytes(b"any file that isn't an exact index is read as an HNSW graph")

    with pytest.raises(VectorIndexError, match="is an HNSW graph, and usearch can't be loaded"):
        load_index(path, dims=DIMS)


def test_an_exact_file_opens_without_usearch(usearch_blocked: str, tmp_path: Path) -> None:
    filled("exact-int8", 10)[0].save(tmp_path / "vectors.usearch")

    assert isinstance(load_index(tmp_path / "vectors.usearch", dims=DIMS), ExactIndex)


def test_a_missing_file_gives_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(VectorIndexError, match="There is no vector index"):
        load_index(tmp_path / "vectors.usearch", dims=DIMS)


def test_usearch_problem_reports_why_usearch_cant_be_imported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    usearch_problem.cache_clear()
    monkeypatch.setitem(sys.modules, "usearch.index", None)  # makes the import fail
    try:
        assert "usearch.index" in (usearch_problem() or "")
    finally:
        usearch_problem.cache_clear()  # later tests ask again, without the patch


def test_the_kind_setting_accepts_only_known_kinds() -> None:
    assert VectorIndexSettings().kind == "exact"
    with pytest.raises(ValidationError):
        VectorIndexSettings(kind="faiss")  # pyright: ignore[reportArgumentType]
