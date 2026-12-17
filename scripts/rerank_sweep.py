"""Reranker quality at several blend weights, on the four test sets (Phase 8 quality round).

One ``rerank:`` config (model, candidates, passage cut) is run on each set once per ``--weights``
value, in one process with a :class:`~deepsearch.models.reranker.CachingReranker`: every
(query, passage) pair is scored once, and the other weights cost almost nothing. So only the
first weight's search times are real; the speed belongs to ``scripts/bench_rerank.py`` and to a
plain ``deepsearch eval`` with the config.

Weight 0 is the fast search's own order (the reranker's score has no share), the same-run
baseline. Every report goes to ``--out``; the table gives nDCG@10 per set and over all scored
questions together, with the 95% range of the change against weight 0 (paired bootstrap, as
``eval compare``).

The indexes are the cached evaluation indexes of the Phase 7 release check (arctic-l, 512
numbers); nothing is indexed again. Run it from the repository root:

    uv run python scripts/rerank_sweep.py --config eval/configs/rerank/minilm-k5-128.yaml
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from deepsearch.core.config import Settings, load_settings
from deepsearch.eval.compare import paired_bootstrap
from deepsearch.eval.queries import load_queries
from deepsearch.eval.report import safe_name, write_report
from deepsearch.eval.runner import EvalResult, run_eval
from deepsearch.models.loader import load_embedder
from deepsearch.models.reranker import CachingReranker
from deepsearch.search import factory

REPO = Path(__file__).resolve().parents[1]
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)


@dataclass(frozen=True, slots=True)
class TestSet:
    label: str
    queries: Path
    corpus: Path
    index: str
    """The cached index, under cache/ next to the queries' folder (as ``eval --index``)."""


SETS = (
    TestSet(
        "en", REPO / "eval/queries/fixture-en.jsonl", REPO / "tests/fixtures/corpus/en", "arctic"
    ),
    TestSet(
        "he", REPO / "eval/queries/fixture-he.jsonl", REPO / "tests/fixtures/corpus", "arctic-he"
    ),
    TestSet(
        "private",
        REPO / "eval/private/queries/private.jsonl",
        REPO / "eval/private/corpus",
        "v0.6.0-release",
    ),
    TestSet(
        "private-he",
        REPO / "eval/private/queries/phase_5_hebrew.jsonl",
        REPO / "eval/private/corpus",
        "v0.6.0-release",
    ),
)


def in_index(settings: Settings, test: TestSet) -> Settings:
    """``settings`` pointed at the set's cached evaluation index, never the user's own."""
    cache = test.queries.parent.parent / "cache" / safe_name(test.index)
    storage = settings.storage.model_copy(
        update={"db_path": cache / "index.db", "vectors_path": cache / "vectors.index"}
    )
    return settings.model_copy(update={"storage": storage})


def pooled(runs: list[EvalResult]) -> dict[str, float]:
    """nDCG@10 of every scored question of every set, by set and id."""
    return {
        f"{run.queries_file}:{q.id}": q.ndcg_10
        for run in runs
        for q in run.queries
        if q.ndcg_10 is not None
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reranker quality at several blend weights.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--weights", type=float, nargs="+", default=list(WEIGHTS))
    parser.add_argument("--name", help="Report name prefix. Default: the config's name.")
    parser.add_argument("--out", type=Path, default=REPO / "eval/private/reports/phase8")
    parser.add_argument("--sets", nargs="+", default=[s.label for s in SETS])
    args = parser.parse_args()

    base = load_settings(args.config)
    loaded = factory.load_configured_reranker(base)
    if loaded is None:
        sys.exit("the config doesn't turn the reranker on (rerank.enabled)")
    reranker = CachingReranker(loaded, max_entries=1_000_000)
    embedder = load_embedder(base)
    prefix = args.name or args.config.stem
    weights = sorted(set(args.weights), reverse=True)  # the reranker's own scores first: real times

    by_weight: dict[float, list[EvalResult]] = {weight: [] for weight in weights}
    tests = [s for s in SETS if s.label in args.sets]
    for test in tests:
        queries = load_queries(test.queries, corpus=test.corpus)
        for weight in weights:
            rerank = base.rerank.model_copy(update={"weight": weight})
            settings = in_index(base.model_copy(update={"rerank": rerank}), test)
            name = f"{prefix}-w{weight:g}-{test.label}"
            result = run_eval(
                queries,
                corpus=test.corpus,
                embedder=embedder,
                settings=settings,
                name=name,
                queries_file=test.queries.name,
                reranker=reranker,
            )
            write_report(result, args.out)
            by_weight[weight].append(result)
            sys.stderr.write(f"{name}: nDCG@10 {result.overall.ndcg_10}\n")
            sys.stderr.flush()

    labels = [test.label for test in tests]
    lines = [
        f"# {prefix}: nDCG@10 by blend weight (0 = the fast order)",
        "",
        "| Weight | " + " | ".join(labels) + " | All | Change vs 0 [95%] |",
        "|---|" + "---|" * (len(labels) + 2),
    ]
    zero = pooled(by_weight[min(weights)])
    for weight in sorted(by_weight):
        runs = by_weight[weight]
        scores = pooled(runs)
        diffs = [scores[key] - zero[key] for key in scores]
        interval = paired_bootstrap(diffs)
        span = f" [{interval.low:+.3f}, {interval.high:+.3f}]" if interval else ""
        cells = " | ".join(f"{run.overall.ndcg_10:.3f}" for run in runs)
        overall = sum(scores.values()) / len(scores)
        change = sum(diffs) / len(diffs)
        lines.append(f"| {weight:g} | {cells} | {overall:.3f} | {change:+.3f}{span} |")
    table = "\n".join(lines) + "\n"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{prefix}-sweep.md").write_text(table, encoding="utf-8")
    sys.stdout.buffer.write(table.encode("utf-8"))


if __name__ == "__main__":
    main()
