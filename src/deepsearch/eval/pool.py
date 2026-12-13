"""Pooling: grade a new set of queries without reading every file (ROADMAP Phase 2).

Nobody can check 400 files for each of 30 questions. Pooling grades only what some method finds:

1. Each method (each embedding model, and keyword search: ``words``) searches every query; its
   top results are kept. Keyword search is pooled too (Phase 3), so a file only it finds is
   graded and not counted as wrong by default.
2. The results of all methods are merged into one list per query: the **pool**.
3. The owner grades the pool in a Markdown **grading sheet** (2 = the answer, 1 = partly
   relevant, empty = not relevant), and the grades are written back into the queries file.

A file that no method found counts as not relevant. That is the usual simplification (TREC
evaluations work this way), and the reason for pooling several different methods: each finds
answers the others miss. A method added later is pooled again; grades already given are kept, so
only its new files need grading.

The sheet, one section per query; only the ``- [ ]`` lines are read back, the rest is for the
reader::

    ## Question en-003: notes from the statistics exam

    **Answer:** `studies/stats/exam-2021.pdf`

    - [ ] Nothing here answers it
    - [2] `studies/stats/exam-2021.pdf`
      Found by: e5-small #1, arctic #2
      > The exam covers hypothesis tests and confidence intervals...

The paths are between backticks, so a path can't contain one (``SheetError``).
"""

import json
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from deepsearch.core.config import Settings
from deepsearch.eval.queries import EvalQuery
from deepsearch.eval.runner import under_corpus
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.embedder import Embedder
from deepsearch.search.by_name import NameSearch
from deepsearch.search.hybrid import Searcher
from deepsearch.search.lexical import LexicalSearch
from deepsearch.search.semantic import SemanticSearch
from deepsearch.store.db import connect

SNIPPET_CHARS = 240
"""Characters of the best chunk shown under each file: enough to judge most files at a glance."""

NOTHING = "Nothing here answers it"


class SheetError(ValueError):
    """The grading sheet can't be read or doesn't match the queries."""


@dataclass(frozen=True, slots=True)
class Hit:
    """One file a method found for a query: its path under the corpus and its best chunk."""

    path: str
    text: str


@dataclass(slots=True)
class Candidate:
    """A file in a query's pool, with every method that found it and at which rank (1 = top)."""

    path: str
    snippet: str
    found: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])

    @property
    def best_rank(self) -> int:
        return min(rank for _, rank in self.found)


@dataclass(frozen=True, slots=True)
class Marks:
    """What the owner wrote for one query: a grade per file (1 or 2), or that nothing answers."""

    grades: dict[str, int]
    nothing: bool = False


def search_corpus(
    queries: Sequence[EvalQuery],
    *,
    corpus: Path,
    embedder: Embedder,
    settings: Settings,
    top: int,
) -> dict[str, list[Hit]]:
    """Index ``corpus`` into ``settings.storage`` (incremental) and keep each query's top files."""
    corpus = corpus.expanduser().resolve()
    conn = connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes)
    try:
        index_folders([corpus], conn=conn, embedder=embedder, settings=settings)
        search = SemanticSearch.open(conn, embedder, settings)
        return {
            query.id: [  # copies are graded as separate files (ADR-016)
                Hit(under_corpus(corpus, path), hit.text)
                for hit in search.search(query.query, top)
                for path in hit.paths
            ]
            for query in queries
        }
    finally:
        conn.close()


KEYWORDS = "words"
NAMES = "name"
"""The pool's name for keyword search (BM25). Its results don't depend on the model."""


def keyword_hits(
    queries: Sequence[EvalQuery], *, corpus: Path, settings: Settings, top: int
) -> dict[str, list[Hit]]:
    """Each query's top files by keyword search, from an index ``search_corpus`` already made."""
    return _index_hits(queries, corpus, settings, top, LexicalSearch)


def name_hits(
    queries: Sequence[EvalQuery], *, corpus: Path, settings: Settings, top: int
) -> dict[str, list[Hit]]:
    """Each query's top files by name search (files kept by name only included), from an index
    ``search_corpus`` already made."""
    return _index_hits(queries, corpus, settings, top, NameSearch)


