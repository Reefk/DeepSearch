"""How the CLI shows results: small functions from results to text, kept apart so they're easy to
test. ``app.py`` prints what they return.

File names and paths go into ``Text`` objects, never into rich markup: a name like
``report [final].pdf`` would otherwise be read as a style tag.
"""

from collections.abc import Sequence
from pathlib import Path

from rich.markup import escape
from rich.text import Text

from deepsearch.api.schemas import Result
from deepsearch.eval.compare import LABELS, Change
from deepsearch.eval.runner import EvalResult
from deepsearch.ingest.pipeline import IndexReport
from deepsearch.search.results import FileHit, place
from deepsearch.store.catalog import FileStatus, IndexModel, IndexSummary
from deepsearch.store.maintenance import Compacted
from deepsearch.text.snippets import make_snippet

SNIPPET_CHARS = 200
"""Longest snippet shown under a search result."""

_NAME_CHARS = 50
"""Longest file name shown on the progress line (it's redrawn several times a second)."""


def locator(kind: str, start: int, end: int) -> str:
    """Where a chunk is: "page 3", "pages 3-4", "lines 10-24", "photo", or "name only"."""
    return place(kind, start, end)


def snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
    """The text on one line, cut at a space to at most ``limit`` characters."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    cut = flat[: limit - 1]  # room for the "…"
    space = cut.rfind(" ")
    if space > limit // 2:  # don't cut a long word in the middle, unless it's very long
        cut = cut[:space]
    return cut + "…"


def size(n_bytes: int) -> str:
    """1,536,000 -> "1.5 MB" (1 MB = 1,000,000 bytes, like the disk numbers in the docs)."""
    if n_bytes < 1000:
        return f"{n_bytes} bytes"
    value = float(n_bytes)
    for unit in ("KB", "MB", "GB"):
        value /= 1000
        if round(value, 1) < 1000:
            return f"{value:.1f} {unit}"
    return f"{value / 1000:.1f} TB"


def duration(seconds: float) -> str:
    """95 -> "1 min 35 s"."""
    total = round(seconds)
    if total < 60:
        return f"{total} s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} min {secs} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def progress(path: Path, report: IndexReport) -> str:
    """The live line while indexing (rich markup, so the file name is escaped): the file just
    checked or embedded."""
    name = path.name
    if len(name) > _NAME_CHARS:
        name = name[: _NAME_CHARS - 1] + "…"
    return (
        f"{report.found:,} files checked · {report.read:,} read · {report.embedded:,} embedded · "
        f"{report.failed:,} failed   [dim]{escape(name)}[/]"
    )


def index_report(report: IndexReport, seconds: float) -> list[Text]:
    """The summary after ``deepsearch index``: counts, then anything that needs attention."""
    lines = [Text(f"Done in {duration(seconds)}: {report.found:,} files found.", style="bold")]
    counts = [
        (report.read, "read and stored (searchable by keyword at once)"),
        (report.embedded, f"embedded ({report.chunks:,} chunks)"),
        (report.reused, "unchanged chunks of changed files kept their vectors"),
        (report.copies, "copies of other files (they share their chunks: nothing embedded)"),
        (report.unchanged, "unchanged"),
        (report.touched, "same content, new date (nothing redone)"),
        (report.empty, "with no text (e.g. scanned PDFs)"),
        (
            report.name_only,
            "kept by name only (text not read: other types, too large, online-only)",
        ),
        (report.text_repacked, "chunks' stored text repacked (`storage.chunk_text` changed)"),
        (report.failed, "couldn't be read (see `deepsearch stats`)"),
        (report.deleted, "removed from the index (deleted or now excluded)"),
    ]
    lines += [Text(f"  {count:>7,}  {label}") for count, label in counts if count]
    if report.skipped:
        skipped = ", ".join(
            f"{count:,} {reason}" for reason, count in sorted(report.skipped.items())
        )
        lines.append(Text(f"Skipped: {skipped}.", style="dim"))
    if report.capped:
        lines.append(
            Text(
                f"{report.capped:,} long {'file' if report.capped == 1 else 'files'}: only the "
                f"first chunks are searched by meaning; {report.keyword_only:,} more chunks are "
                "kept for keyword search (`chunking.max_chunks_per_file`).",
                style="dim",
            )
        )
    if report.text_cut:
        lines.append(
            Text(
                f"{report.text_cut:,} very big {'file' if report.text_cut == 1 else 'files'}: "
                "only the first part of the text is stored for keyword search "
                "(`chunking.max_text_mb_per_file`).",
                style="dim",
            )
        )
    if report.text_recapped:
        lines.append(
            Text(
                f"The cap on stored text per file changed: {report.text_recapped:,} big files "
                "were read again.",
                style="yellow",
            )
        )
    if report.recapped:
        lines.append(
            Text(
                f"The cap on chunks per file changed: {report.recapped:,} long files were "
                "read again.",
                style="yellow",
            )
        )
    if report.redo_all:
        lines.append(Text(f"Every file was embedded again: {report.redo_all}.", style="yellow"))
    if report.repaired or report.stale_vectors:
        lines.append(
            Text(
                f"Repaired after an interrupted run: {report.repaired:,} files redone, "
                f"{report.stale_vectors:,} leftover vectors removed.",
                style="yellow",
            )
        )
    lines += [
        Text(f"Couldn't reach {root}: its files were left in the index as they were.", "yellow")
        for root in report.missing_roots
    ]
    if report.waiting:
        lines.append(
            Text(
                f"{report.waiting:,} {'file waits' if report.waiting == 1 else 'files wait'} in "
                "the queue (locked by another program, on a drive that isn't plugged in, or in "
                "another folder); the next run tries again.",
                style="yellow",
            )
        )
    return lines


COMPACT_HINT_BYTES = 10_000_000
"""Free space inside the database worth giving back (also at least a quarter of the file)."""


def compact_hint(free: int, db_bytes: int) -> list[Text]:
    """After ``index``: suggest ``deepsearch compact`` when much of the database is free space."""
    if free < COMPACT_HINT_BYTES or free * 4 < db_bytes:
        return []
    return [
        Text(
            f"{size(free)} of the database ({size(db_bytes)}) is free space: run "
            "`deepsearch compact` to give it back to the disk.",
            style="dim",
        )
    ]


def old_index_hint(old: Path, new: Path) -> list[Text]:
    """An index from before v0.4.0 is in ``data/`` here, and the settings point elsewhere."""
    return [
        Text(
            f"Note: an index from before v0.4.0 is in {old}. DeepSearch now keeps its index in "
            f"{new}. Run `deepsearch move-index` to move it there, or set `storage:` in "
            "config.yaml to keep using it where it is.",
            style="yellow",
        )
    ]


def moved_index(old: Path, new: Path) -> list[Text]:
    """After ``move-index``."""
    return [Text(f"Moved the index from {old} to {new}.", style="bold")]


def compacted(result: Compacted) -> list[Text]:
    """After ``compact``: the size before and after."""
    return [
        Text(
            f"Compacted: {size(result.before)} -> {size(result.after)} "
            f"({size(result.freed)} given back).",
            style="bold",
        )
    ]


def profile(report: IndexReport) -> list[Text]:
    """``deepsearch index --profile``: seconds per stage and its share of the total, then speed."""
    total = sum(report.stage_seconds.values())
    lines = [Text("Time per stage:", style="bold")]
    for stage, seconds in report.stage_seconds.items():
        share = seconds / total * 100 if total > 0 else 0.0
        lines.append(Text(f"  {stage:<12} {seconds:>9.2f} s  {share:>5.1f} %"))
    lines.append(Text(f"  {'total':<12} {total:>9.2f} s"))
    embed = report.stage_seconds.get("embed", 0.0)
    speed = f"{report.chunks / embed:.2f}" if embed > 0 else "-"
    lines.append(Text(f"{report.chunks:,} chunks embedded, {speed} chunks/s while embedding."))
    return lines


COPIES_SHOWN = 3
"""Other locations of a result (copies, ADR-016) listed in full; the rest are counted."""


MARK_STYLE = "bold yellow"
"""How the query's words are marked in a snippet."""


