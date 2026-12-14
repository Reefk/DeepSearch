"""The Kol-Zchut benchmark loader, on a tiny made-up sample in the same format as the real files
(the real data is never in the repo: its paragraphs are CC BY-NC-SA 2.5)."""

import csv
import dataclasses
import hashlib
import io
import json
import urllib.request
from pathlib import Path

import pytest

from deepsearch.core.config import ChunkingSettings, ModelSettings, Settings
from deepsearch.eval import kolzchut
from deepsearch.eval.kolzchut import (
    Paragraph,
    first_copies,
    index_key,
    load_paragraphs,
    load_questions,
    merge_copies,
    prepare,
    queries_jsonl,
    unique_queries,
    write_corpus,
)
from deepsearch.eval.queries import EvalQuery, load_queries
from deepsearch.eval.report import load_result, write_report
from deepsearch.eval.runner import EvalResult, IndexFacts, QueryResult, summarize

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
    unique = load_queries(folder / "queries-unique.jsonl", corpus=folder / "corpus")
    assert [q.id for q in unique] == ["kz-0001", "kz-0002"]


def test_copies_point_to_the_first_paragraph_with_the_text(raw: Path) -> None:
    first = first_copies(load_paragraphs(raw / "corpus.json"))

    assert first["101/00001.txt"] == first["202/00003.txt"] == "101/00001.txt"  # the notice
    assert first["202/00002.txt"] == "202/00002.txt"


def test_an_answer_that_is_a_copy_becomes_its_first_copy() -> None:
    query = EvalQuery("kz-0001", "שאלה", "he", "paraphrase", "public", {"2/b": 2, "1/a": 2})

    [unique] = unique_queries([query], {"1/a": "1/a", "2/b": "1/a"})

    assert unique.relevant == {"1/a": 2}  # one answer, not two
    assert unique.query == query.query


def result_of(found: list[str], relevant: dict[str, int]) -> EvalResult:
    query = QueryResult(
        id="kz-0001",
        query="שאלה",
        lang="he",
        type="paraphrase",
        author="public",
        relevant=relevant,
        found=found,
        top_score=0.9,
        recall_5=0.0,
        recall_10=0.0,
        mrr_10=0.0,
        ndcg_10=0.0,
        latency_ms=5.0,
        ndcg_20=0.0,
    )
    summary = summarize([query])
    return EvalResult(
        name="kz",
        created="2026-01-02T03:04:05+00:00",
        model="fake",
        model_revision="1",
        vector_index="exact",
        search="semantic",
        chunking="400 tokens, 50 overlap",
        queries_file="queries.jsonl",
        corpus="corpus",
        index=IndexFacts(4, 4, 4, 1.0),
        overall=summary,
        by_lang={"he": summary},
        by_type={"paraphrase": summary},
        by_author={"public": summary},
        queries=[query],
    )


def test_a_run_is_scored_again_with_copies_merged() -> None:
    first = {"1/a": "1/a", "2/a": "1/a", "3/a": "1/a", "4/b": "4/b"}
    run = result_of(["1/a", "2/a", "3/a", "4/b"], {"4/b": 2})

    merged = merge_copies(run, first)

    [query] = merged.queries
    assert query.found == ["1/a", "4/b"]
    assert query.mrr_10 == merged.overall.mrr_10 == merged.by_lang["he"].mrr_10 == 0.5
    assert query.latency_ms == 5.0
    assert (merged.name, merged.queries_file) == ("kz-unique", "queries-unique.jsonl")


def test_a_copy_of_the_answer_is_the_answer() -> None:
    run = result_of(["1/a"], {"2/a": 2})

    assert merge_copies(run, {"1/a": "1/a", "2/a": "1/a"}).overall.ndcg_20 == 1.0


def test_a_saved_report_loads_as_the_result_it_came_from(tmp_path: Path) -> None:
    run = result_of(["1/a"], {"1/a": 2})

    json_path, _ = write_report(run, tmp_path)

    assert load_result(json_path) == run
    assert dataclasses.asdict(load_result(json_path)) == dataclasses.asdict(run)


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


def test_a_download_that_is_not_the_expected_file_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def web_page(*args: object, **kwargs: object) -> io.BytesIO:
        return io.BytesIO(b"<html>Too many users have downloaded this file</html>")

    monkeypatch.setattr(urllib.request, "urlopen", web_page)

    with pytest.raises(kolzchut.DownloadError, match=r"corpus\.json"):
        kolzchut.download(tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_a_download_with_the_right_checksum_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def file(*args: object, **kwargs: object) -> io.BytesIO:
        return io.BytesIO(b"data")

    monkeypatch.setattr(urllib.request, "urlopen", file)
    right = hashlib.sha256(b"data").hexdigest()
    monkeypatch.setattr(kolzchut, "SHA256", dict.fromkeys(kolzchut.FILES, right))

    kolzchut.download(tmp_path)

    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == {
        "corpus.json": b"data",
        "qa.csv": b"data",
    }


@pytest.mark.parametrize(
    "other",
    [
        Settings(models=ModelSettings(embedder="BAAI/bge-m3")),
        Settings(models=ModelSettings(backend="torch")),
        Settings(models=ModelSettings(onnx_file="onnx/model.onnx")),
        Settings(models=ModelSettings(dims=1024)),
        Settings(chunking=ChunkingSettings(max_tokens=256)),
        Settings(chunking=ChunkingSettings(overlap_tokens=20)),
        Settings(chunking=ChunkingSettings(max_chunks_per_file=None)),
    ],
)
def test_every_setting_the_vectors_depend_on_changes_the_index_key(other: Settings) -> None:
    assert index_key(other) != index_key(Settings())


def test_the_index_key_is_safe_for_the_actions_cache() -> None:
    key = index_key(Settings())

    assert "," not in key and "/" not in key and " " not in key
    assert "dims-512" in key  # the model's default size, not "None"
