"""File name and folder as words for the first chunk (owner's addition, Phase 1)."""

from pathlib import PurePosixPath, PureWindowsPath

import pytest

from deepsearch.text.names import MAX_FOLDERS, bare_name, clean_name, name_and_folder, name_words

MAQAF = "\N{HEBREW PUNCTUATION MAQAF}"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("quarterly_report-final", "quarterly report final"),
        ("QuarterlyReport", "Quarterly Report"),
        ("myHTTPServer", "my HTTP Server"),
        ("PDFsAndDocs", "PDFs And Docs"),
        ("IMG_2034", "IMG 2034"),
        ("python-3.12-notes", "python 3.12 notes"),  # a dot inside a number stays
        ("report.v2.final", "report v2 final"),
        ("  spaced__out--name ", "spaced out name"),
        ("résuméFinal", "résumé Final"),  # case rules work beyond ASCII
        ("ÉcoleNormale", "École Normale"),
        ("דוח_רבעוני-2024", "דוח רבעוני 2024"),  # Hebrew has no case: only separators change
        (f"בית{MAQAF}ספר", "בית ספר"),
        ("", ""),
        ("___", ""),
    ],
)
def test_clean_name(name: str, expected: str) -> None:
    assert clean_name(name) == expected


def test_a_file_directly_in_the_indexed_folder_gets_only_its_name() -> None:
    root = PureWindowsPath(r"C:\Users\me\Documents")
    assert name_and_folder(root / "Q3_budget-final.pdf", root) == "Q3 budget final"


def test_the_folder_inside_the_indexed_folder_is_added() -> None:
    root = PureWindowsPath(r"C:\Users\me\Documents")
    path = root / "Finance" / "tax_docs" / "Q3_budget.pdf"
    assert name_and_folder(path, root) == "Q3 budget (Finance / tax docs)"


def test_only_the_closest_folders_are_kept() -> None:
    root = PurePosixPath("/home/me")
    folders = ["a1", "b2", "c3", "d4", "e5", "f6"]
    path = root.joinpath(*folders, "notes.md")
    assert name_and_folder(path, root) == f"notes ({' / '.join(folders[-MAX_FOLDERS:])})"


def test_hebrew_folders_and_names() -> None:
    root = PureWindowsPath(r"D:\מסמכים")
    path = root / "כספים" / "דוח_שנתי.docx"
    assert name_and_folder(path, root) == "דוח שנתי (כספים)"


def test_windows_paths_match_the_root_whatever_the_case() -> None:
    root = PureWindowsPath(r"C:\Users\Me\Documents")
    path = PureWindowsPath(r"c:\users\me\documents\Work\plan.txt")
    assert name_and_folder(path, root) == "plan (Work)"


def test_only_the_last_extension_is_dropped() -> None:
    root = PurePosixPath("/data")
    assert name_and_folder(root / "backup.tar.gz", root) == "backup tar"


def test_a_name_with_no_words_falls_back_to_the_folder() -> None:
    root = PurePosixPath("/data")
    assert name_and_folder(root / "Receipts" / "___.pdf", root) == "Receipts"


def test_a_path_outside_the_root_gets_only_its_name() -> None:
    assert (
        name_and_folder(PurePosixPath("/elsewhere/x/my_file.txt"), PurePosixPath("/data"))
        == "my file"
    )


# --- the name index's text (Phase 3) -------------------------------------------------------------


def test_name_words_hold_the_name_extension_and_closest_folders() -> None:
    path = PurePosixPath("/home/me/Docs/Finance/Q3_budget-final.xlsx")

    assert name_words(path) == "Q3 budget final xlsx Docs Finance"


def test_name_words_leave_out_the_drive() -> None:
    assert name_words(PureWindowsPath("C:/report.pdf")) == "report pdf"
    assert name_words(PureWindowsPath("C:/Work/report.pdf")) == "report pdf Work"


def test_the_bare_name_has_no_extension() -> None:
    assert bare_name(PurePosixPath("/x/myBudget_2024.final.pdf")) == "my Budget 2024 final"
