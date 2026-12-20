"""Hebrew to English, for searching photos in Hebrew (Phase 10, ADR-008).

The image model reads English well and Hebrew badly (top-1 on the Hebrew fixture questions: 39.7%;
translated first: 96.6%). So a Hebrew search is translated to English for the photo part of the
search only; document search reads the Hebrew as it is.

The translator is OPUS-MT's Hebrew-English model (Helsinki-NLP, CC BY 4.0), from an int8 ONNX
export: an encoder reads the Hebrew, a decoder writes the English one token at a time, each time
taking the most likely token ("greedy"), until it writes the end token. It re-reads the words
written so far at every step instead of keeping a cache of them, which needs a third file of
214 MB; for a search of a few words that costs little (23-97 ms on a laptop CPU).

Searches are short, so the input is cut to :data:`MAX_WORDS` words and the output to
:data:`MAX_NEW_TOKENS` tokens: a long one would take seconds (a 15-word sentence: ~4 s).
"""

import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from deepsearch.models.registry import ModelError

log = logging.getLogger(__name__)

MAX_WORDS = 16
MAX_NEW_TOKENS = 32


@dataclass(frozen=True, slots=True)
class TranslatorSpec:
    name: str
    revision: str
    folder: str
    """The folder of the repository with the int8 files."""
    license: str
    base_model: str

    def __post_init__(self) -> None:
        if len(self.revision) != 40:
            raise ValueError(f"{self.name}: pin a full commit, not {self.revision!r}")

    @property
    def files(self) -> list[str]:
        names = (
            "encoder_model.onnx",
            "decoder_model.onnx",
            "config.json",
            "source.spm",
            "target.spm",
            "vocab.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
        )
        return [f"{self.folder}/{name}" for name in names]


HEBREW_TO_ENGLISH = TranslatorSpec(
    name="OpenVoiceOS-Model-Exports/opus-mt-tc-big-he-en-onnx",
    revision="7e4fa5edaff93d47d9f06ffd96626e81f90749d8",
    folder="int8",
    license="CC-BY-4.0",
    base_model="Helsinki-NLP/opus-mt-tc-big-he-en",
)


class Translator(Protocol):
    def translate(self, text: str) -> str:
        """``text`` in English."""
        ...


def is_downloaded(spec: TranslatorSpec = HEBREW_TO_ENGLISH) -> bool:
    try:
        _folder(spec, local_only=True)
    except ModelError:
        return False
    return True


def ensure_downloaded(spec: TranslatorSpec = HEBREW_TO_ENGLISH) -> Path:
    """The translator's folder in the local cache, downloaded first if needed (~365 MB)."""
    try:
        return _folder(spec, local_only=True)
    except ModelError:
        log.info("Downloading the Hebrew-English translator %s (about 365 MB)", spec.name)
        return _folder(spec, local_only=False)


def _folder(spec: TranslatorSpec, *, local_only: bool) -> Path:
    from huggingface_hub import snapshot_download

    try:
        root = Path(
            snapshot_download(
                spec.name,
                revision=spec.revision,
                allow_patterns=spec.files,
                local_files_only=local_only,
            )
        )
    except Exception as exc:  # not in the cache, or no network
        what = "is not downloaded" if local_only else "could not be downloaded"
        raise ModelError(f"The translator {spec.name} {what}: {exc}") from exc
    folder = root / spec.folder
    for name in ("encoder_model.onnx", "decoder_model.onnx", "source.spm"):
        if not (folder / name).is_file():
            raise ModelError(f"The translator {spec.name} is missing {spec.folder}/{name}")
    return folder


