"""The evaluation queries: the loader's checks, and the fixture set that uses it.

The format is described in ``src/deepsearch/eval/queries.py``.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from deepsearch.eval.queries import QUERY_TYPES, EvalQuery, QueryFileError, load_queries

REPO = Path(__file__).parents[2]
QUERIES_FILE = REPO / "eval" / "queries" / "fixture-en.jsonl"
CORPUS = REPO / "tests" / "fixtures" / "corpus" / "en"
HEBREW_QUERIES_FILE = REPO / "eval" / "queries" / "fixture-he.jsonl"
ALL_CORPORA = REPO / "tests" / "fixtures" / "corpus"  # en/, he/ and mixed/: cross-lingual

GOOD: dict[str, Any] = {
    "id": "en-001",
    "query": "the invoice from the studio",
    "lang": "en",
    "type": "paraphrase",
    "author": "owner",
    "relevant": {"work/invoice.docx": 2, "work/notes.md": 1},
}


def write(tmp_path: Path, *lines: dict[str, Any] | str) -> Path:
    path = tmp_path / "queries.jsonl"
    text = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    return path


def changed(**fields: Any) -> dict[str, Any]:
    return {**GOOD, **fields}


# --- The fixture set ---


def test_the_fixture_queries_load_and_point_at_real_files() -> None:
    queries = load_queries(QUERIES_FILE, corpus=CORPUS)
    assert len(queries) >= 50


def test_the_fixture_set_covers_the_query_types_of_phase_1() -> None:
    counts = Counter(query.type for query in load_queries(QUERIES_FILE))
    assert counts["keyword"] >= 5
    assert counts["paraphrase"] >= 10
    assert counts["identifier"] >= 4
    assert counts["file_name"] >= 3
    assert counts["no_answer"] >= 5


def test_the_hebrew_fixture_queries_point_at_real_files_in_all_corpora() -> None:
    queries = load_queries(HEBREW_QUERIES_FILE, corpus=ALL_CORPORA)
    assert len(queries) >= 28


def test_the_hebrew_fixture_set_has_20_hebrew_and_8_cross_lingual_questions() -> None:
    queries = load_queries(HEBREW_QUERIES_FILE)
    counts = Counter(query.type for query in queries)
    assert counts["cross_lingual"] >= 8
    assert len(queries) - counts["cross_lingual"] >= 20
    assert all(counts[kind] >= 2 for kind in ("paraphrase", "keyword", "file_name", "no_answer"))
    # Both directions: a Hebrew question with an English answer, and the other way round.
    crossing = [query for query in queries if query.type == "cross_lingual"]
    answers = [{path.split("/")[0] for path in query.relevant} for query in crossing]
    assert any(q.lang == "he" and a == {"en"} for q, a in zip(crossing, answers, strict=True))
    assert any(q.lang == "en" and a == {"he"} for q, a in zip(crossing, answers, strict=True))


# --- The loader ---


def test_a_good_file_loads(tmp_path: Path) -> None:
    no_answer = changed(id="en-002", type="no_answer", relevant={})

    queries = load_queries(write(tmp_path, GOOD, "", no_answer))  # blank lines are skipped

    assert queries == [
        EvalQuery(
            "en-001",
            "the invoice from the studio",
            "en",
            "paraphrase",
            "owner",
            {"work/invoice.docx": 2, "work/notes.md": 1},
        ),
        EvalQuery("en-002", "the invoice from the studio", "en", "no_answer", "owner", {}),
    ]


def test_hebrew_queries_and_paths_load(tmp_path: Path) -> None:
    hebrew = changed(id="he-001", query="חשבונית מהסטודיו", lang="he", relevant={"עבודה/א.docx": 2})
    assert load_queries(write(tmp_path, hebrew))[0].relevant == {"עבודה/א.docx": 2}


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("{not json", "not valid JSON"),
        ("[1, 2]", "must be a JSON object"),
        ({k: v for k, v in GOOD.items() if k != "author"}, r"missing: \['author'\]"),
        (changed(extra=1), r"unknown: \['extra'\]"),
        (changed(id="EN-1"), "the id must look like en-012"),
        (changed(query=" padded "), "without spaces at its ends"),
        (changed(query=""), "without spaces at its ends"),
        (changed(lang="fr"), "lang must be one of"),
        (changed(type="vibes"), "type must be one of"),
        (changed(author="gpt"), "author must be one of"),
        (changed(relevant=["a.txt"]), "relevant must be an object"),
        (changed(relevant={"work\\a.txt": 2}), "with '/'"),
        (changed(relevant={"/etc/a.txt": 2}), "with '/'"),
        (changed(relevant={"../a.txt": 2}), "can't leave the corpus"),
        (changed(relevant={"a.txt": 3}), "grades are 1 or 2"),
        (changed(relevant={"a.txt": True}), "grades are 1 or 2"),
        (changed(relevant={"a.txt": 1}), "needs at least one answer"),
        (changed(type="no_answer"), "can't have relevant files"),
    ],
)
def test_mistakes_are_refused_with_the_line_number(
    tmp_path: Path, line: dict[str, Any] | str, message: str
) -> None:
    path = write(tmp_path, changed(id="en-000"), line)

    with pytest.raises(QueryFileError, match="queries.jsonl, line 2: .*" + message):
        load_queries(path)


def test_an_id_used_twice_is_refused(tmp_path: Path) -> None:
    with pytest.raises(QueryFileError, match="line 2: the id en-001 is used twice"):
        load_queries(write(tmp_path, GOOD, GOOD))


def test_with_a_corpus_every_relevant_file_must_exist(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    (corpus / "work").mkdir(parents=True)
    (corpus / "work" / "invoice.docx").write_bytes(b"")
    path = write(tmp_path, GOOD)

    with pytest.raises(QueryFileError, match=r"not in the corpus: work/notes\.md"):
        load_queries(path, corpus=corpus)
    (corpus / "work" / "notes.md").write_text("", encoding="utf-8")
    assert len(load_queries(path, corpus=corpus)) == 1


def test_a_draft_may_have_ungraded_queries_but_keeps_every_other_rule(tmp_path: Path) -> None:
    """Drafts are what pooling starts from: questions written, answers not graded yet."""
    path = write(tmp_path, changed(relevant={}), changed(id="en-002", relevant={"a.txt": 1}))

    assert [query.relevant for query in load_queries(path, draft=True)] == [{}, {"a.txt": 1}]
    with pytest.raises(QueryFileError, match="needs at least one answer"):
        load_queries(path)
    with pytest.raises(QueryFileError, match="grades are 1 or 2"):
        load_queries(write(tmp_path, changed(relevant={"a.txt": 5})), draft=True)


def test_the_known_types_include_the_later_phases() -> None:
    assert {"cross_lingual", "image", "no_answer"} <= set(QUERY_TYPES)
