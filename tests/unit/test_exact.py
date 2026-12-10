"""The exact index: what only it does. The tests every index must pass are in ``test_vectors.py``,
which runs them on the exact index too."""

import struct
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from deepsearch.store.exact import ExactIndex, from_int8, to_int8
from deepsearch.store.vectors import EXACT_MAGIC, Precision, VectorIndexError

DIMS = 16
Rows = npt.NDArray[np.float32]


def unit_vectors(n: int, dims: int = DIMS, seed: int = 0) -> Rows:
    rows = np.random.default_rng(seed).standard_normal((n, dims))
    return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)


PRECISIONS = pytest.mark.parametrize("precision", ["int8", "float16"])


def filled(
    n: int = 100, first_id: int = 1, precision: Precision = "int8"
) -> tuple[ExactIndex, list[int], Rows]:
    index = ExactIndex(DIMS, precision)
    ids = list(range(first_id, first_id + n))
    rows = unit_vectors(n)
    index.add(ids, rows)
    return index, ids, rows


@PRECISIONS
def test_it_finds_exactly_the_true_top_10(precision: Precision) -> None:
    """No approximation: the same top 10 as comparing with every stored vector by hand."""
    index, ids, _ = filled(2000, precision=precision)
    stored = index.vectors(ids)
    for query in unit_vectors(50, seed=1):
        true = np.argsort(-(stored @ query))[:10]
        assert [hit.chunk_id for hit in index.search(query, 10)] == [ids[i] for i in true]


def test_equal_scores_are_ordered_by_chunk_id_whatever_the_order_added() -> None:
    """Repeatable results: two runs of the same evaluation must give the same numbers."""
    same = unit_vectors(1)
    index = ExactIndex(DIMS)
    for chunk_id in (30, 10, 40, 20):
        index.add([chunk_id], same)

    assert [hit.chunk_id for hit in index.search(same[0], 4)] == [10, 20, 30, 40]
    assert [hit.chunk_id for hit in index.search(same[0], 2)] == [10, 20]  # ties at the cut


@PRECISIONS
def test_a_removed_vector_leaves_no_gap_and_the_rest_stay_right(precision: Precision) -> None:
    """The last vector (and its int8 scale) moves into the removed one's row."""
    index, _, rows = filled(5, precision=precision)
    before = index.vectors([5, 3])

    index.remove([2])

    assert index.unused_slots == 0
    assert sorted(index.chunk_ids()) == [1, 3, 4, 5]
    np.testing.assert_array_equal(index.vectors([5, 3]), before)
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


@PRECISIONS
def test_scores_are_the_same_after_saving_and_loading(precision: Precision, tmp_path: Path) -> None:
    """Vectors are rounded when added, to exactly what the file stores."""
    index, _, rows = filled(50, precision=precision)
    index.remove([7])  # a moved row must keep its own scale
    index.save(tmp_path / "vectors.usearch")

    loaded = ExactIndex.load(tmp_path / "vectors.usearch", dims=DIMS)

    assert loaded.precision == precision
    for query in rows[:5]:
        assert loaded.search(query, 10) == index.search(query, 10)


def test_int8_moves_no_number_by_more_than_half_a_step() -> None:
    """A step is 1/127 of the vector's largest number, which becomes exactly 127 or -127."""
    rows = unit_vectors(200, dims=512)

    codes, scales = to_int8(rows)
    back = from_int8(codes, scales)

    largest = np.abs(rows).max(axis=1, keepdims=True)
    assert np.all(np.abs(back - rows) <= largest / 254 + 1e-7)
    assert (np.abs(codes).max(axis=1) == 127).all()


def test_an_all_zero_row_stays_zero_in_int8() -> None:
    codes, scales = to_int8(np.zeros((1, 4), dtype=np.float32))

    assert not from_int8(codes, scales).any()


