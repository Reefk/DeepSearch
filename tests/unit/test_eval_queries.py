"""The evaluation queries are well-formed and point at real files of the test corpus.

Format (ROADMAP Phase 2), one JSON object per line of ``eval/queries/fixture-en.jsonl``::

    {"id": "en-012", "query": "...", "lang": "en", "type": "paraphrase", "author": "claude",
     "relevant": {"work/invoices/invoice-INV-2024-11.docx": 2}}

``relevant`` maps a file (its path under ``tests/fixtures/corpus/en/``) to a grade: 2 = the
answer, 1 = partly relevant. Files not listed count as 0. ``author`` records who wrote the query,
so that queries written by Claude (who has read the documents) can be compared with the owner's.
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).parents[2]
QUERIES_FILE = REPO / "eval" / "queries" / "fixture-en.jsonl"
CORPUS = REPO / "tests" / "fixtures" / "corpus" / "en"

KEYS = {"id", "query", "lang", "type", "author", "relevant"}
TYPES = {
    "keyword",  # words that appear in the answer
    "paraphrase",  # the same meaning in other words
    "identifier",  # an ID such as INV-2024-11
    "file_name",  # words from the file's name or folder
    "filter",  # with a condition such as a file type or a date (Phase 9)
    "no_answer",  # nothing in the corpus answers it
    "cross_lingual",  # Phase 5
    "image",  # Phase 6
}


def load_queries() -> list[dict[str, Any]]:
    lines = QUERIES_FILE.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


QUERIES = load_queries()


def test_ids_are_unique() -> None:
    ids = [query["id"] for query in QUERIES]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("query", QUERIES, ids=lambda query: str(query.get("id")))
def test_query_is_well_formed(query: dict[str, Any]) -> None:
    assert set(query) == KEYS
    assert re.fullmatch(r"en-\d{3}", query["id"])
    assert query["query"].strip() == query["query"] != ""
    assert query["lang"] == "en"
    assert query["type"] in TYPES
    assert query["author"] in {"claude", "owner"}

    relevant: dict[str, int] = query["relevant"]
    if query["type"] == "no_answer":
        assert relevant == {}
    else:
        assert 2 in relevant.values(), "an answerable query needs at least one answer (grade 2)"
    assert set(relevant.values()) <= {1, 2}
    for path in relevant:
        assert "\\" not in path and not path.startswith("/"), path
        assert (CORPUS / path).is_file(), f"not in the test corpus: {path}"


def test_the_set_covers_the_query_types_of_phase_1() -> None:
    counts = Counter(query["type"] for query in QUERIES)
    assert counts["keyword"] >= 5
    assert counts["paraphrase"] >= 10
    assert counts["identifier"] >= 4
    assert counts["file_name"] >= 3
    assert counts["no_answer"] >= 5
