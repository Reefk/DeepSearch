"""Phase 5's end-to-end check across languages: a Hebrew question finds an English file and an
English question finds a Hebrew file, in the top 3, through ``deepsearch index`` and
``deepsearch search`` as separate processes.

Uses the model DeepSearch ships with (ADR-005: snowflake-arctic-embed-l-v2.0, int8 ONNX), not the
CI model: e5-small puts at most 2 of the 8 cross-language questions in the top 3, both at rank 3
(measured 2026-12-15), so a test on it would only check that model's luck. Arctic ranks the
questions below first. The model is a 544 MB download, so this runs in the nightly workflow
(``slow``), not on every push (owner's decision, 2026-12-15).
"""

import re
from pathlib import Path

import pytest
from cli_process import Finished, run_cli

pytestmark = [pytest.mark.model, pytest.mark.slow]

CORPUS = Path(__file__).parents[1] / "fixtures" / "corpus"
SHIPPED_MODEL = {"DEEPSEARCH_MODELS__EMBEDDER": "Snowflake/snowflake-arctic-embed-l-v2.0"}
OFFLINE = {"HF_HUB_OFFLINE": "1", **SHIPPED_MODEL}


@pytest.fixture(scope="module")
def workdir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("cli-cross")


@pytest.fixture(scope="module")
def indexed(workdir: Path) -> Finished:
    return run_cli("index", str(CORPUS), cwd=workdir, env=OFFLINE)


def test_index_succeeds(indexed: Finished) -> None:
    assert indexed.code == 0, indexed.stderr


@pytest.mark.parametrize(
    ("query", "answer"),
    [
        # Questions from eval/queries/fixture-he.jsonl (id in the comment).
        # Hebrew question -> English file.
        ("פוליסת ביטוח לרכב", "car-insurance-policy.pdf"),  # he-022
        ("מסלול טיול ברכב באיסלנד", "iceland-road-trip-itinerary.md"),  # he-023
        # English question -> Hebrew file.
        ("library rules late return fine", "תקנון-הספרייה.pdf"),  # he-027
        ("puppy vaccination schedule", "טיפול-בגור-כלבים.txt"),  # he-028
    ],
)
def test_cross_lingual_search_finds_the_file_in_the_top_3(
    indexed: Finished, workdir: Path, query: str, answer: str
) -> None:
    result = run_cli("search", query, "--top", "3", cwd=workdir, env=OFFLINE)

    assert result.code == 0, result.stderr
    names = re.findall(r"^ ?\d+\. (.+?)  ", result.stdout, re.MULTILINE)
    assert len(names) == 3, result.stdout
    assert answer in names, result.stdout
