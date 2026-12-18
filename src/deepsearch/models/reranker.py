"""The ``Reranker`` interface: score how well each passage answers a query (Phase 8).

An embedding model turns the query and each passage into vectors **separately**, so the passages'
vectors are made once, while indexing, and a search only compares numbers. A reranker (a
"cross-encoder") reads the query and one passage **together**, as one input, so every word of the
query can look at every word of the passage. That sees things vectors miss ("not", word order,
which of two names did what), but nothing can be prepared ahead: each search runs the model once
per passage. So it only re-orders the few best results of the fast search.

Every reranker plugs in behind :class:`Reranker`, so search never knows which one it uses, and
the comparison (``scripts/bench_rerank.py``) is a matter of names. Scores are the model's raw
output: higher is more relevant, comparable between passages of one model, not between models.

Like the embedding models, each entry pins an exact version and records its license (ADR-014);
nothing is downloaded while searching.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np

from deepsearch.models.registry import ModelError, torch_is_missing, torch_missing_message

log = logging.getLogger(__name__)

Backend = Literal["onnx", "torch"]


@dataclass(frozen=True, slots=True)
class RerankerSpec:
    name: str
    """Hugging Face model id."""
    revision: str
    """Pinned Hugging Face commit (40 hex characters)."""
    max_tokens: int
    """The longest query + passage the model reads; the passage is cut to fit."""
    params_millions: int
    """Its size, for reports (time per passage grows with it)."""
    license: str
    commercial_use: bool
    onnx_file: str | None = None
    """The ready-made ONNX file the default engine runs; None: PyTorch only."""

    def __post_init__(self) -> None:
        if len(self.revision) != 40:
            raise ValueError(f"{self.name}: pin a full commit, not {self.revision!r}")
        if self.max_tokens < 16:
            raise ValueError(f"{self.name}: max_tokens {self.max_tokens} is too small")


RERANKERS: dict[str, RerankerSpec] = {
    spec.name: spec
    for spec in [
        # The usual small multilingual baseline (mMARCO, 14 languages translated from MS MARCO;
        # Hebrew isn't one of them, but its base model, multilingual MiniLM, read Hebrew). The
        # floor the others must beat. Of its int8 files, the "avx512_vnni" one was fastest on
        # the dev laptop, which has no AVX-512 (20 pairs at 128 tokens: 1.13 s; AVX2 file 1.64 s,
        # 32-bit 1.66 s, PyTorch 1.74 s; 2026-12-17): ONNX Runtime picks the CPU's instructions.
        RerankerSpec(
            name="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
            revision="1427fd652930e4ba29e8149678df786c240d8825",
            max_tokens=512,
            params_millions=118,
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_qint8_avx512_vnni.onnx",
        ),
        # mmBERT-small, trained in 36 languages, Hebrew among them (not evaluated in Hebrew by its
        # publisher). Its only int8 file is tuned for AVX-512 VNNI; it still runs elsewhere.
        RerankerSpec(
            name="syntriq/lupe-multilingual-reranker-small",
            revision="b61c95d623db5627c7839911f91b2c9542871de7",
            max_tokens=512,
            params_millions=141,
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_qint8_avx512_vnni.onnx",
        ),
        # mmBERT, distilled from Qwen3-Reranker-4B, "40+ languages" (Hebrew not named); trained
        # on 384 tokens per pair.
        RerankerSpec(
            name="Horizon-Labs/multilingual-reranker-small",
            revision="71cee4be46041e0d204350b57189e5903fe735e1",
            max_tokens=384,
            params_millions=141,
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_quantized.onnx",
        ),
        RerankerSpec(
            name="Horizon-Labs/multilingual-reranker-base",
            revision="c042e782046f935509a3caf6d70867c3d758427c",
            max_tokens=384,
            params_millions=308,
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_quantized.onnx",
        ),
        # Alibaba's mGTE reranker, 70+ languages, through onnx-community's ONNX export of it
        # (the same license; Alibaba's own repository has no ONNX file). Reads up to 8,192
        # tokens; we never give it more than 512.
        RerankerSpec(
            name="onnx-community/gte-multilingual-reranker-base",
            revision="ee64367e35a2db0da46bb6497e13a18f8bd585cb",
            max_tokens=512,
            params_millions=306,
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_int8.onnx",
        ),
        # The strong, slow one (568M, XLM-RoBERTa-large, like bge-m3): all top-3 solutions of the
        # MAFAT Hebrew retrieval challenge used it. Quality round only (owner, 2026-12-17): the
        # best score to expect, not a candidate for the app on a CPU.
        RerankerSpec(
            name="BAAI/bge-reranker-v2-m3",
            revision="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            max_tokens=512,
            params_millions=568,
            license="Apache-2.0",
            commercial_use=True,
        ),
    ]
}


def get_reranker(name: str) -> RerankerSpec:
    try:
        return RERANKERS[name]
    except KeyError:
        known = ", ".join(sorted(RERANKERS))
        raise ModelError(f"Unknown reranker {name!r}. Known rerankers: {known}") from None


class Reranker(Protocol):
    @property
    def spec(self) -> RerankerSpec: ...

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """One score per passage, in their order: higher answers ``query`` better."""
        ...


class FakeReranker:
    """A stand-in for tests: the share of the query's words found in the passage (no model, the
    same scores every run). Enough to test the plumbing: re-ordering, cutting, caching."""

    def __init__(self, name: str = "fake-reranker") -> None:
        self._spec = RerankerSpec(
            name=name,
            revision="0" * 40,
            max_tokens=512,
            params_millions=0,
            license="MIT",
            commercial_use=True,
        )
        self.calls: list[tuple[str, int]] = []
        """``(query, number of passages)`` per call, so tests can see what was scored."""

    @property
    def spec(self) -> RerankerSpec:
        return self._spec

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.calls.append((query, len(passages)))
        wanted = set(query.casefold().split())
        if not wanted:
            return [0.0] * len(passages)
        return [len(wanted & set(text.casefold().split())) / len(wanted) for text in passages]


class CachingReranker:
    """Another reranker's scores, remembered by query and passage text: the same search again
    (or the same passage in a later search for the same words) costs nothing. Holds at most
    ``max_entries`` scores; when full, the oldest go first."""

    def __init__(self, inner: Reranker, *, max_entries: int = 20_000) -> None:
        if max_entries < 1:
            raise ValueError(f"max_entries must be at least 1, got {max_entries}")
        self._inner = inner
        self._max = max_entries
        self._scores: dict[tuple[str, str], float] = {}

    @property
    def spec(self) -> RerankerSpec:
        return self._inner.spec

    @property
    def size(self) -> int:
        return len(self._scores)

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        missing = list(dict.fromkeys(p for p in passages if (query, p) not in self._scores))
        if missing:
            for passage, value in zip(missing, self._inner.score(query, missing), strict=True):
                self._scores[(query, passage)] = value
            while len(self._scores) > self._max:
                del self._scores[next(iter(self._scores))]  # dicts keep insertion order
        found = [self._scores.get((query, p)) for p in passages]
        if any(value is None for value in found):  # evicted while adding: score them again
            return self._inner.score(query, passages)
        return [value for value in found if value is not None]


class OnnxReranker:
    """A ``Reranker`` run by ONNX Runtime from the model's ready-made ONNX file. Build it with
    :meth:`load`."""

    def __init__(
        self, spec: RerankerSpec, session: Any, tokenizer: Any, *, batch_size: int = 16
    ) -> None:
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, got {batch_size}")
        inputs = {node.name for node in session.get_inputs()}
        if not {"input_ids", "attention_mask"} <= inputs:
            raise ModelError(f"{spec.name}: the ONNX file takes {sorted(inputs)}, not token ids")
        self._spec = spec
        self._session = session
        self._tokenizer = tokenizer
        self._batch_size = batch_size
        self._token_types = "token_type_ids" in inputs  # BERT-style models also want these
        self._output = str(session.get_outputs()[0].name)

    @classmethod
    def load(
        cls,
        spec: RerankerSpec,
        *,
        onnx_file: str | None = None,
        threads: int | None = None,
        batch_size: int = 16,
    ) -> "OnnxReranker":
        """From the local cache only; ``ModelError`` if it isn't there. ``onnx_file`` replaces
        the registry's (the benchmark tries a model's other files)."""
        from deepsearch.models import onnx

        chosen = onnx_file or spec.onnx_file
        if chosen is None:
            raise ModelError(f"{spec.name} has no ONNX file: use the torch backend")
        folder = onnx.local_folder(spec, chosen)
        session = onnx.make_session(spec, folder / chosen, threads)
        tokenizer = onnx.load_tokenizer(spec, folder)
        log.info("Loaded reranker %s at %s (%s)", spec.name, spec.revision[:7], chosen)
        return cls(spec, session, tokenizer, batch_size=batch_size)

    @property
    def spec(self) -> RerankerSpec:
        return self._spec

    def with_max_tokens(self, max_tokens: int) -> "OnnxReranker":
        """The same loaded model, cutting query + passage at ``max_tokens`` (no more than its
        own limit): shorter pairs are faster (the speed benchmark measures how much)."""
        if not 16 <= max_tokens <= self._spec.max_tokens:
            raise ValueError(f"max_tokens must be 16-{self._spec.max_tokens}, got {max_tokens}")
        spec = replace(self._spec, max_tokens=max_tokens)
        return OnnxReranker(spec, self._session, self._tokenizer, batch_size=self._batch_size)

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        scores: list[float] = []
        for start in range(0, len(passages), self._batch_size):
            batch = list(passages[start : start + self._batch_size])
            encoded = self._tokenizer(
                [query] * len(batch),
                batch,
                truncation="only_second",  # cut the passage, never the query
                max_length=self._spec.max_tokens,
                padding=True,
                return_tensors="np",
            )
            feed = {
                "input_ids": encoded["input_ids"].astype(np.int64),
                "attention_mask": encoded["attention_mask"].astype(np.int64),
            }
            if self._token_types:
                types = encoded.get("token_type_ids")
                feed["token_type_ids"] = (
                    np.zeros_like(feed["input_ids"]) if types is None else types.astype(np.int64)
                )
            logits = np.asarray(self._session.run([self._output], feed)[0], dtype=np.float32)
            scores.extend(float(value) for value in logits.reshape(len(batch), -1)[:, 0])
        return scores


class TorchReranker:
    """A ``Reranker`` run by sentence-transformers' ``CrossEncoder`` (PyTorch), for models with
    no ONNX file. Build it with :meth:`load`."""

    def __init__(self, spec: RerankerSpec, model: Any, *, batch_size: int = 16) -> None:
        self._spec = spec
        self._model = model
        self._batch_size = batch_size

    @classmethod
    def load(
        cls, spec: RerankerSpec, *, threads: int | None = None, local_files_only: bool = True
    ) -> "TorchReranker":
        try:
            import torch
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            if torch_is_missing(exc):
                raise ModelError(torch_missing_message(f"The reranker {spec.name}")) from exc
            raise ModelError(f"PyTorch or sentence-transformers can't be loaded: {exc}") from exc
        if threads:
            torch.set_num_threads(threads)
        try:
            model = CrossEncoder(
                spec.name,
                revision=spec.revision,
                device="cpu",
                max_length=spec.max_tokens,
                local_files_only=local_files_only,
            )
        except OSError as exc:
            raise ModelError(
                f"{spec.name} (version {spec.revision[:7]}) can't be loaded: {exc}"
            ) from exc
        log.info("Loaded reranker %s at %s (PyTorch)", spec.name, spec.revision[:7])
        return cls(spec, model)

    @property
    def spec(self) -> RerankerSpec:
        return self._spec

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        import torch

        raw = self._model.predict(
            [(query, text) for text in passages],
            batch_size=self._batch_size,
            show_progress_bar=False,
            activation_fn=torch.nn.Identity(),  # raw scores, as the ONNX engine gives them
            convert_to_numpy=True,
        )
        return [float(value) for value in np.asarray(raw, dtype=np.float32).reshape(-1)]


def load_reranker(
    name: str,
    *,
    backend: Backend = "onnx",
    onnx_file: str | None = None,
    threads: int | None = None,
    max_tokens: int | None = None,
) -> Reranker:
    """The named reranker from the local cache. A model with no ONNX file runs with PyTorch.
    ``max_tokens`` cuts query + passage shorter than the model's own limit (faster)."""
    spec = get_reranker(name)
    if max_tokens is not None:
        if not 16 <= max_tokens <= spec.max_tokens:
            raise ModelError(f"{name} reads 16-{spec.max_tokens} tokens, not {max_tokens}")
        spec = replace(spec, max_tokens=max_tokens)
    if backend == "onnx" and (onnx_file or spec.onnx_file):
        return OnnxReranker.load(spec, onnx_file=onnx_file, threads=threads)
    return TorchReranker.load(spec, threads=threads)


def download_reranker(
    name: str, *, backend: Backend = "onnx", onnx_file: str | None = None
) -> Path:
    """Fetch the files the backend needs, at the pinned version, into the Hugging Face cache."""
    from huggingface_hub import snapshot_download

    from deepsearch.models import onnx

    spec = get_reranker(name)
    chosen = onnx_file or spec.onnx_file
    if backend == "onnx" and chosen:
        patterns = [chosen, f"{chosen}_data", *onnx.TOKENIZER_FILES]
    else:
        patterns = ["*.json", "*.safetensors", "sentencepiece.bpe.model", "*.txt"]
    try:
        folder = snapshot_download(spec.name, revision=spec.revision, allow_patterns=patterns)
    except Exception as exc:  # network, missing repository or version
        raise ModelError(f"Could not download {spec.name}: {exc}") from exc
    return Path(folder)
