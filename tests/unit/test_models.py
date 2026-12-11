"""Model registry, the Embedder vector helpers and the FakeEmbedder."""

import dataclasses
import os
import re
import subprocess
import sys

import numpy as np
import pytest

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder, Passage, normalize, shorten
from deepsearch.models.fake import FakeEmbedder
from deepsearch.models.registry import MODELS, ModelError, ModelSpec, get_model

E5 = "intfloat/multilingual-e5-small"
ARCTIC = "Snowflake/snowflake-arctic-embed-l-v2.0"


# --- registry ---------------------------------------------------------------------------------


def test_the_default_model_is_registered_and_can_shorten_its_vectors() -> None:
    """ADR-005: arctic. The default must support Matryoshka (the small-index profiles need it).
    It stores 512 of its 1024 numbers: no loss measured (ADR-011 amendment, 2026-12-10)."""
    spec = get_model(Settings().models.embedder)
    assert (spec.name, spec.dims, spec.max_tokens) == (ARCTIC, 1024, 8192)
    assert spec.matryoshka_dims == (512, 256)
    assert spec.index_dims == 512


def test_a_model_without_a_default_size_stores_its_full_size() -> None:
    assert get_model(E5).index_dims == 384


def test_a_default_size_the_model_cant_make_is_refused() -> None:
    spec = get_model(ARCTIC)
    with pytest.raises(ModelError, match="not 300"):
        dataclasses.replace(spec, default_dims=300)


@pytest.mark.parametrize("spec", MODELS.values(), ids=lambda spec: spec.name)
def test_every_model_is_pinned_and_records_its_license(spec: ModelSpec) -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", spec.revision)  # a full commit, not a branch like "main"
    # Non-commercial models are allowed (ADR-014), but every license must be on record.
    assert spec.license.strip()
    assert spec.dims > 0
    assert spec.max_tokens > 0
    assert all(0 < size < spec.dims for size in spec.matryoshka_dims)
    # The default engine is ONNX Runtime (ADR-005 amendment): every model names its file.
    assert spec.onnx_file is not None
    assert re.fullmatch(r"onnx/[\w.-]+\.onnx", spec.onnx_file)


def test_the_default_model_runs_its_int8_onnx_file() -> None:
    # Same quality as PyTorch on the private corpus, indexing 1.8-3.7x faster (2026-12-11).
    assert get_model(ARCTIC).onnx_file == "onnx/model_int8.onnx"


def test_a_model_used_through_onnx_only_must_name_its_file() -> None:
    with pytest.raises(ValueError, match="needs an onnx_file"):
        dataclasses.replace(get_model(E5), onnx_file=None, onnx_only=True)


def test_an_unknown_model_names_the_known_ones() -> None:
    with pytest.raises(ModelError, match="Known models: ") as raised:
        get_model("bert-base-uncased")
    assert all(name in str(raised.value) for name in MODELS)


def test_e5_queries_and_documents_get_their_own_prompts() -> None:
    spec = get_model(E5)
    assert spec.format_query("tomato care") == "query: tomato care"
    assert spec.format_document("Water daily.") == "passage: Water daily."
    assert (
        spec.format_document("Water daily.", title="growing tomatoes (garden)")
        == "passage: growing tomatoes (garden)\n\nWater daily."
    )


def test_an_empty_title_means_no_title() -> None:
    assert get_model(E5).format_document("x", title="") == "passage: x"


def test_prompts_keep_hebrew_and_braces_exactly() -> None:
    spec = get_model(E5)
    assert spec.format_query("מה התקציב של {Q3}?") == "query: מה התקציב של {Q3}?"
    assert spec.format_document("{x}", title="{y}") == "passage: {y}\n\n{x}"


def spec_with(**changes: object) -> ModelSpec:
    return dataclasses.replace(get_model(E5), **changes)  # type: ignore[arg-type]


def test_a_template_without_text_is_refused() -> None:
    with pytest.raises(ValueError, match=r"\{text\}"):
        spec_with(query_template="query:")


def test_a_titled_template_without_a_title_is_refused() -> None:
    with pytest.raises(ValueError, match=r"\{title\}"):
        spec_with(titled_document_template="passage: {text}")


