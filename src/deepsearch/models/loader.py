"""Load the configured models: shared by the commands, the indexing worker and the service."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.models.registry import get_model

if TYPE_CHECKING:
    from deepsearch.models.image_model import ImageEmbedder
    from deepsearch.models.page_reader import PageReader


def load_embedder(settings: Settings, *, lazy: bool = False) -> Embedder:
    """The configured model, from the local cache (``deepsearch models download`` puts it there).
    Raises :class:`deepsearch.models.registry.ModelError` if it can't be loaded.

    ``lazy``: with ONNX Runtime, load only the tokenizer now and the network at the first vector
    (:class:`deepsearch.models.lazy.LazyEmbedder`, the indexing worker). PyTorch's model comes
    with its tokenizer, so there it changes nothing."""
    models = settings.models
    spec = get_model(models.embedder)
    if models.backend == "onnx":
        from deepsearch.models.onnx import OnnxEmbedder  # here: each backend loads its runtime

        def load() -> Embedder:
            return OnnxEmbedder.load(
                spec, onnx_file=models.onnx_path, dims=models.dims, threads=models.cpu_threads
            )

        if not lazy:
            return load()
        from deepsearch.models.lazy import LazyEmbedder
        from deepsearch.models.onnx import load_token_counter

        dims = spec.index_dims if models.dims is None else models.dims
        return LazyEmbedder(spec, dims, load_token_counter(spec, models.onnx_path), load)
    from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

    return SentenceTransformerEmbedder.load(
        spec, dims=models.dims, device=models.device, threads=models.cpu_threads
    )


def load_image_model(settings: Settings, *, download: bool = True) -> "ImageEmbedder | None":
    """The configured image model (Phase 10, ADR-008), or None when photo search is off
    (``images.search``). Nothing loads now: each half loads at its first use, and with
    ``download`` it is fetched then if it isn't in the local cache (~0.9 GB, once)."""
    if not settings.images.search:
        return None
    from deepsearch.models.image_model import OnnxImageEmbedder, get_image_model

    spec = get_image_model(settings.images.model)
    return OnnxImageEmbedder(spec, threads=settings.models.cpu_threads, download=download)


def load_translator(
    settings: Settings, *, background: bool
) -> "Callable[[str], str | None] | None":
    """Hebrew to English for photo search, or None when it is off (``images.search`` or
    ``images.translate_hebrew``). It loads at its first use, downloading once (~365 MB) if
    needed; ``background``: that first use doesn't wait, the query is searched untranslated
    until it is ready (the app). Without it, the first use waits (a command, the evaluation)."""
    if not (settings.images.search and settings.images.translate_hebrew):
        return None
    from deepsearch.models.translator import LazyTranslator, OnnxTranslator

    threads = settings.models.cpu_threads
    lazy = LazyTranslator(
        lambda: OnnxTranslator.load(threads=threads, download=True), background=background
    )
    return lazy.translate


def load_page_reader(settings: Settings) -> "PageReader | None":
    """The reader of scanned pages (Phase 12, ADR-012), or None when it is off (``ocr.enabled``).
    It loads, and downloads the first time (~80 MB), only when there is a page to read."""
    if not settings.ocr.enabled:
        return None
    from deepsearch.models.page_reader import OnnxPageReader, get_page_reader

    spec = get_page_reader(settings.ocr.model)
    return OnnxPageReader(spec, threads=settings.models.cpu_threads, download=True)
