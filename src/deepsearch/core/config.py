"""Application settings.

Precedence, lowest to highest:

1. Defaults defined on the models below.
2. A YAML file: the ``path`` argument, else ``$DEEPSEARCH_CONFIG``, else ``./config.yaml``
   if present, else ``config.yaml`` in the per-user folder if present (``core/paths.py``,
   ADR-020). A relative ``storage:`` path in a file counts from that file's folder, so the
   index is found wherever a command, the service or the window starts.
3. Environment variables named ``DEEPSEARCH_<SECTION>__<KEY>``, for example
   ``DEEPSEARCH_MODELS__DEVICE=cpu``. Values are parsed as YAML, so ``[a, b]`` becomes a list
   and ``true`` becomes a boolean.

Unknown keys are errors, so a typo never silently falls back to a default.
"""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from deepsearch.core import paths
from deepsearch.models.registry import ModelError, get_model
from deepsearch.text.hebrew import DEFAULT_PREFIX_MODE, PrefixMode

ENV_PREFIX = "DEEPSEARCH_"
ENV_CONFIG_FILE = "DEEPSEARCH_CONFIG"
DEFAULT_CONFIG_FILE = Path("config.yaml")
_NOT_OVERRIDES = {ENV_CONFIG_FILE, paths.ENV_HOME}
"""``DEEPSEARCH_`` variables that name a place, not a setting."""


class ConfigError(Exception):
    """The configuration file or an environment override is invalid."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IndexSettings(_Section):
    roots: list[Path] = Field(default_factory=list[Path])
    """Folders to index."""
    exclude: list[str] = Field(
        default_factory=lambda: [
            ".git",
            "node_modules",
            "__pycache__",
            ".venv",
            "venv",  # Python environments: thousands of library files (licenses, READMEs)
            "site-packages",
            "~$*",  # Office lock files
            "$Recycle.Bin",
            "System Volume Information",
            "AppData",
        ]
    )
    """File or folder names skipped anywhere while scanning (case-insensitive, ``*`` wildcards)."""
    exclude_folders: list[Path] = Field(default_factory=list[Path])
    """Folders never indexed, by full path, with everything inside them: a private folder inside
    an indexed one. Set from the app's settings, or by hand. Files already indexed from such a
    folder leave the index at the next run."""
    sensitive: list[str] = Field(
        default_factory=lambda: [
            "*.pem",  # private keys and certificates
            "*.key",  # (Apple Keynote files end in .key too)
            "*.pfx",
            "*.p12",
            "*.ppk",  # PuTTY keys
            "id_rsa*",  # SSH keys
            "id_dsa*",
            "id_ecdsa*",
            "id_ed25519*",
            "*.kdbx",  # KeePass password databases
            ".env*",  # environment files, which often hold API keys
            "*.env",
            "credentials",
            "credentials.json",
            "client_secret*.json",  # Google OAuth client secrets
            ".netrc",  # saved logins of command-line tools
            "_netrc",
            ".pgpass",
            ".git-credentials",
        ]
    )
    """Names never indexed, because such files usually hold keys, passwords or tokens. Matched like
    ``exclude``, but a list of its own, so a custom ``exclude`` list doesn't drop them. ``[]``
    indexes them anyway."""
    system_folders: list[str] = Field(
        default_factory=lambda: ["Windows", "Program Files", "Program Files (x86)", "ProgramData"]
    )
    """Folder names skipped only directly under a drive root (``C:\\Windows``), so a user's own
    folder that happens to be called "Windows" is still indexed."""
    build_folders: list[str] = Field(
        default_factory=lambda: ["build", "dist", "out", "target", "bin", "obj"]
    )
    """Folder names skipped only inside a code project: next to one of ``project_files``. They
    hold what a build tool made (compiled files, logs, compressed data named ``.txt``), not
    documents, while a user's own "build" or "out" folder elsewhere is still indexed. ``[]``
    indexes them anyway."""
    project_files: list[str] = Field(
        default_factory=lambda: [
            "package.json",  # JavaScript
            "build.gradle",  # Java, Kotlin, Android
            "build.gradle.kts",
            "settings.gradle",
            "settings.gradle.kts",
            "gradlew",
            "pom.xml",  # Maven
            "Cargo.toml",  # Rust
            "go.mod",
            "pyproject.toml",  # Python
            "setup.py",
            "CMakeLists.txt",  # C, C++
            "Makefile",
            "*.sln",  # .NET
            "*.csproj",
            "*.fsproj",
            "*.vbproj",
            "*.vcxproj",
        ]
    )
    """File names that mark a code project's folder (case-insensitive, ``*`` wildcards)."""
    extensions: list[str] = Field(
        default_factory=lambda: [
            *("txt", "md", "docx", "pdf"),
            *("xlsx", "xlsm", "csv", "pptx"),
            *("jpg", "jpeg", "png", "webp", "heic", "heif"),
        ]
    )
    """File types to index (lower case, without the dot). Photos since Phase 10, HEIC since
    v0.11.1, tables and presentations since v0.14.0."""
    table_rows: int = Field(default=200, ge=1)
    """Rows read from each sheet of an Excel file and from a CSV file (ADR-029): enough to find the
    table, without filling the index with numbers. A change applies to files read from then on."""
    max_file_size_mb: float = Field(default=50, gt=0)
    """Larger files are skipped."""
    check_on_start: bool = True
    """The app checks the folders for changes shortly after it starts: files added, changed or
    deleted while it was closed (ADR-023). Cheap when little changed: the model loads only if
    there is something to embed."""
    check_every_hours: float = Field(default=24, ge=0)
    """And again every this many hours while it runs; 0: only at the start."""
    watch: bool = True
    """The app watches the folders: a file saved, added, renamed or deleted is searchable again
    within seconds (ADR-023 step 5)."""
    settle_seconds: float = Field(default=3, ge=0)
    """A changed file is indexed once it has been quiet this long: a program saving a file often
    writes it several times in a row."""
    worker_idle_minutes: float = Field(default=2, ge=0)
    """After a run, the indexing worker waits this long for the next one with its model loaded
    (a file saved again soon after needs no new model load); 0: it ends at once."""
    pause_on_battery: bool = True
    """The app's background indexing pauses while the computer runs on battery (embedding keeps
    the processor busy and drains a laptop) and goes on when it is plugged in. Indexing started
    by hand (``deepsearch index``) never pauses."""


