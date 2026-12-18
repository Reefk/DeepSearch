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


TORCH_LIBRARIES = frozenset({"torch", "sentence_transformers"})
"""The optional ``torch`` extra (ADR-025): not in a default or portable install."""


def torch_is_missing(exc: ImportError) -> bool:
    """True when ``exc`` means the optional PyTorch libraries aren't installed, and not that an
    installed one is blocked or broken (that has its own message)."""
    name = exc.name or ""
    return isinstance(exc, ModuleNotFoundError) and name.split(".")[0] in TORCH_LIBRARIES


def torch_missing_message(what: str) -> str:
    """What to tell the user when ``what`` needs PyTorch and it isn't installed."""
    return (
        f"{what} needs PyTorch, which is optional and not installed. Install it from the "
        "source folder with `uv sync --extra torch`; the portable app doesn't include it."
    )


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
    """Shorter sizes its vectors can be cut to without losing quality: sizes the model was trained
    for, or sizes measured on our evaluation set (see the entry's comment)."""
    default_dims: int | None = None
    """The size DeepSearch stores when ``models.dims`` isn't set; None: the full size."""
    trust_remote_code: bool = False
    """The model needs Python code from its own repository. Only for a version whose code was read
    (see the entry's comment): with the revision pinned, that code can't change."""
    onnx_file: str | None = None
    """The ready-made ONNX file in the repository that the default engine runs (``models.backend:
    onnx``): its int8 version where the repository has one that runs on any CPU, else the 32-bit
    one. None: the model has none and needs ``models.backend: torch``."""
    onnx_only: bool = False
    """Only its ready-made ONNX files are used (``models.backend: onnx``): its PyTorch version
    needs code from its repository that hasn't been reviewed, while an ONNX file is data only."""
    onnx_pooled: bool = False
    """Its ONNX file gives the finished vector (a ``sentence_embedding`` output: pooled, and any
    layer after pooling already applied), not one vector per token."""

    def __post_init__(self) -> None:
        templates = (self.query_template, self.document_template, self.titled_document_template)
        if not all("{text}" in template for template in templates):
            raise ValueError(f"{self.name}: every template needs a {{text}} placeholder")
        if "{title}" not in self.titled_document_template:
            raise ValueError(f"{self.name}: the titled template needs a {{title}} placeholder")
        if self.onnx_only and self.onnx_file is None:
            raise ValueError(f"{self.name}: a model used through ONNX only needs an onnx_file")
        if self.default_dims is not None:
            self.check_dims(self.default_dims)

    @property
    def index_dims(self) -> int:
        """The size of the vectors DeepSearch stores by default."""
        return self.dims if self.default_dims is None else self.default_dims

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
            # Its only int8 file is made for AVX-512 VNNI CPUs, so the 32-bit one.
            onnx_file="onnx/model.onnx",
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
            onnx_file="onnx/model.onnx",  # its only ONNX file (32-bit)
        ),
        # The default (ADR-005). bge-m3's base (XLM-RoBERTa, 74 languages incl. Hebrew) with
        # Matryoshka trained for 256. 512 is not on the model card but lost nothing on our
        # evaluation set (nDCG@10 0.891 private, 0.981 test corpus, against 0.891 and 0.974 at
        # 1024), so it is stored by default: half the size (ADR-011 amendment, 2026-12-10).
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
            matryoshka_dims=(512, 256),
            default_dims=512,
            # int8: same quality on the private corpus (nDCG@10 0.888 vs 0.891 with PyTorch),
            # indexing 1.8-3.7x faster (ADR-005 amendment, 2026-12-11).
            onnx_file="onnx/model_int8.onnx",
        ),
        # Task 14 candidate (2026-12-10): arctic-l's smaller sibling, for speed on ordinary PCs
        # (about a third of its core math). Multilingual, Matryoshka trained for 256, 8k-token input
        # (its tokenizer allows 32k; the model card says 8k), prefix on queries only. Its PyTorch
        # version runs Alibaba's "gte" model code from the repository, so it is used through its
        # ONNX files only.
        ModelSpec(
            name="Snowflake/snowflake-arctic-embed-m-v2.0",
            revision="95c2741480856aa9666782eb4afe11959938017f",
            dims=768,
            max_tokens=8192,
            query_template="query: {text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            matryoshka_dims=(256,),
            onnx_file="onnx/model_int8.onnx",
            onnx_only=True,
        ),
        # --- Phase 9 fast-indexing candidates (ROADMAP, owner 2026-12-14 and 2026-12-18). Round 0
        # (2026-12-18): file lists, licenses and tokenizers checked; all four read Hebrew with no
        # unknown pieces. No prefixes for any of them (their model cards). ---
        # IBM, 97M, ModernBERT pruned to 12 layers; Hebrew among its 52 "enhanced" languages.
        # Its int8 file (AVX2) was only 6% faster in round 1 and its vectors drifted (cosine
        # 0.95-0.97 to the 32-bit ones), so the 32-bit file.
        ModelSpec(
            name="ibm-granite/granite-embedding-97m-multilingual-r2",
            revision="d0638e6c9b1f30388df3fd3187951b547c422883",
            dims=384,
            max_tokens=32768,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model.onnx",
        ),
        # Pruned mmBERT-small, 13 / 4 layers (25M / 8M parameters at work per token); Matryoshka
        # 384 -> 256 / 128. "100+ languages", Hebrew not claimed. Its default ONNX file keeps the
        # math 32-bit and stores only the word table as int8; the model card calls its fully int8
        # files experimental.
        ModelSpec(
            name="hotchpotch/bekko-embedding-v1-a25m",
            revision="44f0b8af0f487acd0ccf1a7cb7ae7a29a6dfc09c",
            dims=384,
            max_tokens=8192,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
            matryoshka_dims=(256, 128),
            onnx_file="onnx/model.onnx",
        ),
        ModelSpec(
            name="hotchpotch/bekko-embedding-v1-a8m",
            revision="c721113d59a1d91b447450324f51c4b3332c924a",
            dims=384,
            max_tokens=8192,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="MIT",
            commercial_use=True,
            matryoshka_dims=(256, 128),
            onnx_file="onnx/model.onnx",
        ),
        # mmBERT-small (22 layers) taught to copy bge-m3's vectors: 1024 numbers, no Matryoshka,
        # so twice arctic's stored size. Hebrew listed. 512-token input. Its ONNX file applies the
        # layer after pooling itself and gives the finished vector.
        ModelSpec(
            name="Horizon-Labs/multilingual-embedding-small",
            revision="4537dda17aa65ff07d6af46f83ceb327ff329dd4",
            dims=1024,
            max_tokens=512,
            query_template="{text}",
            document_template="{text}",
            titled_document_template="{title}\n\n{text}",
            license="Apache-2.0",
            commercial_use=True,
            onnx_file="onnx/model_quantized.onnx",
            onnx_pooled=True,
        ),
    ]
}


def get_model(name: str) -> ModelSpec:
    try:
        return MODELS[name]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ModelError(f"Unknown embedding model {name!r}. Known models: {known}") from None
