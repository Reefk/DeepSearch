"""The reranker quality sweep's pure parts (scripts/rerank_sweep.py); the runs need real models."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from deepsearch.core.config import Settings

SCRIPT = Path(__file__).parents[2] / "scripts" / "rerank_sweep.py"


@pytest.fixture(scope="module")
def sweep() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rerank_sweep", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rerank_sweep"] = module
    spec.loader.exec_module(module)
    return module


def test_every_set_runs_on_its_cached_evaluation_index(sweep: ModuleType, tmp_path: Path) -> None:
    mine = Settings.model_validate({"storage": {"db_path": str(tmp_path / "my" / "index.db")}})
    test = sweep.TestSet("en", tmp_path / "eval/queries/q.jsonl", tmp_path / "corpus", "arctic")

    settings: Settings = sweep.in_index(mine, test)

    cache = tmp_path / "eval" / "cache" / "arctic"
    assert settings.storage.db_path == cache / "index.db"
    assert settings.storage.vectors_path == cache / "vectors.index"
    assert mine.storage.db_path == tmp_path / "my" / "index.db"  # the user's own: untouched


def test_the_sets_point_at_files_in_the_repository(sweep: ModuleType) -> None:
    labels = [test.label for test in sweep.SETS]
    assert labels == ["en", "he", "private", "private-he"]
    public = [test for test in sweep.SETS if not test.label.startswith("private")]
    assert all(test.queries.is_file() and test.corpus.is_dir() for test in public)


def result(queries_file: str, scores: dict[str, float | None]) -> Any:
    class Query:
        def __init__(self, id: str, ndcg_10: float | None) -> None:
            self.id = id
            self.ndcg_10 = ndcg_10

    class Result:
        def __init__(self) -> None:
            self.queries_file = queries_file
            self.queries = [Query(key, value) for key, value in scores.items()]

    return Result()


def test_pooled_scores_keep_sets_apart_and_skip_unscored(sweep: ModuleType) -> None:
    runs = [result("en.jsonl", {"q1": 1.0, "q2": None}), result("he.jsonl", {"q1": 0.5})]
    assert sweep.pooled(runs) == {"en.jsonl:q1": 1.0, "he.jsonl:q1": 0.5}
