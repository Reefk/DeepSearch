"""The indexing pipeline: keeps the database and the vector index in step with the files on disk.

One run of :func:`index_folders`:

1. **Settings check.** The model (name, version, vector size) and the chunk sizes are stored in
   ``meta``. If they changed, every file is embedded again: old and new vectors can't be compared.
   A new cap on chunks per file sends back only the files longer than the smaller of the two caps.
2. **Repair** (ADR-003). The saved vector index is compared with the database. Vectors whose chunk
   the database no longer knows (left over from a crash) are removed. Indexed files whose vectors
   are missing (the index file was lost or damaged) go back to ``pending``.
3. **Each file found** is compared with what the database knows:

   - same size and modification time: nothing to do;
   - otherwise its content is hashed (sha256); same content: only the new size and time are stored;
   - a copy of a content already stored (another file with the same bytes): it shares that
     content's chunks and vectors and takes its state, without being read or embedded (ADR-016);
   - new, changed or unfinished (``pending``): read, cut into chunks, embedded (the first chunk
     with the file's cleaned name and folder in front), stored as ``pending``, and its vectors
     replace its old ones in memory. Only the first ``chunking.max_chunks_per_file`` chunks get a
     vector; the rest of a long file is kept for keyword search (ADR-004 amendment).

   Each folder is listed first and its files are handled smallest first, so most files are
   searchable soon (at the first save) and the few huge ones come last.

   A file that can't be read is recorded as ``failed`` and the run goes on; it is tried again when
   it changes. A file with no text is ``empty``.
4. **Saving** (ADR-003 and its amendment). Every ``vector_index.save_every_minutes`` and at the end,
   but only if vectors were added or removed since the last save, the index file is rewritten
   atomically. Only then are the files whose vectors it holds marked ``indexed``. Ctrl+C saves
   first, then stops.
5. **Deleted files.** Files in the database that weren't found under a folder that was scanned to
   the end are removed, with their vectors. A folder that can't be reached (an unplugged drive) is
   left as it is, and so are files that OneDrive made online-only (Windows frees up files not opened
   for a while) and everything inside an online-only folder: they are still there, but reading them
   would download them, so their entries stay as they were.

A problem with one file never stops the run. A problem with the model or the database does: it isn't
the file's fault, and recording every file as failed would hide it.
"""

import hashlib
import logging
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from deepsearch.core.config import Settings
from deepsearch.ingest.extract import ExtractionError, Segment, extract
from deepsearch.ingest.fs import fs_path
from deepsearch.ingest.scanner import (
    FoundFile,
    ScanRules,
    SkippedEntry,
    SkipReason,
    is_within,
    outermost_roots,
    scan,
)
from deepsearch.models.embedder import Embedder, Passage
from deepsearch.store import catalog, chunk_text
from deepsearch.store.catalog import (
    LEGACY_ENGINE,
    FileFacts,
    FileRecord,
    FileStatus,
    IndexModel,
    NewChunk,
)
from deepsearch.store.db import get_meta, set_meta, transaction
from deepsearch.store.run_lock import RunLockedError, run_lock
from deepsearch.store.vectors import VectorIndex, VectorIndexError, load_index, new_index
from deepsearch.text.chunker import Chunk, chunk_segments
from deepsearch.text.lang import detect
from deepsearch.text.names import name_and_folder

log = logging.getLogger(__name__)

CAP_KEY = "chunk_max_per_file"
"""``meta`` key of the cap on chunks with a vector per file; ``none`` when there is no cap."""
CAP_NONE = "none"
TEXT_CAP_KEY = "text_max_mb_per_file"
"""``meta`` key of the cap on stored text per file; ``none`` when there is no cap."""
MB = 1024 * 1024
HEAD_FACTOR = 2
"""A file bigger than the text cap is cut into chunks only up to this many times the cap: the
tokenizer is the slow part, and the rest would be thrown away (a 28 MB file took 142 s)."""
NAME_ONLY_REASONS = frozenset({SkipReason.UNSUPPORTED, SkipReason.TOO_LARGE, SkipReason.CLOUD_ONLY})
"""Skipped files kept by their name (Phase 3): their text isn't read, but they are real files the
owner may look for. Files skipped as possibly secret, hidden or excluded get no entry at all."""
SPECIAL_TOKENS = 2
"""The start and end markers a tokenizer adds around every text (``<s>`` and ``</s>`` in e5); the
model's limit counts them too."""


