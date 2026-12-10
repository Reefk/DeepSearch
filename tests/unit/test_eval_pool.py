"""Pooling and the grading sheet (``eval/pool.py``)."""

from pathlib import Path

import pytest

from deepsearch.eval.pool import (
    NOTHING,
    Hit,
    Marks,
    SheetError,
    apply_marks,
    dump_queries,
    marks_from_queries,
    merge,
    read_sheet,
    write_sheet,
)
from deepsearch.eval.queries import EvalQuery, load_queries


def query(query_id: str, relevant: dict[str, int] | None = None, **fields: str) -> EvalQuery:
    return EvalQuery(
        id=query_id,
        query=fields.get("query", f"question {query_id}"),
        lang="en",
        type=fields.get("type", "paraphrase"),  # type: ignore[arg-type]
        author="owner",
        relevant=relevant or {},
    )


Q1, Q2 = query("en-001"), query("en-002")


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    for name in ("a.txt", "b.txt", "c.txt", "notes/(1) d.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("text", encoding="utf-8")
    return tmp_path


# --- merging the methods' results -------------------------------------------------------------


def test_each_file_appears_once_with_every_method_that_found_it_best_rank_first() -> None:
    runs = {
        "e5": {"en-001": [Hit("a.txt", "from e5"), Hit("b.txt", "b by e5")]},
        "arctic": {"en-001": [Hit("c.txt", "c"), Hit("a.txt", "from arctic")]},
    }

    [a, c, b] = merge([Q1], runs)["en-001"]

    assert (a.path, a.found, a.snippet) == ("a.txt", [("e5", 1), ("arctic", 2)], "from e5")
    assert (c.path, c.found) == ("c.txt", [("arctic", 1)])  # rank 1 too: a.txt first by path
    assert (b.path, b.found) == ("b.txt", [("e5", 2)])


def test_the_snippet_comes_from_the_method_that_ranked_the_file_highest() -> None:
    runs = {
        "e5": {"en-001": [Hit("b.txt", "b"), Hit("a.txt", "e5's chunk")]},
        "arctic": {"en-001": [Hit("a.txt", "arctic's chunk")]},
    }

    [a, _] = merge([Q1], runs)["en-001"]

    assert a.snippet == "arctic's chunk"


def test_a_snippet_is_one_short_line() -> None:
    runs = {"e5": {"en-001": [Hit("a.txt", "word\n\n  " * 200)]}}

    [a] = merge([Q1], runs)["en-001"]

    assert "\n" not in a.snippet and "  " not in a.snippet
    assert len(a.snippet) == 240 and a.snippet.endswith("…")


def test_a_query_no_method_answered_has_an_empty_pool() -> None:
    assert merge([Q1, Q2], {"e5": {"en-001": [Hit("a.txt", "a")]}})["en-002"] == []


def test_a_snippet_drops_the_files_own_title_marks_but_keeps_other_hashes() -> None:
    text = "# Plan\n\n## Costs and the #1 issue C# fixes"

    pools = merge([Q1], {"e5": {"en-001": [Hit("a.md", text)]}})

    assert pools["en-001"][0].snippet == "Plan Costs and the #1 issue C# fixes"


# --- the sheet ---------------------------------------------------------------------------------


def sheet(marks: dict[str, Marks] | None = None) -> str:
    runs = {
        "e5": {"en-001": [Hit("a.txt", "alpha"), Hit("notes/(1) d.md", "delta")]},
        "arctic": {"en-001": [Hit("a.txt", "alpha")], "en-002": [Hit("b.txt", "beta")]},
    }
    pools = merge([Q1, Q2], runs)
    return write_sheet(
        [Q1, Q2], pools, methods=["e5", "arctic"], top=10, queries_file="q.jsonl", marks=marks
    )


def test_the_sheet_lists_each_query_with_its_pool_ungraded() -> None:
    text = sheet()

    assert "(e5, arctic; top 10 each)" in text
    assert (
        "## Question en-001: question en-001\n\n"
        "**Answer:** not marked yet. Find it below and mark it 2.\n\n"
        "- [ ] Nothing here answers it\n"
    ) in text
    assert "- [ ] `a.txt`\n  Found by: e5 #1, arctic #1\n  > alpha\n" in text
    assert "- [ ] `notes/(1) d.md`\n  Found by: e5 #2\n  > delta\n" in text
    assert read_sheet(text) == {"en-001": Marks({}), "en-002": Marks({})}


def test_grades_given_before_are_filled_in_even_for_files_not_found_this_time() -> None:
    text = sheet({"en-001": Marks({"a.txt": 2, "c.txt": 1}), "en-002": Marks({}, nothing=True)})

    assert "**Answer:** `a.txt`\n" in text
    assert "- [2] `a.txt`\n  Found by: e5 #1, arctic #1" in text
    # No method found it this time: kept, without a snippet.
    assert "- [1] `c.txt`\n  Found by: no method (not in any top 10)\n" in text
    assert "**Answer:** nothing in the folder answers it.\n\n- [x] Nothing here answers it" in text
    assert read_sheet(text) == {
        "en-001": Marks({"a.txt": 2, "c.txt": 1}),
        "en-002": Marks({}, nothing=True),
    }


def test_marked_files_come_first_the_answers_before_the_partly_relevant() -> None:
    text = sheet({"en-001": Marks({"notes/(1) d.md": 2, "c.txt": 1})})
    first = text[text.index("## Question en-001") : text.index("## Question en-002")]

    order = [first.index(f"`{path}`\n") for path in ("notes/(1) d.md", "c.txt", "a.txt")]
    assert order == sorted(order)


def test_marks_are_read_with_spaces_and_capitals_and_zero_means_not_relevant() -> None:
    text = sheet().replace("- [ ] `a.txt`", "- [ 2 ] `a.txt`")
    text = text.replace("- [ ] `notes", "- [0] `notes")
    text = text.replace(f"- [ ] {NOTHING}\n- [ ] `b.txt`", f"- [X] {NOTHING}\n- [ ] `b.txt`")

    assert read_sheet(text) == {
        "en-001": Marks({"a.txt": 2}),
        "en-002": Marks({}, nothing=True),
    }


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("- [ ] `a.txt`", "- [3] `a.txt`", r"line \d+: a grade is 2, 1 or empty, got \[3\]"),
        ("- [ ] `a.txt`", "- [ ] a.txt", r"line \d+: expected a file path between backticks"),
        (f"- [ ] {NOTHING}", f"- [2] {NOTHING}", r"line \d+: put x or nothing"),
        ("## Question en-002:", "## Question en-001:", r"line \d+: en-001 appears twice"),
    ],
)
def test_a_mistake_in_the_sheet_names_its_line(old: str, new: str, message: str) -> None:
    with pytest.raises(SheetError, match=message):
        read_sheet(sheet().replace(old, new, 1))


