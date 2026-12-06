"""The committed English test corpus must match what its generator produces."""

import zipfile
from pathlib import Path

import pytest
from corpus_content import DOCUMENTS
from generate_corpus import DEFAULT_OUT, generate

COMMITTED = DEFAULT_OUT
REGENERATE = "uv run python tests/fixtures/generate_corpus.py"


def comparable(path: Path) -> bytes | list[tuple[str, bytes]]:
    """The file's bytes, or for a DOCX its unzipped parts.

    Deflate output can differ between zlib builds (Windows vs. Linux Python), so two DOCX files
    with the same parts may still differ byte for byte.
    """
    if path.suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            return [(name, archive.read(name)) for name in archive.namelist()]
    return path.read_bytes()


@pytest.fixture(scope="module")
def regenerated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out_dir = tmp_path_factory.mktemp("corpus")
    generate(out_dir)
    return out_dir


def committed_files() -> list[str]:
    return sorted(p.relative_to(COMMITTED).as_posix() for p in COMMITTED.rglob("*") if p.is_file())


def test_corpus_has_the_planned_size_and_formats() -> None:
    names = [doc.name for doc in DOCUMENTS]
    assert 95 <= len(names) <= 105
    assert len(set(names)) == len(names)
    assert {Path(name).suffix for name in names} == {".txt", ".md", ".docx", ".pdf"}


def test_committed_files_match_the_document_list() -> None:
    assert committed_files() == sorted(doc.name for doc in DOCUMENTS), f"Run: {REGENERATE}"


@pytest.mark.parametrize("name", [doc.name for doc in DOCUMENTS])
def test_committed_file_is_up_to_date(name: str, regenerated: Path) -> None:
    # Compare first, then assert on the bool: a pytest diff of two binary files is unreadable.
    up_to_date = comparable(COMMITTED / name) == comparable(regenerated / name)
    assert up_to_date, f"{name} is out of date. Run: {REGENERATE}"
