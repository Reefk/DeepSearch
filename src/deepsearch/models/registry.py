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
        # --- Phase 2 model comparison candidates (ROADMAP, ADR-005 to come). Prompts, sizes and
        # limits from each model card at the pinned version, checked on 2026-12-09. ---
        # Proven on Hebrew (MAFAT challenge); no Matryoshka, so a Hebrew yardstick only.
        ModelSpec(
            name="intfloat/multilingual-e5-large-instruct",
            revision="274baa43b0e13e37fafa6428dbc7938e62e5c439",
            dims=1024,
            max_tokens=512,
            query_template=(
                "Instruct: Given a web search query, retrieve relevant passages that answer the "
                "query\nQuery: {text}"
            ),
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
        ),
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
        # bge-m3's base (XLM-RoBERTa, 74 languages incl. Hebrew) with Matryoshka trained for 256.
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
        # Instruction on queries only (the library's "query" prompt, written out here).
        ModelSpec(
            name="Qwen/Qwen3-Embedding-0.6B",
            revision="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            dims=1024,
            max_tokens=32768,
            query_template=(
                "Instruct: Given a web search query, retrieve relevant passages that answer the "
                "query\nQuery:{text}"
            ),
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            matryoshka_dims=(768, 512, 256, 128),
        ),
        # Hebrew isn't among the 34 languages it was evaluated on. 2048 dims, sliceable.
        ModelSpec(
            name="nvidia/Nemotron-3-Embed-1B-BF16",
            revision="0cdc5d16d358570653f9cbc2cff1f15cdf47cbdb",
            dims=2048,
            max_tokens=32768,
            query_template="query: {text}",
            document_template="passage: {text}",
            titled_document_template="passage: {title}\n\n{text}",
            license="OpenMDW-1.1",
            commercial_use=True,
            matryoshka_dims=(1024, 512),
        ),
        # The retrieval variant of jina v5 small (the base repository needs a task adapter).
        ModelSpec(
            name="jinaai/jina-embeddings-v5-text-small-retrieval",
            revision="6856e76bb72982e58de0620458a4e8b3614da340",
            dims=1024,
            max_tokens=32768,
            query_template="Query: {text}",
            document_template="Document: {text}",
            titled_document_template="Document: {title}\n\n{text}",
            license="CC-BY-NC-4.0",
            commercial_use=False,
            matryoshka_dims=(768, 512, 256, 128, 64, 32),
        ),
        # Hebrew is one of its 52 languages with retrieval training; no prefixes.
        ModelSpec(
            name="ibm-granite/granite-embedding-311m-multilingual-r2",
            revision="44399559930365213510b1ee2eb15ded83374f0e",
            dims=768,
            max_tokens=32768,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            matryoshka_dims=(512, 384, 256, 128),
        ),
        # Native int8 output (compare by cosine: we normalize). Its card says Matryoshka but lists
        # no sizes, so none are allowed until measured. Needs its own code: modeling.py,
        # configuration.py and st_quantize.py at this revision were read on 2026-12-09: a Qwen3
        # model with bidirectional attention and an int8/binary rounding step; no file, network
        # or system access.
        ModelSpec(
            name="perplexity-ai/pplx-embed-v1-0.6b",
            revision="2c4d510dd4a732063c31a0f70193e35067b51fd8",
            dims=1024,
            max_tokens=32768,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
            trust_remote_code=True,
        ),
    ]
}


def get_model(name: str) -> ModelSpec:
    try:
        return MODELS[name]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ModelError(f"Unknown embedding model {name!r}. Known models: {known}") from None
