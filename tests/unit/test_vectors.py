"""The HNSW vector index: add, remove, search, read back, save and load, size, and recall."""

import threading
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from usearch.index import Index

from deepsearch.core.config import VectorIndexSettings
from deepsearch.store.vectors import HnswIndex, Neighbour, VectorIndex, VectorIndexError

DIMS = 16
Rows = npt.NDArray[np.float32]


def unit_vectors(n: int, dims: int = DIMS, seed: int = 0) -> Rows:
    rows = np.random.default_rng(seed).standard_normal((n, dims))
    return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)


def text_like_vectors(n: int, queries: int, *, dims: int = 384, seed: int = 3) -> tuple[Rows, Rows]:
    """Vectors that lie close to a 32-dimensional subspace, plus noise, like text embeddings.

    Uniformly random vectors are the wrong test for an HNSW index: in 384 dimensions they are all
    about equally far apart, so "the 10 nearest" are decided by tiny differences that no real data
    has (measured: 64 candidates find 26% of them at 20,000 vectors). Text vectors have a few dozen
    main directions, so true neighbours stand out. On these vectors the library's default (64
    candidates) finds ~96% of the true top 10 at 10,000 vectors, close to what it found on real
    multilingual-e5-small vectors of the test corpus (98% at 5,106; ADR-003).
    """
    rng = np.random.default_rng(seed)
    hidden = 32
    directions = rng.standard_normal((dims, hidden)) / np.sqrt(hidden)

    def draw(count: int) -> Rows:
        noise = 0.3 * rng.standard_normal((count, dims)) * np.sqrt(hidden / dims)
        rows = rng.standard_normal((count, hidden)) @ directions.T + noise
        return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)

    return draw(n), draw(queries)


def filled(n: int = 100, first_id: int = 1) -> tuple[HnswIndex, list[int], Rows]:
    index = HnswIndex(DIMS)
    ids = list(range(first_id, first_id + n))
    vectors = unit_vectors(n)
    index.add(ids, vectors)
    return index, ids, vectors


def recall_at_10(index: HnswIndex, data: Rows, queries: Rows) -> float:
    exact = np.argsort(-(queries @ data.T), axis=1)[:, :10]
    found = [
        len({hit.chunk_id for hit in index.search(query, 10)} & set(true.tolist())) / 10
        for query, true in zip(queries, exact, strict=True)
    ]
    return float(np.mean(found))


def test_it_is_a_vector_index() -> None:
    index: VectorIndex = HnswIndex(DIMS)
    assert index.dims == DIMS
    assert len(index) == 0
    assert index.chunk_ids() == []


def test_search_finds_the_nearest_chunks_best_first_with_their_scores() -> None:
    index, ids, vectors = filled(200, first_id=1000)
    query = vectors[7]

    hits = index.search(query, 5)

    exact = np.argsort(-(vectors @ query))[:5]
    assert [hit.chunk_id for hit in hits] == [ids[i] for i in exact]
    assert hits[0].chunk_id == 1007
    assert hits[0].score == pytest.approx(1, abs=2e-3)
    for hit in hits:  # scores are the inner products (float16 storage: ~3 decimal places)
        assert hit.score == pytest.approx(float(vectors[hit.chunk_id - 1000] @ query), abs=2e-3)
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)
    assert all(isinstance(hit, Neighbour) for hit in hits)


def test_every_vector_can_be_found_after_adding_and_rebuilding() -> None:
    """usearch's parallel add can leave a vector that no search reaches (usearch issue #735).
    Measured before the fix: 1,951 of 2,000 builds of these 200 vectors lost at least one."""
    index, ids, vectors = filled(200, first_id=1000)

    for current in (index, index.rebuilt()):
        found = [current.search(vector, 1)[0].chunk_id for vector in vectors]
        assert found == ids


def test_asking_for_more_than_there_is_returns_everything() -> None:
    index, ids, vectors = filled(3)
    assert sorted(hit.chunk_id for hit in index.search(vectors[0], 10)) == ids
    assert HnswIndex(DIMS).search(vectors[0], 10) == []


def test_adding_a_chunk_again_replaces_its_vector() -> None:
    """After a crash a file is embedded again, while the saved index may still hold its vectors."""
    index, _, vectors = filled(2)

    index.add([1], vectors[1:2])

    assert len(index) == 2
    np.testing.assert_allclose(index.vectors([1])[0], vectors[1], atol=1e-3)


