"""The public Hebrew benchmark: Kol-Zchut questions and paragraphs (ROADMAP Phase 5).

Webiks built it for MAFAT / NNLP-IL from Kol-Zchut, the Israeli rights website: 24,487 paragraphs
from 7,007 pages, and 3,890 human-written questions (2,950 different ones), each paired with the
paragraph that answers it. The published baseline is NDCG@20 0.397 (multilingual-e5-base).

**Licences.** The questions are CC BY 4.0; the paragraphs are **CC BY-NC-SA 2.5**, so the data is
used for evaluation only: it is downloaded into ``data/benchmarks/kolzchut/`` (git-ignored) and
never committed or shipped (``THIRD_PARTY.md``).

:func:`prepare` turns the two files into what ``deepsearch eval`` reads:

* ``corpus/<page id>/<row>.txt`` — one text file per paragraph, so ranking files ranks
  paragraphs, as the published numbers do. The names are made up, so the benchmark's config turns
  name search off (``eval/configs/kolzchut-arctic-onnx-int8.yaml``).
* ``queries.jsonl`` — one query per different question (``kz-0001``...), grade 2 for each
  paragraph that answers it. A paragraph is found by its page *and* its text: about 1,000 texts
  (menus, notices) repeat on many pages, and matching by text alone would make all of them
  answers.
* ``queries-unique.jsonl`` — the same questions for a corpus without repeated texts (21,150
  paragraphs), as some published numbers use (21,142): each answer is the first paragraph with its
  text. No second corpus or index is needed: copies already share one result (ADR-016), so
  :func:`merge_copies` turns the saved report of a full run into the score without copies.
"""

import csv
import hashlib
import json
import logging
import re
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from deepsearch.core.config import Settings
from deepsearch.eval.queries import EvalQuery
from deepsearch.eval.runner import TOP, EvalResult, rescored, with_queries
from deepsearch.models.registry import get_model

log = logging.getLogger(__name__)

FILES = {
    "corpus.json": "1w4d6O5pnFAVPExb9SzcaCXRL8qjT9blB",
    "qa.csv": "1YaQ8ZbpqfBzZvxZZQv01tlSSnVnFBgMz",
}
"""The two files on Google Drive (linked from the NNLP-IL repositories
``Webiks-Hebrew-RAGbot-KolZchut-Paragraph-Corpus`` and ``...-QA-Training-DataSet``), by the name
they are saved under."""

SHA256 = {
    "corpus.json": "dbc7ad3493120a77c3f6a5a805ad5f1ed5bbdb08b77a727290985ab8a9e520f4",
    "qa.csv": "4674f0b611f32693f44914a428f7299ce21bc35c7cc565353188a7ee5e88f160",
}
"""The files our numbers were measured on. Google Drive answers with a web page when it refuses a
download, and the authors could change a file: either would silently change the benchmark."""

UNIQUE_QUERIES = "queries-unique.jsonl"

_DRIVE = "https://drive.usercontent.google.com/download?id={}&export=download&confirm=t"


@dataclass(frozen=True, slots=True)
class Paragraph:
    row: int
    """Its row in the corpus file: a stable, unique name."""
    page: str
    """The Kol-Zchut page it comes from (``doc_id``)."""
    text: str

    @property
    def path(self) -> str:
        """Where :func:`write_corpus` puts it, under the corpus folder."""
        return f"{self.page}/{self.row:05d}.txt"


@dataclass(frozen=True, slots=True)
class Prepared:
    paragraphs: int
    queries: int
    unmatched: int
    """Question rows whose paragraph isn't in the corpus (left out)."""


class DownloadError(Exception):
    """A downloaded file isn't the one our numbers were measured on."""


def download(folder: Path) -> None:
    """Fetch the two files into ``folder``, unless they are there already, and check them."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, file_id in FILES.items():
        target = folder / name
        if target.exists():
            continue
        log.info("Downloading %s", name)
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(_DRIVE.format(file_id), timeout=120) as response:
            content = response.read()
        if hashlib.sha256(content).hexdigest() != SHA256[name]:
            raise DownloadError(
                f"{name} from Google Drive isn't the expected file ({len(content):,} bytes): "
                "the download was refused, or the file changed"
            )
        partial.write_bytes(content)
        partial.replace(target)


def load_paragraphs(path: Path) -> list[Paragraph]:
    """The corpus file: one JSON object of columns (``doc_id``, ``content``...), each a mapping
    from row number to value, as pandas writes a table."""
    columns = cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    pages = cast(dict[str, object], columns["doc_id"])
    texts = cast(dict[str, str], columns["content"])
    return [Paragraph(int(row), str(pages[row]), texts[row]) for row in texts]


def load_questions(path: Path, paragraphs: Sequence[Paragraph]) -> tuple[list[EvalQuery], int]:
    """The questions file (``question``, ``paragraph``, ``link``, ``doc_id``; one row per question
    and answer) as queries, and how many rows had no matching paragraph."""
    where = _paths_by_page_and_text(paragraphs)
    answers: dict[str, set[str]] = {}  # question -> paths, in the file's order
    unmatched = 0
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            question = _flat(row["question"])
            if not question:
                continue
            paths = where.get((row["doc_id"].strip(), _flat(row["paragraph"])))
            if paths is None:
                unmatched += 1
                continue
            answers.setdefault(question, set()).update(paths)
    queries = [
        EvalQuery(
            id=f"kz-{number:04d}",
            query=question,
            lang="he",
            type="paraphrase",
            author="public",
            relevant=dict.fromkeys(sorted(paths), 2),
        )
        for number, (question, paths) in enumerate(answers.items(), start=1)
    ]
    return queries, unmatched


def write_corpus(paragraphs: Iterable[Paragraph], folder: Path) -> int:
    """One text file per paragraph under ``folder``; files already there with the same text are
    left alone, so indexing them again is quick."""
    count = 0
    for paragraph in paragraphs:
        target = folder / paragraph.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_text(encoding="utf-8") != paragraph.text:
            target.write_text(paragraph.text, encoding="utf-8", newline="\n")
        count += 1
    return count


def first_copies(paragraphs: Iterable[Paragraph]) -> dict[str, str]:
    """Each paragraph's path -> the path of the first paragraph with exactly the same text (its
    own path, when it is the first). Same text means the same file, so this agrees with the
    index, which merges files with the same bytes."""
    first: dict[str, str] = {}
    return {p.path: first.setdefault(p.text, p.path) for p in paragraphs}


def unique_queries(queries: Iterable[EvalQuery], first: Mapping[str, str]) -> list[EvalQuery]:
    """The queries with every answer replaced by its first copy. Finding the text anywhere counts:
    without copies there is only one place to find it."""
    return [
        replace(query, relevant=dict.fromkeys(_unique(query.relevant, first), 2))
        for query in queries
    ]


def merge_copies(run: EvalResult, first: Mapping[str, str]) -> EvalResult:
    """``run`` scored as if the corpus had no repeated texts: copies in a result list become one
    result, and a copy of the answer is the answer. Nothing is searched again: the run kept the
    top 50 different texts of every query, with all their copies."""
    return replace(
        with_queries(
            run,
            [
                rescored(
                    query,
                    found=_unique(query.found, first)[:TOP],
                    relevant=dict.fromkeys(_unique(query.relevant, first), 2),
                )
                for query in run.queries
            ],
        ),
        name=f"{run.name}-unique",
        corpus=f"{run.corpus} without copies",
        queries_file=UNIQUE_QUERIES,
    )


def queries_jsonl(queries: Iterable[EvalQuery]) -> str:
    """The queries in the ``.jsonl`` format ``deepsearch eval`` reads (``eval/queries.py``)."""
    lines = [
        json.dumps(
            {
                "id": query.id,
                "query": query.query,
                "lang": query.lang,
                "type": query.type,
                "author": query.author,
                "relevant": dict(query.relevant),
            },
            ensure_ascii=False,
        )
        for query in queries
    ]
    return "\n".join(lines) + "\n"


def prepare(folder: Path) -> Prepared:
    """Download if needed, then write ``corpus/``, ``queries.jsonl`` and ``queries-unique.jsonl``
    into ``folder``."""
    raw = folder / "raw"
    download(raw)
    paragraphs = load_paragraphs(raw / "corpus.json")
    queries, unmatched = load_questions(raw / "qa.csv", paragraphs)
    written = write_corpus(paragraphs, folder / "corpus")
    unique = unique_queries(queries, first_copies(paragraphs))
    for name, kept in (("queries.jsonl", queries), (UNIQUE_QUERIES, unique)):
        (folder / name).write_text(queries_jsonl(kept), encoding="utf-8", newline="\n")
    log.info("%d paragraphs, %d questions, %d unmatched rows", written, len(queries), unmatched)
    return Prepared(paragraphs=written, queries=len(queries), unmatched=unmatched)


def index_key(settings: Settings) -> str:
    """A name for the index these settings make, for the cache on GitHub Actions: everything the
    stored vectors depend on, so a change to any of it starts a new cache entry."""
    models, chunking = settings.models, settings.chunking
    spec = get_model(models.embedder)
    parts = [
        spec.name,
        spec.revision[:12],
        models.engine,
        f"dims {models.dims or spec.index_dims}",
        f"chunks {chunking.max_tokens} {chunking.overlap_tokens} {chunking.max_chunks_per_file}",
        f"data {SHA256['corpus.json'][:8]}",
    ]
    return re.sub(r"[^a-z0-9._]+", "-", " ".join(parts).lower())


def _paths_by_page_and_text(
    paragraphs: Iterable[Paragraph],
) -> Mapping[tuple[str, str], list[str]]:
    """(page, text with its spaces flattened) -> the paragraphs' paths. A list: one page has the
    same paragraph twice."""
    where: dict[tuple[str, str], list[str]] = {}
    for paragraph in paragraphs:
        where.setdefault((paragraph.page, _flat(paragraph.text)), []).append(paragraph.path)
    return where


def _unique(paths: Iterable[str], first: Mapping[str, str]) -> list[str]:
    """The paths' first copies, each once, in order."""
    return list(dict.fromkeys(first[path] for path in paths))


def _flat(text: str) -> str:
    """Runs of spaces and line breaks as one space: the two files don't always agree on them."""
    return " ".join(text.split())
