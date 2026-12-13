"""The search page's helpers: marked text, folder paths for mixed Hebrew/English, sizes and type
groups (``deepsearch.ui.pages``)."""

import pytest

from deepsearch.api.schemas import Mark
from deepsearch.ui.pages import TYPE_GROUPS, folder_html, human_size, segments, type_group


def marks(*spans: tuple[int, int]) -> list[Mark]:
    return [Mark(start=a, end=b) for a, b in spans]


def test_segments_cut_the_text_at_the_marks() -> None:
    assert segments("simmer tomatoes slowly", marks((7, 15))) == [
        ("simmer ", False),
        ("tomatoes", True),
        (" slowly", False),
    ]


def test_segments_without_marks_is_the_whole_text() -> None:
    assert segments("plain", []) == [("plain", False)]
    assert segments("", []) == []


def test_segments_take_marks_in_any_order_and_clip_overlaps_and_overruns() -> None:
    text = "abcdefghij"
    assert segments(text, marks((6, 8), (0, 2), (1, 4), (9, 50))) == [
        ("ab", True),
        ("cd", True),  # the overlapping mark continues where the first one ended
        ("ef", False),
        ("gh", True),
        ("i", False),
        ("j", True),
    ]


def test_segments_keep_hebrew_and_marks_at_the_ends() -> None:
    assert segments("שלום עולם", marks((0, 4), (5, 9))) == [
        ("שלום", True),
        (" ", False),
        ("עולם", True),
    ]


def test_a_folder_path_keeps_its_order_with_hebrew_names() -> None:
    html = folder_html("C:\\Users\\me\\ריף\\פרוייקטים")

    assert html == (
        '<span class="path" dir="ltr"><bdi>C:</bdi>\\<bdi>Users</bdi>\\<bdi>me</bdi>\\'
        "<bdi>ריף</bdi>\\<bdi>פרוייקטים</bdi></span>"
    )


def test_a_posix_folder_path_keeps_its_leading_slash() -> None:
    assert folder_html("/home/me") == (
        '<span class="path" dir="ltr">/<bdi>home</bdi>/<bdi>me</bdi></span>'
    )


def test_a_folder_name_is_escaped() -> None:
    html = folder_html("/data/<b>&co")

    assert "<bdi>&lt;b&gt;&amp;co</bdi>" in html
    assert "<b>" not in html


@pytest.mark.parametrize(
    ("size", "expected"),
    [(0, "0 bytes"), (994, "994 bytes"), (2_970, "2.9 KB"), (5 * 1024**2, "5.0 MB")],
)
def test_human_size(size: int, expected: str) -> None:
    assert human_size(size) == expected


def test_human_size_stops_at_gigabytes() -> None:
    assert human_size(3 * 1024**4) == "3,072.0 GB"


def test_type_group_by_extension_any_case() -> None:
    assert type_group("pdf") == "pdf"
    assert type_group("DOCX") == "documents"
    assert type_group("jpg") == "images"
    assert type_group("zip") == "other"
    assert type_group("") == "other"


@pytest.mark.parametrize("group", list(TYPE_GROUPS))
def test_every_type_group_fits_the_services_limit(group: str) -> None:
    _, extensions = TYPE_GROUPS[group]
    assert 1 <= len(extensions) <= 20  # SearchRequest.types takes at most 20
    assert len(set(extensions)) == len(extensions)
