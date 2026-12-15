"""Load the configured embedding model: shared by the commands and the indexing worker."""

from deepsearch.core.config import Settings
from deepsearch.models.embedder import Embedder
from deepsearch.models.registry import get_model


def load_embedder(settings: Settings) -> Embedder:
    """The configured model, from the local cache (``deepsearch models download`` puts it there).
    Raises :class:`deepsearch.models.registry.ModelError` if it can't be loaded."""
    models = settings.models
    spec = get_model(models.embedder)
    if models.backend == "onnx":
        from deepsearch.models.onnx import OnnxEmbedder  # here: each backend loads its runtime

        return OnnxEmbedder.load(
            spec, onnx_file=models.onnx_path, dims=models.dims, threads=models.threads
        )
    from deepsearch.models.sentence_transformer import SentenceTransformerEmbedder

    return SentenceTransformerEmbedder.load(
        spec, dims=models.dims, device=models.device, threads=models.threads
    )
