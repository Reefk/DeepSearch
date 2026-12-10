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
    trust_remote_code: bool = False
    """The model needs Python code from its own repository. Only for a version whose code was read
    (see the entry's comment): with the revision pinned, that code can't change."""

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
        # Phase 1 default (D5); now the model of the tests and CI, which need a small, fast one
        # (ADR-005). Multilingual (incl. Hebrew), small enough for a CPU. Its model card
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
        # --- Phase 2 model comparison (ROADMAP, ADR-005). Round 1 on the laptop (2026-12-09)
        # dropped six candidates, mostly for CPU speed; round 2 on the private corpus (2026-12-10)
        # chose arctic as the default. bge-m3 stays as the Hebrew yardstick for Phase 5.
        # Prompts, sizes and limits from each model card at the pinned version. ---
        # Proven on Hebrew; no prefixes; no Matryoshka (a Hebrew yardstick only).
        ModelSpec(
            name="BAAI/bge-m3",
            revision="5617a9f61b028005a4858fdac845db406aefb181",
            dims=1024,
            max_tokens=8192,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
        ),
        # The default (ADR-005). bge-m3's base (XLM-RoBERTa, 74 languages incl. Hebrew) with
        # Matryoshka trained for 256.
        # Prefix on queries only.
        ModelSpec(
            name="Snowflake/snowflake-arctic-embed-l-v2.0",
            revision="ac6544c8a46e00af67e330e85a9028c66b8cfd9a",
            dims=1024,
            max_tokens=8192,
            query_template="query: {text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            matryoshka_dims=(256,),
        ),
    ]
}


def get_model(name: str) -> ModelSpec:
    try:
        return MODELS[name]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ModelError(f"Unknown embedding model {name!r}. Known models: {known}") from None