STAGES = ("scan", "hash", "extract", "chunk", "embed", "db_write", "vector_save")
"""The parts of a run that are timed (``IndexReport.stage_seconds``): listing the folders, hashing,
reading the files, cutting them into chunks (the tokenizer), embedding, writing the database, and
adding to / saving the vector index."""


class IndexingError(Exception):
    """The run can't start: the settings don't fit the model, or another run holds the index."""


class IndexingStopped(Exception):  # noqa: N818 - not an error: the caller asked for it
    """The run stopped because ``should_stop`` said so. The work done so far is saved."""


@dataclass
class IndexReport:
    """What a run did."""

    found: int = 0
    """Files found by the scanner."""
    unchanged: int = 0
    touched: int = 0
    """Same content, new modification time: nothing was redone."""
    embedded: int = 0
    """New, changed or unfinished files that were read and embedded."""
    copies: int = 0
    """New or changed files with the same bytes as a stored file: they share its chunks and
    vectors, and nothing was embedded for them (ADR-016)."""
    capped: int = 0
    """Embedded files longer than ``chunking.max_chunks_per_file``: only their first chunks got
    a vector."""
    keyword_only: int = 0
    """Chunks of those files kept without a vector, for keyword search."""
    recapped: int = 0
    """Indexed files sent back to be embedded again because the cap on chunks per file changed."""
    text_cut: int = 0
    """Files bigger than ``chunking.max_text_mb_per_file``: the rest of their text wasn't
    stored."""
    text_recapped: int = 0
    """Indexed files sent back to be read again because the cap on stored text changed."""
    name_only: int = 0
    """Files stored (new or changed) by name only: their text isn't read (Phase 3)."""
    text_repacked: int = 0
    """Chunks whose stored text was repacked because ``storage.chunk_text`` changed (ADR-018)."""
    chunks: int = 0
    """Chunks embedded."""
    empty: int = 0
    failed: int = 0
    deleted: int = 0
    saves: int = 0
    """Times the vector index file was written."""
    stale_vectors: int = 0
    """Vectors removed because the database no longer knows their chunk (left from a crash)."""
    repaired: int = 0
    """Indexed files sent back to be embedded again because their vectors were missing."""
    redo_all: str | None = None
    """Why every file had to be embedded again, when it had to."""
    missing_roots: list[Path] = field(default_factory=list[Path])
    """Folders that couldn't be reached: their files were left as they were."""
    skipped: Counter[SkipReason] = field(default_factory=Counter[SkipReason])
    """What the scanner left out, by reason."""
    stage_seconds: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STAGES, 0.0))
    """Wall-clock seconds spent in each of :data:`STAGES`, added up over the run."""


def index_folders(
    roots: Sequence[Path],
    *,
    conn: sqlite3.Connection,
    embedder: Embedder,
    settings: Settings,
    clock: Callable[[], float] = time.monotonic,
    on_file: Callable[[FoundFile, IndexReport], None] | None = None,
    timer: Callable[[], float] = time.perf_counter,
    should_stop: Callable[[], bool] | None = None,
    prune_outside_roots: bool = False,
) -> IndexReport:
    """Bring the index up to date with the files under ``roots`` (see the module docstring).

    ``conn`` is an open index database (:func:`deepsearch.store.db.connect`). ``clock`` (seconds)
    times the saves; ``on_file`` is called after each file, e.g. to show progress; ``timer``
    (seconds) times the stages in ``IndexReport.stage_seconds``.

    ``should_stop`` is asked after each file; when it says yes, the work so far is saved and
    :class:`IndexingStopped` is raised. ``prune_outside_roots``: ``roots`` are all the folders
    the index should hold (the app's folder list), so files outside them leave the index (a
    folder was removed). Without it, other folders' files are kept, so ``deepsearch index
    <one folder>`` doesn't drop the rest.

    Only one run per index at a time, across processes (``store/run_lock.py``): if another run
    holds it, :class:`IndexingError` is raised before anything is touched.
    """
    try:
        with run_lock(settings.storage.db_path):
            run = _Run(conn, embedder, settings, clock, on_file, timer, should_stop)
            return run.run(roots, prune_outside_roots=prune_outside_roots)
    except RunLockedError as exc:
        raise IndexingError(
            f"{exc} Another `deepsearch index` or the DeepSearch app is indexing; "
            "wait for it to finish."
        ) from exc


