"""``SentenceTransformerEmbedder``: a real embedding model, run on this computer.

sentence-transformers runs the model: it splits text into tokens, runs the network and pools the
result into one vector per text. Two rules on top of it:

* **Offline.** Indexing and search never download anything: the model is loaded only from the
  local Hugging Face cache, at the exact version pinned in the registry. ``deepsearch models
  download`` fetches it once, ahead of time.
* **Our prompts.** Texts are formatted with the registry's templates (``query: ...`` /
  ``passage: ...`` for e5) before they reach the model, and the library's own default prompt is
  switched off, so a prompt is never added twice or forgotten.

torch and sentence-transformers take seconds to import, so they are imported only when a model is
loaded: commands that don't embed stay fast, and unit tests never import them.
"""

import importlib
import logging
import sys
from collections.abc import Sequence
from typing import Any, Literal, Protocol

import numpy as np

from deepsearch.models.embedder import Passage, Vectors, shorten
from deepsearch.models.registry import (
    ModelError,
    ModelSpec,
    torch_is_missing,
    torch_missing_message,
)

log = logging.getLogger(__name__)

Device = Literal["auto", "cpu", "cuda"]

DOWNLOAD_HINT = "Open Unbury while connected to the internet: it downloads what is missing."

UNNEEDED_LIBRARY = "kernels"
"""``kernels`` swaps some model layers for faster versions downloaded from the Hugging Face Hub,
mostly for GPUs. transformers 5.x installs it, imports it whenever it is installed, and turns it on
for every model it loads. We turn it off (``use_kernels=False``): in transformers 5.26 its list
has nothing for our models on CPU (one GPU layer type), and indexing never uses the network.

Its compiled part can also be blocked on Windows by Smart App Control (it happened on the dev
machine on 2026-12-07), and then the import alone stops every model from loading. So if it can't
be imported, it is hidden (``_hide_unloadable``)."""


CPU_DTYPE = "float32"
"""Number precision of the model's weights when it runs on the CPU.

Many models are stored in 16-bit precision (``bfloat16`` / ``float16``) to halve the download,
and transformers 5.x keeps that precision when it loads them. A laptop CPU has no fast 16-bit math:
on the dev machine Qwen3-Embedding-0.6B embedded 0.10 chunks/s in bfloat16 and 0.61 in float32
(2026-12-09). So on the CPU every model is loaded in 32-bit. A GPU (``device: cuda``) is fast in
16-bit, so there the stored precision is kept."""


def _weights_dtype(device: Device) -> str:
    return "auto" if device == "cuda" else CPU_DTYPE  # "auto" = as stored in the model's files


class LoadedModel(Protocol):
    """The parts of a loaded ``SentenceTransformer`` that we use (unit tests pass a stand-in)."""

    @property
    def tokenizer(self) -> Any: ...

    def get_embedding_dimension(self) -> int | None: ...

    def encode(
        self,
        inputs: list[str],
        *,
        batch_size: int,
        show_progress_bar: bool,
        convert_to_numpy: bool,
        normalize_embeddings: bool,
    ) -> Any: ...


class SentenceTransformerEmbedder:
    """An ``Embedder`` backed by a sentence-transformers model. Build it with ``load()``."""

    def __init__(
        self, spec: ModelSpec, model: LoadedModel, *, dims: int | None = None, batch_size: int = 32
    ) -> None:
        made = model.get_embedding_dimension()
        if made != spec.dims:
            raise ModelError(
                f"{spec.name} makes vectors of size {made}, but the registry says {spec.dims}"
            )
        dims = spec.index_dims if dims is None else dims
        spec.check_dims(dims)
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, got {batch_size}")
        self._spec = spec
        self._model = model
        self._dims = dims
        self._batch_size = batch_size

    @classmethod
    def load(
        cls,
        spec: ModelSpec,
        *,
        dims: int | None = None,
        device: Device = "auto",
        batch_size: int = 32,
        threads: int | None = None,
    ) -> SentenceTransformerEmbedder:
        """Load the model from the local cache only. Raises ``ModelError`` if it isn't there."""
        model = _load(spec, device=device, local_files_only=True)
        if threads is not None:
            import torch  # already imported by _load

            torch.set_num_threads(threads)
        return cls(spec, model, dims=dims, batch_size=batch_size)

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def dims(self) -> int:
        return self._dims

    def count_tokens(self, text: str) -> int:
        """Tokens the model sees for ``text`` itself, without its start and end markers or the
        prompt. Long texts are counted in full: ``verbose=False`` only silences the tokenizer's
        warning about texts longer than the model's limit, which is what the chunker measures."""
        encoded = self._model.tokenizer(text, add_special_tokens=False, verbose=False)
        return len(encoded["input_ids"])

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        return self._embed([self._spec.format_query(query) for query in queries])

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        return self._embed([self._spec.format_document(p.text, p.title) for p in passages])

    def _embed(self, texts: list[str]) -> Vectors:
        if not texts:
            return np.zeros((0, self._dims), dtype=np.float32)
        raw = self._model.encode(
            texts,
            batch_size=self._batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
            normalize_embeddings=False,  # shorten() normalizes, after any Matryoshka cut
        )
        return shorten(np.asarray(raw, dtype=np.float32), self._dims)


