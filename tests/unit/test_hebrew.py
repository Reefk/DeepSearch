"""Tests for the Hebrew normalizer: known cases, mixed text, the prefix rules, and property-based
checks (idempotence, niqqud robustness, no crash on any text)."""

import unicodedata
from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from deepsearch.models.hebrew_lemmas import pick_lemma
from deepsearch.text.hebrew import (
    MAX_PREFIX,
    MIN_STEM,
    NOT_PREFIXED,
    PREFIXES,
    HebrewNormalizer,
    fold,
    prefix_variants,
)

RULES = HebrewNormalizer("rules")
WHOLE = HebrewNormalizer("none")


def test_term_groups_keep_each_word_once_with_its_forms() -> None:
    groups = RULES.term_groups("ובבית ובבית INV-2024-11")
    (house,) = [group for group in groups if group[0] == "ובבית"]  # once, though written twice
    assert "בית" in house  # found when the index has "בית"
    assert ["inv202411"] in groups  # an identifier: whole, then its parts, each alone
    assert ["inv"] in groups


def test_without_prefix_rules_each_group_is_the_word_alone() -> None:
    assert WHOLE.term_groups("ובבית") == [["ובבית"]]
    assert RULES.term_groups("") == []


HEBREW_LETTERS = "אבגדהוזחטיכלמנסעפצקרשתךםןףץ"
NIQQUD = [chr(c) for c in range(0x05B0, 0x05BD)] + ["ֿ", "ׁ", "ׂ", "ׇ"]


def finds(query: str, text: str, normalizer: HebrewNormalizer = RULES) -> bool:
    """Whether keyword search would match: the query and the text share a word."""
    return bool(set(normalizer.terms(query)) & set(normalizer.terms(text)))


# ---------------------------------------------------------------- spelling


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("שָׁלוֹם", ["שלומ"]),  # niqqud off, final mem as a normal mem
        ("שלום", ["שלומ"]),
        ("ארץ ארצות", ["ארצ", "ארצות"]),  # final and normal tsadi agree
        ('צה"ל', ["צהל"]),  # gershayim typed as an ASCII quote
        ("צה״ל", ["צהל"]),  # ... or as the Hebrew mark
        ("ג'ירפה", ["גירפה"]),  # geresh typed as an apostrophe
        ("ג׳ירפה", ["גירפה"]),  # ... or as the Hebrew mark
        ("דו־שנתי", ["דושנתי", "דו", "שנתי"]),  # maqaf joins like a hyphen
        ("דו-שנתי", ["דושנתי", "דו", "שנתי"]),
        ("", []),
        ("ו", []),  # a lone prefix letter is no word
    ],
)
def test_hebrew_spelling(text: str, expected: list[str]) -> None:
    assert WHOLE.terms(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("דוח Q3 של INV-2024-11", ["דוח", "q3", "של", "inv202411", "inv", "2024", "11"]),
        ("Report INV-2024-11 café", ["report", "inv202411", "inv", "2024", "11", "cafe"]),
        ("שילמנו 5,400 ש״ח", ["שילמנו", "5", "400", "שח"]),  # a comma splits, as in English
        ("גרסה 2.3 של ה-API", ["גרסה", "23", "2", "3", "של", "הapi", "api"]),
    ],
)
def test_mixed_text_is_handled_word_by_word(text: str, expected: list[str]) -> None:
    assert WHOLE.terms(text) == expected


# ---------------------------------------------------------------- prefixes (option A)


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("בית", "ובבית"),  # ROADMAP Phase 5
        ("הלכתי", "וכשהלכתי"),  # ROADMAP Phase 5
        ("חוזה", "בחוזה"),
        ("בחוזה", "לחוזה"),  # both sides drop their prefix
        ("ספרים", "מהספרים"),
        ("סבלנות אין סופית", "הַסַּבְלָנוּת הָאֵין־סוֹפִית"),  # niqqud, prefix and maqaf at once
        ("ג'ירפות", "הג׳ירפות"),
    ],
)
def test_a_word_finds_its_prefixed_forms(query: str, text: str) -> None:
    assert finds(query, text)
    assert finds(text, query)  # symmetric


def test_without_prefix_rules_only_whole_words_match() -> None:
    assert not finds("בית", "ובבית", WHOLE)
    assert finds("ובבית", "ובבית", WHOLE)


def test_the_whole_word_comes_first_then_shorter_stems() -> None:
    assert RULES.terms("וכשהלכתי") == ["וכשהלכתי", "כשהלכתי", "שהלכתי", "הלכתי"]
    assert RULES.terms("ובבית") == ["ובבית", "בבית", "בית"]


@pytest.mark.parametrize("word", ["משה", "בית", "מים", "כלב", "שלום"])
def test_excepted_words_keep_their_first_letter(word: str) -> None:
    # "משה" is a name, not "from" + "שה"; "מים" is water, not "from" + "ים" (sea).
    assert RULES.terms(word) == WHOLE.terms(word)


