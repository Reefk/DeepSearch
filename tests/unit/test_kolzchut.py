"""The Kol-Zchut benchmark loader, on a tiny made-up sample in the same format as the real files
(the real data is never in the repo: its paragraphs are CC BY-NC-SA 2.5)."""

import csv
import json
import urllib.request
from pathlib import Path

import pytest

from deepsearch.eval import kolzchut
from deepsearch.eval.kolzchut import (
    Paragraph,
    load_paragraphs,
    load_questions,
    prepare,
    queries_jsonl,
    write_corpus,
)
from deepsearch.eval.queries import EvalQuery, load_queries

NOTICE = "המידע באתר אינו מהווה ייעוץ משפטי."
"""A boilerplate paragraph, on two pages: only the page a question names makes it the answer."""

ROWS = [  # (page, text)
    (101, "דמי אבטלה משולמים למי שעבד לפחות 12 חודשים."),
    (101, NOTICE),
    (202, "הנחה בארנונה ניתנת לאזרחים ותיקים."),
    (202, NOTICE),
]
QUESTIONS = [  # (question, paragraph, doc_id)
    ("מי זכאי לדמי אבטלה?", "דמי אבטלה משולמים למי שעבד לפחות  12 חודשים.", "101"),
    ("מי זכאי לדמי אבטלה?", NOTICE, "101"),  # the same question again: a second answer
    ("האם יש הנחה בארנונה?", "הנחה בארנונה\nניתנת לאזרחים ותיקים.", "202"),
    ("שאלה שאין לה פסקה", "פסקה שלא קיימת בקורפוס.", "303"),
]


def write_sample(raw: Path) -> None:
    """The two files as the benchmark has them: columns of row -> value, and a CSV of pairs."""
    raw.mkdir(parents=True)
    rows = {str(n): row for n, row in enumerate(ROWS)}
    columns = {
        "doc_id": {n: page for n, (page, _) in rows.items()},
        "title": {n: f"page {page}" for n, (page, _) in rows.items()},
        "content": {n: text for n, (_, text) in rows.items()},
        "license": "Creative Commons BY-NC-SA 2.5",
        "link": {n: f"https://example.org/{page}" for n, (page, _) in rows.items()},
    }
    (raw / "corpus.json").write_text(json.dumps(columns), encoding="utf-8")
    with (raw / "qa.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["question", "paragraph", "link", "doc_id"])
        for question, paragraph, page in QUESTIONS:
            writer.writerow([question, paragraph, f"https://example.org/{page}", page])


@pytest.fixture
def raw(tmp_path: Path) -> Path:
    folder = tmp_path / "kolzchut" / "raw"
    write_sample(folder)
    return folder


def test_paragraphs_are_read_from_the_columns(raw: Path) -> None:
    paragraphs = load_paragraphs(raw / "corpus.json")

    assert paragraphs[0] == Paragraph(0, "101", ROWS[0][1])
    assert [p.path for p in paragraphs] == [
        "101/00000.txt",
        "101/00001.txt",
        "202/00002.txt",
        "202/00003.txt",
    ]


def test_questions_are_grouped_and_matched_by_page_and_text(raw: Path) -> None:
    queries, unmatched = load_questions(raw / "qa.csv", load_paragraphs(raw / "corpus.json"))

    assert [(q.id, q.query) for q in queries] == [
        ("kz-0001", "מי זכאי לדמי אבטלה?"),
        ("kz-0002", "האם יש הנחה בארנונה?"),
    ]
    # Both answers of the repeated question; the notice only on the page the question names;
    # spaces and line breaks don't have to agree between the two files.
    assert queries[0].relevant == {"101/00000.txt": 2, "101/00001.txt": 2}
    assert queries[1].relevant == {"202/00002.txt": 2}
    assert unmatched == 1
    assert {(q.lang, q.type, q.author) for q in queries} == {("he", "paraphrase", "public")}


def test_prepare_writes_a_corpus_and_queries_that_eval_reads(raw: Path) -> None:
    folder = raw.parent

    done = prepare(folder)  # the files are there, so nothing is downloaded

    assert (done.paragraphs, done.queries, done.unmatched) == (4, 2, 1)
    assert (folder / "corpus" / "101" / "00000.txt").read_text(encoding="utf-8") == ROWS[0][1]
    queries = load_queries(folder / "queries.jsonl", corpus=folder / "corpus")
    assert [q.id for q in queries] == ["kz-0001", "kz-0002"]


def test_writing_the_corpus_again_leaves_unchanged_files_alone(tmp_path: Path) -> None:
    paragraph = Paragraph(7, "101", "טקסט")
    write_corpus([paragraph], tmp_path)
    target = tmp_path / paragraph.path
    before = target.stat().st_mtime_ns

    write_corpus([paragraph], tmp_path)

    assert target.stat().st_mtime_ns == before


def test_queries_keep_hebrew_readable_in_the_file() -> None:
    query = EvalQuery("kz-0001", "שאלה", "he", "paraphrase", "public", {"1/00001.txt": 2})

    text = queries_jsonl([query])

    assert "שאלה" in text  # not ש... escapes
    assert text.endswith("\n")


def test_download_skips_files_that_are_there(raw: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("downloaded a file that was already there")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)

    kolzchut.download(raw)