def no_answer() -> list[Text]:
    """Before the results when nothing in the files seems to answer the query (ADR-024)."""
    return [
        Text("No results found: nothing in your files seems to answer this.", style="bold"),
        Text("The closest matches:", style="dim"),
    ]


def understood(type_label: str, date_label: str) -> list[Text]:
    """The filters read in the query, before its results."""
    parts = [("Type", type_label), ("Date", date_label)]
    shown = " · ".join(f"{name}: {label}" for name, label in parts if label)
    return [Text(f"{shown}  (--no-filters searches for these words instead)", style="dim")]


OUTSIDE = Text("Outside this filter:", style="bold")


def hits(results: Sequence[FileHit], query: str = "") -> list[Text]:
    """Search results: name, place, score and which searches found it, then the full path, the
    copies' paths and a snippet of the best chunk with ``query``'s words marked."""
    if not results:
        return [Text("No results.")]
    lines: list[Text] = []
    for rank, hit in enumerate(results, start=1):
        place = locator(hit.locator_kind, hit.locator_start, hit.locator_end)
        lines += _result_head(rank, hit.path, place, hit.score, hit.matched_by, hit.also_at)
        if hit.text:  # a file found only by its name has no text to show
            lines.append(_snippet_line(hit.text, query))
    return lines