def test_nothing_answers_and_a_grade_together_are_refused() -> None:
    text = sheet().replace(f"- [ ] {NOTHING}", f"- [x] {NOTHING}", 1)
    text = text.replace("- [ ] `a.txt`", "- [2] `a.txt`")

    with pytest.raises(SheetError, match="en-001: marked 'Nothing here answers it', but"):
        read_sheet(text)


def test_a_path_with_a_backtick_cant_go_in_the_sheet() -> None:
    pools = merge([Q1], {"e5": {"en-001": [Hit("odd`name.txt", "x")]}})

    with pytest.raises(SheetError, match="backtick"):
        write_sheet([Q1], pools, methods=["e5"], top=10, queries_file="q.jsonl")


# --- writing the grades back -------------------------------------------------------------------


def test_grades_and_no_answers_are_written_into_the_queries(corpus: Path) -> None:
    marks = {"en-001": Marks({"a.txt": 2, "b.txt": 1}), "en-002": Marks({}, nothing=True)}

    graded = apply_marks([Q1, Q2], marks, corpus=corpus)

    assert graded[0].relevant == {"a.txt": 2, "b.txt": 1} and graded[0].type == "paraphrase"
    assert graded[1].relevant == {} and graded[1].type == "no_answer"


def test_a_query_left_ungraded_stops_the_whole_save(corpus: Path) -> None:
    marks = {"en-001": Marks({"a.txt": 1}), "en-002": Marks({})}  # 1 alone isn't an answer

    with pytest.raises(SheetError, match=r"no answer .* en-001, en-002\. Nothing was saved"):
        apply_marks([Q1, Q2], marks, corpus=corpus)


def test_the_sheet_has_the_final_word_on_a_query_it_lists(corpus: Path) -> None:
    graded_before = query("en-001", {"a.txt": 2})

    with pytest.raises(SheetError, match="en-001"):  # its grade was erased in the sheet
        apply_marks([graded_before], {"en-001": Marks({})}, corpus=corpus)
    assert apply_marks([graded_before], {}, corpus=corpus) == [graded_before]  # not listed


def test_a_graded_file_must_be_in_the_corpus(corpus: Path) -> None:
    with pytest.raises(SheetError, match=r"en-001: not in the corpus: gone\.txt"):
        apply_marks([Q1], {"en-001": Marks({"gone.txt": 2})}, corpus=corpus)


def test_a_query_the_queries_file_doesnt_have_is_refused(corpus: Path) -> None:
    with pytest.raises(SheetError, match="en-009"):
        apply_marks([Q1], {"en-001": Marks({"a.txt": 2}), "en-009": Marks({})}, corpus=corpus)


def test_a_no_answer_query_with_grades_must_change_type_first(corpus: Path) -> None:
    none = query("en-001", type="no_answer")

    with pytest.raises(SheetError, match="change its type"):
        apply_marks([none], {"en-001": Marks({"a.txt": 2})}, corpus=corpus)


def test_grades_in_the_queries_file_become_marks() -> None:
    queries = [query("en-001", {"a.txt": 2}), query("en-002", type="no_answer"), query("en-003")]

    assert marks_from_queries(queries) == {
        "en-001": Marks({"a.txt": 2}),
        "en-002": Marks({}, nothing=True),
    }


def test_the_saved_queries_load_again_unchanged(corpus: Path, tmp_path: Path) -> None:
    graded = [
        query("en-001", {"a.txt": 2}, query="מסמך על תקציב"),
        query("en-002", type="no_answer"),
    ]
    path = tmp_path / "q.jsonl"
    path.write_text(dump_queries(graded), encoding="utf-8")

    assert load_queries(path, corpus=corpus) == graded
    assert "מסמך" in path.read_text(encoding="utf-8")  # kept readable, not \\u escapes
