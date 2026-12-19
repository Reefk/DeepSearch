"""Would a chunk cache pay off? (ROADMAP Phase 9, "Chunk-level embedding cache": measure first.)

A chunk cache would give a chunk the vector of an earlier chunk with the same text, instead of
running the model again. Copies of a whole file already share one set of vectors (ADR-016), so
it could only help in two cases, measured here without any model (only chunk text):

1. **Repeated text** (``repeats``): in an index that is already built, a chunk whose text was
   already embedded (in another file's content, or earlier in the same one) would come from the
   cache. Each content counts once (copies are shared already), and only chunks that get a vector
   count. A file's first chunk is embedded with the file's name and folder (its title), which no
   other file has, so a first chunk is never reused and never reuses.
2. **Edited files** (``edits``): files from a folder are read and chunked as the indexer does
   (arctic's tokenizer, 400 tokens, 50 of overlap); then each one gets a simulated edit and is
   chunked again. A chunk of the new version whose text was in the old one would come from the
   cache (the first chunk only from the old first chunk: same title).

The share reported is of the text that would be embedded: characters for ``repeats`` (the index
doesn't store token counts), tokens for ``edits``. Embedding time grows with it, roughly in line.

Run from the repository root. Only counts are printed and written, never text or file names:

    uv run python scripts/bench_chunk_cache.py repeats --db <index.db> --name private
    uv run python scripts/bench_chunk_cache.py edits --folder eval/private/corpus --name private

The index is opened read-only. Writes bench/chunk-cache-<part>-<name>.json (bench/ is ignored by
git).
"""

import argparse
import hashlib
import json
import sqlite3
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from deepsearch.ingest.extract import EXTRACTORS, ExtractionError, Segment, extract
from deepsearch.store.chunk_text import packed_column, unpack
from deepsearch.text.chunker import Chunk, chunk_segments

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "bench"
MAX_TOKENS = 400
OVERLAP_TOKENS = 50
ARCTIC = "Snowflake/snowflake-arctic-embed-l-v2.0"
ARCTIC_ONNX = "onnx/model_int8.onnx"
NEW_PARAGRAPH = (
    "This paragraph was added in an edit. It talks about the next steps, who does them and by "
    "when, so that the edited file has a few new sentences of ordinary length."
)
BIG_FILE_CHUNKS = 5
"""Files with at least this many chunks are reported apart: they are where re-embedding costs."""


# --- 1. repeated text ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Repeats:
    contents: int
    """Different file contents with at least one chunk that gets a vector."""
    chunks: int
    """Chunks that get a vector."""
    repeated_chunks: int
    """Of those, chunks whose text was already embedded: the cache's hits."""
    chars: int
    repeated_chars: int
    contents_with_repeats: int

    @property
    def chunk_share(self) -> float:
        return self.repeated_chunks / self.chunks if self.chunks else 0.0

    @property
    def char_share(self) -> float:
        return self.repeated_chars / self.chars if self.chars else 0.0


def count_repeats(contents: Iterable[Sequence[str]]) -> Repeats:
    """``contents``: each content's embedded chunk texts, first chunk first. A chunk other than
    the first is a hit when the same text was seen before in a chunk other than a first one."""
    seen: set[bytes] = set()
    n_contents = chunks = repeated = chars = repeated_chars = with_repeats = 0
    for texts in contents:
        if not texts:
            continue
        n_contents += 1
        chunks += len(texts)
        chars += sum(len(text) for text in texts)
        hits = 0
        for text in texts[1:]:
            key = _key(text)
            if key in seen:
                hits += 1
                repeated_chars += len(text)
            seen.add(key)
        repeated += hits
        with_repeats += hits > 0
    return Repeats(n_contents, chunks, repeated, chars, repeated_chars, with_repeats)


def read_contents(db: Path) -> Iterator[list[str]]:
    """Each content's chunk texts that get a vector, in order, from an index (read-only)."""
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        packed = packed_column(conn)
        rows = conn.execute(
            f"SELECT content_id, text, {packed} FROM chunks WHERE vector = 1 "
            "ORDER BY content_id, ordinal"
        )
        current: int | None = None
        texts: list[str] = []
        for content_id, text, blob in rows:
            if content_id != current:
                if texts:
                    yield texts
                current, texts = content_id, []
            texts.append(unpack(text, blob))
        if texts:
            yield texts
    finally:
        conn.close()


# --- 2. edited files -----------------------------------------------------------------------------

Edit = Callable[[list[Segment]], list[Segment] | None]
"""A simulated edit of a file's segments; ``None`` when the file is too short for it."""


def append_paragraph(segments: list[Segment]) -> list[Segment] | None:
    """A paragraph added at the end (the most common edit of notes and logs)."""
    return [*segments, Segment(NEW_PARAGRAPH, segments[-1].locator)]


def insert_near_start(segments: list[Segment]) -> list[Segment] | None:
    """A paragraph added after the first one (an update near the top)."""
    first = segments[0]
    return [first, Segment(NEW_PARAGRAPH, first.locator), *segments[1:]]


