"""The HNSW index (usearch): what only it does. The tests every index must pass are in
``test_vectors.py``, which runs them on HNSW too."""

from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from usearch_check import require_usearch

require_usearch(module_level=True)  # Windows Smart App Control can block usearch (2026-12-09)

from usearch.index import Index  # noqa: E402

from deepsearch.core.config import VectorIndexSettings  # noqa: E402
from deepsearch.store.hnsw import HnswIndex  # noqa: E402
from deepsearch.store.vectors import VectorIndexError  # noqa: E402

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


@pytest.mark.parametrize("damage", ["half", "garbage", "empty"])
def test_a_damaged_file_gives_a_clear_error(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "vectors.usearch"
    filled(50)[0].save(path)
    data = path.read_bytes()
    damaged = {"half": data[: len(data) // 2], "garbage": b"not an index" * 50, "empty": b""}
    path.write_bytes(damaged[damage])

    with pytest.raises(VectorIndexError, match="is damaged"):
        HnswIndex.load(path, dims=DIMS)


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
