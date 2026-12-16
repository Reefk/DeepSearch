"""Load the configured embedding model: shared by the commands and the indexing worker."""

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.models.registry import get_model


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
