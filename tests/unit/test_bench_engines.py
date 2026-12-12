"""The engine benchmark script's own logic (no real model: the timing runs are by hand or in the
bench-engines workflow)."""

import pytest
from bench_engines import (
    DEFAULT_VARIANTS,
    ORT_VARIANTS,
    Variant,
    cpu_name,
    markdown,
    summarize,
)

from deepsearch.models.registry import ModelError

ARCTIC_L = "Snowflake/snowflake-arctic-embed-l-v2.0"


def test_a_variant_is_a_model_and_an_engine() -> None:
    assert Variant.parse(f"{ARCTIC_L}:torch") == Variant(ARCTIC_L, "torch")
    onnx = Variant.parse(f"{ARCTIC_L}:onnx/model_int8.onnx")
    assert onnx.engine == "onnx/model_int8.onnx"
    assert onnx.label == "snowflake-arctic-embed-l-v2.0, ONNX onnx/model_int8.onnx"


@pytest.mark.parametrize("text", [ARCTIC_L, f"{ARCTIC_L}:", f"{ARCTIC_L}:model.bin", ":torch"])
def test_a_variant_without_a_known_engine_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="torch"):
        Variant.parse(text)


def test_an_unknown_model_is_refused_before_any_work() -> None:
    with pytest.raises(ModelError, match="Unknown embedding model"):
        Variant.parse("someone/unknown:torch")


def test_the_default_variants_are_all_known() -> None:
    variants = [Variant.parse(text) for text in DEFAULT_VARIANTS]
    assert variants[0].engine == "torch"  # the reference: PyTorch


def test_the_median_of_the_rounds_that_worked() -> None:
    variant = Variant(ARCTIC_L, "torch")
    rounds = [
        {"chunks_per_s": 0.5, "load_s": 3.0},
        {"error": "killed"},
        {"chunks_per_s": 0.9, "load_s": 2.0},
        {"chunks_per_s": 0.6, "load_s": 4.0},
    ]
    row = summarize(variant, rounds)
    assert row["chunks_per_s"] == 0.6
    assert (row["slowest"], row["fastest"], row["rounds"], row["load_s"]) == (0.5, 0.9, 3, 3.0)


def test_a_variant_that_never_worked_shows_its_error() -> None:
    row = summarize(Variant(ARCTIC_L, "torch"), [{"error": "out of memory"}])
    assert row["error"] == "out of memory"


def test_the_table_compares_with_the_first_variant_that_worked() -> None:
    rows = [
        {"variant": "a", "error": "no | onnxruntime"},
        {"variant": "b", "chunks_per_s": 0.5, "slowest": 0.4, "fastest": 0.6, "load_s": 2.0},
        {"variant": "c", "chunks_per_s": 1.5, "slowest": 1.4, "fastest": 1.6, "load_s": 1.0},
    ]
    table = markdown("test machine", rows, tokens=400, chunks=32)
    assert "| a | failed: no \\| onnxruntime | | | |" in table
    assert "| b | 0.5 | 0.4 / 0.6 | 1.00x | 2.0 |" in table
    assert "| c | 1.5 | 1.4 / 1.6 | 3.00x | 1.0 |" in table


def test_the_cpu_has_a_name() -> None:
    assert cpu_name().strip()


def test_an_onnx_variant_can_name_its_graph_optimization() -> None:
    plain, every, saved = (Variant.parse(text) for text in ORT_VARIANTS)

    assert (plain.optimization, every.optimization, saved.optimization) == (
        "default",
        "all",
        "saved",
    )
    assert every.engine == saved.engine == "onnx/model_int8.onnx"
    assert every.label.endswith("ONNX onnx/model_int8.onnx (all optimized)")
    assert [Variant.parse(v.text) for v in (plain, every, saved)] == [plain, every, saved]
    assert plain.text == f"{ARCTIC_L}:onnx/model_int8.onnx"  # nothing added for the default


@pytest.mark.parametrize("text", [f"{ARCTIC_L}:torch#all", f"{ARCTIC_L}:onnx/model.onnx#fast"])
def test_a_graph_optimization_is_for_onnx_and_must_be_known(text: str) -> None:
    with pytest.raises(ValueError, match="#"):
        Variant.parse(text)
