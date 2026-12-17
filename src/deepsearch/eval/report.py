"""Write an evaluation result as JSON (for comparing runs) and as a Markdown report (for reading).

Both go to ``<folder>/<date>-<name>.json`` and ``.md``. A report holds the query texts and the file
paths, so a run on the owner's private corpus must write its reports next to the private queries
(``eval/private/``, never committed): the CLI's default output folder does that.
"""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from deepsearch.eval import no_answer
from deepsearch.eval.runner import EvalResult, IndexFacts, QueryResult, Summary, summarize

_MISSES_SHOWN = 10
_NDCG_MISS = 0.5
"""A scored query below this nDCG@10 is listed under "Misses"."""


def write_report(result: EvalResult, folder: Path) -> tuple[Path, Path]:
    """Write the JSON and Markdown files; returns their paths (JSON first)."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{result.created[:10]}-{safe_name(result.name)}"
    json_path = folder / f"{stem}.json"
    markdown_path = folder / f"{stem}.md"
    json_path.write_text(to_json(result), encoding="utf-8", newline="\n")
    markdown_path.write_text(to_markdown(result), encoding="utf-8", newline="\n")
    return json_path, markdown_path


def to_json(result: EvalResult) -> str:
    return json.dumps(asdict(result), indent=2, ensure_ascii=False) + "\n"


def read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def load_result(path: Path) -> EvalResult:
    """A saved JSON report as the result it was written from."""
    data = read_json(path)
    for key in ("by_lang", "by_type", "by_author"):
        data[key] = {name: Summary(**summary) for name, summary in data[key].items()}
    data["index"] = IndexFacts(**data["index"])
    data["overall"] = Summary(**data["overall"])
    data["queries"] = [QueryResult(**query) for query in data["queries"]]
    return EvalResult(**data)


def to_markdown(result: EvalResult) -> str:
    overall = result.overall
    no_answer = overall.queries - overall.scored
    lines = [
        f"# Evaluation: {result.name}",
        "",
        f"- **When:** {result.created}",
        f"- **Model:** {result.model} (version {result.model_revision[:7]})",
        f"- **Search:** {result.search}",
        f"- **No results found when:** {result.no_answer or 'not recorded'}",
        f"- **Vector index:** {result.vector_index}; chunks of {result.chunking}",
        f"- **Corpus:** `{result.corpus}`, {result.index.files} files, "
        f"{result.index.chunks} chunks ({result.index.embedded} embedded by this run, "
        f"{result.index.seconds} s)",
        f"- **Queries:** `{result.queries_file}`, {overall.queries} "
        f"({overall.scored} scored, {no_answer} without an answer)",
        "",
        "## Quality",
        "",
        *_table("", {"All": overall}),
        "",
        "### By query type",
        "",
        *_table("Type", result.by_type),
        "",
        "### By author",
        "",
        *_table("Author", result.by_author),
        "",
        *_routes(result.queries),
        "### By language",
        "",
        *_table("Language", result.by_lang),
        "",
        "## Speed",
        "",
        f"Per query (embedding the query + searching): p50 {overall.latency_p50_ms} ms, "
        f"p95 {overall.latency_p95_ms} ms.",
        "",
        *_no_answer(result.queries),
        *_misses(result.queries),
    ]
    return "\n".join(lines) + "\n"


def _table(label: str, groups: dict[str, Summary]) -> list[str]:
    lines = [
        f"| {label} | Queries | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | nDCG@20 | Recall@50 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, summary in groups.items():
        lines.append(
            f"| {name} | {summary.queries} | {_number(summary.recall_5)} | "
            f"{_number(summary.recall_10)} | {_number(summary.mrr_10)} | "
            f"{_number(summary.ndcg_10)} | {_number(summary.ndcg_20)} | "
            f"{_number(summary.recall_50)} |"
        )
    return lines


def _routes(queries: list[QueryResult]) -> list[str]:
    """The quality of each route (a query with a code weighs keywords more,
    :mod:`deepsearch.search.routing`); nothing when the run didn't route queries."""
    groups: dict[str, list[QueryResult]] = {}
    for query in queries:
        if query.route is not None:
            groups.setdefault(query.route, []).append(query)
    if not groups:
        return []
    summaries = {name: summarize(groups[name]) for name in sorted(groups)}
    return ["### By route", "", *_table("Route", summaries), ""]


