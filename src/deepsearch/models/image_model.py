"""The image model: photos and search text as vectors in one space (Phase 10, ADR-008).

SigLIP 2 was trained on image-caption pairs, so the vector of a photo of a dog lies close to the
vector of "a dog running in a field". It has two halves, each its own ONNX file:

* the **vision** half turns a photo into a vector. Only indexing needs it;
* the **text** half turns a search into a vector. Only search needs it.

So each half loads the first time it is used, and the indexing worker never loads the text half
(568 MB) nor search the vision half (319 MB).

What the model expects, done here by hand as SigLIP 2's own processor does it: the photo squeezed
to 256 x 256 (bilinear, the shape is not kept), pixel values from 0..255 to -1..1, channels first;
the text in lower case, cut or padded to 64 tokens. The vectors are the models' ``pooler_output``,
normalized to length 1, so the similarity of a photo and a text is the dot product.

The files are downloaded once, at the pinned version, the first time they are needed
(:func:`ensure_downloaded`); indexing and search then load them from the local cache.
"""

import hashlib
import logging
import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
from PIL import Image

from deepsearch.models.embedder import Vectors, normalize
from deepsearch.models.registry import ModelError

log = logging.getLogger(__name__)

Half = Literal["vision", "text"]
BATCH = 1
"""Photos per run of the vision half. One: the int8 file scales its numbers per batch, so in a
batch a photo's vector depends on the other photos (similarity 0.985 with its vector alone).
One at a time, the same photo always gets the same vector; batches of 8 were only 9% faster."""


@dataclass(frozen=True, slots=True)
class ImageModelSpec:
    name: str
    """Hugging Face repository with the ONNX files."""
    revision: str
    """Pinned commit (40 hex characters)."""
    dims: int
    image_size: int
    """Photos are squeezed to this many pixels a side."""
    max_tokens: int
    vision_file: str
    text_file: str
    license: str
    commercial_use: bool
    base_model: str
    """The original model the ONNX files were made from (for credits)."""

    def __post_init__(self) -> None:
        if len(self.revision) != 40:
            raise ValueError(f"{self.name}: pin a full commit, not {self.revision!r}")

    @property
    def files(self) -> list[str]:
        """What is downloaded: both halves and the tokenizer (not the repository's other files,
        such as its uint8 copies)."""
        return [
            self.vision_file,
            self.text_file,
            "config.json",
            "preprocessor_config.json",
            "special_tokens_map.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "tokenizer.model",
        ]

    @property
    def key(self) -> str:
        """What the index records of the model, so that a change of model is noticed."""
        return f"{self.name}@{self.revision}:{self.dims}"


IMAGE_MODELS: dict[str, ImageModelSpec] = {
    spec.name: spec
    for spec in [
        # ADR-008: 100% top-1 on the English fixture questions, 96.6% on the Hebrew ones once they
        # are translated (models/translator.py); 0.2 s a photo on a laptop CPU. The export repo
        # states no license; it is built from Google's model, Apache 2.0.
        ImageModelSpec(
            name="onnx-community/siglip2-large-patch16-256-ONNX",
            revision="c03fb63ddd5fe363212cbd08110f92a35250db6a",
            dims=1024,
            image_size=256,
            max_tokens=64,
            vision_file="onnx/vision_model_int8.onnx",
            text_file="onnx/text_model_int8.onnx",
            license="Apache-2.0",
            commercial_use=True,
            base_model="google/siglip2-large-patch16-256",
        ),
    ]
}
DEFAULT_IMAGE_MODEL = "onnx-community/siglip2-large-patch16-256-ONNX"


def get_image_model(name: str) -> ImageModelSpec:
    try:
        return IMAGE_MODELS[name]
    except KeyError:
        known = ", ".join(sorted(IMAGE_MODELS))
        raise ModelError(f"Unknown image model {name!r}. Known: {known}") from None


