"""Phase 5's end-to-end check in Hebrew: ``deepsearch index`` on the whole test corpus (English,
Hebrew and mixed files), then ``deepsearch search`` with a Hebrew question finds the right file in
the top 3. Each command is a separate process with the real model.

Runs on the CI model (multilingual-e5-small), which ranks all of these first. Questions across
languages need the shipped model: ``test_cli_search_cross_lingual.py`` (nightly).
"""

import re
from pathlib import Path

import pytest
from cli_process import TEST_MODEL, Finished, run_cli

pytestmark = pytest.mark.model

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
OFFLINE = {"HF_HUB_OFFLINE": "1", **TEST_MODEL}


@pytest.fixture(scope="module")
def workdir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("cli-he")


@pytest.fixture(scope="module")
def indexed(workdir: Path) -> Finished:
    return run_cli("index", str(CORPUS), cwd=workdir, env=OFFLINE)


def test_index_succeeds(indexed: Finished) -> None:
    assert indexed.code == 0, indexed.stderr


@pytest.mark.parametrize(
    ("query", "answer"),
    [
        # Questions from eval/queries/fixture-he.jsonl (id in the comment).
        # he-003: found thanks to meaning; no word is shared with the file name.
        ("מרק סמיך מקטניות לימים קרים", "מרק-עדשים.txt"),
        # he-012: keyword search with prefixes ("בהחזרת" vs "החזרת"), in a Hebrew PDF.
        ("קנס על איחור בהחזרת ספרים", "תקנון-הספרייה.pdf"),
        # he-014: mixed Hebrew and English, the code only in the file's text.
        ("תקלה TKT-8841", "פרוטוקול-ישיבת-צוות-מרץ.txt"),
        # he-017: a Hebrew file name.
        ("שיעור גיטרה", "שיעור-גיטרה-ראשון.txt"),
    ],
)
def test_hebrew_search_finds_the_file_in_the_top_3(
    indexed: Finished, workdir: Path, query: str, answer: str
) -> None:
    result = run_cli("search", query, "--top", "3", cwd=workdir, env=OFFLINE)

    assert result.code == 0, result.stderr
    names = re.findall(r"^ ?\d+\. (.+?)  ", result.stdout, re.MULTILINE)
    assert len(names) == 3, result.stdout
    assert answer in names, result.stdout
