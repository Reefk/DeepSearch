"""Snippets (text/snippets.py): the part of a chunk that shows the query's words, marked through
the same normalizer as the keyword index."""

from hypothesis import given
from hypothesis import strategies as st

from deepsearch.text.normalize import get_normalizer
from deepsearch.text.snippets import ELLIPSIS, Snippet, make_snippet


def marked(snippet: Snippet) -> list[str]:
    return [snippet.text[start:end] for start, end in snippet.marks]


def test_words_are_marked_through_the_normalizer() -> None:
    snippet = make_snippet("Meet at the Café, invoice INV-2024-11 attached.", "cafe inv 2024")

    assert snippet.text == "Meet at the Café, invoice INV-2024-11 attached."
    assert marked(snippet) == ["Café", "INV-2024-11"]  # punctuation at the ends isn't marked


def test_case_and_accents_do_not_matter() -> None:
    assert marked(make_snippet("RÉSUMÉ and resume", "Resume")) == ["RÉSUMÉ", "resume"]


def test_a_short_text_is_shown_whole_on_one_line() -> None:
    snippet = make_snippet("Tomato soup\n\n  with basil.", "basil")

    assert snippet == Snippet("Tomato soup with basil.", ((17, 22),))


def test_without_a_match_the_snippet_is_the_start_of_the_text() -> None:
    text = " ".join(f"word{n}" for n in range(100))

    snippet = make_snippet(text, "volcano", limit=50)

    assert snippet.marks == ()
    assert snippet.text.endswith(ELLIPSIS)
    assert snippet.text.startswith("word0 word1 ")
    assert len(snippet.text) <= 50 + 1


def test_a_long_text_is_cut_around_the_match_with_some_context() -> None:
    text = " ".join(["filler"] * 200 + ["the", "budget", "review", "moved"] + ["filler"] * 200)

    snippet = make_snippet(text, "budget", limit=100)

    assert snippet.text.startswith(ELLIPSIS) and snippet.text.endswith(ELLIPSIS)
    assert marked(snippet) == ["budget"]
    assert not snippet.text[1:].startswith("budget")  # some words before the match
    assert len(snippet.text) <= 100 + 2


def test_the_window_with_the_most_different_query_words_wins() -> None:
    first = "budget " * 5
    later = "budget review Thursday"
    text = first + "filler " * 100 + later + " filler" * 100

    snippet = make_snippet(text, "budget review thursday", limit=80)

    assert set(marked(snippet)) == {"budget", "review", "Thursday"}


def test_other_scripts_are_kept_as_they_are() -> None:
    snippet = make_snippet("פגישה עם the budget team", "budget")

    assert snippet.text == "פגישה עם the budget team"
    assert marked(snippet) == ["budget"]


words = st.sampled_from(["budget", "Café", "INV-2024-11", "review,", "(note)", "שלום", "x", ""])


@given(st.lists(words, max_size=120), st.lists(words, max_size=4), st.integers(20, 300))
def test_snippets_stay_short_and_mark_only_matching_words(
    text_words: list[str], query_words: list[str], limit: int
) -> None:
    query = " ".join(query_words)
    normalizer = get_normalizer(None)
    wanted = set(normalizer.terms(query))

    snippet = make_snippet(" ".join(text_words), query, limit=limit)

    assert len(snippet.text) <= limit + 2 * len(ELLIPSIS)
    previous_end = 0
    for start, end in snippet.marks:
        assert previous_end <= start < end <= len(snippet.text)
        assert set(normalizer.terms(snippet.text[start:end])) & wanted
        previous_end = end