class ImageEmbedder(Protocol):
    @property
    def key(self) -> str:
        """The model's name, version and vector size (:attr:`ImageModelSpec.key`)."""
        ...

    @property
    def dims(self) -> int: ...

    def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
        """One vector per photo (RGB, any size)."""
        ...

    def embed_texts(self, texts: Sequence[str]) -> Vectors:
        """One vector per search text, comparable with the photos' vectors."""
        ...

    def release_texts(self) -> None:
        """Free the text half's memory; the next text loads it again."""
        ...


def is_downloaded(spec: ImageModelSpec) -> bool:
    try:
        _folder(spec, local_only=True)
    except ModelError:
        return False
    return True


def ensure_downloaded(spec: ImageModelSpec) -> Path:
    """The model's folder in the local cache, downloaded first if it isn't there (~0.9 GB)."""
    try:
        return _folder(spec, local_only=True)
    except ModelError:
        log.info("Downloading the image model %s (about 0.9 GB)", spec.name)
        return _folder(spec, local_only=False)


def _folder(spec: ImageModelSpec, *, local_only: bool) -> Path:
    from huggingface_hub import snapshot_download

    try:
        folder = Path(
            snapshot_download(
                spec.name,
                revision=spec.revision,
                allow_patterns=spec.files,
                local_files_only=local_only,
            )
        )
    except Exception as exc:  # not in the cache, or no network: the library has many kinds
        what = "is not downloaded" if local_only else "could not be downloaded"
        raise ModelError(f"The image model {spec.name} {what}: {exc}") from exc
    for name in (spec.vision_file, spec.text_file, "tokenizer.json"):
        if not (folder / name).is_file():
            raise ModelError(f"The image model {spec.name} is missing {name}")
    return folder


class OnnxImageEmbedder:
    """SigLIP 2 run by ONNX Runtime from the local cache. Nothing is read when it is made: each
    half loads at its first use, and with ``download`` the files are fetched then if they aren't
    in the cache. So a run with no photos to embed never loads (or downloads) the model."""

    def __init__(
        self,
        spec: ImageModelSpec,
        *,
        threads: int | None = None,
        download: bool = False,
        folder: Path | None = None,
    ) -> None:
        self._spec = spec
        self._threads = threads
        self._download = download
        self._folder = folder
        self._sessions: dict[Half, Any] = {}
        self._tokenizer: Any = None
        self._lock = threading.Lock()

    @classmethod
    def load(
        cls, spec: ImageModelSpec, *, threads: int | None = None, download: bool = False
    ) -> "OnnxImageEmbedder":
        """Checked now: from the local cache (``download``: fetched first if it isn't there)."""
        folder = ensure_downloaded(spec) if download else _folder(spec, local_only=True)
        return cls(spec, threads=threads, folder=folder)

    @property
    def key(self) -> str:
        return self._spec.key

    @property
    def dims(self) -> int:
        return self._spec.dims

    def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
        if not images:
            return np.zeros((0, self.dims), dtype=np.float32)
        session = self._session("vision")
        size = self._spec.image_size
        rows: list[Vectors] = []
        for start in range(0, len(images), BATCH):
            batch = np.stack([pixel_values(image, size) for image in images[start : start + BATCH]])
            rows.append(_pooled(session, {"pixel_values": batch}))
        return normalize(np.concatenate(rows))

    def embed_texts(self, texts: Sequence[str]) -> Vectors:
        if not texts:
            return np.zeros((0, self.dims), dtype=np.float32)
        session = self._session("text")
        tokens = self._tokens()(
            [text.lower() for text in texts],
            padding="max_length",  # how SigLIP was trained: always 64 tokens
            max_length=self._spec.max_tokens,
            truncation=True,
            return_tensors="np",
        )
        return normalize(_pooled(session, {"input_ids": tokens["input_ids"].astype(np.int64)}))

    def release_texts(self) -> None:
        with self._lock:
            self._sessions.pop("text", None)

    def _session(self, half: Half) -> Any:
        from deepsearch.models.onnx import make_session

        with self._lock:
            if half not in self._sessions:
                file = self._spec.vision_file if half == "vision" else self._spec.text_file
                path = self._files() / file
                self._sessions[half] = make_session(self._spec, path, self._threads)
            return self._sessions[half]

    def _tokens(self) -> Callable[..., Any]:
        from deepsearch.models.onnx import load_tokenizer

        with self._lock:
            if self._tokenizer is None:
                self._tokenizer = _quietly(lambda: load_tokenizer(self._spec, self._files()))
            return self._tokenizer

    def _files(self) -> Path:
        """The model's folder (called with the lock held)."""
        if self._folder is None:
            spec = self._spec
            self._folder = (
                ensure_downloaded(spec) if self._download else _folder(spec, local_only=True)
            )
        return self._folder