def service_hits(results: Sequence[Result]) -> list[Text]:
    """The same as :func:`hits`, for results from the running service, which come with their
    snippet and marks already made."""
    if not results:
        return [Text("No results.")]
    lines: list[Text] = []
    for rank, result in enumerate(results, start=1):
        lines += _result_head(
            rank, result.path, result.place, result.score, result.matched_by, result.also_at
        )
        if result.snippet:
            lines.append(_marked_line(result.snippet, [(m.start, m.end) for m in result.marks]))
    return lines


def _result_head(
    rank: int,
    path: str,
    place: str,
    score: float,
    matched_by: Sequence[str],
    also_at: Sequence[str],
) -> list[Text]:
    head = Text()
    head.append(f"{rank:>2}. ", style="bold")
    head.append(Path(path).name, style="bold cyan")
    head.append(f"  {place}", "green")
    head.append(f"  {score:.2f}", style="dim")
    if matched_by:  # hybrid search: "words", "meaning" or both
        head.append(f"  {' + '.join(matched_by)}", style="magenta")
    lines = [head, Text(f"    {path}", style="dim")]
    lines += [Text(f"    also at {copy}", style="dim") for copy in also_at[:COPIES_SHOWN]]
    if len(also_at) > COPIES_SHOWN:
        more = len(also_at) - COPIES_SHOWN
        lines.append(Text(f"    and {more:,} more {'copy' if more == 1 else 'copies'}", "dim"))
    return lines


def _name_only(count: int) -> str:
    """The stats' note on files kept by name only (their text isn't read), when there are any."""
    return f" · {count:,} by name only" if count else ""


def _snippet_line(text: str, query: str) -> Text:
    if not query.strip():
        return Text(f"    {snippet(text)}")
    found = make_snippet(text, query)
    return _marked_line(found.text, found.marks)


def _marked_line(text: str, marks: Sequence[tuple[int, int]]) -> Text:
    line = Text(f"    {text}")
    for start, end in marks:
        line.stylize(MARK_STYLE, start + 4, end + 4)  # 4: the indent
    return line


def stats(
    summary: IndexSummary,
    model: IndexModel | None,
    *,
    db_path: Path,
    db_bytes: int,
    vectors_path: Path,
    vectors_bytes: int | None,
) -> list[Text]:
    """What ``deepsearch stats`` prints."""
    files = summary.files
    vectors = "missing" if vectors_bytes is None else size(vectors_bytes)
    rows = [
        ("Database", f"{db_path}  ({size(db_bytes)})"),
        ("Vector index", f"{vectors_path}  ({vectors})"),
        ("Model", "none yet" if model is None else _model(model)),
        (
            "Files",
            f"{files[FileStatus.INDEXED]:,} indexed · {files[FileStatus.PENDING]:,} waiting · "
            f"{files[FileStatus.EMPTY]:,} with no text · {files[FileStatus.FAILED]:,} failed"
            + _name_only(files[FileStatus.NAME_ONLY]),
        ),
        ("Chunks", _chunks(summary) + _shared(summary.copies)),
        ("Indexed files", f"{size(summary.indexed_bytes)} on disk"),
        ("Last indexed", _when(summary.last_indexed_at)),
    ]
    lines = [Text(f"{label:<14}{value}") for label, value in rows]
    if summary.failed:
        shown = len(summary.failed)
        total = files[FileStatus.FAILED]
        title = "Failed files" if shown == total else f"Failed files (first {shown} of {total:,})"
        lines.append(Text(f"{title}:", style="bold"))
        for failed in summary.failed:
            line = Text(f"  {failed.path}", style="yellow")
            line.append(f"  {failed.error}", style="dim")
            lines.append(line)
    return lines


