"""The exact index: what only it does. The tests every index must pass are in ``test_vectors.py``,
which runs them on the exact index too."""

import struct
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from deepsearch.store.exact import ExactIndex
from deepsearch.store.vectors import EXACT_MAGIC, VectorIndexError

DIMS = 16
Rows = npt.NDArray[np.float32]


def unit_vectors(n: int, dims: int = DIMS, seed: int = 0) -> Rows:
    rows = np.random.default_rng(seed).standard_normal((n, dims))
    return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)


def filled(n: int = 100, first_id: int = 1) -> tuple[ExactIndex, list[int], Rows]:
    index = ExactIndex(DIMS)
    ids = list(range(first_id, first_id + n))
    rows = unit_vectors(n)
    index.add(ids, rows)
    return index, ids, rows


def test_it_finds_exactly_the_true_top_10() -> None:
    """No approximation: the same top 10 as comparing with every vector by hand."""
    index, ids, rows = filled(2000)
    for query in unit_vectors(50, seed=1):
        true = np.argsort(-(rows.astype(np.float16).astype(np.float32) @ query))[:10]
        assert [hit.chunk_id for hit in index.search(query, 10)] == [ids[i] for i in true]


def test_equal_scores_are_ordered_by_chunk_id_whatever_the_order_added() -> None:
    """Repeatable results: two runs of the same evaluation must give the same numbers."""
    same = unit_vectors(1)
    index = ExactIndex(DIMS)
    for chunk_id in (30, 10, 40, 20):
        index.add([chunk_id], same)

    assert [hit.chunk_id for hit in index.search(same[0], 4)] == [10, 20, 30, 40]
    assert [hit.chunk_id for hit in index.search(same[0], 2)] == [10, 20]  # ties at the cut


def test_a_removed_vector_leaves_no_gap_and_the_rest_stay_right() -> None:
    """The last vector moves into the removed one's row."""
    index, _, rows = filled(5)

    index.remove([2])

    assert index.unused_slots == 0
    assert sorted(index.chunk_ids()) == [1, 3, 4, 5]
    np.testing.assert_allclose(index.vectors([5, 3]), rows[[4, 2]], atol=1e-3)
    for chunk_id in (1, 3, 4, 5):
        assert index.search(rows[chunk_id - 1], 1)[0].chunk_id == chunk_id


def test_it_grows_when_vectors_are_added_one_file_at_a_time() -> None:
    index = ExactIndex(DIMS)
    rows = unit_vectors(2500)
    for chunk_id, row in enumerate(rows):
        index.add([chunk_id], row[np.newaxis])

    assert len(index) == 2500
    assert index.search(rows[2400], 1)[0].chunk_id == 2400


def test_an_empty_rebuilt_copy_can_still_grow() -> None:
    fresh = ExactIndex(DIMS).rebuilt()

    fresh.add([1, 2], unit_vectors(2))

    assert sorted(fresh.chunk_ids()) == [1, 2]


def test_scores_are_the_same_after_saving_and_loading(tmp_path: Path) -> None:
    """Vectors are rounded to float16 when added, as the file stores them."""
    index, _, rows = filled(50)
    index.save(tmp_path / "vectors.usearch")

    loaded = ExactIndex.load(tmp_path / "vectors.usearch", dims=DIMS)

    assert loaded.search(rows[3], 10) == index.search(rows[3], 10)


def test_the_file_layout(tmp_path: Path) -> None:
    """Header (magic, format 1, numbers per vector, count), then the ids, then float16 vectors."""
    rows = unit_vectors(2, dims=4)
    index = ExactIndex(4)
    index.add([17, 18], rows)
    path = tmp_path / "vectors.usearch"

    index.save(path)

    data = path.read_bytes()
    assert data[:24] == struct.pack("<8sIIQ", EXACT_MAGIC, 1, 4, 2)
    assert data[24:40] == np.array([17, 18], dtype="<i8").tobytes()
    assert data[40:] == rows.astype("<f2").tobytes()


def test_the_file_takes_776_bytes_per_chunk_at_384_dims(tmp_path: Path) -> None:
    """The owner wants a small index: 384 float16 numbers (768 bytes) plus the 8-byte chunk id,
    against ~916 in the HNSW file. At ~716,000 chunks per GB of text: ~555 MB per GB of text."""
    index = ExactIndex(384)
    index.add(list(range(2000)), unit_vectors(2000, dims=384))
    index.save(tmp_path / "vectors.usearch")

    assert (tmp_path / "vectors.usearch").stat().st_size == 24 + 2000 * 776


@pytest.mark.parametrize("damage", ["empty", "short", "half", "other magic", "extra"])
def test_a_damaged_file_gives_a_clear_error(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "vectors.usearch"
    filled(50)[0].save(path)
    data = path.read_bytes()
    damaged = {
        "empty": b"",
        "short": data[:10],
        "half": data[: len(data) // 2],
        "other magic": b"NOTEXACT" + data[8:],
        "extra": data + b"\x00",
    }
    path.write_bytes(damaged[damage])

    with pytest.raises(VectorIndexError, match="is damaged"):
        ExactIndex.load(path, dims=DIMS)


@pytest.mark.parametrize(("ids", "label"), [([1, 1], "a repeated id"), ([-5, 2], "a negative id")])
def test_a_file_with_bad_chunk_ids_is_refused(tmp_path: Path, ids: list[int], label: str) -> None:
    path = tmp_path / "vectors.usearch"
    header = struct.pack("<8sIIQ", EXACT_MAGIC, 1, DIMS, 2)
    path.write_bytes(
        header + np.array(ids, dtype="<i8").tobytes() + unit_vectors(2).astype("<f2").tobytes()
    )

    with pytest.raises(VectorIndexError, match="bad chunk ids"):
        ExactIndex.load(path, dims=DIMS)


def test_a_file_from_a_newer_deepsearch_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vectors.usearch"
    path.write_bytes(struct.pack("<8sIIQ", EXACT_MAGIC, 2, DIMS, 0))

    with pytest.raises(VectorIndexError, match="has format 2; this DeepSearch reads format 1"):
        ExactIndex.load(path, dims=DIMS)


def test_a_missing_file_gives_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(VectorIndexError, match="There is no vector index"):
        ExactIndex.load(tmp_path / "vectors.usearch", dims=DIMS)
