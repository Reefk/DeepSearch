import pytest

from deepsearch.search.filtered import holds_phrase

TEXT = "The shed is locked;  three Green bicycles\nwith wicker baskets, and שלושה זוגות אופניים."


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("green bicycles with wicker baskets", True),
        ('"Three Green Bicycles"', True),  # quotes, capitals and line breaks don't matter
        ("שלושה זוגות אופניים", True),
        ("wicker bicycles baskets", False),  # the same words, another order
        ("green bicycles", False),  # too short to say much
        ("", False),
    ],
)
def test_a_phrase_is_found_word_for_word(query: str, found: bool) -> None:
    assert holds_phrase(TEXT, query) is found