def test_removed_chunks_are_never_found() -> None:
    index, _, vectors = filled(50)

    assert index.remove([3, 4, 999]) == 2  # 999 was never added: ignored
    assert index.remove([3]) == 0

    assert len(index) == 48
    assert 3 not in index
    assert 5 in index
    assert {hit.chunk_id for hit in index.search(vectors[2], 50)}.isdisjoint({3, 4})


def test_removed_space_is_reused_and_dropped_by_a_rebuild(tmp_path: Path) -> None:
    index, ids, _ = filled(100)
    index.remove(ids[:40])
    assert index.unused_slots == 40

    index.add([500, 501], unit_vectors(2, seed=1))
    assert index.unused_slots == 38

    index.save(tmp_path / "before.usearch")
    fresh = index.rebuilt()
    fresh.save(tmp_path / "after.usearch")

    assert fresh.unused_slots == 0
    assert sorted(fresh.chunk_ids()) == sorted(index.chunk_ids())
    kept = index.chunk_ids()
    np.testing.assert_array_equal(fresh.vectors(kept), index.vectors(kept))
    size = {name: (tmp_path / name).stat().st_size for name in ("before.usearch", "after.usearch")}
    assert size["after.usearch"] < size["before.usearch"]


def test_vectors_are_read_back_as_stored() -> None:
    """The vectors live only in this index (D1): reading them back is what a rebuild needs."""
    index, _, vectors = filled(20)

    back = index.vectors([5, 1])

    assert back.dtype == np.float32
    np.testing.assert_allclose(back, vectors[[4, 0]], atol=1e-3)  # float16 precision
    assert index.vectors([]).shape == (0, DIMS)
    with pytest.raises(VectorIndexError, match=r"chunk ids \[77\]"):
        index.vectors([1, 77])


def test_save_and_load_in_a_folder_with_hebrew_letters(tmp_path: Path) -> None:
    """usearch's own file functions fail on such paths on Windows; ours don't use them."""
    index, ids, vectors = filled(100)
    path = tmp_path / "תיקייה" / "vectors.usearch"  # the folder doesn't exist yet

    index.save(path)
    loaded = HnswIndex.load(path, dims=DIMS)

    assert sorted(loaded.chunk_ids()) == ids
    assert loaded.search(vectors[9], 5) == index.search(vectors[9], 5)
    assert [p.name for p in path.parent.iterdir()] == ["vectors.usearch"]


def test_a_failed_save_keeps_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(10)
    old.save(path)
    new, _, _ = filled(30, first_id=100)

    def fail(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        new.save(path)

    assert len(HnswIndex.load(path, dims=DIMS)) == 10
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]  # no temporary file left


def test_saving_waits_while_a_search_reads_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows the rename is refused while another handle has the file open."""
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_WAIT", 0.05)
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(10)
    old.save(path)
    new, _, _ = filled(30, first_id=100)

    reader = path.open("rb")  # a search loading the index
    timer = threading.Timer(0.3, reader.close)
    timer.start()
    try:
        new.save(path)
    finally:
        timer.join()

    assert len(HnswIndex.load(path, dims=DIMS)) == 30


def test_saving_tries_again_when_the_file_is_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    index, _, _ = filled(10)

    index.save(tmp_path / "vectors.usearch")

    assert len(tries) == 3
    assert len(HnswIndex.load(tmp_path / "vectors.usearch", dims=DIMS)) == 10


def test_saving_gives_up_when_the_file_stays_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_WAIT", 0)
    monkeypatch.setattr("deepsearch.store.vectors._REPLACE_TRIES", 3)
    path = tmp_path / "vectors.usearch"
    old, _, _ = filled(10)
    old.save(path)
    tries: list[Path] = []

    def always_busy(self: Path, target: Path) -> Path:
        tries.append(self)
        raise PermissionError("in use by another process")

    monkeypatch.setattr(Path, "replace", always_busy)
    new, _, _ = filled(30, first_id=100)
    with pytest.raises(PermissionError):
        new.save(path)

    assert len(tries) == 3
    assert len(HnswIndex.load(path, dims=DIMS)) == 10  # the old index is kept
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]


def test_a_temporary_file_left_by_a_crash_is_overwritten(tmp_path: Path) -> None:
    (tmp_path / "vectors.usearch.tmp").write_bytes(b"half of an index")
    index, _, _ = filled(10)

    index.save(tmp_path / "vectors.usearch")

    assert len(HnswIndex.load(tmp_path / "vectors.usearch", dims=DIMS)) == 10
    assert [p.name for p in tmp_path.iterdir()] == ["vectors.usearch"]


def test_a_missing_file_gives_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(VectorIndexError, match="There is no vector index"):
        HnswIndex.load(tmp_path / "vectors.usearch", dims=DIMS)


@pytest.mark.parametrize("damage", ["half", "garbage", "empty"])
def test_a_damaged_file_gives_a_clear_error(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "vectors.usearch"
    filled(50)[0].save(path)
    data = path.read_bytes()
    damaged = {"half": data[: len(data) // 2], "garbage": b"not an index" * 50, "empty": b""}
    path.write_bytes(damaged[damage])

    with pytest.raises(VectorIndexError, match="is damaged"):
        HnswIndex.load(path, dims=DIMS)


def test_an_index_for_another_vector_size_is_refused(tmp_path: Path) -> None:
    """A model with another vector size can't use the old vectors: everything is embedded again."""
    filled(5)[0].save(tmp_path / "vectors.usearch")

    with pytest.raises(VectorIndexError, match="size 16, but the model makes 384"):
        HnswIndex.load(tmp_path / "vectors.usearch", dims=384)


