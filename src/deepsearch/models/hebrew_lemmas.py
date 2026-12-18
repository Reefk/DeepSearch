"""Option B for Hebrew keyword search: each word's base form (lemma), found by a model in context
(Phase 5, measured against option A's prefix rules).

In simple words: "ובבתים" (and in the houses) and "הבית" (the house) both have the base form
"בית". A model that reads the sentence can tell which base form a word has, also where rules
can't ("בנו" is "his son" or "they built"). DictaBERT-lex does this: it is a BERT model trained
to put, at each word, the word's lemma from its vocabulary.

* **Model:** ``dicta-il/dictabert-lex`` (CC BY 4.0), pinned to :data:`REVISION`. Only its weights
  and tokenizer are downloaded (about 740 MB). It is a plain BERT masked-language model, so it is
  loaded with the standard ``transformers`` class: no code from the model page runs.
* **Decoding** (our own, following the model card's description): for each word, the model's
  :data:`TOP` best vocabulary entries at the word's first piece; the first that shares at least
  two "strong" letters with the word (not א ה ו י, which come and go in Hebrew spelling) is the
  lemma. If none does, or the model gives its "[BLANK]" answer (a name, a rare word), the word has
  no lemma here and stays as it is.
* **Not used:** the model's ``use_lexicon`` mode needs the dicta-il/wordlist data, which is
  CC BY-NC 4.0 (non-commercial).

Cost: one BERT pass per window of :data:`WINDOW` words, at indexing and for every query.
"""

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Self

from deepsearch.models.registry import ModelError, torch_is_missing, torch_missing_message

log = logging.getLogger(__name__)

MODEL = "dicta-il/dictabert-lex"
REVISION = "91b97a6125732f1c0dda7b479e48050b0fd01ab4"
FILES = [
    "config.json",
    "model.safetensors",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
]
TOP = 3
"""Vocabulary entries looked at per word."""
WINDOW = 100
"""Words the model reads at once: enough context, well under BERT's 512 pieces."""
BATCH = 8
"""Windows per model call."""
WEAK_LETTERS = frozenset("אהוי")
"""Letters Hebrew spelling adds or drops, so they don't show that two words are related."""


def pick_lemma(word: str, candidates: Sequence[str]) -> str | None:
    """The first candidate that shares at least two strong letters with ``word`` (fewer if the
    word or the candidate has fewer); ``None`` if none does."""
    strong = {letter for letter in word if letter not in WEAK_LETTERS}
    for candidate in candidates:
        if candidate.startswith(("[", "##")):
            continue  # special entries such as [BLANK], and word pieces
        candidate_strong = [letter for letter in candidate if letter not in WEAK_LETTERS]
        shared = sum(letter in strong for letter in candidate_strong)
        if shared >= min(2, len(strong), len(candidate_strong)):
            return candidate
    return None


class DictaLemmatizer:
    """DictaBERT-lex on the CPU (or wherever torch puts it). Thread-safe for reading."""

    def __init__(self, folder: Path) -> None:
        try:
            import torch
            from transformers import AutoTokenizer, BertForMaskedLM
        except ImportError as exc:
            if torch_is_missing(exc):
                message = torch_missing_message('The Hebrew lemma mode "model"')
                raise ModelError(f"{message} Or set search.hebrew_prefixes to rules.") from exc
            raise

        self._torch: Any = torch
        self._tokenizer: Any = AutoTokenizer.from_pretrained(str(folder))
        self._model: Any = BertForMaskedLM.from_pretrained(str(folder)).eval()

    @classmethod
    def load(cls, *, download: bool = True) -> Self:
        """The model from the local cache, downloaded first (pinned revision) if allowed."""
        from huggingface_hub import snapshot_download

        folder = snapshot_download(
            MODEL, revision=REVISION, allow_patterns=FILES, local_files_only=not download
        )
        log.info("Hebrew lemma model loaded: %s @ %s", MODEL, REVISION[:12])
        return cls(Path(folder))

    def lemmas(self, words: Sequence[str]) -> list[str | None]:
        """Each word's lemma, read in context, or ``None`` where the model has none."""
        windows = [list(words[start : start + WINDOW]) for start in range(0, len(words), WINDOW)]
        result: list[str | None] = []
        for start in range(0, len(windows), BATCH):
            result.extend(self._batch(windows[start : start + BATCH]))
        return result

    def _batch(self, windows: list[list[str]]) -> list[str | None]:
        encoded = self._tokenizer(
            windows,
            is_split_into_words=True,
            truncation=True,
            max_length=512,
            padding=True,
            return_tensors="pt",
        )
        with self._torch.inference_mode():
            logits = self._model(
                input_ids=encoded["input_ids"], attention_mask=encoded["attention_mask"]
            ).logits
        best = logits.topk(TOP, dim=-1).indices.tolist()
        result: list[str | None] = []
        for row, window in enumerate(windows):
            first_piece: dict[int, int] = {}
            for position, word_id in enumerate(encoded.word_ids(row)):
                if word_id is not None and word_id not in first_piece:
                    first_piece[word_id] = position
            for word_id, word in enumerate(window):
                position = first_piece.get(word_id)  # missing if cut off at 512 pieces
                if position is None:
                    result.append(None)
                    continue
                candidates = self._tokenizer.convert_ids_to_tokens(best[row][position])
                result.append(pick_lemma(word, candidates))
        return result