def pixel_values(image: Image.Image, size: int) -> Vectors:
    """``image`` as SigLIP reads it: ``size`` x ``size`` RGB, values -1..1, channels first."""
    square = image.convert("RGB").resize((size, size), Image.Resampling.BILINEAR)
    values = np.asarray(square, dtype=np.float32) / 255.0
    return ((values - 0.5) / 0.5).transpose(2, 0, 1)


def _pooled(session: Any, inputs: dict[str, Any]) -> Vectors:
    names = [output.name for output in session.get_outputs()]
    if "pooler_output" not in names:
        raise ModelError(f"The image model's ONNX file has no pooler_output ({names})")
    return np.asarray(session.run(["pooler_output"], inputs)[0], dtype=np.float32)


# --- a stand-in for tests ---------------------------------------------------------------------

COLOURS = {
    "red": (1.0, 0.0, 0.0),
    "green": (0.0, 1.0, 0.0),
    "blue": (0.0, 0.0, 1.0),
    "yellow": (1.0, 1.0, 0.0),
    "white": (1.0, 1.0, 1.0),
}
"""The colour words :class:`FakeImageEmbedder` understands."""
_WORD = re.compile(r"\w+")


def _quietly[T](load: Callable[[], T]) -> T:
    """Load without transformers' warnings: SigLIP 2's settings file names CLIP's start and end
    token ids (49406, 49407), outside its 32,000-word vocabulary, and transformers says so on
    every load. The tokenizer doesn't use them (it pads to 64 tokens and adds no start token)."""
    from transformers.utils import logging as hf_logging

    level = hf_logging.get_verbosity()
    hf_logging.set_verbosity_error()
    try:
        return load()
    finally:
        hf_logging.set_verbosity(level)


class FakeImageEmbedder:
    """A stand-in image model for tests: no download, the same vectors every run.

    A photo's vector is its average colour; a text's is the colour it names ("a red car" is
    red), so a search for "red" finds the red photos with similarity close to 1. A text that
    names no colour gets a vector in the other dimensions, unrelated to every photo (similarity
    0). It counts what it embeds, to check what was embedded.
    """

    def __init__(self, dims: int = 8, *, name: str = "fake-image-model") -> None:
        if dims < 4:
            raise ValueError("dims must be at least 4")
        self._dims = dims
        self._name = name
        self.images_embedded = 0
        self.texts_embedded: list[str] = []

    @property
    def key(self) -> str:
        return f"{self._name}:{self._dims}"

    @property
    def dims(self) -> int:
        return self._dims

    def embed_images(self, images: Sequence[Image.Image]) -> Vectors:
        self.images_embedded += len(images)
        vectors = np.zeros((len(images), self._dims), dtype=np.float32)
        for row, image in enumerate(images):
            colour = np.asarray(image.convert("RGB"), dtype=np.float32).mean(axis=(0, 1)) / 255
            vectors[row, :3] = colour
        return normalize(vectors)

    def embed_texts(self, texts: Sequence[str]) -> Vectors:
        self.texts_embedded.extend(texts)
        vectors = np.zeros((len(texts), self._dims), dtype=np.float32)
        for row, text in enumerate(texts):
            words = _WORD.findall(text.casefold())
            named = [COLOURS[word] for word in words if word in COLOURS]
            if named:
                vectors[row, :3] = np.mean(named, axis=0)
            else:
                digest = hashlib.blake2b(text.encode("utf-8"), digest_size=2).digest()
                vectors[row, 3 + digest[0] % (self._dims - 3)] = 1.0
        return normalize(vectors)

    def release_texts(self) -> None:
        pass