def change_one_word(segments: list[Segment]) -> list[Segment] | None:
    """One word changed in the middle of the file (a fixed typo, a new date)."""
    middle = len(segments) // 2
    words = segments[middle].text.split(" ")
    if len(words) < 2:
        return None
    words[len(words) // 2] = "edited"
    changed = replace(segments[middle], text=" ".join(words))
    return [*segments[:middle], changed, *segments[middle + 1 :]]


def delete_middle_paragraph(segments: list[Segment]) -> list[Segment] | None:
    """A paragraph in the middle deleted."""
    if len(segments) < 3:
        return None
    middle = len(segments) // 2
    return [*segments[:middle], *segments[middle + 1 :]]


EDITS: dict[str, Edit] = {
    "append": append_paragraph,
    "insert_near_start": insert_near_start,
    "change_one_word": change_one_word,
    "delete_middle": delete_middle_paragraph,
}


def cached_tokens(old: Sequence[Chunk], new: Sequence[Chunk]) -> int:
    """Tokens of ``new`` whose chunk text was in ``old``: the first chunk only from the old first
    chunk (the same title), any other from any other old chunk."""
    if not new:
        return 0
    rest = {_key(chunk.text) for chunk in old[1:]}
    hits = new[0].tokens if old and new[0].text == old[0].text else 0
    return hits + sum(chunk.tokens for chunk in new[1:] if _key(chunk.text) in rest)


@dataclass
class EditResult:
    files: int = 0
    tokens: int = 0
    cached: int = 0
    big_files: int = 0
    big_tokens: int = 0
    big_cached: int = 0

    def add(self, old: Sequence[Chunk], new: Sequence[Chunk]) -> None:
        tokens = sum(chunk.tokens for chunk in new)
        cached = cached_tokens(old, new)
        self.files += 1
        self.tokens += tokens
        self.cached += cached
        if len(old) >= BIG_FILE_CHUNKS:
            self.big_files += 1
            self.big_tokens += tokens
            self.big_cached += cached

    @property
    def share(self) -> float:
        return self.cached / self.tokens if self.tokens else 0.0

    @property
    def big_share(self) -> float:
        return self.big_cached / self.big_tokens if self.big_tokens else 0.0


def measure_edits(
    files: Iterable[list[Segment]], chunk: Callable[[Sequence[Segment]], list[Chunk]]
) -> dict[str, EditResult]:
    results = {name: EditResult() for name in EDITS}
    for segments in files:
        old = chunk(segments)
        if not old:
            continue
        for name, edit in EDITS.items():
            edited = edit(segments)
            if edited is not None:
                results[name].add(old, chunk(edited))
    return results


def read_folder(folder: Path) -> Iterator[list[Segment]]:
    """The segments of every readable file under ``folder``; files that fail are skipped."""
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix.lower().removeprefix(".") not in EXTRACTORS:
            continue
        try:
            segments = [segment for segment in extract(path) if segment.text.strip()]
        except ExtractionError:
            continue
        if segments:
            yield segments


# -------------------------------------------------------------------------------------------------


def _key(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


def _arctic_chunker() -> Callable[[Sequence[Segment]], list[Chunk]]:
    from deepsearch.models.onnx import load_token_counter
    from deepsearch.models.registry import get_model

    count = load_token_counter(get_model(ARCTIC), ARCTIC_ONNX)
    return lambda segments: chunk_segments(
        segments, count, max_tokens=MAX_TOKENS, overlap_tokens=OVERLAP_TOKENS
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Would a chunk cache pay off?")
    sub = parser.add_subparsers(dest="part", required=True)
    repeats = sub.add_parser("repeats", help="repeated text in a built index")
    repeats.add_argument("--db", type=Path, required=True)
    edits = sub.add_parser("edits", help="simulated edits of the files in a folder")
    edits.add_argument("--folder", type=Path, required=True)
    for part in (repeats, edits):
        part.add_argument("--name", required=True, help="names the output file")
    args = parser.parse_args(argv)

    report: dict[str, object]
    if args.part == "repeats":
        result = count_repeats(read_contents(args.db))
        report = {
            **asdict(result),
            "chunk_share": round(result.chunk_share, 4),
            "char_share": round(result.char_share, 4),
        }
        sys.stdout.write(
            f"{result.contents} contents, {result.chunks} chunks with a vector: "
            f"{result.repeated_chunks} repeated ({result.chunk_share:.1%} of chunks, "
            f"{result.char_share:.1%} of text), in {result.contents_with_repeats} contents\n"
        )
    else:
        results = measure_edits(read_folder(args.folder), _arctic_chunker())
        report = {
            name: {**asdict(r), "share": round(r.share, 4), "big_share": round(r.big_share, 4)}
            for name, r in results.items()
        }
        for name, r in results.items():
            sys.stdout.write(
                f"{name:18} {r.files:4} files: {r.share:5.1%} of tokens from the cache; "
                f"files with {BIG_FILE_CHUNKS}+ chunks ({r.big_files}): {r.big_share:5.1%}\n"
            )
    OUT.mkdir(exist_ok=True)
    out = OUT / f"chunk-cache-{args.part}-{args.name}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    sys.stdout.write(f"Wrote {out.relative_to(REPO)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