def _chunks(summary: IndexSummary) -> str:
    if not summary.keyword_only:
        return f"{summary.chunks:,}"
    searched = summary.chunks - summary.keyword_only
    return (
        f"{summary.chunks:,}: {searched:,} searched by meaning, {summary.keyword_only:,} from "
        "long files kept for keyword search"
    )


def _shared(copies: int) -> str:
    if not copies:
        return ""
    if copies == 1:
        return "  (1 indexed file is a copy of another and shares its chunks)"
    return f"  ({copies:,} indexed files are copies of others and share their chunks)"


def _model(model: IndexModel) -> str:
    return (
        f"{model.name} (version {model.revision[:7]}, vectors of size {model.dims}, "
        f"run by {_engine(model.engine)})"
    )


def _engine(engine: str) -> str:
    """``torch`` -> "PyTorch"; ``onnx <file>`` -> "ONNX Runtime (<file>)"."""
    if engine == "torch":
        return "PyTorch"
    kind, _, file = engine.partition(" ")
    return f"ONNX Runtime ({file})" if kind == "onnx" and file else engine


def _when(timestamp: str | None) -> str:
    """Turn "2026-12-07T10:15:00+00:00" into "2026-12-07 10:15 UTC"."""
    if timestamp is None:
        return "never"
    return f"{timestamp[:10]} {timestamp[11:16]} UTC"


def eval_summary(result: EvalResult, report_path: Path) -> list[Text]:
    """The summary after ``deepsearch eval``: the main numbers and where the full report is."""
    overall = result.overall

    def number(value: float | None) -> str:
        return "-" if value is None else f"{value:.3f}"

    return [
        Text(
            f"{result.name}: {overall.queries} queries ({overall.scored} scored) on "
            f"{result.index.files:,} files, {result.model}, {result.vector_index} index, "
            f"{result.search} search",
            style="bold",
        ),
        Text(
            f"  nDCG@10 {number(overall.ndcg_10)}   Recall@10 {number(overall.recall_10)}   "
            f"MRR@10 {number(overall.mrr_10)}   Recall@5 {number(overall.recall_5)}   "
            f"nDCG@20 {number(overall.ndcg_20)}   Recall@50 {number(overall.recall_50)}"
        ),
        Text(f"  Per query: p50 {overall.latency_p50_ms} ms, p95 {overall.latency_p95_ms} ms"),
        Text(f"Report: {report_path} (and .json)"),
    ]


def comparison(
    changes: Sequence[Change],
    names: tuple[str, str],
    latencies: tuple[tuple[float, float], tuple[float, float]],
) -> list[Text]:
    """``deepsearch eval compare``: each metric in A and B and the change, overall then per type."""

    def number(value: float | None) -> str:
        return "    -" if value is None else f"{value:.3f}"

    lines = [
        Text(f"A = {names[0]}   B = {names[1]}", style="bold"),
        Text(
            "Change = B - A, with its 95% range from resampling the questions (paired bootstrap). "
            "A range that includes 0 may be noise.",
            style="dim",
        ),
    ]
    group = ""
    for change in changes:
        if change.group != group:
            group = change.group
            lines.append(Text(f"{'All queries' if group == 'all' else group}:", style="bold"))
        delta = change.delta
        style = "" if delta is None or abs(delta) < 0.0005 else ("green" if delta > 0 else "red")
        shown = "     -" if delta is None else f"{delta:+.3f}"
        line = Text(
            f"  {LABELS[change.metric]:<10} {number(change.a)}  ->  {number(change.b)}  "
        ) + Text(shown, style=style)
        if change.interval is not None:
            low, high = change.interval.low, change.interval.high
            line += Text(f"  [{low:+.3f}, {high:+.3f}]")
            if change.interval.includes_zero and delta:
                line += Text("  may be noise", style="dim")
        lines.append(line)
    (p50_a, p95_a), (p50_b, p95_b) = latencies
    lines.append(Text(f"Per query: p50 {p50_a} -> {p50_b} ms, p95 {p95_a} -> {p95_b} ms"))
    return lines