def test_the_file_layout_with_int8(tmp_path: Path) -> None:
    """Header (magic, format 2, numbers per vector, count, precision 1, 0), the ids, one scale
    per vector, then the vectors as whole numbers."""
    rows = np.array([[0.6, -0.8, 0, 0], [0.5, 0.5, 0.5, -0.5]], dtype=np.float32)
    index = ExactIndex(4, "int8")
    index.add([17, 18], rows)
    path = tmp_path / "vectors.usearch"

    index.save(path)

    data = path.read_bytes()
    assert data[:32] == struct.pack("<8sIIQII", EXACT_MAGIC, 2, 4, 2, 1, 0)
    assert data[32:48] == np.array([17, 18], dtype="<i8").tobytes()
    assert data[48:56] == np.array([0.8 / 127, 0.5 / 127], dtype="<f4").tobytes()
    assert data[56:] == np.array([[95, -127, 0, 0], [127, 127, 127, -127]], dtype="i1").tobytes()


def test_the_file_layout_with_float16(tmp_path: Path) -> None:
    rows = unit_vectors(2, dims=4)
    index = ExactIndex(4, "float16")
    index.add([17, 18], rows)
    path = tmp_path / "vectors.usearch"

    index.save(path)

    data = path.read_bytes()
    assert data[:32] == struct.pack("<8sIIQII", EXACT_MAGIC, 2, 4, 2, 0, 0)
    assert data[32:48] == np.array([17, 18], dtype="<i8").tobytes()
    assert data[48:] == rows.astype("<f2").tobytes()


@pytest.mark.parametrize(
    ("dims", "precision", "per_chunk"), [(512, "int8", 524), (384, "float16", 776)]
)
def test_bytes_per_chunk_on_disk(
    dims: int, precision: Precision, per_chunk: int, tmp_path: Path
) -> None:
    """The owner wants a small index. The default, 512 int8 numbers, takes 512 + a 4-byte scale +
    the 8-byte chunk id: at ~716,000 chunks per GB of text, ~375 MB per GB of text (ADR-011
    amendment). Before it, arctic's 1024 float16 numbers took 2,056 bytes (~1,472 MB)."""
    index = ExactIndex(dims, precision)
    index.add(list(range(2000)), unit_vectors(2000, dims=dims))
    index.save(tmp_path / "vectors.usearch")

    assert (tmp_path / "vectors.usearch").stat().st_size == 32 + 2000 * per_chunk


def test_a_format_1_file_still_opens_as_float16(tmp_path: Path) -> None:
    """Indexes saved before 2026-12-10 have no precision field and hold float16 numbers."""
    rows = unit_vectors(2)
    path = tmp_path / "vectors.usearch"
    path.write_bytes(
        struct.pack("<8sIIQ", EXACT_MAGIC, 1, DIMS, 2)
        + np.array([17, 18], dtype="<i8").tobytes()
        + rows.astype("<f2").tobytes()
    )

    loaded = ExactIndex.load(path, dims=DIMS)

    assert loaded.precision == "float16"
    np.testing.assert_array_equal(loaded.vectors([18]), rows[1:].astype(np.float16))


def test_a_file_with_an_unknown_precision_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vectors.usearch"
    path.write_bytes(struct.pack("<8sIIQII", EXACT_MAGIC, 2, DIMS, 0, 7, 0))

    with pytest.raises(VectorIndexError, match="is damaged: precision 7"):
        ExactIndex.load(path, dims=DIMS)


def test_an_unknown_precision_is_refused() -> None:
    with pytest.raises(ValueError, match="precision must be float16 or int8"):
        ExactIndex(DIMS, "int4")  # pyright: ignore[reportArgumentType]


@PRECISIONS
@pytest.mark.parametrize("damage", ["empty", "short", "half", "other magic", "extra"])
def test_a_damaged_file_gives_a_clear_error(
    tmp_path: Path, damage: str, precision: Precision
) -> None:
    path = tmp_path / "vectors.usearch"
    filled(50, precision=precision)[0].save(path)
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
    path.write_bytes(struct.pack("<8sIIQII", EXACT_MAGIC, 3, DIMS, 0, 1, 0))

    with pytest.raises(
        VectorIndexError, match="has format 3; this DeepSearch reads formats 1 and 2"
    ):
        ExactIndex.load(path, dims=DIMS)


def test_a_missing_file_gives_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(VectorIndexError, match="There is no vector index"):
        ExactIndex.load(tmp_path / "vectors.usearch", dims=DIMS)