class _Run:
    def __init__(
        self,
        conn: sqlite3.Connection,
        embedder: Embedder,
        settings: Settings,
        clock: Callable[[], float],
        on_file: Callable[[FoundFile, IndexReport], None] | None,
        timer: Callable[[], float] = time.perf_counter,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        self._timer = timer
        self._should_stop = should_stop
        self._conn = conn
        self._embedder = embedder
        self._settings = settings
        self._clock = clock
        self._on_file = on_file
        self._rules = ScanRules.from_settings(settings.index)
        self._path = settings.storage.vectors_path
        self._text_store = chunk_text.store_for(settings.storage.chunk_text)
        self._save_every = settings.vector_index.save_every_minutes * 60
        self._unsaved: list[int] = []
        """Files whose vectors are in memory but not yet in the saved index file."""
        self._dirty_since: float | None = None
        """When the index in memory first differed from the saved file; ``None``: no difference."""
        self._fresh_reason: str | None = None
        """Why the run started from an empty index, if it did."""
        self._written: set[str] = set()
        """Content hashes read and stored in this run: another file with one of them is a copy,
        even while its content is still ``pending``."""
        self.report = IndexReport()

    @contextmanager
    def _timed(self, stage: str) -> Iterator[None]:
        """Add the time spent inside the block to ``stage`` (also when it raises)."""
        start = self._timer()
        try:
            yield
        finally:
            self.report.stage_seconds[stage] += self._timer() - start

    def run(self, roots: Sequence[Path], *, prune_outside_roots: bool = False) -> IndexReport:
        _check_chunk_size(self._embedder, self._settings)
        self._index = self._open_index()
        self._repair()
        self._check_cap()
        self._check_text_cap()
        with self._timed("db_write"):
            self.report.text_repacked = chunk_text.ensure_packed(self._conn, self._text_store)
            records = catalog.file_records(self._conn)
        seen: set[str] = set()
        scanned: list[Path] = []
        online_only_folders: list[Path] = []

        by_name: list[SkippedEntry] = []

        def keep_by_name(entry: SkippedEntry) -> None:
            """A file whose text isn't read is still there: it is seen (not deleted) and kept by
            its name. An online-only folder can't be listed without downloading it."""
            if entry.is_dir:
                if entry.reason is SkipReason.CLOUD_ONLY:
                    online_only_folders.append(entry.path)
            elif entry.reason in NAME_ONLY_REASONS:
                seen.add(str(entry.path))
                by_name.append(entry)

        try:
            for root in outermost_roots(roots):
                try:
                    with self._timed("scan"):
                        found_files = list(
                            scan([root], self._rules, self.report.skipped, keep_by_name)
                        )
                except NotADirectoryError:
                    self._missing(root)
                    continue
                # Smallest first: most files are searchable at the first save, huge ones come last.
                for found in sorted(found_files, key=lambda found: (found.size, str(found.path))):
                    seen.add(str(found.path))
                    self._update(found, records.get(str(found.path)))
                    if self._on_file is not None:
                        self._on_file(found, self.report)
                    if self._should_stop is not None and self._should_stop():
                        raise IndexingStopped
                    if self._save_due():
                        self._save()
                for entry in by_name:
                    self._keep_name(entry, records.get(str(entry.path)))
                by_name.clear()
                # A drive unplugged during the scan looks like an empty folder: don't trust it.
                if _is_folder(root):
                    scanned.append(root)
                else:
                    self._missing(root)
            self._delete_missing(records, seen, scanned, online_only_folders)
            if prune_outside_roots:
                self._delete_outside(records, roots)
        except (KeyboardInterrupt, IndexingStopped):
            log.warning("Stopped: saving the work done so far")
            self._save()
            raise
        self._save()
        log.info(
            "Indexing done: %d files found, %d embedded (%d chunks), %d copies, %d unchanged, "
            "%d touched, %d empty, %d failed, %d deleted, %d saves",
            self.report.found,
            self.report.embedded,
            self.report.chunks,
            self.report.copies,
            self.report.unchanged,
            self.report.touched,
            self.report.empty,
            self.report.failed,
            self.report.deleted,
            self.report.saves,
        )
        log.debug(
            "Seconds per stage: %s",
            ", ".join(
                f"{stage} {seconds:.2f}" for stage, seconds in self.report.stage_seconds.items()
            ),
        )
        return self.report

    def _open_index(self) -> VectorIndex:
        """The saved index, or a new empty one when the settings changed or the file is unusable."""
        dims = self._embedder.dims
        wanted = _vector_settings(self._embedder, self._settings)
        stored = {key: get_meta(self._conn, key) for key in wanted}
        if stored["embed_model"] is not None and stored["embed_engine"] is None:
            stored["embed_engine"] = LEGACY_ENGINE  # made before the engine was recorded
        if any(value is not None for value in stored.values()) and stored != wanted:
            changed = ", ".join(key for key in wanted if stored[key] != wanted[key])
            self._fresh_reason = f"the model or chunk settings changed ({changed})"
            log.warning("Every file will be embedded again: %s", self._fresh_reason)
            # The old vectors leave the disk before the new settings are recorded, so a crash in
            # between can't pair old vectors with the new model.
            self._path.unlink(missing_ok=True)
        if stored != wanted:
            with transaction(self._conn):
                for key, value in wanted.items():
                    set_meta(self._conn, key, value)
        if self._fresh_reason is None:
            try:
                return load_index(self._path, dims=dims, settings=self._settings.vector_index)
            except VectorIndexError as exc:
                if self._path.exists():
                    self._fresh_reason = f"the vector index file can't be used: {exc}"
                    log.warning("Starting a new vector index: %s", self._fresh_reason)
                else:
                    self._fresh_reason = f"the vector index file is missing: {self._path}"
        index = new_index(dims, self._settings.vector_index)
        self._mark_dirty()  # write the new file even if nothing is added to it
        return index

    def _repair(self) -> None:
        """Make the index and the database agree after a crash or a lost file (ADR-003)."""
        in_index = np.asarray(self._index.chunk_ids(), dtype=np.int64)
        stale = np.setdiff1d(in_index, catalog.chunk_ids(self._conn))
        if stale.size:
            log.info("Removing %d vectors left over from an earlier run", stale.size)
            self.report.stale_vectors = self._forget(stale.tolist())
        chunk_ids, content_ids = catalog.indexed_chunks(self._conn)
        without_vectors = np.unique(content_ids[~np.isin(chunk_ids, in_index)])
        if without_vectors.size:
            with self._timed("db_write"):
                self.report.repaired = catalog.mark_pending(self._conn, without_vectors.tolist())
            if self._fresh_reason is not None:
                self.report.redo_all = self._fresh_reason
            log.warning(
                "%d indexed files have no vectors and will be embedded again", self.report.repaired
            )

    def _check_cap(self) -> None:
        """If the cap on chunks per file changed, send back the files it affects: those longer
        than the smaller of the old and new caps (an index from before the cap had none)."""
        cap = self._settings.chunking.max_chunks_per_file
        wanted = CAP_NONE if cap is None else str(cap)
        stored = get_meta(self._conn, CAP_KEY) or CAP_NONE
        if stored != wanted:
            caps = [int(value) for value in (stored, wanted) if value != CAP_NONE]
            with self._timed("db_write"):
                affected = catalog.contents_longer_than(self._conn, min(caps))
                self.report.recapped = catalog.mark_pending(self._conn, affected)
            if self.report.recapped:
                log.warning(
                    "%d long files will be embedded again: the cap on chunks per file changed",
                    self.report.recapped,
                )
        if get_meta(self._conn, CAP_KEY) != wanted:
            set_meta(self._conn, CAP_KEY, wanted)

    def _check_text_cap(self) -> None:
        """If the cap on stored text per file changed, send back the files it affects: those
        holding at least the smaller of the old and new caps. A cut file always holds at least its
        cap, because the chunk that crosses the mark is kept (an index from before the cap had
        none)."""
        cap = self._settings.chunking.max_text_mb_per_file
        wanted = CAP_NONE if cap is None else str(float(cap))  # 4 and 4.0 are the same cap
        stored = get_meta(self._conn, TEXT_CAP_KEY) or CAP_NONE
        if stored != wanted:
            caps = [float(value) for value in (stored, wanted) if value != CAP_NONE]
            with self._timed("db_write"):
                affected = catalog.contents_with_text_of_at_least(self._conn, int(min(caps) * MB))
                self.report.text_recapped = catalog.mark_pending(self._conn, affected)
            if self.report.text_recapped:
                log.warning(
                    "%d big files will be read again: the cap on stored text per file changed",
                    self.report.text_recapped,
                )
            set_meta(self._conn, TEXT_CAP_KEY, wanted)

    def _update(self, found: FoundFile, record: FileRecord | None) -> None:
        """Bring one file's rows and vectors up to date."""
        self.report.found += 1
        # A pending file is unfinished work: redone even if it looks unchanged. A file kept by
        # name only whose text can now be read (its type was added, say) is read.
        unfinished = (FileStatus.PENDING, FileStatus.NAME_ONLY)
        done = record if record is not None and record.status not in unfinished else None
        if done is not None and (done.size, done.mtime_ns) == (found.size, found.mtime_ns):
            self.report.unchanged += 1
            return
        try:
            with self._timed("hash"):
                content_hash = _sha256(found.path)
        except OSError as exc:
            self._fail(_facts(found, None), f"Can't read the file: {exc.strerror or exc}")
            return
        if done is not None and done.content_hash == content_hash:
            with self._timed("db_write"):
                catalog.update_stat(self._conn, done.id, found.size, found.mtime_ns)
            self.report.touched += 1
            return
        with self._timed("db_write"):
            stored = catalog.find_content(self._conn, content_hash, other_than=str(found.path))
        # A pending content from an earlier run is unfinished: it is read and embedded again.
        if stored is not None and (
            stored.status is not FileStatus.PENDING or content_hash in self._written
        ):
            self._share(found, content_hash, stored.id)
            return
        self._embed_file(found, content_hash)

    def _keep_name(self, entry: SkippedEntry, record: FileRecord | None) -> None:
        """Store a file whose text isn't read by its name only (unless that is already done)."""
        if record is not None:
            if record.status is FileStatus.NAME_ONLY and (record.size, record.mtime_ns) == (
                entry.size,
                entry.mtime_ns,
            ):
                return  # unchanged
            if entry.reason is SkipReason.CLOUD_ONLY and record.status is not FileStatus.NAME_ONLY:
                return  # read while it was on the disk: its text stays searchable
        facts = FileFacts(
            str(entry.path), entry.path.suffix.lstrip(".").lower(), entry.size, entry.mtime_ns, None
        )
        with self._timed("db_write"):
            written = catalog.write_name_only(self._conn, facts)
        self._forget(written.removed_chunk_ids)  # its text was indexed before: no longer
        self.report.name_only += 1

    def _share(self, found: FoundFile, content_hash: str, content_id: int) -> None:
        """Store a copy of a stored content: no reading, no embedding (ADR-016)."""
        # A copy is not read: it has the language of the stored file it is a copy of.
        row = self._conn.execute(
            "SELECT lang FROM files WHERE content_hash = ? AND lang IS NOT NULL LIMIT 1",
            (content_hash,),
        ).fetchone()
        facts = _facts(found, content_hash, row[0] if row else "en")
        with self._timed("db_write"):
            written = catalog.link_file(self._conn, facts, content_id)
        self._forget(written.removed_chunk_ids)
        if written.status is FileStatus.PENDING:  # marked indexed with its content, at the save
            self._unsaved.append(written.file_id)
        self.report.copies += 1

    def _chunk(self, segments: Sequence[Segment]) -> tuple[Sequence[Chunk], bool]:
        """The file's chunks within the text cap, and whether the cap cut the file."""
        chunking = self._settings.chunking

        def chunk(part: Sequence[Segment]) -> list[Chunk]:
            return chunk_segments(
                part,
                self._embedder.count_tokens,
                max_tokens=chunking.max_tokens,
                overlap_tokens=chunking.overlap_tokens,
            )

        if chunking.max_text_mb_per_file is None:
            return chunk(segments), False
        return chunk_within_cap(segments, chunk, int(chunking.max_text_mb_per_file * MB))

    def _embed_file(self, found: FoundFile, content_hash: str) -> None:
        facts = _facts(found, content_hash)
        try:
            with self._timed("extract"):
                segments = extract(found.path)  # a list: the file is fully read here
            with self._timed("chunk"):
                chunks, cut = self._chunk(segments)
        except Exception as exc:  # a damaged or unusual file: record it and go on (CLAUDE.md)
            self._fail(facts, _describe(exc))
            return
        if cut:
            self.report.text_cut += 1
        if chunks:  # a file without text keeps the default
            facts = replace(facts, lang=detect(" ".join(chunk.text for chunk in chunks)))
        cap = self._settings.chunking.max_chunks_per_file
        embedded = chunks if cap is None else chunks[:cap]  # the rest: keyword search only
        vectors = None
        if chunks:
            with self._timed("chunk"):  # the tokenizer again
                title = _fit_title(
                    name_and_folder(found.path, found.root), chunks[0], self._embedder
                )
            passages = [
                Passage(chunk.text, title if ordinal == 0 else None)
                for ordinal, chunk in enumerate(embedded)
            ]
            with self._timed("embed"):
                vectors = self._embedder.embed_documents(passages)
        rows = [
            _new_chunk(chunk, vector=ordinal < len(embedded))
            for ordinal, chunk in enumerate(chunks)
        ]
        with self._timed("db_write"):
            written = catalog.write_file(self._conn, facts, rows, text_store=self._text_store)
        self._written.add(content_hash)
        self._forget(written.removed_chunk_ids)
        if vectors is None:
            self.report.empty += 1
            return
        with self._timed("vector_save"):
            self._index.add(written.chunk_ids[: len(embedded)], vectors)
        self._mark_dirty()
        self._unsaved.append(written.file_id)
        self.report.embedded += 1
        self.report.chunks += len(embedded)
        if len(chunks) > len(embedded):
            self.report.capped += 1
            self.report.keyword_only += len(chunks) - len(embedded)

    def _fail(self, facts: FileFacts, error: str) -> None:
        log.warning("Can't index %s: %s", facts.path, error)
        with self._timed("db_write"):
            written = catalog.write_failure(self._conn, facts, error)
        self._forget(written.removed_chunk_ids)
        self.report.failed += 1

    def _delete_missing(
        self,
        records: dict[str, FileRecord],
        seen: set[str],
        scanned: list[Path],
        online_only_folders: list[Path],
    ) -> None:
        """Remove the files that are gone from the folders scanned to the end. Files inside an
        online-only folder stay: listing the folder would download it, so we can't tell."""
        gone = [
            record.id
            for path, record in records.items()
            if path not in seen
            and any(is_within(Path(path), root) for root in scanned)
            and not any(is_within(Path(path), folder) for folder in online_only_folders)
        ]
        if gone:
            with self._timed("db_write"):
                removed = catalog.delete_files(self._conn, gone)
            self._forget(removed)
            self.report.deleted = len(gone)

    def _delete_outside(self, records: dict[str, FileRecord], roots: Sequence[Path]) -> None:
        """Remove the files under none of ``roots``: their folder was taken off the list."""
        kept = outermost_roots(roots)
        outside = [
            record.id
            for path, record in records.items()
            if not any(is_within(Path(path), root) for root in kept)
        ]
        if outside:
            with self._timed("db_write"):
                removed = catalog.delete_files(self._conn, outside)
            self._forget(removed)
            self.report.deleted += len(outside)

    def _missing(self, root: Path) -> None:
        log.warning("Can't reach %s: its files are left as they are", root)
        self.report.missing_roots.append(root)

    def _forget(self, chunk_ids: Sequence[int]) -> int:
        """Remove these chunks' vectors from the index in memory. Returns how many were there."""
        with self._timed("vector_save"):
            removed = self._index.remove(chunk_ids) if chunk_ids else 0
        if removed:
            self._mark_dirty()
        return removed

    def _mark_dirty(self) -> None:
        if self._dirty_since is None:
            self._dirty_since = self._clock()

    def _save_due(self) -> bool:
        return (
            self._dirty_since is not None and self._clock() - self._dirty_since >= self._save_every
        )

    def _save(self) -> None:
        """Write the index file if it changed, then mark the files it now holds ``indexed``."""
        if self._dirty_since is not None:
            with self._timed("vector_save"):
                self._index.save(self._path)
            self._dirty_since = None
            self.report.saves += 1
        if self._unsaved:
            with self._timed("db_write"):
                catalog.mark_indexed(self._conn, self._unsaved, self._embedder.spec.name)
            self._unsaved = []


def _vector_settings(embedder: Embedder, settings: Settings) -> dict[str, str]:
    """Everything the stored vectors depend on: if one of these changes, they must be redone."""
    model = IndexModel(
        embedder.spec.name, embedder.spec.revision, embedder.dims, settings.models.engine
    )
    return {
        **model.as_meta(),
        "chunk_max_tokens": str(settings.chunking.max_tokens),
        "chunk_overlap_tokens": str(settings.chunking.overlap_tokens),
    }


def _check_chunk_size(embedder: Embedder, settings: Settings) -> None:
    """Refuse chunks longer than the model reads: it would silently cut off their ends."""
    spec = embedder.spec
    prompt = embedder.count_tokens(spec.format_document(""))
    room = spec.max_tokens - SPECIAL_TOKENS - prompt
    if settings.chunking.max_tokens > room:
        raise IndexingError(
            f"chunking.max_tokens is {settings.chunking.max_tokens}, but {spec.name} reads at "
            f"most {room} tokens of text per chunk (its limit of {spec.max_tokens} minus its "
            "prompt): set chunking.max_tokens lower"
        )


def _fit_title(title: str, first_chunk: Chunk, embedder: Embedder) -> str | None:
    """The title, shortened if needed so that prompt + title + chunk fit in what the model reads.

    Words are dropped from the end, so the folder goes before the file name. Usually the whole
    title fits: chunks are at most ``chunking.max_tokens`` (400 of e5's 512).
    """
    spec = embedder.spec
    limit = spec.max_tokens - SPECIAL_TOKENS
    words = title.split()
    while words:
        candidate = " ".join(words)
        if embedder.count_tokens(spec.format_document(first_chunk.text, candidate)) <= limit:
            return candidate
        words.pop()
    return None


def _facts(found: FoundFile, content_hash: str | None, lang: str = "en") -> FileFacts:
    return FileFacts(
        path=str(found.path),
        ext=found.ext,
        size=found.size,
        mtime_ns=found.mtime_ns,
        content_hash=content_hash,
        lang=lang,
    )


def chunk_within_cap(
    segments: Sequence[Segment],
    chunk: Callable[[Sequence[Segment]], list[Chunk]],
    cap: int,
) -> tuple[Sequence[Chunk], bool]:
    """``chunk(segments)`` cut at the text cap (:func:`_within_text_cap`), and whether it cut.

    Only the file's first :data:`HEAD_FACTOR` x ``cap`` characters are chunked, when that is
    enough: the result is the same as chunking everything, because a chunk depends only on the
    text before and at it. To be sure the shortened text didn't shape a kept chunk, at least two
    chunks must come after the kept ones; otherwise (say, a file that is mostly blank space, so
    little of it is stored) everything is chunked.
    """
    head, shortened = _head(segments, HEAD_FACTOR * cap)
    chunks = chunk(head)
    kept = _within_text_cap(chunks, cap)
    if shortened and len(chunks) - len(kept) < 2:
        chunks = chunk(segments)
        kept = _within_text_cap(chunks, cap)
    return kept, len(kept) < len(chunks)


def _head(segments: Sequence[Segment], size: int) -> tuple[list[Segment], bool]:
    """The segments holding the first ``size`` characters (the last one cut there), and whether
    anything was left out."""
    head: list[Segment] = []
    total = 0
    for segment in segments:
        room = size - total
        if room <= 0:
            return head, True
        if len(segment.text) > room:
            head.append(replace(segment, text=segment.text[:room]))
            return head, True
        head.append(segment)
        total += len(segment.text)
    return head, False


def _within_text_cap(chunks: Sequence[Chunk], cap: int) -> Sequence[Chunk]:
    """The chunks that start before ``cap`` bytes of stored text (UTF-8). The one that crosses the
    mark is kept, so a cut file holds at least ``cap``: a later change of the cap can find it."""
    stored = 0
    for count, chunk in enumerate(chunks):
        if stored >= cap:
            return chunks[:count]
        stored += len(chunk.text.encode("utf-8"))
    return chunks


def _new_chunk(chunk: Chunk, *, vector: bool) -> NewChunk:
    locator = chunk.locator
    return NewChunk(
        chunk.text, locator.kind, locator.start, locator.end, detect(chunk.text), vector
    )


def _sha256(path: Path) -> str:
    with open(fs_path(path), "rb") as file:  # noqa: PTH123 - fs_path gives a str (long paths)
        return hashlib.file_digest(file, "sha256").hexdigest()


def _describe(exc: Exception) -> str:
    """The error as stored in ``files.error``: the message alone for the errors we raise."""
    return str(exc) if isinstance(exc, ExtractionError) else f"{type(exc).__name__}: {exc}"


def _is_folder(path: Path) -> bool:
    return Path(fs_path(path)).is_dir()
