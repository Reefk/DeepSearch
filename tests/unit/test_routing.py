"""Query routing (search/routing.py): which queries hold a code, and the fusion each kind gets."""

import pytest

from deepsearch.search.fusion import Linear
from deepsearch.search.routing import (
    CODE,
    CROSS,
    PLAIN,
    Router,
    crosses_languages,
    kind,
    looks_like_code,
)


@pytest.mark.parametrize(
    "query",
    [
        "INV-2024-11",
        "invoice INV-2025-03",
        "error E35",
        "E3 error",
        "P60",
        "WPA3 setup",
        "release 2.18.3",  # a version
        "router address 192.168.1.1",
        "order_not_found",  # snake_case
        "git commit --amend",  # a command flag
        "--dry-run",
        "(QX7PLM)",  # punctuation around the code
        "booking RX-55812?",
        "חשבונית INV-HE-2025-07",  # a code in a Hebrew query
        "באג BUG-3307",
        "S4/S19-Max",
    ],
)
def test_codes_are_recognized(query: str) -> None:
    assert looks_like_code(query)
    assert kind(query) == CODE


@pytest.mark.parametrize(
    "query",
    [
        "the November invoice",
        "budget 2024",  # a plain number
        "e-mail from the bank",  # a hyphenated word
        "how to tune a piano",
        "U.S. tax return",
        "1.5 liters of water",  # a decimal, not a version
        "_private",  # an underscore at the edge only
        "--",  # dashes alone
        "שלום עולם 2024",
        "מסמך ה-PDF",  # Hebrew letters and Latin letters, no digits
        "",
    ],
)
def test_plain_queries_are_not_codes(query: str) -> None:
    assert not looks_like_code(query)
    assert kind(query) == PLAIN


def test_the_router_gives_each_kind_its_fusion() -> None:
    plain, code = Linear(weights={"words": 0.3}), Linear(weights={"words": 0.7})
    router = Router({PLAIN: plain, CODE: code})

    assert router.route("error E35").fusion is code
    assert router.route("error E35").kind == CODE
    assert router.route("an error").fusion is plain


def test_a_kind_without_its_own_fusion_uses_the_plain_one() -> None:
    plain = Linear(weights={"words": 0.3})
    assert Router({PLAIN: plain}).route("error E35").fusion is plain


def test_the_router_needs_a_plain_fusion() -> None:
    with pytest.raises(ValueError, match="plain"):
        Router({CODE: Linear()})


# --- cross-language (Phase 8) -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "passage"),
    [
        ("puppy vaccination schedule", "לוח החיסונים של הגור: בגיל שישה שבועות"),
        ("תקנון הספרייה", "Library rules: a late return costs a fine of one dollar a day."),
        ("ג'ירפה בגן החיות", "The giraffe enclosure opens at nine."),  # geresh in the query
    ],
)
def test_a_query_and_its_best_match_in_different_languages_cross(query: str, passage: str) -> None:
    assert crosses_languages(query, passage)
    assert kind(query, passage) == CROSS


@pytest.mark.parametrize(
    ("query", "passage"),
    [
        ("puppy vaccination", "The puppy gets its first vaccine at six weeks."),  # same language
        ("מרק עגבניות", "מרק עגבניות עם בזיליקום"),
        ("2024", "דוח שנתי 2024"),  # no letters in the query
        ("annual report", "2024 - 2025"),  # no letters in the passage
        ("Acme חשבונית", "Invoice from Acme for November"),  # a mixed query
        ("invoice", None),  # no match by meaning
    ],
)
def test_same_language_mixed_or_unknown_never_crosses(query: str, passage: str | None) -> None:
    assert not crosses_languages(query, passage)
    assert kind(query, passage) == PLAIN


def test_a_code_stays_a_code_even_across_languages() -> None:
    assert kind("שגיאה E35", "Error E35: the pump is blocked.") == CODE


def test_the_router_gives_a_cross_language_query_its_fusion() -> None:
    plain, cross = Linear(weights={"words": 0.3}), Linear(weights={"words": 0.15})
    router = Router({PLAIN: plain, CROSS: cross})

    route = router.route("תקנון הספרייה", "Library rules and fines")
    assert (route.kind, route.fusion) == (CROSS, cross)
    assert router.route("תקנון הספרייה").fusion is plain  # best match unknown
