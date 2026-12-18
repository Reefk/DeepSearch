"""``OnnxEmbedder``: a model run by ONNX Runtime, from a ready-made ``.onnx`` file in its
repository.

Why a second engine (ROADMAP task 14, "runs on ordinary PCs"): ONNX Runtime runs on Windows, macOS
and Linux, on Intel, AMD and ARM CPUs, and many model repositories ship an ``onnx/`` folder with
an int8 version of the model (its numbers stored in 1 byte instead of 4). int8 math is faster on
most CPUs, and the file is about 4x smaller.

What PyTorch's sentence-transformers does for us, done here by hand:

1. **Tokens.** The model's own tokenizer (the same one the PyTorch engine uses), cut at the model's
   limit.
2. **Batches.** Texts are sorted by length, so each batch pads its texts to a similar length and
   little time goes into padding; the vectors are put back in the original order at the end.
3. **Pooling.** The network gives one vector per token; the model's ``1_Pooling/config.json``
   says how to make one vector per text: the first token's (``cls``) or the average (``mean``).
4. **Size.** Cut to the stored size (Matryoshka) and normalized, as the PyTorch engine does.

Like the PyTorch engine, it never downloads anything while indexing or searching: the files come
from the local Hugging Face cache, at the pinned version (``deepsearch models download``).
onnxruntime and transformers are imported only when a model is loaded.
"""

import json
import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

import numpy as np
import numpy.typing as npt

from deepsearch.models.embedder import Passage, Vectors, shorten
from deepsearch.models.registry import ModelError, ModelSpec

if TYPE_CHECKING:  # the download module imports this one
    from deepsearch.models.download import Bytes

log = logging.getLogger(__name__)

Pooling = Literal["cls", "mean"]
SessionOptionsHook = Callable[[Any], None]
"""Changes an ``onnxruntime.SessionOptions`` before the session is made (the benchmark script
tries other graph optimization settings); ``None`` keeps our settings."""

DOWNLOAD_HINT = "Download it once with: python -m deepsearch models download"
INSTALL_HINT = "ONNX Runtime is missing: install the dependencies again with `uv sync`."

POOLING_FILE = "1_Pooling/config.json"
SENTENCE_OUTPUT = "sentence_embedding"
"""The output of an ONNX file that gives the finished vector (``ModelSpec.onnx_pooled``)."""
TOKENIZER_FILES = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
)
"""The tokenizer's files, as sentence-transformers repositories keep them (a missing one is
fine)."""


class HubModel(Protocol):
    """What the loading helpers need to know of a model: an embedder's ``ModelSpec`` or a
    reranker's ``RerankerSpec`` (:mod:`deepsearch.models.reranker`)."""

    @property
    def name(self) -> str: ...

    @property
    def revision(self) -> str: ...


class Tokenizer(Protocol):
    """The parts of a Hugging Face tokenizer that we use (unit tests pass a stand-in)."""

    @property
    def pad_token_id(self) -> int | None: ...

    def __call__(self, text: Any, **options: Any) -> Any: ...


class Session(Protocol):
    """The parts of an ``onnxruntime.InferenceSession`` that we use."""

    def get_inputs(self) -> Sequence[Any]: ...

    def get_outputs(self) -> Sequence[Any]: ...

    def run(self, output_names: list[str], input_feed: dict[str, Any]) -> Sequence[Any]: ...