class OnnxTranslator:
    """OPUS-MT Hebrew-English, run by ONNX Runtime from the local cache."""

    def __init__(self, spec: TranslatorSpec, folder: Path, threads: int | None = None) -> None:
        from deepsearch.models.onnx import make_session

        self._spec = spec
        self._encoder = make_session(spec, folder / "encoder_model.onnx", threads)
        self._decoder = make_session(spec, folder / "decoder_model.onnx", threads)
        self._tokenizer = _marian_tokenizer(spec, folder)
        config = _read_config(folder)
        self._start = int(config["decoder_start_token_id"])
        self._end = int(config["eos_token_id"])
        self._pad = int(config["pad_token_id"])
        self._lock = threading.Lock()

    @classmethod
    def load(
        cls,
        spec: TranslatorSpec = HEBREW_TO_ENGLISH,
        *,
        threads: int | None = None,
        download: bool = False,
    ) -> "OnnxTranslator":
        folder = ensure_downloaded(spec) if download else _folder(spec, local_only=True)
        return cls(spec, folder, threads)

    def translate(self, text: str) -> str:
        words = text.split()[:MAX_WORDS]
        if not words:
            return ""
        with self._lock:  # one translation at a time: the sessions are shared
            source = self._tokenizer([" ".join(words)], return_tensors="np")
            ids = source["input_ids"].astype(np.int64)
            mask = source["attention_mask"].astype(np.int64)
            hidden = self._encoder.run(
                ["last_hidden_state"], {"input_ids": ids, "attention_mask": mask}
            )[0]
            written = [self._start]
            for _ in range(MAX_NEW_TOKENS):
                logits = self._decoder.run(
                    ["logits"],
                    {
                        "input_ids": np.array([written], dtype=np.int64),
                        "encoder_hidden_states": hidden,
                        "encoder_attention_mask": mask,
                    },
                )[0][0, -1]
                logits[self._pad] = -np.inf  # the padding token is never a word
                token = int(logits.argmax())
                if token == self._end:
                    break
                written.append(token)
            return str(self._tokenizer.decode(written[1:], skip_special_tokens=True)).strip()


def _marian_tokenizer(spec: TranslatorSpec, folder: Path) -> Any:
    os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
    import warnings

    from transformers import MarianTokenizer

    try:
        with warnings.catch_warnings():  # "Recommended: pip install sacremoses": not needed
            warnings.simplefilter("ignore", UserWarning)
            return MarianTokenizer.from_pretrained(str(folder), local_files_only=True)
    except (OSError, ValueError, ImportError) as exc:
        raise ModelError(f"Can't load the tokenizer of {spec.name}: {exc}") from exc


def _read_config(folder: Path) -> Mapping[str, Any]:
    import json

    try:
        return json.loads((folder / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelError(f"Can't read the translator's settings: {exc}") from exc


class FakeTranslator:
    """A stand-in for tests: a word list, Hebrew to English; unknown words stay as they are."""

    def __init__(self, words: Mapping[str, str] | None = None) -> None:
        self._words = dict(words or {})
        self.calls: list[str] = []

    def translate(self, text: str) -> str:
        self.calls.append(text)
        return " ".join(self._words.get(word, word) for word in text.split()[:MAX_WORDS])


class LazyTranslator:
    """Loads (and, if needed, downloads) the translator in the background at its first use.

    Until it is ready, :meth:`translate` returns None at once, so a Hebrew photo search never
    waits for a 365 MB download: that search reads the Hebrew as it is, and later ones are
    translated. A failed load is tried again at most every ``retry_seconds``.
    """

    def __init__(
        self,
        load: Callable[[], Translator],
        *,
        clock: Callable[[], float] | None = None,
        retry_seconds: float = 600,
        background: bool = True,
    ) -> None:
        import time

        self._load = load
        self._clock = clock or time.monotonic
        self._retry = retry_seconds
        self._background = background
        self._model: Translator | None = None
        self._loading = False
        self._failed_at: float | None = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def translate(self, text: str) -> str | None:
        """``text`` in English, or None while the translator isn't ready."""
        model = self._model
        if model is not None:
            return model.translate(text)
        self._start_loading()
        model = self._model  # a load that isn't in the background is done by now
        return model.translate(text) if model is not None else None

    def _start_loading(self) -> None:
        with self._lock:
            if self._loading or self._model is not None:
                return
            if self._failed_at is not None and self._clock() - self._failed_at < self._retry:
                return
            self._loading = True
        if self._background:
            threading.Thread(target=self._load_now, name="translator-load", daemon=True).start()
        else:
            self._load_now()

    def _load_now(self) -> None:
        try:
            model = self._load()
        except (ModelError, OSError) as exc:
            log.warning("The Hebrew-English translator isn't available: %s", exc)
            with self._lock:
                self._failed_at = self._clock()
                self._loading = False
            return
        with self._lock:
            self._model = model
            self._loading = False
