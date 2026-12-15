"""An embedder whose network loads only when the first vector is needed (ADR-023, step 4).

The indexing worker's keyword pass needs only the model's ruler, its tokenizer, to cut text into
chunks; the network (seconds to load, most of the memory) is needed only for vectors. So a run
that finds nothing new never loads it, and new files reach keyword search before it has loaded.
"""

import threading
from collections.abc import Callable, Sequence

from deepsearch.models.embedder import Embedder, Passage, Vectors
from deepsearch.models.registry import ModelError, ModelSpec


class LazyEmbedder:
    """``count_tokens`` must count as the loaded model does (the same tokenizer); ``load`` loads
    the whole model, which must make vectors of ``dims`` numbers."""

    def __init__(
        self,
        spec: ModelSpec,
        dims: int,
        count_tokens: Callable[[str], int],
        load: Callable[[], Embedder],
    ) -> None:
        spec.check_dims(dims)
        self._spec = spec
        self._dims = dims
        self._count = count_tokens
        self._load = load
        self._model: Embedder | None = None
        self._lock = threading.Lock()

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def dims(self) -> int:
        return self._dims

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def count_tokens(self, text: str) -> int:
        return self._count(text)

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        return self._loaded().embed_queries(queries)

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        return self._loaded().embed_documents(passages)

    def _loaded(self) -> Embedder:
        with self._lock:
            if self._model is None:
                model = self._load()
                if model.spec != self._spec or model.dims != self._dims:
                    raise ModelError(
                        f"{model.spec.name} loaded with vectors of size {model.dims}, "
                        f"not {self._spec.name} with {self._dims}"
                    )
                self._model = model
            return self._model
