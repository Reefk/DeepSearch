"""The ``Embedder`` interface: turn queries and chunks into vectors.

Every embedding model plugs in behind this interface, so the pipeline and search never know which
model they use; that is what makes model comparisons (Phase 2) a config change, not a code change.

Vectors are float32, one row per text, and L2-normalized (length 1), so the similarity of two texts
is the dot product of their vectors (cosine similarity).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import numpy.typing as npt

from deepsearch.models.registry import ModelSpec

Vectors = npt.NDArray[np.float32]
"""Shape ``(number of texts, dims)``."""


@dataclass(frozen=True, slots=True)
class Passage:
    """A chunk to embed. A file's first chunk has a title: its cleaned name and folder."""

    text: str
    title: str | None = None


class Embedder(Protocol):
    @property
    def spec(self) -> ModelSpec:
        """The model: name, pinned version, prompts. Stored with the index, so that a change of
        model is noticed."""
        ...

    @property
    def dims(self) -> int:
        """Size of the vectors made: the model's own size, or a shorter Matryoshka size."""
        ...

    def count_tokens(self, text: str) -> int:
        """How many tokens the model sees in ``text`` (the chunker's ruler)."""
        ...

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        """Vectors for search queries, written with the model's query prompt."""
        ...

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        """Vectors for chunks, written with the model's document prompt."""
        ...


def normalize(vectors: Vectors) -> Vectors:
    """Scale every row to length 1. An all-zero row stays zero instead of becoming NaN."""
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return (vectors / np.where(lengths == 0, 1, lengths)).astype(np.float32)


def shorten(vectors: Vectors, dims: int) -> Vectors:
    """Keep the first ``dims`` numbers of each vector and normalize again (Matryoshka models are
    trained so that the start of a vector is a smaller vector of its own; after cutting, the length
    is no longer 1)."""
    return normalize(vectors[:, :dims])