class OnnxEmbedder:
    """An ``Embedder`` backed by ONNX Runtime. Build it with ``load()``."""

    def __init__(
        self,
        spec: ModelSpec,
        session: Session,
        tokenizer: Tokenizer,
        *,
        pooling: Pooling,
        dims: int | None = None,
        batch_size: int = 32,
    ) -> None:
        dims = spec.index_dims if dims is None else dims
        spec.check_dims(dims)
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, got {batch_size}")
        inputs = {node.name for node in session.get_inputs()}
        if not {"input_ids", "attention_mask"} <= inputs:
            raise ModelError(f"{spec.name}: the ONNX file takes {sorted(inputs)}, not token ids")
        if spec.onnx_pooled:  # the finished vector: (texts, numbers)
            outputs = [node for node in session.get_outputs() if node.name == SENTENCE_OUTPUT]
            if not outputs or len(outputs[0].shape) != 2:
                raise ModelError(f"{spec.name}: the ONNX file has no {SENTENCE_OUTPUT} output")
            made = outputs[0].shape[1]
        else:  # one vector per token: (texts, tokens, numbers)
            outputs = [node for node in session.get_outputs() if len(node.shape) == 3]
            if not outputs:
                raise ModelError(
                    f"{spec.name}: the ONNX file has no output with one vector per token"
                )
            made = outputs[0].shape[2]
        if made != spec.dims:
            raise ModelError(
                f"{spec.name} makes vectors of size {made}, but the registry says {spec.dims}"
            )
        self._spec = spec
        self._session = session
        self._tokenizer = tokenizer
        self._pooling: Pooling = pooling
        self._dims = dims
        self._batch_size = batch_size
        self._output = str(outputs[0].name)
        self._token_types = "token_type_ids" in inputs  # BERT-style models also want these
        self._pad = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0

    @classmethod
    def load(
        cls,
        spec: ModelSpec,
        *,
        onnx_file: str,
        dims: int | None = None,
        threads: int | None = None,
        batch_size: int = 32,
        session_options: SessionOptionsHook | None = None,
    ) -> "OnnxEmbedder":
        """Load the model from the local cache only. Raises ``ModelError`` if it isn't there."""
        folder = local_folder(spec, onnx_file)
        session = make_session(spec, folder / onnx_file, threads, session_options)
        tokenizer = load_tokenizer(spec, folder)
        pooling = _pooling(spec, folder / POOLING_FILE)
        log.info("Loaded %s at %s with ONNX Runtime (%s)", spec.name, spec.revision[:7], onnx_file)
        return cls(spec, session, tokenizer, pooling=pooling, dims=dims, batch_size=batch_size)

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def dims(self) -> int:
        return self._dims

    def count_tokens(self, text: str) -> int:
        """Tokens the model sees for ``text`` itself, without its start and end markers or the
        prompt, counted in full even beyond the model's limit (the chunker's ruler)."""
        return _count_tokens(self._tokenizer, text)

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        return self._embed([self._spec.format_query(query) for query in queries])

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        return self._embed([self._spec.format_document(p.text, p.title) for p in passages])

    def _embed(self, texts: list[str]) -> Vectors:
        if not texts:
            return np.zeros((0, self._dims), dtype=np.float32)
        tokens: list[list[int]] = self._tokenizer(
            texts, truncation=True, max_length=self._spec.max_tokens
        )["input_ids"]
        order = sorted(range(len(texts)), key=lambda i: len(tokens[i]), reverse=True)
        vectors = np.zeros((len(texts), self._spec.dims), dtype=np.float32)
        for start in range(0, len(order), self._batch_size):
            batch = order[start : start + self._batch_size]
            vectors[batch] = self._run([tokens[i] for i in batch])
        return shorten(vectors, self._dims)

    def _run(self, batch: list[list[int]]) -> npt.NDArray[np.float32]:
        """One vector per text of ``batch``: pad to the longest, run the network, pool."""
        longest = max(len(ids) for ids in batch)
        ids = np.full((len(batch), longest), self._pad, dtype=np.int64)
        mask = np.zeros((len(batch), longest), dtype=np.int64)
        for row, text_ids in enumerate(batch):
            ids[row, : len(text_ids)] = text_ids
            mask[row, : len(text_ids)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if self._token_types:
            feed["token_type_ids"] = np.zeros_like(ids)
        out = np.asarray(self._session.run([self._output], feed)[0], dtype=np.float32)
        if self._spec.onnx_pooled:
            return out
        return pool(out, mask, self._pooling)


def load_token_counter(spec: ModelSpec, onnx_file: str) -> Callable[[str], int]:
    """The model's ruler alone (:meth:`OnnxEmbedder.count_tokens`): its tokenizer from the local
    cache, without the network, which takes seconds to load and most of the memory."""
    tokenizer = load_tokenizer(spec, local_folder(spec, onnx_file))
    return lambda text: _count_tokens(tokenizer, text)


def _count_tokens(tokenizer: Tokenizer, text: str) -> int:
    encoded = tokenizer(text, add_special_tokens=False, verbose=False)
    return len(encoded["input_ids"])


def pool(
    per_token: npt.NDArray[np.float32], mask: npt.NDArray[np.int64], pooling: Pooling
) -> npt.NDArray[np.float32]:
    """One vector per text from one vector per token. Padding never counts: it sits after the
    text, so the first token is always real, and ``mean`` leaves it out with the mask."""
    if pooling == "cls":
        return per_token[:, 0, :]
    weights = mask[:, :, None].astype(np.float32)
    total = (per_token * weights).sum(axis=1)
    return (total / np.maximum(weights.sum(axis=1), 1.0)).astype(np.float32)


def download_onnx_model(
    spec: ModelSpec, onnx_file: str, report: Callable[["Bytes"], None] | None = None
) -> None:
    """Fetch the ONNX file, its weights file if it has a separate one (``<file>_data``), the
    tokenizer and the pooling settings, at the pinned version (``report`` hears the bytes); then
    load them once to prove they work."""
    from deepsearch.models.download import download_files

    if report is None:
        download_files(spec.name, onnx_file)
    else:
        download_files(spec.name, onnx_file, report)
    OnnxEmbedder.load(spec, onnx_file=onnx_file)


def repo_files(onnx_file: str) -> list[str]:
    """What the ONNX engine needs from a model's repository."""
    return [onnx_file, f"{onnx_file}_data", POOLING_FILE, *TOKENIZER_FILES]


def local_folder(spec: HubModel, onnx_file: str) -> Path:
    """The model's folder in the local cache; ``ModelError`` if a file it needs is missing."""
    from huggingface_hub import snapshot_download

    missing = f"{spec.name} (version {spec.revision[:7]}, {onnx_file}) is not downloaded."
    try:
        # The same file list as the download: the cache is checked for these files only (the
        # repository's other formats, several GB, are never fetched).
        folder = Path(
            snapshot_download(
                spec.name,
                revision=spec.revision,
                allow_patterns=repo_files(onnx_file),
                local_files_only=True,
            )
        )
    except Exception as exc:  # the library raises several kinds for "not in the cache"
        raise ModelError(f"{missing} {DOWNLOAD_HINT}") from exc
    if not (folder / onnx_file).is_file():
        raise ModelError(f"{missing} {DOWNLOAD_HINT}")
    return folder


def make_session(
    spec: HubModel, path: Path, threads: int | None, hook: SessionOptionsHook | None = None
) -> Session:
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ModelError(f"{INSTALL_HINT} ({exc})") from exc
    options = ort.SessionOptions()
    if threads is not None:
        options.intra_op_num_threads = threads  # 0, the default, lets the library choose
    # Threads with nothing to do sleep instead of spinning. By default they spin, waiting for
    # work; on CPUs with fast and slow cores (most laptops since Intel's 12th generation) that made
    # a search 3-6x slower: 450-860 ms against 115-135 ms per query on the dev laptop, with any
    # thread count. Indexing speed was the same either way (2026-12-11).
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    if hook is not None:
        hook(options)
    try:
        # The CPU everywhere (ROADMAP: runs on ordinary PCs); a GPU can be added as an option.
        return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    except Exception as exc:  # a damaged or unsupported file
        raise ModelError(f"ONNX Runtime can't load {spec.name} from {path.name}: {exc}") from exc


def load_tokenizer(spec: HubModel, folder: Path) -> Tokenizer:
    # Without the optional PyTorch (ADR-025), transformers would print an "advice" that models
    # aren't available on import: only its tokenizers are used here, so the advice is noise.
    os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
    from transformers import AutoTokenizer

    try:
        # From the downloaded folder: no network, and no model code (only the tokenizer's files).
        return AutoTokenizer.from_pretrained(str(folder), local_files_only=True)
    except (OSError, ValueError) as exc:
        raise ModelError(f"Can't load the tokenizer of {spec.name}: {exc}") from exc


def _pooling(spec: ModelSpec, path: Path) -> Pooling:
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelError(f"{spec.name}: can't read its pooling settings ({exc})") from exc
    if settings.get("pooling_mode_cls_token"):
        return "cls"
    if settings.get("pooling_mode_mean_tokens"):
        return "mean"
    raise ModelError(f"{spec.name}: only first-token (cls) and mean pooling are supported")