class ChunkingSettings(_Section):
    max_tokens: int = Field(default=400, ge=32, le=8192)
    """Largest chunk, in the embedding model's tokens (ADR-004; Phase 2 measures 256/400/512)."""
    overlap_tokens: int = Field(default=50, ge=0)
    """How much of the end of a chunk is repeated at the start of the next one."""
    max_chunks_per_file: int | None = Field(default=200, ge=1)
    """Only a file's first chunks get a vector (are searched by meaning): about 100-150 pages. The
    rest of a longer file is kept for keyword search (Phase 3). One huge file, such as a data dump
    or a log, would otherwise take hours to embed (ADR-004 amendment). ``null``: no cap. Changing
    it embeds again only the files it affects."""
    max_text_mb_per_file: float | None = Field(default=4, gt=0)
    """How much of a file's text is stored for keyword search, in MB (owner, 2026-12-12): the
    chunks that start before this mark are kept, the rest of the file is not stored and can't be
    found. One data dump held 80% of all stored text; 4 MB is about 1,000 pages. ``null``: no
    cap. Changing it reads again only the files it affects."""

    @model_validator(mode="after")
    def _overlap_smaller_than_chunk(self) -> Self:
        if self.overlap_tokens * 2 > self.max_tokens:
            raise ValueError("overlap_tokens must be at most half of max_tokens")
        return self


