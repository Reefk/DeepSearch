"""The embedding models DeepSearch knows, with everything needed to use them correctly.

Each entry pins an exact model version (a Hugging Face commit), so an upgrade upstream can never
change our vectors silently. It also holds the model's prompts: many retrieval models are trained
with one prefix for queries and another for documents (e5: ``query:`` / ``passage:``), and
forgetting them quietly makes search worse. Each entry records its license and whether it allows
commercial use: non-commercial models are allowed in this personal project (ADR-014), and the flag
lists the ones to replace if that ever changes.
"""

from dataclasses import dataclass


class ModelError(Exception):
    """A model is unknown, or used in a way it doesn't support."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    """Hugging Face model id."""
    revision: str
    """Pinned Hugging Face commit (40 hex characters)."""
    dims: int
    """Size of the vectors the model makes."""
    max_tokens: int
    """The longest input the model reads; longer text is cut off by the model."""
    query_template: str
    """How a search query is written for the model; ``{text}`` is the query."""
    document_template: str
    """How a chunk is written for the model; ``{text}`` is the chunk."""
    titled_document_template: str
    """The same for a chunk with a title (a file's first chunk gets its cleaned name and folder)."""
    license: str
    commercial_use: bool
    matryoshka_dims: tuple[int, ...] = ()
    """Shorter sizes the model was trained to support (its vectors can be cut to these sizes)."""

    def __post_init__(self) -> None:
        templates = (self.query_template, self.document_template, self.titled_document_template)
        if not all("{text}" in template for template in templates):
            raise ValueError(f"{self.name}: every template needs a {{text}} placeholder")
        if "{title}" not in self.titled_document_template:
            raise ValueError(f"{self.name}: the titled template needs a {{title}} placeholder")

    def format_query(self, text: str) -> str:
        return self.query_template.format(text=text)

    def format_document(self, text: str, title: str | None = None) -> str:
        if title:
            return self.titled_document_template.format(title=title, text=text)
        return self.document_template.format(text=text)

    def check_dims(self, dims: int) -> None:
        """Refuse a vector size the model wasn't trained for."""
        if dims != self.dims and dims not in self.matryoshka_dims:
            sizes = ", ".join(str(size) for size in (self.dims, *self.matryoshka_dims))
            raise ModelError(f"{self.name} makes vectors of size {sizes}, not {dims}")


MODELS: dict[str, ModelSpec] = {
    spec.name: spec
    for spec in [
        # Phase 1 default (D5). Multilingual (incl. Hebrew), small enough for a CPU. Its model card
        # asks for "query: " and "passage: " prefixes; the library's config doesn't add them, so we
        # do.
        ModelSpec(
            name="intfloat/multilingual-e5-small",
            revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
            dims=384,
            max_tokens=512,
            query_template="query: {text}",
            document_template="passage: {text}",
            titled_document_template="passage: {title}\n\n{text}",
            license="MIT",
            commercial_use=True,
        ),
    ]
}


def get_model(name: str) -> ModelSpec:
    try:
        return MODELS[name]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ModelError(f"Unknown embedding model {name!r}. Known models: {known}") from None