def _no_answer(queries: list[QueryResult]) -> list[str]:
    """Where a "no answer" threshold could go (``no_answer.py``): each signal with and without an
    answer in the corpus, and the best threshold within the nDCG budget."""
    answerable = [q for q in queries if q.ndcg_10 is not None]
    unanswerable = [q for q in queries if q.ndcg_10 is None]
    if not answerable or not unanswerable:
        return []
    lines = [
        "## No answer",
        "",
        f"Each signal: lowest / median / highest, with and without an answer; then the highest "
        f"threshold that costs the answerable queries at most {no_answer.NDCG_BUDGET} nDCG@10, "
        f"and how well it finds the {len(unanswerable)} queries without an answer.",
        "",
        "| Signal | With an answer | Without | Threshold | Precision | Recall | nDCG lost |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, signal in no_answer.SIGNALS.items():
        cut = no_answer.best_cut(queries, signal)
        if cut is None:
            continue
        lines.append(
            f"| {name} | {_spread([signal(q) for q in answerable])} | "
            f"{_spread([signal(q) for q in unanswerable])} | {cut.threshold} | "
            f"{_number(cut.precision)} | {_number(cut.recall)} | {cut.ndcg_lost:.3f} |"
        )
    with_answer, without = no_answer.agreement(queries)
    rule = no_answer.rule_scores(queries)
    if rule is not None:
        hidden, precision, recall = rule
        lines += [
            "",
            f"**The rule of this run** hid {hidden} queries: precision {_number(precision)}, "
            f"recall {_number(recall)} (hidden queries count as nothing found above).",
        ]
    lines += [
        "",
        f"Meaning and keyword search put the same file first: {_share(with_answer)} of the "
        f"queries with an answer, {_share(without)} of those without.",
        "",
    ]
    return lines


def _spread(values: list[float | None]) -> str:
    """``lowest / median / highest`` of the values present; ``-`` when none are."""
    present = sorted(value for value in values if value is not None)
    if not present:
        return "-"
    return f"{present[0]:.3f} / {_median(present):.3f} / {present[-1]:.3f}"


def _share(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def _misses(queries: list[QueryResult]) -> list[str]:
    misses = sorted(
        (q for q in queries if q.ndcg_10 is not None and q.ndcg_10 < _NDCG_MISS),
        key=lambda q: (q.ndcg_10 or 0.0, q.id),
    )
    if not misses:
        return ["## Misses", "", f"No query scored below nDCG@10 {_NDCG_MISS}."]
    lines = [
        "## Misses",
        "",
        f"Queries below nDCG@10 {_NDCG_MISS}, worst first (at most {_MISSES_SHOWN}).",
        "",
        "| Id | Type | nDCG@10 | Query | Expected | Found (top 3) |",
        "|---|---|---|---|---|---|",
    ]
    for q in misses[:_MISSES_SHOWN]:
        expected = ", ".join(path for path, grade in q.relevant.items() if grade == 2)
        found = ", ".join(q.found[:3]) or "nothing"
        lines.append(
            f"| {q.id} | {q.type} | {_number(q.ndcg_10)} | {_cell(q.query)} | {_cell(expected)} "
            f"| {_cell(found)} |"
        )
    return lines


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def _median(values: list[float]) -> float:
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return round((values[middle - 1] + values[middle]) / 2, 4)


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def safe_name(name: str) -> str:
    """A name usable in a file name on every system."""
    kept = "".join(c if c.isalnum() or c in "-_." else "-" for c in name).strip("-.")
    return kept or "run"
