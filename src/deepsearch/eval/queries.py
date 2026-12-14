"""The evaluation queries: questions with known answers, used to score search (ROADMAP Phase 2).

One JSON object per line (a ``.jsonl`` file), for example::

    {"id": "en-012", "query": "summary of the lecture on neural networks", "lang": "en",
     "type": "paraphrase", "author": "claude",
     "relevant": {"study/ml/lecture-neural-networks.pdf": 2, "study/ml/exam-notes.md": 1}}

* ``relevant`` maps a file, as a path under the corpus folder with ``/`` between folders, to a
  grade: **2** = the answer, **1** = partly relevant. A file not listed counts as 0.
* ``type`` says what kind of question it is (``QUERY_TYPES``), so scores can be split by type:
  keyword search should win on identifiers and file names, meaning search on paraphrases.
* A ``no_answer`` query has no relevant file; it calibrates the minimum score below which a result
  isn't shown. Every other query needs at least one answer (grade 2).
* ``author`` (``claude``, ``owner`` or ``public``) records who wrote it: Claude writes queries
  after reading the documents, so its wording may be closer to theirs than a real user's;
  ``public`` questions come from a published benchmark (``kolzchut.py``).

``load_queries`` checks all of this and stops at the first mistake, naming its line.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast, get_args

QueryType = Literal[
    "keyword",  # words that appear in the answer
    "paraphrase",  # the same meaning in other words
    "identifier",  # an ID such as INV-2024-11
    "file_name",  # words from the file's name or folder
    "filter",  # with a condition such as a file type or a date (Phase 11)
    "no_answer",  # nothing in the corpus answers it
    "cross_lingual",  # the query in one language, the answer in another (Phase 5)
    "image",  # the answer is a picture (Phase 10)
]
QUERY_TYPES: tuple[str, ...] = get_args(QueryType)
Language = Literal["en", "he"]
Author = Literal["claude", "owner", "public"]

_KEYS = {"id", "query", "lang", "type", "author", "relevant"}
_ID = re.compile(r"[a-z]{2}-\d{3,}")
_GRADES = {1, 2}


class QueryFileError(ValueError):
    """The queries file has a mistake; the message names the line."""


@dataclass(frozen=True, slots=True)
class EvalQuery:
    id: str
    query: str
    lang: Language
    type: QueryType
    author: Author
    relevant: Mapping[str, int]
    """Path under the corpus folder (``/`` between folders) -> grade: 2 = the answer, 1 = partly
    relevant."""


def load_queries(path: Path, *, corpus: Path | None = None, draft: bool = False) -> list[EvalQuery]:
    """Read and check the queries in ``path``. With ``corpus``, every relevant file must exist in
    that folder. A ``draft`` file may have queries that aren't graded yet (``pool.py`` grades
    them); every other rule still holds."""
    queries: list[EvalQuery] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            query = _parse(line, corpus, draft=draft)
        except ValueError as exc:
            raise QueryFileError(f"{path.name}, line {number}: {exc}") from exc
        if query.id in seen:
            raise QueryFileError(f"{path.name}, line {number}: the id {query.id} is used twice")
        seen.add(query.id)
        queries.append(query)
    return queries


def _parse(line: str, corpus: Path | None, *, draft: bool = False) -> EvalQuery:
    try:
        raw: object = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON ({exc.msg})") from exc
    if not isinstance(raw, dict):
        raise ValueError("each line must be a JSON object")
    data = cast(dict[str, Any], raw)
    if set(data) != _KEYS:
        missing, extra = sorted(_KEYS - set(data)), sorted(set(data) - _KEYS)
        raise ValueError(f"wrong keys (missing: {missing}, unknown: {extra})")

    query_id, text = data["id"], data["query"]
    if not isinstance(query_id, str) or not _ID.fullmatch(query_id):
        raise ValueError(f"the id must look like en-012, got {query_id!r}")
    if not isinstance(text, str) or not text.strip() or text != text.strip():
        raise ValueError(f"{query_id}: the query must be text without spaces at its ends")
    lang = _one_of(data["lang"], get_args(Language), "lang", query_id)
    query_type = _one_of(data["type"], QUERY_TYPES, "type", query_id)
    author = _one_of(data["author"], get_args(Author), "author", query_id)
    relevant = _relevant(data["relevant"], query_id, corpus)

    if query_type == "no_answer" and relevant:
        raise ValueError(f"{query_id}: a no_answer query can't have relevant files")
    if query_type != "no_answer" and 2 not in relevant.values() and not draft:
        raise ValueError(f"{query_id}: an answerable query needs at least one answer (grade 2)")
    return EvalQuery(
        id=query_id,
        query=text,
        lang=cast(Language, lang),
        type=cast(QueryType, query_type),
        author=cast(Author, author),
        relevant=relevant,
    )


def _one_of(value: object, allowed: tuple[str, ...], key: str, query_id: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{query_id}: {key} must be one of {list(allowed)}, got {value!r}")
    return value


def _relevant(value: object, query_id: str, corpus: Path | None) -> dict[str, int]:
    if not isinstance(value, dict):
        raise ValueError(f"{query_id}: relevant must be an object of path -> grade")
    relevant: dict[str, int] = {}
    for file, grade in cast(dict[object, object], value).items():
        if not isinstance(file, str) or "\\" in file or PurePosixPath(file).is_absolute():
            raise ValueError(f"{query_id}: write paths under the corpus with '/': {file!r}")
        if ".." in PurePosixPath(file).parts:
            raise ValueError(f"{query_id}: a path can't leave the corpus folder: {file!r}")
        if isinstance(grade, bool) or grade not in _GRADES:
            raise ValueError(f"{query_id}: grades are 1 or 2, got {grade!r} for {file}")
        if corpus is not None and not (corpus / file).is_file():
            raise ValueError(f"{query_id}: not in the corpus: {file}")
        relevant[file] = cast(int, grade)
    return relevant