def half_the_cores(cores: int | None = None) -> int:
    """Half of ``cores`` (by default the computer's logical cores), at least 1."""
    return max(1, (cores or os.cpu_count() or 2) // 2)


class ModelSettings(_Section):
    embedder: str = "Snowflake/snowflake-arctic-embed-l-v2.0"
    """Embedding model name (Hugging Face id). Chosen by the Phase 2 comparison (ADR-005); tests and
    CI use the small multilingual-e5-small instead, for speed."""
    dims: int | None = Field(default=None, ge=1)
    """Size of the stored vectors: the model's full size or one of its Matryoshka sizes. Unset: the
    model's default (arctic: 512, ADR-011 amendment). Changing it embeds every file again."""
    device: Literal["auto", "cpu", "cuda"] = "auto"
    """PyTorch only (``backend: torch``); ONNX Runtime runs on the CPU."""
    backend: Literal["torch", "onnx"] = "onnx"
    """What runs the model: ONNX Runtime (default, ADR-005 amendment), with a ready-made ``.onnx``
    file from the model's repository, or PyTorch (through sentence-transformers). Both give the
    same kind of vectors, but not the exact same numbers, so changing it means indexing everything
    again."""
    onnx_file: str | None = None
    """For ``backend: onnx``: the file in the model's repository, e.g. ``onnx/model.onnx`` (32-bit
    numbers) or ``onnx/model_int8.onnx`` (1-byte numbers: about 4x smaller, faster on most CPUs).
    Unset: the model's own choice in the registry (arctic: int8)."""
    threads: int | None = Field(default=None, ge=1)
    """CPU threads for the model, in every process (search, the indexing worker, the commands).
    Unset: half the computer's logical cores (:attr:`cpu_threads`). The app runs two models at
    once while it indexes, search's and the worker's; together they then fit the cores. Measured
    on 16 logical cores (2026-12-16, ADR-023): search p95 while indexing 251 -> 215 ms, with the
    same indexing speed and the same idle search; the library's own choice (about one per
    physical core, 10 there) in both was slower, and so was half in the worker only (320 ms)."""

    @property
    def cpu_threads(self) -> int:
        """``threads``, or half the computer's logical cores when it is unset."""
        if self.threads is not None:
            return self.threads
        return half_the_cores()

    @property
    def onnx_path(self) -> str:
        """The ONNX file to run: ``onnx_file``, else the registry's choice for the model. Raises
        ``ModelError`` for an unknown model or one without an ONNX file."""
        if self.onnx_file is not None:
            return self.onnx_file
        spec = get_model(self.embedder)
        if spec.onnx_file is None:
            raise ModelError(
                f"{spec.name} has no ONNX file: set models.backend to torch, or models.onnx_file"
            )
        return spec.onnx_file

    @property
    def engine(self) -> str:
        """What runs the model, as recorded with the index: ``torch``, or ``onnx`` and the file."""
        return "torch" if self.backend == "torch" else f"onnx {self.onnx_path}"

    @model_validator(mode="after")
    def _check_onnx_file(self) -> Self:
        path = self.onnx_file
        if path is None:
            return self
        if not path.endswith(".onnx") or path.startswith(("/", "\\")) or ".." in path.split("/"):
            raise ValueError("onnx_file must be a .onnx file inside the model's repository")
        return self


class StorageSettings(_Section):
    """By default the index lives in the per-user folder (``core/paths.py``, ADR-020)."""

    db_path: Path = Field(default_factory=lambda: paths.app_dir() / paths.DB_NAME)
    vectors_path: Path = Field(default_factory=lambda: paths.app_dir() / paths.VECTORS_NAME)
    """The vector index (HNSW graph + the only copy of the vectors, ADR-003)."""
    chunk_text: Literal["plain", "zlib"] = "zlib"
    """How chunk text (for snippets) is stored: ``zlib`` (default) about halves it; ``plain``
    stores it as is. A change takes effect at the next ``deepsearch index`` (ADR-018)."""


class VectorIndexSettings(_Section):
    """The vector index (ADR-003). The HNSW defaults pass the >= 0.99 recall test (2026-12-06)."""

    kind: Literal["exact", "hnsw"] = "exact"
    """The kind of a new index. ``exact`` (default): compares the query with every vector (numpy
    only); faster than HNSW on Windows below ~250k chunks and never misses. ``hnsw``: an
    approximate graph (usearch), for very large indexes. A saved index keeps the kind it was made
    with. Chosen by the Phase 2 benchmark (ADR-003 amendment, 2026-12-09)."""
    connectivity: int = Field(default=16, ge=4, le=64)
    """Links per vector. More links: a little more accurate, a bigger file (at 384 dims: 16 -> 916
    bytes per chunk, 32 -> 1,044). Fixed when the index is built."""
    expansion_add: int = Field(default=128, ge=16)
    """How many candidates are looked at when a vector is added (the graph's quality)."""
    expansion_search: int = Field(default=512, ge=16)
    """How many candidates a search looks at. 64 (the library's default) found only 84% of the true
    top 10 on 150,000 text-like vectors; 512 found 100%, in under 2 ms."""
    precision: Literal["float16", "int8"] = "int8"
    """How each number of a new exact index's vectors is stored. ``int8`` (default): 1 byte, with
    one 4-byte scale per vector; it lost nothing on the evaluation set and halves the file (ADR-011
    amendment, 2026-12-10). ``float16``: 2 bytes. A saved index keeps the precision it was made
    with. HNSW always uses float16: its int8 fails the >= 0.99 recall rule (``store/hnsw.py``)."""
    save_every_minutes: float = Field(default=10, gt=0)
    """During a long indexing run, save the vectors this often (and always at the end), but only
    if some were added or removed since the last save. A crash loses at most this much work,
    which is redone (ADR-003 amendment). A save appends the changes to a small file
    (``store/delta.py``); the whole index is rewritten only when a merge is due (below)."""
    delta_merge_percent: float = Field(default=5, gt=0)
    """Rewrite the whole index with its changes in it (a merge) once the changes file passes this
    share of the index file's size (owner's choice, 2026-12-15). Keeps the changes file small, so
    loading stays fast, while the writes stay in step with what changed."""
    delta_merge_hours: float = Field(default=24, gt=0)
    """... or once the changes file is this many hours old, whichever comes first."""


class ServiceSettings(_Section):
    """The local service (``deepsearch serve``, Phase 4). It always listens on 127.0.0.1 only."""

    port: int = Field(default=47625, ge=1024, le=65535)


class DesktopSettings(_Section):
    """The desktop app (``deepsearch app``, Phase 4): a search window that a global shortcut opens,
    with a tray icon. Windows only for now (ADR-015)."""

    hotkey: str = "ctrl+shift+space"
    """The global shortcut that shows and hides the window: modifiers (ctrl, shift, alt, win) and
    a key, joined by ``+``. Checked when the app starts."""
    width: int = Field(default=1100, ge=480)
    height: int = Field(default=700, ge=320)
    """The window's size in screen points (it scales with the display). Smaller on a
    small screen."""
    hide_on_blur: bool = True
    """Hide the window when another window is clicked, like other quick-search boxes. Not while a
    search is running."""
    start_banner: bool = True
    """When the app starts, show a Windows notification that it runs and how to open it."""
    taskbar: bool = True
    """Keep a Unbury button on the taskbar while the app runs, like other apps (owner,
    2026-12-13): a click elsewhere then minimizes the window instead of hiding it. Off: the
    app lives in the tray only. The app's Settings panel switches it."""


class AppearanceSettings(_Section):
    """How the window looks. Settings, General changes it."""

    theme: Literal["system", "light", "dark"] = "system"
    """system: light or dark, as Windows is set."""
    text_size: Literal["small", "normal", "large", "larger"] = "normal"
    accent: Literal["blue", "green", "purple", "orange"] = "blue"
    """The color of buttons, switches and the selected result."""


class AssistantSettings(_Section):
    """Search from AI assistants such as Claude, through ``deepsearch mcp`` (ADR-031). What an
    assistant finds usually goes to its maker's servers, so it is off until the user turns it on."""

    enabled: bool = False
    folders: list[Path] = Field(default_factory=list[Path])
    """The only folders an assistant may see, each a searched folder or inside one. Empty: none."""


class SearchSettings(_Section):
    mode: Literal["semantic", "lexical", "hybrid"] = "hybrid"
    """semantic: by meaning (the model); lexical: by words (BM25, no model needed); hybrid: both,
    plus file names, combined by ``fusion``. Hybrid is the default (ADR-006): best overall on the
    private test set, with no question type where it collapses."""
    fusion: Literal["rrf", "zscore", "linear"] = "linear"
    """How hybrid search combines the lists: reciprocal rank fusion (ranks only), z-scores or
    min-max scaled scores (weighted by ``lexical_weight`` and ``name_weight``). Min-max is the
    default (ADR-006); RRF did badly on cross-lingual questions, z-score on file names."""
    lexical_weight: float = Field(default=0.3, ge=0, le=1)
    """For z-score and linear fusion: the keyword list's weight; meaning gets 1 minus it. 0.3 was
    best in the Phase 3 ablation (0.15 lost codes such as ``W-33901``); RRF weighs lists equally."""
    depth: int = Field(default=50, ge=1)
    """Hybrid search: files taken from each list before fusion."""
    names: bool = True
    """Lexical and hybrid search also search file names (typos included), and find files whose
    text isn't read. Off: words (and meaning) only, for the ablation."""
    name_weight: float = Field(default=0.3, ge=0, le=1)
    """For z-score and linear fusion: the name list's weight (0.3, from the Phase 3 ablation)."""
    routing: bool = True
    """For z-score and linear fusion: a query that holds a code (``INV-2024-11``, ``E35``,
    ``--dry-run``) weighs keywords ``code_lexical_weight`` instead of ``lexical_weight``
    (``search/routing.py``, Phase 7), and a cross-language one ``cross_lexical_weight``
    (Phase 8). Off: every query is weighed alike."""
    code_lexical_weight: float = Field(default=0.7, ge=0, le=1)
    """The keyword list's weight for a query with a code. 0.7 was best on the four test sets in
    Phase 7 (identifier queries 0.81 -> 0.93 nDCG@10)."""
    cross_lexical_weight: float = Field(default=0.15, ge=0, le=1)
    """The keyword list's weight for a cross-language query: Hebrew words, English best match by
    meaning, or the other way round (Phase 8, ADR-009: cross-language 0.692 -> 0.757 nDCG@10 on
    the four test sets; 0.1 scored the same)."""
    understand: bool = True
    """Read file types and dates in a query as filters ("PDFs from last week", Phase 11,
    ``search/query_parser.py``). Off: every word is searched for."""
    no_answer: bool = True
    """Say "No results found" when nothing in the files answers the query: a word of it is in
    none of them and the best meaning match is weak (ADR-024). Works only for a model whose
    cut-off was measured (``search/trust.py``); the closest matches stay one click away."""
    hebrew_prefixes: PrefixMode = DEFAULT_PREFIX_MODE
    """Keyword search, Hebrew words: ``rules`` also indexes each word without its prefixes
    (ו ה ב כ ל מ ש, so "בית" finds "ובבית"); ``none`` keeps words whole; ``model`` adds each
    word's base form from the DictaBERT-lex model (about 740 MB, downloaded on first use; Phase 5
    ablation). Changing it rebuilds the keyword index from the stored text (seconds with rules or
    none, no embedding model)."""


class RerankSettings(_Section):
    """A reranker re-orders the best results of hybrid search (Phase 8, ``search/rerank.py``)."""

    enabled: bool = False
    """Off until the Phase 8 measurement shows it worth its time (ADR-009)."""
    model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    """The reranker (Hugging Face id, from ``models/reranker.py``'s registry)."""
    backend: Literal["torch", "onnx"] = "onnx"
    """What runs it; a model without an ONNX file runs with PyTorch either way."""
    onnx_file: str | None = None
    """Another ONNX file of the model's repository; unset: the registry's choice."""
    candidates: int = Field(default=20, ge=1, le=100)
    """How many of the best files it re-reads: more can find more, and each one costs time."""
    per_file: int = Field(default=2, ge=1, le=5)
    """Passages read per file: the fused one, then meaning's and keywords' best."""
    max_tokens: int | None = Field(default=None, ge=16)
    """Cut query + passage at this many of the model's tokens (faster: time grows with it);
    unset: the model's own limit (512 for most)."""
    weight: float = Field(default=1.0, ge=0, le=1)
    """The reranker's share of the final order of the candidates; the rest is the fast search's
    score (both scaled to 0..1). 1: the reranker alone; 0: the fast order."""
    passage_chars: int | None = Field(default=None, ge=50)
    """Cut each passage to this many characters around the query's words (faster); unset: the
    whole chunk, which the model cuts at its own limit."""


class ImageSettings(_Section):
    """Photos (Phase 10, ``ingest/extract/image.py``, ``ingest/photos.py``, ADR-008)."""

    search: bool = True
    """Find photos by what they show: indexing gives each photo a vector from the image model
    (downloaded the first time photos are found, ~0.9 GB), and search compares the query with
    them. Off: photos are found by their name and folder only."""
    model: str = "onnx-community/siglip2-large-patch16-256-ONNX"
    """The image model (from ``models/image_model.py``'s registry)."""
    translate_hebrew: bool = True
    """A Hebrew search is translated to English for the photo part (the image model reads
    English far better); the translator downloads at the first Hebrew photo search (~365 MB)."""
    min_similarity: float = Field(default=0.08, ge=-1, le=1)
    """A photo counts as found only from this similarity to the query up: below it, the image
    model is only guessing. The Images filter shows every photo from here up. Measured per model
    (ADR-008)."""
    list_min_similarity: float = Field(default=0.11, ge=-1, le=1)
    """In the results of all types, a photo joins only from this similarity up. Higher than
    ``min_similarity``, because the best photo for a question about documents scores higher the
    more photos there are (ADR-008 amendment of 2026-12-21)."""
    unload_minutes: float = Field(default=10, ge=0)
    """The app frees the image model's memory (~0.56 GB) after this many minutes without a search;
    the next search loads it again, about a second. 0: never."""
    keep_documents: int = Field(default=3, ge=0)
    """When the documents clearly match the search, its first this many results stay documents,
    before any photo. 0: photos and documents are merged by rank alone."""
    thumbnails_mb: float = Field(default=500, ge=0)
    """The most disk all photo thumbnails may take together, in the index database (256 px WebP,
    ~6 KB each, so 500 MB holds about 85,000 photos). Past it, the oldest photos' thumbnails
    are dropped and show a file badge instead. 0: no thumbnails."""
    decode_budget_mb: float = Field(default=400, gt=0)
    """The most memory one photo may take to decode. A JPEG is decoded at a reduced size, so
    almost any photo fits; a larger image (such as a huge scanned PNG) is skipped with an error
    instead of using up the computer's memory."""


class OcrSettings(_Section):
    """Text in scanned PDFs and in photos (Phase 12, ``ingest/scans.py``, ``ingest/photo_text.py``,
    ``models/page_reader.py``, ADR-012)."""

    enabled: bool = True
    """Read the pages of PDFs that hold only a picture, after everything else is indexed. The
    model is downloaded when the first such page or photo is found (~80 MB)."""
    model: str = "Rivok/paddleocr-hebrew"
    """The page reader (from ``models/page_reader.py``'s registry)."""
    photos: bool = True
    """Read the text inside photos and screenshots too, after the scanned PDFs: about half a second
    a photo, a few seconds for one with text. Needs ``enabled``."""
    min_photo_words: int = Field(default=5, ge=1)
    """A photo with fewer words than this isn't read: a few letters on a shirt or in a pattern
    would only add wrong results."""
    max_pages_per_file: int = Field(default=200, ge=1)
    """Only the first this many scanned pages of a PDF are read (a few seconds each)."""
    min_confidence: float = Field(default=0.7, ge=0, le=1)
    """Text the model was less sure of than this (the mean over the page) isn't used: it is mostly
    nonsense and would only add wrong results."""


class Settings(_Section):
    index: IndexSettings = Field(default_factory=IndexSettings)
    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    vector_index: VectorIndexSettings = Field(default_factory=VectorIndexSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    rerank: RerankSettings = Field(default_factory=RerankSettings)
    images: ImageSettings = Field(default_factory=ImageSettings)
    ocr: OcrSettings = Field(default_factory=OcrSettings)
    service: ServiceSettings = Field(default_factory=ServiceSettings)
    desktop: DesktopSettings = Field(default_factory=DesktopSettings)
    appearance: AppearanceSettings = Field(default_factory=AppearanceSettings)
    assistants: AssistantSettings = Field(default_factory=AssistantSettings)


def load_settings(path: Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from defaults, an optional YAML file and environment overrides.

    ``environ`` defaults to ``os.environ``; tests pass their own mapping.
    """
    env = os.environ if environ is None else environ
    config_file = _find_config_file(path, env)
    data = _read_yaml(config_file)
    if config_file is not None:
        _anchor_storage_paths(data, config_file.parent)
    _apply_env_overrides(data, env)
    try:
        return Settings.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid configuration:\n{exc}") from exc


def config_file_for_writing(
    path: Path | None = None, environ: Mapping[str, str] | None = None
) -> Path:
    """The config file the app's settings are saved to: the one the settings were read from
    (same order as :func:`load_settings`), else ``config.yaml`` in the per-user folder."""
    env = os.environ if environ is None else environ
    found = _find_config_file(path, env)
    return found if found is not None else paths.app_dir(env) / paths.CONFIG_NAME


def find_config_file(
    path: Path | None = None, environ: Mapping[str, str] | None = None
) -> Path | None:
    """The config file :func:`load_settings` reads, or ``None`` if it uses the defaults."""
    return _find_config_file(path, os.environ if environ is None else environ)


def _find_config_file(path: Path | None, env: Mapping[str, str]) -> Path | None:
    if path is not None:
        return path
    if ENV_CONFIG_FILE in env:
        return Path(env[ENV_CONFIG_FILE])
    for candidate in (DEFAULT_CONFIG_FILE, paths.app_dir() / paths.CONFIG_NAME):
        if candidate.is_file():
            return candidate
    return None


def _anchor_storage_paths(data: dict[str, Any], base: Path) -> None:
    """Make a relative ``storage:`` path in a config file count from the file's folder."""
    storage = data.get("storage")
    if not isinstance(storage, dict):
        return  # absent, or invalid: validation reports it
    for key in ("db_path", "vectors_path"):
        value = storage.get(key)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if isinstance(value, str) and not Path(value).is_absolute():
            storage[key] = str(base / value)


def _read_yaml(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Config file is not valid YAML: {path}\n{exc}") from exc
    if data is None:  # empty file
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must contain a mapping at the top level: {path}")
    return data  # pyright: ignore[reportUnknownVariableType]


def _apply_env_overrides(data: dict[str, Any], env: Mapping[str, str]) -> None:
    for name, raw_value in env.items():
        if not name.upper().startswith(ENV_PREFIX) or name.upper() in _NOT_OVERRIDES:
            continue
        keys = name[len(ENV_PREFIX) :].lower().split("__")
        if len(keys) < 2 or not all(keys):
            raise ConfigError(
                f"{name}: expected {ENV_PREFIX}<SECTION>__<KEY>, e.g. {ENV_PREFIX}MODELS__DEVICE"
            )
        section: dict[str, Any] = data
        for key in keys[:-1]:
            child = section.setdefault(key, {})
            if not isinstance(child, dict):
                raise ConfigError(f"{name}: '{key}' is a value, not a section")
            section = child  # pyright: ignore[reportUnknownVariableType]
        section[keys[-1]] = _parse_env_value(raw_value)


def _parse_env_value(raw: str) -> Any:
    """Parse like YAML (``[a, b]`` -> list, ``true`` -> bool); fall back to the raw string."""
    try:
        return yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw
