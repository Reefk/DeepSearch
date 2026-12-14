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
"""

import csv
import json
import logging
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from deepsearch.eval.queries import EvalQuery

log = logging.getLogger(__name__)

FILES = {
    "corpus.json": "1w4d6O5pnFAVPExb9SzcaCXRL8qjT9blB",
    "qa.csv": "1YaQ8ZbpqfBzZvxZZQv01tlSSnVnFBgMz",
}
"""The two files on Google Drive (linked from the NNLP-IL repositories
``Webiks-Hebrew-RAGbot-KolZchut-Paragraph-Corpus`` and ``...-QA-Training-DataSet``), by the name
they are saved under."""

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


def download(folder: Path) -> None:
    """Fetch the two files into ``folder``, unless they are there already."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, file_id in FILES.items():
        target = folder / name
        if target.exists():
            continue
        log.info("Downloading %s", name)
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(_DRIVE.format(file_id), timeout=120) as response:
            partial.write_bytes(response.read())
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
    """Download if needed, then write ``corpus/`` and ``queries.jsonl`` into ``folder``."""
    raw = folder / "raw"
    download(raw)
    paragraphs = load_paragraphs(raw / "corpus.json")
    queries, unmatched = load_questions(raw / "qa.csv", paragraphs)
    written = write_corpus(paragraphs, folder / "corpus")
    (folder / "queries.jsonl").write_text(queries_jsonl(queries), encoding="utf-8", newline="\n")
    log.info("%d paragraphs, %d questions, %d unmatched rows", written, len(queries), unmatched)
    return Prepared(paragraphs=written, queries=len(queries), unmatched=unmatched)


def _paths_by_page_and_text(
    paragraphs: Iterable[Paragraph],
) -> Mapping[tuple[str, str], list[str]]:
    """(page, text with its spaces flattened) -> the paragraphs' paths. A list: one page has the
    same paragraph twice."""
    where: dict[tuple[str, str], list[str]] = {}
    for paragraph in paragraphs:
        where.setdefault((paragraph.page, _flat(paragraph.text)), []).append(paragraph.path)
    return where


def _flat(text: str) -> str:
    """Runs of spaces and line breaks as one space: the two files don't always agree on them."""
    return " ".join(text.split())
