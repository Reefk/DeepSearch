"""Our tokenizer code on tiny made-up vocabularies (models/tokenizer.py). That the real models read
the same numbers as with ``transformers`` is in tests/integration/test_tokenizers_model.py."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers, processors

from deepsearch.models.image_model import DEFAULT_IMAGE_MODEL, get_image_model
from deepsearch.models.onnx import load_tokenizer
from deepsearch.models.registry import ModelError
from deepsearch.models.tokenizer import MarianText, TextTokenizer

WORDS = ["<unk>", "<pad>", "<s>", "</s>", "red", "blue", "green", "dog"]
UNK, PAD, START, END, RED, BLUE, GREEN, DOG = range(8)


def folder(path: Path, **settings: Any) -> Path:
    tokenizer = Tokenizer(models.WordLevel({w: i for i, w in enumerate(WORDS)}, unk_token="<unk>"))
    tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()  # pyright: ignore[reportAttributeAccessIssue]
    tokenizer.post_processor = processors.TemplateProcessing(  # pyright: ignore[reportAttributeAccessIssue]
        single="<s> $A </s>",
        pair="<s> $A </s> $B:1 </s>:1",
        special_tokens=[("<s>", START), ("</s>", END)],
    )
    tokenizer.save(str(path / "tokenizer.json"))
    (path / "tokenizer_config.json").write_text(
        json.dumps({"pad_token": "<pad>", **settings}), encoding="utf-8"
    )
    return path


def test_one_text_and_several(tmp_path: Path) -> None:
    read = TextTokenizer.load(folder(tmp_path))

    assert read("red dog")["input_ids"] == [START, RED, DOG, END]
    assert read(["red", "blue cat"])["input_ids"] == [[START, RED, END], [START, BLUE, UNK, END]]
    assert read("red dog", add_special_tokens=False, verbose=False)["input_ids"] == [RED, DOG]
    assert read.pad_token_id == PAD


def test_cutting_keeps_the_marks_and_doesnt_last(tmp_path: Path) -> None:
    read = TextTokenizer.load(folder(tmp_path))

    assert read("red blue green dog", truncation=True, max_length=4)["input_ids"] == [
        *(START, RED, BLUE, END)
    ]
    assert len(read("red blue green dog")["input_ids"]) == 6  # the next text is whole
    with pytest.raises(ValueError, match="max_length"):
        read("red", truncation=True)


def test_padding_and_pairs(tmp_path: Path) -> None:
    read = TextTokenizer.load(folder(tmp_path))

    pairs = read(
        ["red", "red"],
        ["dog", "blue green dog"],
        truncation="only_second",
        max_length=6,
        padding=True,
        return_tensors="np",
    )

    assert pairs["input_ids"].tolist() == [
        [START, RED, END, DOG, END, PAD],
        [START, RED, END, BLUE, GREEN, END],
    ]
    assert pairs["attention_mask"].tolist() == [[1, 1, 1, 1, 1, 0], [1] * 6]
    assert pairs["token_type_ids"].tolist() == [[0, 0, 0, 1, 1, 0], [0, 0, 0, 1, 1, 1]]
    full = read(["red"], padding="max_length", max_length=5, return_tensors="np")
    assert full["input_ids"].tolist() == [[START, RED, END, PAD, PAD]]


def test_models_that_dont_know_token_types_get_none(tmp_path: Path) -> None:
    listed = TextTokenizer.load(folder(tmp_path, model_input_names=["input_ids"]))
    assert "token_type_ids" not in listed("red")
    family = TextTokenizer.load(folder(tmp_path, tokenizer_class="XLMRobertaTokenizer"))
    assert "token_type_ids" not in family("red")


def test_the_padding_word_can_be_in_either_settings_file(tmp_path: Path) -> None:
    folder(tmp_path, pad_token=None)
    assert TextTokenizer.load(tmp_path).pad_token_id is None
    (tmp_path / "special_tokens_map.json").write_text(
        json.dumps({"pad_token": {"content": "<pad>", "lstrip": False}}), encoding="utf-8"
    )
    assert TextTokenizer.load(tmp_path).pad_token_id == PAD


def test_threads_with_different_limits_dont_mix(tmp_path: Path) -> None:
    read = TextTokenizer.load(folder(tmp_path))
    text = " ".join(["dog"] * 50)

    def length(limit: int) -> bool:
        return len(read(text, truncation=True, max_length=limit)["input_ids"]) == limit

    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(length, [5 + n % 40 for n in range(2000)]))


@pytest.mark.parametrize("content", [None, "{ not json", '{"model": 5}'])
def test_a_missing_or_damaged_file_is_a_model_error(tmp_path: Path, content: str | None) -> None:
    if content is not None:
        (tmp_path / "tokenizer.json").write_text(content, encoding="utf-8")
    with pytest.raises(ModelError, match="Can't load the tokenizer"):
        load_tokenizer(get_image_model(DEFAULT_IMAGE_MODEL), tmp_path)


def test_damaged_translator_files_are_a_value_error(tmp_path: Path) -> None:
    (tmp_path / "vocab.json").write_text("{}", encoding="utf-8")
    (tmp_path / "source.spm").write_bytes(b"not a model")
    with pytest.raises(ValueError, match="damaged"):
        MarianText(tmp_path)