def download_model(spec: ModelSpec) -> None:
    """Fetch the model's files into the local Hugging Face cache, at the pinned version.

    Loading it once is the simplest way to get exactly the files the library needs (not every
    format in the repository), and it proves they work.
    """
    _load(spec, device="cpu", local_files_only=False)


def _load(spec: ModelSpec, *, device: Device, local_files_only: bool) -> LoadedModel:
    if spec.onnx_only:
        raise ModelError(
            f"{spec.name} runs only with ONNX Runtime: set models.backend to onnx (see the "
            "model registry)"
        )
    _hide_unloadable(UNNEEDED_LIBRARY)  # before transformers first looks for it
    try:
        # Slow imports: see the module docstring.
        from sentence_transformers import SentenceTransformer
        from transformers.utils import logging as transformers_logging
    except ImportError as exc:
        if torch_is_missing(exc):
            message = torch_missing_message("models.backend: torch")
            raise ModelError(f"{message} Or set models.backend to onnx.") from exc
        raise ModelError(_cant_load(exc)) from exc

    log.info("Loading %s at %s", spec.name, spec.revision[:7])
    # From the local cache, the library's "Loading weights" progress bar is only noise on every
    # `deepsearch index` and `search`. A download keeps its bars: it can take minutes.
    bars_were_on = transformers_logging.is_progress_bar_enabled()
    if local_files_only:
        transformers_logging.disable_progress_bar()
    try:
        model = SentenceTransformer(
            spec.name,
            revision=spec.revision,
            device=None if device == "auto" else device,
            local_files_only=local_files_only,
            trust_remote_code=spec.trust_remote_code,  # only for reviewed, pinned versions
            model_kwargs={
                "use_kernels": False,  # see UNNEEDED_LIBRARY
                "dtype": _weights_dtype(device),  # see CPU_DTYPE
            },
        )
    except OSError as exc:  # what the library raises for missing files and network failures
        if local_files_only:
            raise ModelError(
                f"{spec.name} (version {spec.revision[:7]}) is not downloaded. {DOWNLOAD_HINT}"
            ) from exc
        raise ModelError(f"Could not download {spec.name}: {exc}") from exc
    except ImportError as exc:  # parts of the libraries are imported only while loading
        raise ModelError(_cant_load(exc)) from exc
    finally:
        if bars_were_on:
            transformers_logging.enable_progress_bar()
    model.default_prompt_name = None  # our templates add the prompts (see the module docstring)
    return model


def _hide_unloadable(name: str) -> None:
    """If the library ``name`` is installed but can't be imported, make Python treat it as not
    installed.

    A ``None`` entry in ``sys.modules`` is Python's way to say "this module doesn't exist":
    ``import`` fails at once and ``importlib.util.find_spec`` returns ``None``, which is how
    transformers checks whether an optional library is installed.
    """
    if name in sys.modules:
        return  # already imported, or already hidden
    try:
        importlib.import_module(name)
    except ImportError as exc:
        log.debug("%s can't be imported (%s); models load without it", name, exc)
        sys.modules[name] = None  # pyright: ignore[reportArgumentType]


def _cant_load(exc: ImportError) -> str:
    return (
        f"The model's libraries can't be loaded: {exc}. On Windows, Smart App Control can block "
        "a library's files; see THIRD_PARTY.md."
    )