def _index_hits(
    queries: Sequence[EvalQuery],
    corpus: Path,
    settings: Settings,
    top: int,
    searcher: Callable[[sqlite3.Connection], Searcher],
) -> dict[str, list[Hit]]:
    corpus = corpus.expanduser().resolve()
    conn = connect(settings.storage.db_path, hebrew_prefixes=settings.search.hebrew_prefixes)
    try:
        search = searcher(conn)
        return {
            query.id: [
                Hit(under_corpus(corpus, path), hit.text)
                for hit in search.search(query.query, top)
                for path in hit.paths
            ]
            for query in queries
        }
    finally:
        conn.close()


def merge(
    queries: Sequence[EvalQuery], runs: Mapping[str, Mapping[str, Sequence[Hit]]]
) -> dict[str, list[Candidate]]:
    """One pool per query: every file any method found, best rank first, then by path.

    ``runs`` maps a method's name to its hits per query id. A file found by several methods
    appears once; its snippet comes from the method that ranked it highest.
    """
    pools: dict[str, list[Candidate]] = {}
    for query in queries:
        by_path: dict[str, Candidate] = {}
        for method, hits_by_query in runs.items():
            for rank, hit in enumerate(hits_by_query.get(query.id, []), start=1):
                candidate = by_path.get(hit.path)
                if candidate is None:
                    candidate = by_path[hit.path] = Candidate(hit.path, _snippet(hit.text))
                elif rank < candidate.best_rank:
                    candidate.snippet = _snippet(hit.text)
                candidate.found.append((method, rank))
        pools[query.id] = sorted(by_path.values(), key=lambda c: (c.best_rank, c.path))
    return pools


def write_sheet(
    queries: Sequence[EvalQuery],
    pools: Mapping[str, Sequence[Candidate]],
    *,
    methods: Sequence[str],
    top: int,
    queries_file: str,
    marks: Mapping[str, Marks] | None = None,
) -> str:
    """The grading sheet as Markdown. ``marks`` fills in grades already given: from the queries
    file and from an earlier sheet. A graded file no method found this time is kept too."""
    marks = marks or {}
    lines = [
        f"# Grading sheet: {queries_file}",
        "",
        "**How to read it.** Each *Question* is one search. Under it are the files the methods"
        f" ({', '.join(methods)}; top {top} each) found for it, best first. Each file shows which"
        " method found it at which rank (#1 = top), and a piece of its text.",
        "",
        "**How to grade.** Between the brackets before each file: **2** = this file is the"
        " answer, **1** = partly relevant, empty = not relevant. If no file answers the question,"
        f" put **x** on '{NOTHING}'. Files already marked come first, and *Answer* repeats them.",
        "",
        "When done: `python -m deepsearch eval grade <this sheet> --queries <queries file>"
        " --corpus <corpus folder>`.",
    ]
    for query in queries:
        given = marks.get(query.id, Marks({}))
        pool = list(pools.get(query.id, []))
        pooled = {candidate.path for candidate in pool}
        pool += [Candidate(path, "") for path in sorted(given.grades) if path not in pooled]
        # Marked files first (2s, then 1s); the rest keep the pool's order (sorted is stable).
        pool.sort(key=lambda candidate: -given.grades.get(candidate.path, 0))
        lines += ["", "---", "", f"## Question {query.id}: {query.query}", ""]
        lines += [_answer_line(given), "", f"- [{'x' if given.nothing else ' '}] {NOTHING}"]
        for candidate in pool:
            if "`" in candidate.path:
                raise SheetError(f"a path with a backtick can't go in the sheet: {candidate.path}")
            grade = given.grades.get(candidate.path)
            where = ", ".join(f"{method} #{rank}" for method, rank in candidate.found)
            lines.append(f"- [{grade if grade else ' '}] `{candidate.path}`")
            lines.append(f"  Found by: {where or f'no method (not in any top {top})'}")
            if candidate.snippet:
                lines.append(f"  > {candidate.snippet}")
    return "\n".join(lines) + "\n"


def _answer_line(given: Marks) -> str:
    """The summary under a question: the files marked 2 when the sheet was written."""
    if given.nothing:
        return "**Answer:** nothing in the folder answers it."
    answers = [f"`{path}`" for path, grade in sorted(given.grades.items()) if grade == 2]
    if not answers:
        return "**Answer:** not marked yet. Find it below and mark it 2."
    return f"**Answer:** {', '.join(answers)}"


_HEADING = re.compile(r"## Question ([a-z]{2}-\d{3,}): ")
_ITEM = re.compile(r"- \[([^\]]*)\] (.*)")
_PATH = re.compile(r"`([^`]+)`")


