"""Our tokenizers give exactly the numbers of ``transformers`` (models/tokenizer.py).

The vectors in every index were made with those numbers, so "nearly the same" isn't enough. Each
model is compared when it is downloaded: the CI model on every push, the shipped ones at night.
``transformers`` comes with the development tools; the app doesn't have it.
"""

import random
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from deepsearch.ingest.extract import ExtractionError, extract
from deepsearch.models import image_model, translator
from deepsearch.models.onnx import local_folder
from deepsearch.models.registry import ModelError, get_model
from deepsearch.models.tokenizer import MarianText, TextTokenizer

pytestmark = pytest.mark.model
CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
ODD = [
    "",
    " ",
    "\n",
    "a line at the end\n",
    "\n\n  both ends \t\n",
    "a  b\t c\r\n\r\n d\u00a0e\u2003f\u3000g",
    "צה\"ל, צה״ל, ג'ירפה, ג׳ירפה, בית־ספר",
    "בְּרֵאשִׁית בָּרָא אֱלֹהִים",
    "\u200fמעורב mixed\u200e 123 ₪45.90\u202c",
    "ם ן ץ ף ך וכשמהבית",
    "INV-2024-11 E35 --dry-run C:\\Users\\me\\a_b.txt https://example.com/?q=1&r=%20",
    "😀 👩‍👩‍👧 🇮🇱 e\u0301 é ﬁ ½ Ａ ① ™",  # noqa: RUF001
    "日本語のテキスト 中文 한국어 العربية русский",
    "\x00\x01\x7f\ufeff\ufffd",
    "▁▁ already marked ▁",
    "</s> <s> <pad> <mask> <unk> <bos> <eos> [CLS] ##x <start_of_turn>",
    "x" * 5000,
    "א" * 3000,
    "word " * 3000,
]


@cache
def texts() -> tuple[str, ...]:
    """Odd texts, every test document (whole and line by line), and random mixtures."""
    found = list(ODD)
    for path in sorted(p for p in CORPUS.rglob("*") if p.is_file()):
        try:
            segments = [segment.text for segment in extract(path)]
        except ExtractionError, LookupError, ValueError:
            continue
        found += ["\n".join(segments), *segments]
        found += [line + "\n" for text in segments for line in text.splitlines()[:20]]
    pick = random.Random(14)
    letters = "abcXYZ019 \n\t.,-'\"()אבגםןץְִ־׳״éß中😀\u200f\u00a0"
    found += ["".join(pick.choices(letters, k=pick.randint(1, 60))) for _ in range(3000)]
    return tuple(found)


def theirs(folder: Path) -> Any:
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(str(folder), local_files_only=True)


@pytest.mark.parametrize(
    "name", ["intfloat/multilingual-e5-small", "Snowflake/snowflake-arctic-embed-l-v2.0"]
)
def test_the_search_models_read_the_same_numbers(name: str) -> None:
    spec = get_model(name)
    assert spec.onnx_file is not None
    try:
        folder = local_folder(spec, spec.onnx_file)
    except ModelError as exc:
        pytest.skip(str(exc))
    ours, reference = TextTokenizer.load(folder), theirs(folder)
    every = list(texts())
    assert len(every) > 4000
    assert ours.pad_token_id == reference.pad_token_id

    cut: dict[str, Any] = {"truncation": True, "max_length": spec.max_tokens}
    whole: dict[str, Any] = {"add_special_tokens": False, "verbose": False}
    prompted = [spec.format_query(text) for text in every]
    for options, batch in ((cut, every), (cut, prompted), (whole, every)):
        assert_same(ours(batch, **options)["input_ids"], reference(batch, **options)["input_ids"])
    assert ours("one text\n", **whole)["input_ids"] == reference("one text\n", **whole)["input_ids"]


def test_pairs_are_cut_and_padded_the_same() -> None:
    """As a reranker reads them (off by default)."""
    spec = get_model("intfloat/multilingual-e5-small")
    assert spec.onnx_file is not None
    try:
        folder = local_folder(spec, spec.onnx_file)
    except ModelError as exc:
        pytest.skip(str(exc))
    passages = [text for text in texts() if text.strip()][:400]
    options: dict[str, Any] = {
        "truncation": "only_second",
        "max_length": 64,
        "padding": True,
        "return_tensors": "np",
    }
    queries = ["ביטוח דירה\n"] * len(passages)

    mine = TextTokenizer.load(folder)(queries, passages, **options)
    reference = theirs(folder)(queries, passages, **options)

    assert set(mine) == set(reference)
    for key in mine:
        assert (mine[key] == reference[key]).all(), key


@pytest.mark.slow
def test_the_photo_model_reads_the_same_numbers() -> None:
    spec = image_model.get_image_model(image_model.DEFAULT_IMAGE_MODEL)
    if not image_model.is_downloaded(spec):
        pytest.skip("the image model isn't downloaded")
    folder = image_model.ensure_downloaded(spec)
    lowered = [text.lower() for text in texts()]
    options: dict[str, Any] = {
        "padding": "max_length",
        "max_length": spec.max_tokens,
        "truncation": True,
        "return_tensors": "np",
    }

    mine = TextTokenizer.load(folder)(lowered, **options)["input_ids"]

    assert_same(mine.tolist(), theirs(folder)(lowered, **options)["input_ids"].tolist())


@pytest.mark.slow
def test_the_translator_reads_and_writes_the_same() -> None:
    from transformers import MarianTokenizer

    if not translator.is_downloaded():
        pytest.skip("the translator isn't downloaded")
    folder = translator.ensure_downloaded()
    ours = MarianText(folder)
    reference: Any = MarianTokenizer.from_pretrained(str(folder), local_files_only=True)
    # What the translator gets: words with single spaces. Not the marks nobody searches for.
    searches = [
        " ".join(text.split()[: translator.MAX_WORDS]) for text in texts() if "<" not in text
    ]
    searches = [text for text in searches if text]

    assert_same([ours.encode(t) for t in searches], reference(searches)["input_ids"], searches)

    pick = random.Random(14)
    size = max(reference.get_vocab().values())
    written = [[pick.randint(0, size) for _ in range(pick.randint(0, 32))] for _ in range(3000)]
    written += [ours.encode(text) for text in searches]
    for numbers in written:
        expected = reference.decode(numbers, skip_special_tokens=True).strip()
        assert ours.decode(numbers) == expected, numbers


def assert_same(
    mine: list[list[int]], reference: list[list[int]], of: list[str] | None = None
) -> None:
    source = of or list(texts())
    different = [i for i, (a, b) in enumerate(zip(mine, reference, strict=True)) if a != b]
    shown = [(source[i][:60], mine[i][:20], reference[i][:20]) for i in different[:5]]
    assert not different, f"{len(different)} of {len(mine)}: {shown}"
