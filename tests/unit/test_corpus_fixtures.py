"""The committed test corpora must match what their generator produces."""

import re
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from corpus_content import DOCUMENTS, PdfDoc, TextDoc
from corpus_content_he import GERESH, GERSHAYIM, HEBREW, MAQAF, MIXED
from generate_corpus import CORPORA, CORPUS_ROOT, generate

REGENERATE = "uv run python tests/fixtures/generate_corpus.py"
ALL_FILES = [(corpus, doc.name) for corpus, docs in CORPORA.items() for doc in docs]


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
    root = tmp_path_factory.mktemp("corpus")
    for corpus, documents in CORPORA.items():
        generate(root / corpus, documents)
    return root


def committed_files(corpus: str) -> list[str]:
    folder = CORPUS_ROOT / corpus
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_english_corpus_has_the_planned_size_and_formats() -> None:
    names = [doc.name for doc in DOCUMENTS]
    assert 95 <= len(names) <= 105
    assert len(set(names)) == len(names)
    assert {Path(name).suffix for name in names} == {".txt", ".md", ".docx", ".pdf"}


def test_hebrew_corpora_have_every_format() -> None:
    names = [doc.name for doc in [*HEBREW, *MIXED]]
    assert len(HEBREW) >= 20
    assert len(MIXED) >= 5
    assert len(set(names)) == len(names)
    assert {Path(name).suffix for name in names} == {".txt", ".md", ".docx", ".pdf"}


@pytest.mark.parametrize("corpus", list(CORPORA))
def test_committed_files_match_the_document_list(corpus: str) -> None:
    expected = sorted(doc.name for doc in CORPORA[corpus])
    assert committed_files(corpus) == expected, f"Run: {REGENERATE}"


@pytest.mark.parametrize(("corpus", "name"), ALL_FILES)
def test_committed_file_is_up_to_date(corpus: str, name: str, regenerated: Path) -> None:
    # Compare first, then assert on the bool: a pytest diff of two binary files is unreadable.
    up_to_date = comparable(CORPUS_ROOT / corpus / name) == comparable(regenerated / corpus / name)
    assert up_to_date, f"{corpus}/{name} is out of date. Run: {REGENERATE}"


def hebrew_text() -> str:
    """Every text of the Hebrew corpus, joined (DOCX tables left out: they repeat the body)."""
    parts: list[str] = []
    for doc in HEBREW:
        if isinstance(doc, TextDoc):
            parts.append(doc.text)
        elif isinstance(doc, PdfDoc):
            parts.extend(text for page in doc.pages for text in page)
        else:
            parts.extend(block for block in doc.blocks if isinstance(block, str))
    return "\n".join(parts)


@pytest.mark.parametrize(
    ("case", "pattern"),
    [
        ("niqqud", "[ְ-ּ]"),
        ("final letters", "[םןץףך]"),
        ("ASCII geresh", "[א-ת]'[א-ת]"),
        ("ASCII gershayim", '[א-ת]"[א-ת]'),
        ("Hebrew geresh or gershayim", f"[{GERESH}{GERSHAYIM}]"),
        ("maqaf", MAQAF),
        ("prefix combination", r"\bוכשה"),
        ("numbers inside Hebrew", "[א-ת] [0-9]+ [א-ת]"),
    ],
)
def test_hebrew_corpus_covers_the_hard_cases(case: str, pattern: str) -> None:
    assert re.search(pattern, hebrew_text()), f"no {case} in the Hebrew corpus"


def test_one_hebrew_text_file_is_windows_1255() -> None:
    legacy = [doc for doc in HEBREW if isinstance(doc, TextDoc) and doc.encoding == "cp1255"]
    assert len(legacy) == 1
    data = (CORPUS_ROOT / "he" / legacy[0].name).read_bytes()
    with pytest.raises(UnicodeDecodeError):
        data.decode("utf-8")


def test_hebrew_pdfs_store_text_in_reading_order_except_the_reversed_one() -> None:
    """The PDF's own text, before the extractor repairs anything (that is tested in
    ``test_extract_pdf.py``)."""
    pdfs = [doc for doc in HEBREW if isinstance(doc, PdfDoc)]
    assert sum(doc.reversed_hebrew for doc in pdfs) == 1
    for doc in pdfs:
        raw = raw_pdf_text(CORPUS_ROOT / "he" / doc.name)
        first = doc.pages[0][0]
        if doc.reversed_hebrew:
            assert first[::-1] in raw, doc.name
        else:
            assert first in raw, doc.name


def raw_pdf_text(path: Path) -> str:
    pdf = pdfium.PdfDocument(path.read_bytes())
    try:
        texts: list[str] = []
        for index in range(len(pdf)):
            page = pdf[index]
            textpage = page.get_textpage()
            texts.append(textpage.get_text_range())
            textpage.close()
            page.close()
    finally:
        pdf.close()
    return "\n".join(texts).replace("\r\n", "\n")