@pytest.mark.parametrize(("metric", "dtype"), [("cos", "f16"), ("ip", "f32")])
def test_an_index_made_with_other_settings_is_refused(
    tmp_path: Path, metric: str, dtype: str
) -> None:
    other = Index(ndim=DIMS, metric=metric, dtype=dtype)
    other.add(np.array([1]), unit_vectors(1))
    data = other.save()
    assert data is not None
    (tmp_path / "vectors.usearch").write_bytes(bytes(data))

    with pytest.raises(VectorIndexError, match="not made by DeepSearch"):
        HnswIndex.load(tmp_path / "vectors.usearch", dims=DIMS)


@pytest.mark.parametrize(
    ("ids", "vectors", "message"),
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
def test_bad_input_to_add_is_refused(ids: list[int], vectors: Rows, message: str) -> None:
    index = HnswIndex(DIMS)
    with pytest.raises(ValueError, match=message):
        index.add(ids, vectors)
    assert len(index) == 0


def test_adding_nothing_does_nothing() -> None:
    index = HnswIndex(DIMS)
    index.add([], np.zeros((0, DIMS), dtype=np.float32))
    assert len(index) == 0


def test_bad_input_to_search_is_refused() -> None:
    index, _, vectors = filled(5)
    with pytest.raises(ValueError, match=r"shape \(16,\)"):
        index.search(vectors[:2], 3)
    with pytest.raises(ValueError, match="k must be at least 1"):
        index.search(vectors[0], 0)


def test_dims_must_be_positive() -> None:
    with pytest.raises(ValueError, match="dims"):
        HnswIndex(0)


@pytest.mark.parametrize("value", ["1", 1.0, -1, None])
def test_only_chunk_ids_can_be_in_the_index(value: object) -> None:
    index, _, _ = filled(3)
    assert value not in index


def test_the_file_takes_about_916_bytes_per_chunk_at_384_dims(tmp_path: Path) -> None:
    """The owner wants a small index: 384 float16 numbers (768 bytes) plus the graph's links.
    At ~716,000 chunks per GB of text (ADR-011) that is ~650 MB per GB of text."""
    index = HnswIndex(384)
    index.add(list(range(2000)), unit_vectors(2000, dims=384))
    index.save(tmp_path / "vectors.usearch")

    assert (tmp_path / "vectors.usearch").stat().st_size / 2000 < 950


def test_recall_at_10_against_exact_search_is_at_least_0_99(tmp_path: Path) -> None:
    """The approximate index must not silently cost quality (ROADMAP Phase 1, ADR-003).

    Built once with the default settings, then loaded twice: the search setting is not stored in
    the file, so loading applies the configured one. The library's default of 64 would fail."""
    data, queries = text_like_vectors(10_000, 200)
    built = HnswIndex(384)
    built.add(list(range(len(data))), data)
    path = tmp_path / "vectors.usearch"
    built.save(path)

    configured = HnswIndex.load(path, dims=384)
    library_default = HnswIndex.load(
        path, dims=384, settings=VectorIndexSettings(expansion_search=64)
    )

    assert recall_at_10(configured, data, queries) >= 0.99
    assert recall_at_10(library_default, data, queries) < 0.99