def read_sheet(text: str) -> dict[str, Marks]:
    """The marks in a grading sheet, per query id. Stops at the first mistake, naming its line."""
    grades: dict[str, dict[str, int]] = {}
    nothing: set[str] = set()
    current: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        heading = _HEADING.match(line)
        if heading:
            heading_id: str = heading.group(1)
            if heading_id in grades:
                raise SheetError(f"line {number}: {heading_id} appears twice")
            grades[heading_id] = {}
            current = heading_id
            continue
        item = _ITEM.fullmatch(line.rstrip())
        if item is None or current is None:
            continue  # titles, help text, snippets
        query_id = current
        mark, rest = item.group(1).strip().lower(), item.group(2)
        if rest == NOTHING:
            if mark not in ("", "x"):
                raise SheetError(f"line {number}: put x or nothing in [{mark}] ({NOTHING})")
            if mark == "x":
                nothing.add(query_id)
            continue
        path = _PATH.match(rest)
        if path is None:
            raise SheetError(f"line {number}: expected a file path between backticks")
        if mark not in ("", "0", "1", "2"):
            raise SheetError(f"line {number}: a grade is 2, 1 or empty, got [{mark}]")
        if mark in ("1", "2"):
            grades[query_id][path.group(1)] = int(mark)
    for query_id in sorted(nothing):
        if grades[query_id]:
            raise SheetError(f"{query_id}: marked '{NOTHING}', but some files are graded too")
    return {query_id: Marks(given, query_id in nothing) for query_id, given in grades.items()}


def marks_from_queries(queries: Sequence[EvalQuery]) -> dict[str, Marks]:
    """The grades a queries file already holds, as marks for the sheet."""
    return {
        query.id: Marks(dict(query.relevant), query.type == "no_answer")
        for query in queries
        if query.relevant or query.type == "no_answer"
    }


def apply_marks(
    queries: Sequence[EvalQuery], marks: Mapping[str, Marks], *, corpus: Path
) -> list[EvalQuery]:
    """The queries with the sheet's grades. Every query must end up graded: at least one answer
    (2), or marked as having none. If one isn't, ``SheetError`` lists them and nothing changes."""
    unknown = sorted(set(marks) - {query.id for query in queries})
    if unknown:
        raise SheetError(f"the sheet has queries the queries file doesn't: {', '.join(unknown)}")
    updated: list[EvalQuery] = []
    ungraded: list[str] = []
    for query in queries:
        given = marks.get(query.id)
        if given is not None and given.nothing:
            query = replace(query, type="no_answer", relevant={})
        elif given is not None:  # the sheet has the final word: a grade erased there is erased
            if query.type == "no_answer" and given.grades:
                raise SheetError(
                    f"{query.id} is a no_answer query, but files are graded for it now: change"
                    " its type in the queries file first"
                )
            missing = [path for path in given.grades if not (corpus / path).is_file()]
            if missing:
                raise SheetError(f"{query.id}: not in the corpus: {', '.join(missing)}")
            query = replace(query, relevant=dict(given.grades))
        if query.type != "no_answer" and 2 not in query.relevant.values():
            ungraded.append(query.id)
        updated.append(query)
    if ungraded:
        raise SheetError(
            f"no answer (2) and not marked '{NOTHING}': {', '.join(ungraded)}. Nothing was saved."
        )
    return updated


def dump_queries(queries: Sequence[EvalQuery]) -> str:
    """The queries file's text: one JSON object per line, in the loader's key order."""
    lines = [
        json.dumps(
            {
                "id": query.id,
                "query": query.query,
                "lang": query.lang,
                "type": query.type,
                "author": query.author,
                "relevant": query.relevant,
            },
            ensure_ascii=False,
        )
        for query in queries
    ]
    return "\n".join(lines) + "\n"


_TITLE_MARK = re.compile(r"(?:(?<=\s)|^)\\?#{1,6}\s+")
"""A Markdown title mark (``## ``) inside a file's text: dropped, or the editor shows the snippet
as one of the sheet's own titles."""


def _snippet(text: str) -> str:
    flat = _TITLE_MARK.sub("", " ".join(text.split()))
    return flat if len(flat) <= SNIPPET_CHARS else flat[: SNIPPET_CHARS - 1].rstrip() + "…"
