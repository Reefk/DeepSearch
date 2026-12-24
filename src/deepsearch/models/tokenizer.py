"""The models' tokenizers: text to the numbers a model reads, without the ``transformers`` library.

Every model here ships its tokenizer as ``tokenizer.json``, a file for Hugging Face's small
``tokenizers`` library (compiled, 8 MB). ``transformers`` (30 MB, 2,000 files, plus three
libraries only it needs) runs the same library underneath, so the app uses the small one directly.

**The numbers must be exactly those of ``transformers``**: the vectors in every index were made with
them. For one family that takes a correction, see :data:`XLM_ROBERTA`. The tests compare the two
libraries on every model the app ships with (``tests/integration/test_tokenizers_model.py``).

The translator's files are older: two SentencePiece models and a word list (:class:`MarianText`).
"""

import json
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np

XLM_ROBERTA = frozenset({"XLMRobertaTokenizer", "XLMRobertaTokenizerFast"})
"""Tokenizers that ``transformers`` doesn't run as their ``tokenizer.json`` says: it splits the text
at white space first. Following the file, a line break at the end of a text becomes one token more
(67 of 908 test texts)."""

TOKENIZER_FILE = "tokenizer.json"


class TextTokenizer:
    """A model's tokenizer, called like one of ``transformers`` with the options used here.

    Safe to use from several threads: cutting is a setting of the one shared tokenizer, so it is set
    and used under a lock."""

    def __init__(self, tokenizer: Any, *, pad_token: str | None, token_types: bool) -> None:
        """``token_types``: also give each token's text, first or second (BERT-style models)."""
        tokenizer.no_padding()
        self._tokenizer = tokenizer
        self._pad = None if pad_token is None else tokenizer.token_to_id(pad_token)
        self._token_types = token_types
        self._lock = threading.Lock()

    @classmethod
    def load(cls, folder: Path) -> TextTokenizer:
        """From a model's folder. ``OSError`` or ``ValueError`` if its files can't be read."""
        from tokenizers import Tokenizer, pre_tokenizers

        path = folder / TOKENIZER_FILE
        text = path.read_text(encoding="utf-8")
        try:
            tokenizer = Tokenizer.from_str(text)
        except Exception as exc:  # the library raises plain Exception
            raise ValueError(f"{path.name}: {exc}") from exc
        settings = _json(folder / "tokenizer_config.json")
        family = settings.get("tokenizer_class")
        if family in XLM_ROBERTA:
            tokenizer.pre_tokenizer = pre_tokenizers.Sequence(  # pyright: ignore[reportAttributeAccessIssue]
                [
                    pre_tokenizers.WhitespaceSplit(),
                    pre_tokenizers.Metaspace(replacement="▁", prepend_scheme="always"),
                ]
            )
        pad = settings.get("pad_token") or _json(folder / "special_tokens_map.json").get(
            "pad_token"
        )
        wanted = settings.get("model_input_names")
        return cls(
            tokenizer,
            pad_token=pad.get("content") if isinstance(pad, Mapping) else pad,  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]
            token_types=family not in XLM_ROBERTA and (not wanted or "token_type_ids" in wanted),
        )

    @property
    def pad_token_id(self) -> int | None:
        return self._pad

    def __call__(
        self,
        text: str | Sequence[str],
        pairs: Sequence[str] | None = None,
        *,
        add_special_tokens: bool = True,
        truncation: bool | Literal["only_second"] = False,
        max_length: int | None = None,
        padding: bool | Literal["max_length"] = False,
        return_tensors: Literal["np"] | None = None,
        verbose: bool = True,
    ) -> dict[str, Any]:
        """``input_ids`` and ``attention_mask`` (and ``token_type_ids``) of one text or several.

        ``pairs``: a second text for each. ``truncation``: cut at ``max_length`` tokens;
        ``"only_second"`` never cuts the first text. ``padding``: to the longest, or to
        ``max_length``. ``return_tensors="np"``: arrays, for padded texts. ``verbose`` is there
        for ``transformers``' sake and does nothing."""
        one = isinstance(text, str)
        texts = [text] if isinstance(text, str) else list(text)
        inputs = texts if pairs is None else list(zip(texts, pairs, strict=True))
        with self._lock:
            if truncation:
                if max_length is None:
                    raise ValueError("truncation needs max_length")
                strategy = "longest_first" if truncation is True else truncation
                self._tokenizer.enable_truncation(max_length, strategy=strategy)
            else:
                self._tokenizer.no_truncation()
            encoded = self._tokenizer.encode_batch(inputs, add_special_tokens=add_special_tokens)
        columns: dict[str, list[list[int]]] = {
            "input_ids": [list(e.ids) for e in encoded],
            "attention_mask": [list(e.attention_mask) for e in encoded],
        }
        if self._token_types:
            columns["token_type_ids"] = [list(e.type_ids) for e in encoded]
        if padding:
            longest = max((len(row) for row in columns["input_ids"]), default=0)
            size = max_length if padding == "max_length" and max_length is not None else longest
            for name, rows in columns.items():
                fill = (self._pad or 0) if name == "input_ids" else 0
                for row in rows:
                    row.extend([fill] * (size - len(row)))
        if return_tensors == "np":
            return {name: np.asarray(rows, dtype=np.int64) for name, rows in columns.items()}
        return {name: rows[0] for name, rows in columns.items()} if one else dict(columns)


class MarianText:
    """The translator's (OPUS-MT) tokenizer: SentencePiece cuts the text into pieces, and the word
    list ``vocab.json`` numbers them. A piece that isn't on the list is "unknown"."""

    def __init__(self, folder: Path) -> None:
        """``OSError`` or ``ValueError`` if the files can't be read."""
        import sentencepiece

        vocabulary: dict[str, int] = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))
        # The files' bytes, not their path: SentencePiece can't open every path on Windows.
        try:
            self._pieces: Any = sentencepiece.SentencePieceProcessor(
                model_proto=(folder / "source.spm").read_bytes()
            )
            self._end = vocabulary["</s>"]
            self._unknown = vocabulary["<unk>"]
        except (RuntimeError, KeyError) as exc:
            raise ValueError(f"the translator's word files are damaged: {exc}") from exc
        self._ids = vocabulary
        self._words = {number: piece for piece, number in vocabulary.items()}
        self._special = {self._end, self._unknown, vocabulary.get("<pad>", self._end)}

    def encode(self, text: str) -> list[int]:
        """The text's numbers, with the end mark."""
        pieces: list[str] = self._pieces.encode(text, out_type=str)
        return [*(self._ids.get(piece, self._unknown) for piece in pieces), self._end]

    def decode(self, numbers: Sequence[int]) -> str:
        """The text of ``numbers``, without the special marks."""
        pieces = [self._words[n] for n in numbers if n not in self._special and n in self._words]
        return str(self._pieces.decode_pieces(pieces)).replace("▁", " ").strip()


def _json(path: Path) -> dict[str, Any]:
    """A settings file; empty when the model has none."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
