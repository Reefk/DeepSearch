"""The pre-commit check that keeps private things out of git (scripts/check_private.py). The
private words here are made up; the real list lives only on the owner's PC."""

from pathlib import Path

import pytest
from check_private import load_words, main, problems

WORDS = ["jdoe", "\\פרטי\\"]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_a_clean_file_passes(repo: Path) -> None:
    (repo / "notes.md").write_text("Hybrid search combines meaning and words.", encoding="utf-8")

    assert problems(["notes.md"], WORDS) == []


def test_a_private_word_in_the_text_is_found_with_its_line(repo: Path) -> None:
    (repo / "config.md").write_text("vault:\n  C:\\Users\\JDoe\\notes\n", encoding="utf-8")

    found = problems(["config.md"], WORDS)

    assert found == ["config.md: line 2 contains a private word ('jdoe')"]


def test_a_hebrew_folder_name_is_found_but_not_a_longer_word(repo: Path) -> None:
    (repo / "private.py").write_text("PATH = 'D:\\x\\פרטי\\a.txt'", encoding="utf-8")
    (repo / "other.py").write_text("PATH = 'D:\\x\\פרטיות'", encoding="utf-8")

    assert len(problems(["private.py"], WORDS)) == 1
    assert problems(["other.py"], WORDS) == []


def test_a_private_word_in_the_path_is_found(repo: Path) -> None:
    (repo / "jdoe-notes.txt").write_text("nothing here", encoding="utf-8")

    assert problems(["jdoe-notes.txt"], WORDS) == [
        "jdoe-notes.txt: its path contains a private word ('jdoe')"
    ]


def test_pictures_are_searched_too(repo: Path) -> None:
    (repo / "shot.png").write_bytes(b"\x89PNG\r\n" + "C:\\Users\\jdoe".encode("utf-16-le"))

    assert problems(["shot.png"], WORDS) == ["shot.png: contains a private word ('jdoe') in UTF-16"]


@pytest.mark.parametrize(
    "path",
    [
        "eval/private/queries.jsonl",
        "data/deepsearch.db",
        "index.db",
        "vectors.usearch",
        ".env",
        "models/model.onnx",
        ".private-words",
        "notes/obsidian-vault/Log.md",
    ],
)
def test_private_kinds_of_file_are_refused_whatever_they_hold(repo: Path, path: str) -> None:
    assert problems([path], []) == [f"{path}: this kind of file is private and never committed"]


def test_the_word_list_skips_comments_and_blank_lines(repo: Path) -> None:
    (repo / ".private-words").write_text(
        "# my words\njdoe  # user name\n\n  someone@example.com\n", encoding="utf-8"
    )

    assert load_words(repo / ".private-words") == ["jdoe", "someone@example.com"]


def test_main_refuses_the_commit_and_says_why(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".private-words").write_text("jdoe\n", encoding="utf-8")
    (repo / "a.md").write_text("by jdoe", encoding="utf-8")

    code = main(["a.md"], repo / ".private-words")

    assert code == 1
    assert "commit refused" in capsys.readouterr().err


def test_without_a_word_list_only_file_kinds_are_checked(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "a.md").write_text("by jdoe", encoding="utf-8")

    assert main(["a.md"], repo / "missing") == 0
    assert "only private file kinds" in capsys.readouterr().err
    assert main(["index.db"], repo / "missing") == 1