def test_only_trained_vector_sizes_are_allowed() -> None:
    spec = get_model(E5)
    spec.check_dims(384)
    with pytest.raises(ModelError, match="not 256"):
        spec.check_dims(256)
    spec_with(matryoshka_dims=(256, 128)).check_dims(128)


# --- vector helpers ---------------------------------------------------------------------------


def test_normalize_gives_length_one_and_leaves_zero_rows_alone() -> None:
    vectors = normalize(np.array([[3, 4], [0, 0]], dtype=np.float32))
    np.testing.assert_allclose(vectors, [[0.6, 0.8], [0, 0]])
    assert vectors.dtype == np.float32


def test_shorten_cuts_and_normalizes_again() -> None:
    vectors = shorten(normalize(np.ones((2, 8), dtype=np.float32)), 4)
    assert vectors.shape == (2, 4)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-6)


# --- FakeEmbedder -----------------------------------------------------------------------------


def test_the_fake_fits_the_embedder_interface() -> None:
    embedder: Embedder = FakeEmbedder()  # checked by pyright
    assert embedder.dims == embedder.spec.dims == 64


def test_fake_vectors_have_the_right_shape_type_and_length() -> None:
    embedder = FakeEmbedder(dims=32)
    vectors = embedder.embed_documents([Passage("one"), Passage("two words")])
    assert vectors.shape == (2, 32)
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-6)
    assert embedder.embed_queries([]).shape == (0, 32)


def test_fake_vectors_are_the_same_every_time() -> None:
    first = FakeEmbedder().embed_queries(["tomato care"])
    np.testing.assert_array_equal(first, FakeEmbedder().embed_queries(["tomato care"]))


def test_fake_vectors_are_the_same_in_another_process() -> None:
    """Python's own hash() of a string changes from run to run; the fake must not."""
    code = (
        "from deepsearch.models.fake import FakeEmbedder;"
        "print(FakeEmbedder().embed_queries(['tomato care']).tobytes().hex())"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONHASHSEED": "1"},
    )
    assert result.stdout.strip() == FakeEmbedder().embed_queries(["tomato care"]).tobytes().hex()


def test_texts_that_share_words_are_closer() -> None:
    embedder = FakeEmbedder()
    [query] = embedder.embed_queries(["tomato watering"])
    documents = embedder.embed_documents(
        [Passage("Watering tomato plants every morning"), Passage("Invoice total due in 30 days")]
    )
    scores = documents @ query
    assert scores[0] > scores[1]


def test_case_does_not_matter_and_hebrew_words_count() -> None:
    embedder = FakeEmbedder()
    np.testing.assert_array_equal(
        embedder.embed_queries(["Tomato"]), embedder.embed_queries(["tomato"])
    )
    [query] = embedder.embed_queries(["תקציב"])
    documents = embedder.embed_documents([Passage("תקציב שנתי"), Passage("פגישה מחר")])
    scores = documents @ query
    assert scores[0] > scores[1]


def test_empty_text_still_gets_a_vector() -> None:
    vectors = FakeEmbedder().embed_documents([Passage(""), Passage("   ")])
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, rtol=1e-6)
    np.testing.assert_array_equal(vectors[0], vectors[1])


def test_a_title_brings_the_first_chunk_closer_to_queries_about_the_file() -> None:
    embedder = FakeEmbedder()
    plain, titled = embedder.embed_documents(
        [Passage("Water daily."), Passage("Water daily.", title="growing tomatoes")]
    )
    [query] = embedder.embed_queries(["tomatoes"])
    assert titled @ query > plain @ query


def test_the_fake_counts_words_and_punctuation() -> None:
    embedder = FakeEmbedder()
    assert embedder.count_tokens("Hello, world!") == 4
    assert embedder.count_tokens("שלום עולם") == 2
    assert embedder.count_tokens("") == 0


def test_no_model_runs_its_own_code() -> None:
    """A model's own Python code runs on the user's computer. Allowing it takes a review of that
    code at the pinned version, recorded in the registry comment, and a change to this test."""
    assert [spec.name for spec in MODELS.values() if spec.trust_remote_code] == []


def test_every_model_allows_commercial_use() -> None:
    assert [spec.name for spec in MODELS.values() if not spec.commercial_use] == []
