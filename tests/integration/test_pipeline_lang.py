"""Indexing stores each file's and chunk's language, found from its text (fake model)."""

from pathlib import Path

import pytest

from deepsearch.core.config import load_settings
from deepsearch.ingest.pipeline import index_folders
from deepsearch.models.fake import FakeEmbedder
from deepsearch.store.db import connect

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
# Hebrew share among letters: he/travel/bike-ride-western-galilee.md 1.0,
# en/tech/git-cheatsheet.md 0.0, mixed/tech/release-notes-v2.3.md 0.79 (between 0.2 and 0.8).
FILES = {
    "he": CORPUS / "he" / "travel" / "bike-ride-western-galilee.md",
    "en": CORPUS / "en" / "tech" / "git-cheatsheet.md",
    "mixed": CORPUS / "mixed" / "tech" / "release-notes-v2.3.md",
}


def test_file_and_chunk_languages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    for name, source in FILES.items():
        (docs / f"{name}.md").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    # A copy is stored without reading it again (ADR-016); it must get the language too.
    (docs / "copy-of-he.md").write_text(FILES["he"].read_text(encoding="utf-8"), encoding="utf-8")
    settings = load_settings()
    conn = connect(settings.storage.db_path)
    try:
        index_folders([docs], conn=conn, embedder=FakeEmbedder(64), settings=settings)
        for name in FILES:
            (file_lang,) = conn.execute(
                "SELECT lang FROM files WHERE path LIKE ?", (f"%{name}.md",)
            ).fetchone()
            chunk_langs = {
                row[0]
                for row in conn.execute(
                    "SELECT c.lang FROM chunks c JOIN files f ON f.content_id = c.content_id"
                    " WHERE f.path LIKE ?",
                    (f"%{name}.md",),
                )
            }
            assert file_lang == name
            assert chunk_langs == {name}
        (copy_lang,) = conn.execute(
            "SELECT lang FROM files WHERE path LIKE ?", ("%copy-of-he.md",)
        ).fetchone()
        assert copy_lang == "he"
    finally:
        conn.close()
