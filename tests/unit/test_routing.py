"""Query routing (search/routing.py): which queries hold a code, and the fusion each kind gets."""

import pytest

from deepsearch.search.fusion import Linear
from deepsearch.search.routing import CODE, PLAIN, Router, kind, looks_like_code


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
