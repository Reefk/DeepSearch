"""``FakeEmbedder``: a stand-in model for tests. No download, no torch, the same vectors every run.

Each word is hashed to one position of the vector ("feature hashing"), so texts that share words
get similar vectors and a search for "tomato" finds the tomato document. It knows nothing about
meaning ("car" and "automobile" are unrelated to it), which is fine for testing the plumbing:
pipeline, vector index, search, CLI. It uses ``hashlib``, not Python's ``hash()``, which changes
from one run to the next.
"""

import hashlib
import re
from collections.abc import Sequence

import numpy as np

from deepsearch.models.embedder import Passage, Vectors, normalize
from deepsearch.models.registry import ModelSpec

_WORD = re.compile(r"\w+")
_TOKEN = re.compile(r"\w+|[^\w\s]")


class FakeEmbedder:
    def __init__(self, dims: int = 64, max_tokens: int = 512) -> None:
        self._spec = ModelSpec(
            name="fake-embedder",
            revision="0" * 40,
            dims=dims,
            max_tokens=max_tokens,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
        )

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    @property
    def dims(self) -> int:
        return self._spec.dims

    def count_tokens(self, text: str) -> int:
        """Words and punctuation marks, a rough stand-in for a real tokenizer."""
        return len(_TOKEN.findall(text))

    def embed_queries(self, queries: Sequence[str]) -> Vectors:
        return self._embed([self._spec.format_query(query) for query in queries])

    def embed_documents(self, passages: Sequence[Passage]) -> Vectors:
        return self._embed([self._spec.format_document(p.text, p.title) for p in passages])

    def _embed(self, texts: list[str]) -> Vectors:
        vectors = np.zeros((len(texts), self.dims), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.casefold()) or [""]:  # empty text: one fixed vector
                position, sign = self._bucket(word)
                vectors[row, position] += sign
        return normalize(vectors)

    def _bucket(self, word: str) -> tuple[int, float]:
        """A stable position and sign for a word; the sign keeps unrelated words from piling up."""
        digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, "little")
        return number % self.dims, 1.0 if (number >> 63) & 1 else -1.0