def test_at_least_two_letters_remain() -> None:
    assert RULES.terms("של") == ["של"]  # "ש" + "ל" would leave one letter
    assert all(len(stem) >= MIN_STEM for stem in prefix_variants("והב"))


def test_the_prefixes_follow_hebrew_order() -> None:
    assert {"ו", "ה", "ב", "כ", "ל", "מ", "ש", "וכש", "מה", "שה", "ומה"} <= PREFIXES
    assert all(len(p) <= MAX_PREFIX for p in PREFIXES)
    # ו only comes first, and the article ה is never written after ב כ ל.
    assert not any("ו" in p[1:] for p in PREFIXES)
    assert not ({"בה", "כה", "לה"} & PREFIXES)


def test_the_exception_list_is_stored_in_folded_spelling() -> None:
    assert all(word == fold(word) for word in NOT_PREFIXED)


# ---------------------------------------------------------------- properties

hebrew_words = st.text(alphabet=HEBREW_LETTERS, min_size=1, max_size=12)
hebrew_text = st.lists(hebrew_words, max_size=8).map(" ".join)


@given(st.text())
def test_normalize_is_idempotent(text: str) -> None:
    once = RULES.normalize(text)
    assert RULES.normalize(once) == once


@given(st.text())
def test_any_text_gives_words_without_crashing(text: str) -> None:
    for word in RULES.terms(text):
        assert word
        assert " " not in word


@given(hebrew_text, st.data())
def test_niqqud_does_not_change_the_words(text: str, data: st.DataObject) -> None:
    # norm(with niqqud) == norm(without): points dropped anywhere after a letter.
    pointed = "".join(
        ch + "".join(data.draw(st.lists(st.sampled_from(NIQQUD), max_size=2))) if ch != " " else ch
        for ch in text
    )
    assert RULES.terms(pointed) == RULES.terms(text)
    assert RULES.normalize(pointed) == RULES.normalize(text)


@given(hebrew_text)
def test_index_and_query_get_the_same_words(text: str) -> None:
    # Symmetry: the same function on both sides, so a text always finds itself.
    words = RULES.terms(text)
    assert words == RULES.terms(text)
    assert all(word in words for word in WHOLE.terms(text))


@given(hebrew_words)
def test_every_variant_is_a_tail_of_the_word(word: str) -> None:
    folded = fold(unicodedata.normalize("NFC", word))
    for stem in prefix_variants(folded):
        assert folded.endswith(stem)
        assert len(stem) >= MIN_STEM
        assert folded[: len(folded) - len(stem)] in PREFIXES


# ---------------------------------------------------------------- lemmas (option B)


class FakeLemmatizer:
    """A lemma table instead of a model; records what it was asked."""

    def __init__(self, table: dict[str, str]) -> None:
        self.table = table
        self.asked: list[list[str]] = []

    def lemmas(self, words: Sequence[str]) -> list[str | None]:
        self.asked.append(list(words))
        return [self.table.get(word) for word in words]


def test_model_mode_adds_each_words_lemma() -> None:
    lemmatizer = FakeLemmatizer({"ובבתים": "בית", "הלכתי": "הלך"})
    normalizer = HebrewNormalizer("model", lemmatizer)

    assert normalizer.terms("ובבתים הלכתי invoice") == ["ובבתימ", "בית", "הלכתי", "הלכ", "invoice"]
    # The model reads the words as written: final letters kept, niqqud and English left out.
    assert lemmatizer.asked == [["ובבתים", "הלכתי"]]


def test_a_query_finds_a_text_through_their_shared_lemma() -> None:
    lemmatizer = FakeLemmatizer({"ובבתים": "בית", "הבית": "בית"})
    normalizer = HebrewNormalizer("model", lemmatizer)
    assert set(normalizer.terms("הבית")) & set(normalizer.terms("ובבתים")) == {"בית"}


def test_model_mode_and_only_it_needs_a_lemmatizer() -> None:
    with pytest.raises(ValueError, match="lemmatizer"):
        HebrewNormalizer("model")
    with pytest.raises(ValueError, match="lemmatizer"):
        HebrewNormalizer("rules", FakeLemmatizer({}))


@pytest.mark.parametrize(
    ("word", "candidates", "expected"),
    [
        ("בשנת", ["שנה", "שנת"], "שנה"),
        ("לימודיו", ["[BLANK]", "לימוד"], "לימוד"),  # special answers are skipped
        ("קישון", ["[BLANK]", "##ון", "ספר"], None),  # nothing related: no lemma
        ("ספרים", ["ספר"], "ספר"),
        ("אוהב", ["אהב"], "אהב"),  # one strong letter each is enough when that is all there is
    ],
)
def test_the_lemma_is_the_first_candidate_sharing_strong_letters(
    word: str, candidates: list[str], expected: str | None
) -> None:
    assert pick_lemma(word, candidates) == expected
