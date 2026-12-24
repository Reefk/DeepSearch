"""The indexing pipeline: keeps the database and the vector index in step with the files on disk.

One run of :func:`index_folders` (ADR-023):

1. **Settings check.** The model (name, version, vector size) and the chunk sizes are stored in
   ``meta``. If the model changed, every file is embedded again from its stored chunks (old and
   new vectors can't be compared); if the chunk sizes changed, every file is also read again. The
   old vector files are deleted before the new settings are recorded, so search never pairs old
   vectors with the new model, and ``meta`` marks the rebuild until no file waits for a vector
   (``catalog.REBUILD_KEY``): meaning search covers the files embedded so far, as on a first
   install (ADR-023 step 9). A new cap on chunks per file or on stored text per file sends back
   only the files it affects, to be read again.
2. **Repair** (ADR-003). The saved vector index is compared with the database. Vectors whose chunk
   the database no longer knows (left over from a crash) are removed. Indexed files whose vectors
   are missing (the index file was lost or damaged) go back to ``pending``: their stored chunks are
   embedded again; nothing is read.
3. **Check scan.** Each folder is listed. A file whose size and modification time are what the
   database knows is left alone; every other file becomes a job in the queue
   (:mod:`deepsearch.store.jobs`): files changed in the last :data:`RECENT_DAYS` days first, then
   those in the user's Documents and Desktop (:mod:`deepsearch.ingest.user_folders`), then the
   rest; the smallest first within each. Files kept by name only and files that are gone are
   handled here, without reading anything (see "Deleted files" below).
4. **Keyword pass**: each job brings one path up to date, without the model ("index this file"):

   - gone: removed with its chunks and vectors, unless its folder can't be reached (an unplugged
     drive: then nothing changes and the job waits);
   - same content (sha256) as stored: only the new size and time are stored;
   - a copy of a content already stored (another file with the same bytes): it shares that
     content's chunks and vectors and takes its state, without being read (ADR-016);
   - otherwise: read, cut into chunks and stored as ``pending``, so keyword search finds it at
     once. Only the first ``chunking.max_chunks_per_file`` chunks will get a vector; the rest of a
     long file is kept for keyword search (ADR-004 amendment). A changed file's chunks whose text
     didn't change keep their vectors (copied to the new chunks), so the embedding pass embeds
     only the changed part (ADR-017); the first chunk only if its vector carries this file's
     name.

   A file that can't be read is recorded as ``failed`` and tried again when it changes. One that
   can't be opened (another program has it locked) is tried again later (``store/jobs.py``) and
   recorded as ``failed`` after the last try. A file with no text is ``empty``.
5. **Embedding pass.** The stored chunks of the ``pending`` files are embedded in the queue's
   order: recently changed, then the user's folders, then the rest, the smallest first within
   each. The first chunk has the file's cleaned name and folder in front. A content shared by
   copies is embedded once. No file is read again.
6. **Saving** (ADR-003 and its amendment). Every ``vector_index.save_every_minutes`` and at the end,
   but only if vectors were added or removed since the last save, the index file is rewritten
   atomically. Only then are the files whose vectors it holds marked ``indexed``. Ctrl+C or a stop
   request saves first, then stops; the jobs not done yet stay in the queue.

7. **Photo pass** (Phase 10, ADR-008, :mod:`deepsearch.ingest.photos`): each indexed photo gets a
   thumbnail, and with an image model a vector from it, in a vector file of its own. The
   thumbnails alone are already made before step 5: they are quick, and embedding isn't.

8. **Scan pass** (Phase 12, ADR-012, :mod:`deepsearch.ingest.scans`): the pages of PDFs that hold
   only a picture are read by the page reader, last because it takes seconds a page. Each page's
   text is stored at once (``store/scans.py``), so a stopped run goes on where it was. After a
   file's last page the file is stored again with that text, and embedded; its other chunks keep
   their vectors.

9. **Photo text pass** (:mod:`deepsearch.ingest.photo_text`, ``ocr.photos``): the page reader looks
   at each photo once, the likeliest to hold text first. The text it reads becomes chunks after the
   photo's own one, which stays, with the photo's vector and thumbnail. Several photos are read at
   once (:mod:`deepsearch.models.side_by_side`).

**Deleted files.** Files in the database that weren't found under a folder that was scanned to the
end are removed, with their vectors. A folder that can't be reached (an unplugged drive) is left as
it is, and so are files that OneDrive made online-only (Windows frees up files not opened for a
while) and everything inside an online-only folder: they are still there, but reading them would
download them, so their entries stay as they were.

A problem with one file never stops the run. A problem with the model or the database does: it isn't
the file's fault, and recording every file as failed would hide it.
"""

import hashlib
import logging
import os
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

import numpy as np

from deepsearch.core.config import Settings
from deepsearch.ingest import user_folders
from deepsearch.ingest.extract import ExtractionError, Segment, extract
from deepsearch.ingest.extract.image import IMAGE_EXTENSIONS, UnreadableNowError
from deepsearch.ingest.fs import fs_path
from deepsearch.ingest.photo_text import Opener, likely_first, usable
from deepsearch.ingest.photo_text import segment as photo_text_segment
from deepsearch.ingest.photos import PhotoReport, photo_pass
from deepsearch.ingest.scanner import (
    FoundFile,
    ScanRules,
    SkippedEntry,
    SkipReason,
    check_file,
    is_within,
    outermost_roots,
    scan,
)
from deepsearch.ingest.scans import scanned_pages, with_scans
from deepsearch.models.embedder import Embedder, Passage
from deepsearch.models.image_model import ImageEmbedder
from deepsearch.models.page_reader import OpenPicture, PageReader, PageText, one_by_one
from deepsearch.models.registry import ModelError
from deepsearch.store import catalog, chunk_text, delta, jobs, reading, scans, share
from deepsearch.store.catalog import (
    LEGACY_ENGINE,
    FileFacts,
    FileRecord,
    FileStatus,
    IndexModel,
    NewChunk,
    PendingFile,
)
from deepsearch.store.db import get_meta, set_meta, transaction
from deepsearch.store.jobs import Action, Job, NewJob, Priority
from deepsearch.store.run_lock import RunLockedError, run_lock, stop_path
from deepsearch.store.vectors import (
    VectorIndex,
    VectorIndexError,
    load_index,
    new_index,
    temporary_of,
)
from deepsearch.text.chunker import Chunk, chunk_segments
from deepsearch.text.lang import detect
from deepsearch.text.names import name_and_folder

log = logging.getLogger(__name__)

CAP_KEY = "chunk_max_per_file"
"""``meta`` key of the cap on chunks with a vector per file; ``none`` when there is no cap."""
CAP_NONE = "none"
TEXT_CAP_KEY = "text_max_mb_per_file"
"""``meta`` key of the cap on stored text per file; ``none`` when there is no cap."""
CHUNK_KEYS = ("chunk_max_tokens", "chunk_overlap_tokens")
"""``meta`` keys of the chunk sizes: when one changes, every file is read again."""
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
RECENT_DAYS = 30
"""Files changed within this many days are queued before the others: likely what the user looks
for first."""
MAX_DEATHS = 2
"""A file is given up (recorded as failed, until it changes) once this many runs died while reading
it. Not at the first: a power cut or a kill can hit any file."""
NS_PER_DAY = 86_400 * 1_000_000_000


STAGES = ("scan", "hash", "extract", "chunk", "embed", "db_write", "vector_save")
"""The parts of a run that are timed (``IndexReport.stage_seconds``): listing the folders, hashing,
reading the files, cutting them into chunks (the tokenizer), embedding, writing the database, and
adding to / saving the vector index."""


class IndexingError(Exception):
    """The run can't start: the settings don't fit the model, or another run holds the index."""


class IndexingStopped(Exception):  # noqa: N818 - not an error: the caller asked for it
    """The run stopped because ``should_stop`` said so. The work done so far is saved."""


class _Locked(Exception):  # noqa: N818 - a passing state of the file, handled inside the run
    """The file can't be opened now (another program has it locked): try it again later."""

    def __init__(self, error: str) -> None:
        super().__init__(error)
        self.error = error


@dataclass(frozen=True, slots=True)
class _Photo:
    """A photo being read for text."""

    file: scans.Waiting
    found: FoundFile


@dataclass(slots=True)
class _PhotoQueue:
    """Where the photo text pass is."""

    waiting: Sequence[scans.Waiting]
    done: set[int] = field(default_factory=set[int])
    """Contents handed to the reader or given up."""
    out_of_reach: list[int] = field(default_factory=list[int])
    open: set[str] = field(default_factory=set[str])
    """Paths of the photos the reader has now: each has a mark."""
    suspects: list[scans.Waiting] = field(default_factory=list[scans.Waiting])
    """Photos that were open when an earlier run died."""
    alone: bool = False
    """The suspects' turn."""


@dataclass
class IndexReport:
    """What a run did."""

    found: int = 0
    """Files found by the scanner."""
    unchanged: int = 0
    touched: int = 0
    """Same content, new modification time: nothing was redone."""
    queued: int = 0
    """Files the check scan put in the queue: new, changed, or kept by name only before."""
    read: int = 0
    """Files read, cut into chunks and stored (the keyword pass)."""
    embedded: int = 0
    """Files whose stored chunks were embedded (the embedding pass)."""
    left_to_embed: int | None = None
    """Files the embedding pass still has to do, without PDFs and photos (they have a later step
    too); ``None`` before it. The database only knows at the next save (``store/share.py``)."""
    copies: int = 0
    """New or changed files with the same bytes as a stored file: they share its chunks and
    vectors, and nothing was read or embedded for them (ADR-016)."""
    capped: int = 0
    """Files read that are longer than ``chunking.max_chunks_per_file``: only their first chunks
    get a vector."""
    keyword_only: int = 0
    """Chunks of those files kept without a vector, for keyword search."""
    recapped: int = 0
    """Files sent back to be read again because the cap on chunks per file changed."""
    text_cut: int = 0
    """Files bigger than ``chunking.max_text_mb_per_file``: the rest of their text wasn't
    stored."""
    text_recapped: int = 0
    """Files sent back to be read again because the cap on stored text changed."""
    name_only: int = 0
    """Files stored (new or changed) by name only: their text isn't read (Phase 3)."""
    text_repacked: int = 0
    """Chunks whose stored text was repacked because ``storage.chunk_text`` changed (ADR-018)."""
    chunks: int = 0
    """Chunks embedded."""
    reused: int = 0
    """Chunks of changed files whose text didn't change: they kept their vectors instead of
    being embedded again (ADR-017)."""
    empty: int = 0
    failed: int = 0
    deleted: int = 0
    retitled: int = 0
    """Files renamed or moved (or a copy's original deleted): only their first chunk was embedded
    again, with the new name (ADR-023 step 6)."""
    saves: int = 0
    """Times the vectors were saved: their changes appended to the changes file, or the whole
    index file written (step 7 of ADR-023)."""
    merges: int = 0
    """Of the saves, times the whole index file was written, with the changes in it."""
    stale_vectors: int = 0
    """Vectors removed because the database no longer knows their chunk (left from a crash)."""
    repaired: int = 0
    """Indexed files sent back to be embedded again because their vectors were missing."""
    waiting: int = 0
    """Jobs left in the queue at the end: locked files waiting for another try, files on a drive
    that isn't plugged in, or files of folders this run didn't cover."""
    left: set[int] = field(default_factory=set[int])
    """Of the waiting jobs, the ids of those this run couldn't do at all: their drive isn't plugged
    in, or their folder isn't one of the run's."""
    redo_all: str | None = None
    """Why every file had to be embedded again, when it had to."""
    missing_roots: list[Path] = field(default_factory=list[Path])
    """Folders that couldn't be reached: their files were left as they were."""
    skipped: Counter[SkipReason] = field(default_factory=Counter[SkipReason])
    """What the scanner left out, by reason."""
    stage_seconds: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STAGES, 0.0))
    """Wall-clock seconds spent in each of :data:`STAGES`, added up over the run."""
    pages_scanned: int = 0
    """Scanned pages read by the page reader (the scan pass)."""
    scans: int = 0
    """PDFs that got text from their scanned pages."""
    photos_looked_at: int = 0
    """Photos looked at for text (the photo text pass)."""
    photos_with_text: int = 0
    """Of these, the photos whose text can now be searched."""
    photos: PhotoReport | None = None
    """What the photo pass did; None when it didn't run (no image model and no thumbnails)."""


def index_folders(
    roots: Sequence[Path],
    *,
    conn: sqlite3.Connection,
    embedder: Embedder,
    settings: Settings,
    clock: Callable[[], float] = time.monotonic,
    on_file: Callable[[FoundFile, IndexReport], None] | None = None,
    on_embedded: Callable[[Path, IndexReport], None] | None = None,
    timer: Callable[[], float] = time.perf_counter,
    should_stop: Callable[[], bool] | None = None,
    prune_outside_roots: bool = False,
    wall_clock: Callable[[], float] = time.time,
    only_queued: bool = False,
    first_folders: Sequence[Path] | None = None,
    image_model: ImageEmbedder | None = None,
    on_photo: Callable[[PhotoReport], None] | None = None,
    page_reader: PageReader | None = None,
) -> IndexReport:
    """Bring the index up to date with the files under ``roots`` (see the module docstring).

    ``conn`` is an open index database (:func:`deepsearch.store.db.connect`). ``clock`` (seconds)
    times the saves; ``on_file`` is called for each file the check scan finds and ``on_embedded``
    after each file embedded, e.g. to show progress; ``timer`` (seconds) times the stages in
    ``IndexReport.stage_seconds``; ``wall_clock`` (Unix seconds) times the retries of locked
    files, which the queue keeps across runs.

    ``should_stop`` is asked after each file read and each file embedded; when it says yes, the
    work so far is saved and :class:`IndexingStopped` is raised. A stop file
    (:func:`deepsearch.store.run_lock.request_stop`) stops a run the same way, from any process.

    ``prune_outside_roots``: ``roots`` are all the folders the index should hold (the app's
    folder list), so files outside them leave the index (a folder was removed). Without it, other
    folders' files are kept, so ``deepsearch index <one folder>`` doesn't drop the rest.

    ``only_queued``: no check scan; only the queued jobs are done (the watcher queued them), each
    file checked against the scan's rules on its own (:func:`check_file`).

    ``first_folders``: files in these folders go before the others (after the recently changed
    ones); by default the user's Documents and Desktop (:func:`user_folders.first_folders`).

    ``image_model``: give photos vectors from it at the end (:mod:`deepsearch.ingest.photos`), as
    well as thumbnails; ``on_photo`` is called after each photo. Without it, photos are found by
    name and folder only (and still get thumbnails).

    ``page_reader``: read the scanned pages of PDFs with it, last (the scan pass), then the text in
    photos (``ocr.photos``); ``on_embedded`` is called after each page and photo too. Without it,
    they have no text.

    Only one run per index at a time, across processes (``store/run_lock.py``): if another run
    holds it, :class:`IndexingError` is raised before anything is touched.
    """
    db_path = settings.storage.db_path
    asked = stop_path(db_path)

    def stop() -> bool:
        return asked.exists() or (should_stop is not None and should_stop())

    try:
        with run_lock(db_path):
            asked.unlink(missing_ok=True)  # asked of an earlier run
            run = _Run(
                conn,
                embedder,
                settings,
                clock,
                on_file,
                timer,
                stop,
                on_embedded=on_embedded,
                wall_clock=wall_clock,
                first_folders=(
                    user_folders.first_folders() if first_folders is None else first_folders
                ),
                image_model=image_model,
                on_photo=on_photo,
                page_reader=page_reader,
            )
            return run.run(roots, prune_outside_roots=prune_outside_roots, only_queued=only_queued)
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
        *,
        on_embedded: Callable[[Path, IndexReport], None] | None = None,
        wall_clock: Callable[[], float] = time.time,
        first_folders: Sequence[Path] = (),
        image_model: ImageEmbedder | None = None,
        on_photo: Callable[[PhotoReport], None] | None = None,
        page_reader: PageReader | None = None,
    ) -> None:
        self._page_reader = page_reader
        self._image_model = image_model
        self._on_photo = on_photo
        self._timer = timer
        self._first_folders = tuple(first_folders)
        self._should_stop = should_stop
        self._conn = conn
        self._embedder = embedder
        self._settings = settings
        self._clock = clock
        self._wall_clock = wall_clock
        self._on_file = on_file
        self._on_embedded = on_embedded
        self._rules = ScanRules.from_settings(settings.index)
        self._path = settings.storage.vectors_path
        self._text_store = chunk_text.store_for(settings.storage.chunk_text)
        self._save_every = settings.vector_index.save_every_minutes * 60
        self._roots: list[Path] = []
        self._unsaved: list[int] = []
        """Files whose vectors are in memory but not yet in the saved index file."""
        self._dirty_since: float | None = None
        """When the index in memory first differed from the saved file; ``None``: no difference."""
        self._delta = delta.delta_path(self._path)
        self._added: set[int] = set()
        self._removed: set[int] = set()
        """Chunk ids whose vectors were added or removed since the last save: what the next save
        appends to the changes file."""
        self._merge_next = False
        """The next save writes the whole index: it is new, or its changes file was unusable."""
        self._fresh_reason: str | None = None
        """Why the run started from an empty index, if it did."""
        self._read_all = False
        """The chunk sizes changed: every stored content is read again."""
        self._found: dict[str, FoundFile] = {}
        """The files this run's scan found, by path: the only ones the keyword pass reads."""
        self._gone: list[int] = []
        """Files the scan didn't find any more: removed after the keyword pass, so a renamed
        file found under its new name shares their stored content first (ADR-023 step 6)."""
        self._titles: dict[int, str] = {}
        """Contents whose first chunk was embedded in this run, and with which file's name:
        recorded once the vectors are saved."""
        self._reused: set[int] = set()
        """Chunks whose vector this run copied from an unchanged chunk of the same file
        (ADR-017): not embedded again."""
        self.report = IndexReport()
        self._left = self.report.left
        """Jobs this run leaves in the queue (:attr:`IndexReport.left`)."""

    @contextmanager
    def _timed(self, stage: str) -> Iterator[None]:
        """Add the time spent inside the block to ``stage`` (also when it raises)."""
        start = self._timer()
        try:
            yield
        finally:
            self.report.stage_seconds[stage] += self._timer() - start

    def run(
        self, roots: Sequence[Path], *, prune_outside_roots: bool = False, only_queued: bool = False
    ) -> IndexReport:
        _check_chunk_size(self._embedder, self._settings)
        self._roots = outermost_roots(roots)
        self._index = self._open_index()
        self._repair()
        if self._read_all:
            self._read_again_later(catalog.contents_longer_than(self._conn, 0))
        self._check_cap()
        self._check_text_cap()
        with self._timed("db_write"):
            self.report.text_repacked = chunk_text.ensure_packed(self._conn, self._text_store)
        try:
            if not only_queued:
                self._scan(roots, prune_outside_roots=prune_outside_roots)
            self._keyword_pass()
            self._delete_gone()
            if self._settings.images.thumbnails_mb > 0:
                self._photo_pass(None, waiting_too=True)  # pictures first, vectors take longer
            self._embedding_pass()
        except KeyboardInterrupt, IndexingStopped:
            log.warning("Stopped: saving the work done so far")
            self._save()
            raise
        self._save(last=True)
        if catalog.end_rebuild(self._conn):
            log.info("Every file has vectors of the new settings again")
        if self._image_model is not None or self._settings.images.thumbnails_mb > 0:
            self._photo_pass(self._image_model)
        if self._page_reader is not None:
            try:
                self._scan_pass(self._page_reader)
                if self._settings.ocr.photos:
                    self._photo_text_pass(self._page_reader)
            finally:  # also when stopped: the files done so far
                self._save(last=True)
        self.report.waiting = jobs.count(self._conn)
        log.info(
            "Indexing done: %d files found, %d read, %d embedded (%d chunks, %d reused), "
            "%d copies, %d unchanged, %d touched, %d empty, %d failed, %d deleted, "
            "%d saves (%d merged), %d jobs waiting",
            self.report.found,
            self.report.read,
            self.report.embedded,
            self.report.chunks,
            self.report.reused,
            self.report.copies,
            self.report.unchanged,
            self.report.touched,
            self.report.empty,
            self.report.failed,
            self.report.deleted,
            self.report.saves,
            self.report.merges,
            self.report.waiting,
        )
        log.debug(
            "Seconds per stage: %s",
            ", ".join(
                f"{stage} {seconds:.2f}" for stage, seconds in self.report.stage_seconds.items()
            ),
        )
        return self.report

    def _photo_pass(self, model: ImageEmbedder | None, *, waiting_too: bool = False) -> None:
        before = self.report.photos
        found = photo_pass(
            self._conn,
            self._settings,
            model,
            should_stop=self._should_stop or (lambda: False),
            clock=self._clock,
            on_photo=self._on_photo,
            waiting_too=waiting_too,
        )
        if before is not None:  # the thumbnails made before the embedding pass count too
            found.thumbnails += before.thumbnails
            found.dropped += before.dropped
        self.report.photos = found
        log.info(
            "Photo pass: %d embedded, %d thumbnails, %d failed, %d waiting, %d removed (%.1f s)",
            found.embedded,
            found.thumbnails,
            found.failed,
            found.waiting,
            found.removed,
            found.seconds,
        )
        if found.stopped:
            raise IndexingStopped

    def _scan_pass(self, reader: PageReader) -> None:
        """Read the scanned pages of the PDFs not looked at yet, the smallest file first."""
        done: set[int] = set()
        for waiting in scans.waiting(self._conn, reader.key):
            if waiting.content_id in done:  # a copy
                continue
            self._stop_if_asked()
            found = self._to_look_at(waiting)
            if found is None or _changed(found, waiting):
                continue  # a copy may be there
            done.add(waiting.content_id)
            try:
                self._read_scans(reader, waiting, found)
            except ModelError as exc:  # no network for the download, say: the next run tries again
                log.warning("Scanned pages are left for the next run: %s", exc)
                return
            if self._save_due():
                self._save()

    def _to_look_at(self, file: scans.Waiting) -> FoundFile | None:
        """The file, if it can be read now; None if it is gone, online-only or left out."""
        path = Path(file.path)
        root = self._root_of(path)
        found = None if root is None else check_file(path, root, self._rules)
        return found if isinstance(found, FoundFile) else None

    def _photo_text_pass(self, reader: PageReader) -> None:
        """Look for text in the photos not looked at yet, the likeliest to hold some first.

        Several photos are read at once, but only the reader works on other threads: choosing the
        photos, their marks (``store/reading.py``) and storing the texts stay on this one. When a
        run dies, every photo open then has a mark, and only one of them did it. So photos with a
        mark are read last, one by one: the next death leaves a second mark on the guilty one only.
        """
        photos = _PhotoQueue(scans.waiting(self._conn, reader.key, photos=True))
        photos.waiting = likely_first(self._conn, self._settings, self._image_model, photos.waiting)
        words = self._settings.ocr.min_photo_words
        try:
            self._store_texts(
                reader.key,
                photos,
                reader.read_many(self._to_read(reader.key, photos), min_words=words),
            )
            photos.waiting, photos.alone = photos.suspects, True
            self._store_texts(
                reader.key,
                photos,
                one_by_one(reader, self._to_read(reader.key, photos), min_words=words),
            )
        except ModelError as exc:
            log.warning("Text in photos is left for the next run: %s", exc)
            return
        finally:  # not reached when the process dies: then the marks stay
            for path in photos.open:
                reading.finish(self._conn, path)
        share.set_photos_out_of_reach(
            self._conn, sum(content_id not in photos.done for content_id in photos.out_of_reach)
        )

    def _to_read(
        self, reader_key: str, photos: _PhotoQueue
    ) -> Iterator[tuple[_Photo, OpenPicture]]:
        """The photos to read now, each marked just before the reader gets it."""
        opener = Opener(int(self._settings.images.decode_budget_mb * MB))
        for photo in photos.waiting:
            if photo.content_id in photos.done:  # a copy
                continue
            self._stop_if_asked()
            found = self._to_look_at(photo)
            if found is None:
                photos.out_of_reach.append(photo.content_id)
                continue
            if _changed(found, photo):
                continue
            version = f"photo text {_version(found)}"
            deaths = reading.deaths(self._conn, photo.path, version)
            if deaths and not photos.alone:
                photos.suspects.append(photo)
                continue
            photos.done.add(photo.content_id)
            if deaths >= MAX_DEATHS:
                log.warning("Text in %s skipped: DeepSearch stopped on it", photo.path)
                scans.finish(self._conn, photo.content_id, reader_key)
                reading.finish(self._conn, photo.path)
                continue
            reading.start(self._conn, photo.path, version)
            photos.open.add(photo.path)
            yield _Photo(photo, found), partial(opener.open, found.path)

    def _store_texts(
        self,
        reader_key: str,
        photos: _PhotoQueue,
        texts: Iterator[tuple[_Photo, PageText | Exception]],
    ) -> None:
        """Store and embed each photo's text as it comes."""
        while True:
            with self._timed("extract"):  # the wait for the next one
                read = next(texts, None)
            if read is None:
                return
            photo, text = read
            self._store_text(reader_key, photo.file, text)
            reading.finish(self._conn, photo.file.path)
            photos.open.discard(photo.file.path)
            if self._on_embedded is not None:
                self._on_embedded(photo.found.path, self.report)
            if self._save_due():
                self._save()

    def _store_text(
        self, reader_key: str, photo: scans.Waiting, text: PageText | Exception
    ) -> None:
        content_id = photo.content_id
        if isinstance(text, UnreadableNowError | OSError):  # locked, say: the next run tries again
            log.info("Can't open %s now: %s", photo.path, _describe(text))
            return
        if isinstance(text, Exception):  # one damaged photo never stops the run
            log.warning("Can't look for text in %s: %s", photo.path, _describe(text))
        elif text.text:
            scans.put_page(self._conn, content_id, 1, reader_key, text.text, text.confidence)
        else:
            scans.drop_page(self._conn, content_id, 1)
        self.report.photos_looked_at += 1
        self._store_photo_text(photo)
        scans.finish(self._conn, content_id, reader_key)

    def _store_photo_text(self, photo: scans.Waiting) -> None:
        cap = self._settings.chunking.max_chunks_per_file
        rows = [
            _new_chunk(chunk, vector=cap is None or ordinal < cap)
            for ordinal, chunk in enumerate(self._photo_text(photo.content_hash), start=1)
        ]
        with self._timed("db_write"):
            removed, new_ids = catalog.set_photo_text(
                self._conn, photo.content_id, rows, text_store=self._text_store
            )
        self._forget(removed)
        if not removed and not new_ids:
            return
        embed = [(i, row.text) for i, row in zip(new_ids, rows, strict=True) if row.vector]
        if embed:
            with self._timed("embed"):
                vectors = self._embedder.embed_documents([Passage(text) for _, text in embed])
            with self._timed("vector_save"):
                self._index.add([i for i, _ in embed], vectors)
            self._note_added([i for i, _ in embed])
        # The photo's own chunk keeps its vector, and the name in it: nothing to record there.
        self._unsaved.extend(
            pending.id
            for pending in catalog.pending_files(self._conn)
            if pending.content_id == photo.content_id
        )
        self.report.photos_with_text += bool(new_ids)

    def _photo_text(self, content_hash: str) -> Sequence[Chunk]:
        """The text read in a photo, if it can be used, as chunks."""
        read = scans.photo_text(self._conn, content_hash)
        if read is None or not usable(*read, self._settings.ocr):
            return []
        with self._timed("chunk"):
            return self._chunk([photo_text_segment(read[0])])[0]

    def _read_scans(self, reader: PageReader, file: scans.Waiting, found: FoundFile) -> None:
        """Read one PDF's scanned pages, then store and embed the file with their text."""
        content_id = file.content_id
        version = f"scan {_version(found)}"
        if reading.deaths(self._conn, file.path, version) >= MAX_DEATHS:
            log.warning("Scanned pages of %s skipped: DeepSearch stopped on them", file.path)
            scans.finish(self._conn, content_id, reader.key)
            reading.finish(self._conn, file.path)
            return
        read_before = scans.pages_read(self._conn, content_id, reader.key)
        limit = self._settings.ocr.max_pages_per_file
        reading.start(self._conn, file.path, version)
        try:
            for number, picture in scanned_pages(found.path, skip=read_before, limit=limit):
                with self._timed("extract"):
                    page = reader.read(picture)
                scans.put_page(
                    self._conn, content_id, number, reader.key, page.text, page.confidence
                )
                self.report.pages_scanned += 1
                if self._on_embedded is not None:
                    self._on_embedded(found.path, self.report)
                self._stop_if_asked()
        except IndexingStopped, ModelError:
            raise
        except OSError as exc:  # locked, or its drive is gone: the next run tries again
            log.info("Can't open %s now: %s", file.path, _describe(exc))
            return
        except Exception as exc:  # one damaged file never stops the run
            log.warning("Can't read the scanned pages of %s: %s", file.path, _describe(exc))
        finally:  # not reached when the process dies: then the mark stays
            reading.finish(self._conn, file.path)
        if scans.texts(self._conn, file.content_hash, self._settings.ocr.min_confidence):
            self._read(found, file.content_hash, again=True)
            for pending in catalog.pending_files(self._conn):
                if pending.content_id == content_id:
                    self._embed(pending, found.root)
                    break
            self.report.scans += 1
        scans.finish(self._conn, content_id, reader.key)

    # --- before the scan: settings and repair ----------------------------------------------------

    def _open_index(self) -> VectorIndex:
        """The saved index, or a new empty one when the settings changed or the file is unusable."""
        # A whole-index save cut short by a crash leaves its temporary file; this run holds the
        # run lock, so no other save is writing it.
        temporary_of(self._path).unlink(missing_ok=True)
        dims = self._embedder.dims
        wanted = _vector_settings(self._embedder, self._settings)
        stored = {key: get_meta(self._conn, key) for key in wanted}
        if stored["embed_model"] is not None and stored["embed_engine"] is None:
            stored["embed_engine"] = LEGACY_ENGINE  # made before the engine was recorded
        rebuild: str | None = None  # "model" or "chunks": what the stored vectors no longer fit
        if any(value is not None for value in stored.values()) and stored != wanted:
            changed = [key for key in wanted if stored[key] != wanted[key]]
            rebuild = "chunks" if all(key in CHUNK_KEYS for key in changed) else "model"
            self._fresh_reason = f"the model or chunk settings changed ({', '.join(changed)})"
            self._read_all = any(key in CHUNK_KEYS for key in changed)
            log.warning("Every file will be embedded again: %s", self._fresh_reason)
            # The old vectors leave the disk before the new settings are recorded, so a crash in
            # between can't pair old vectors with the new model.
            self._path.unlink(missing_ok=True)
            delta.discard(self._delta)
        if stored != wanted:
            with transaction(self._conn):
                for key, value in wanted.items():
                    set_meta(self._conn, key, value)
                if rebuild is not None:
                    set_meta(self._conn, catalog.REBUILD_KEY, rebuild)
        if self._fresh_reason is None:
            try:
                index = load_index(self._path, dims=dims, settings=self._settings.vector_index)
            except VectorIndexError as exc:
                if self._path.exists():
                    self._fresh_reason = f"the vector index file can't be used: {exc}"
                    log.warning("Starting a new vector index: %s", self._fresh_reason)
                else:
                    self._fresh_reason = f"the vector index file is missing: {self._path}"
            else:
                self._replay(index)
                return index
        # Changes made to the old index must never be replayed on the new one.
        delta.discard(self._delta)
        index = new_index(dims, self._settings.vector_index)
        self._merge_next = True
        self._mark_dirty()  # write the new file even if nothing is added to it
        return index

    def _replay(self, index: VectorIndex) -> None:
        """Apply the changes file to the index just loaded. If it can't be read, the index is
        used without it: the files whose vectors it held then have none, and ``_repair`` marks
        them to be embedded again."""
        try:
            replayed = delta.replay(self._delta, index)
        except VectorIndexError as exc:
            log.warning("The vector changes file can't be used, so it is dropped: %s", exc)
            self._merge_next = True  # the next save writes the whole index and deletes the file
            self._mark_dirty()
            return
        if replayed.end < replayed.size:
            # Cut short by a crash; the next append cuts it off. Its files are still pending.
            log.warning("The vector changes file ends with a save cut short; it is ignored")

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
        """If the cap on chunks per file changed, send back the files it affects to be read
        again: those longer than the smaller of the old and new caps (an index from before the cap
        had none)."""
        cap = self._settings.chunking.max_chunks_per_file
        wanted = CAP_NONE if cap is None else str(cap)
        stored = get_meta(self._conn, CAP_KEY) or CAP_NONE
        if stored != wanted:
            caps = [int(value) for value in (stored, wanted) if value != CAP_NONE]
            with self._timed("db_write"):
                affected = catalog.contents_longer_than(self._conn, min(caps))
                self.report.recapped = self._read_again_later(affected)
            if self.report.recapped:
                log.warning(
                    "%d long files will be read again: the cap on chunks per file changed",
                    self.report.recapped,
                )
            # The jobs are queued: a crash from here on still reads the files again.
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
                self.report.text_recapped = self._read_again_later(affected)
            if self.report.text_recapped:
                log.warning(
                    "%d big files will be read again: the cap on stored text per file changed",
                    self.report.text_recapped,
                )
            set_meta(self._conn, TEXT_CAP_KEY, wanted)

    def _read_again_later(self, content_ids: Sequence[int]) -> int:
        """Queue one file of each of these contents to be read again (its copies follow it).
        Returns how many files hold them."""
        if not content_ids:
            return 0
        paths = catalog.paths_of_contents(self._conn, content_ids)
        jobs.add(
            self._conn,
            (NewJob(path, Priority.OTHER, size, Action.READ) for path, size in paths),
        )
        return catalog.files_holding(self._conn, content_ids)

    # --- the check scan ---------------------------------------------------------------------------

    def _scan(self, roots: Sequence[Path], *, prune_outside_roots: bool) -> None:
        """List the folders, queue the files that changed, keep skipped files by name, and
        remove the files that are gone."""
        with self._timed("db_write"):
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

        for root in self._roots:
            try:
                with self._timed("scan"):
                    found_files = list(scan([root], self._rules, self.report.skipped, keep_by_name))
            except NotADirectoryError:
                self._missing(root)
                continue
            queued: list[NewJob] = []
            # Smallest first, as the queue does: the progress shown follows the same order.
            for found in sorted(found_files, key=lambda found: (found.size, str(found.path))):
                seen.add(str(found.path))
                self._found[str(found.path)] = found
                job = self._compare(found, records.get(str(found.path)))
                if job is not None:
                    queued.append(job)
                if self._on_file is not None:
                    self._on_file(found, self.report)
            with self._timed("db_write"):
                jobs.add(self._conn, queued)
            self.report.queued += len(queued)
            for entry in by_name:
                self._keep_name(entry, records.get(str(entry.path)))
            by_name.clear()
            # A drive unplugged during the scan looks like an empty folder: don't trust it.
            if _is_folder(root):
                scanned.append(root)
            else:
                self._missing(root)
        self._gone = self._missing_files(records, seen, scanned, online_only_folders)
        if prune_outside_roots:
            self._delete_outside(records, roots)

    def _compare(self, found: FoundFile, record: FileRecord | None) -> NewJob | None:
        """A job for a file that changed since it was stored, or ``None`` if it didn't."""
        self.report.found += 1
        # A file kept by name only whose text can now be read (its type was added, say) is read.
        if (
            record is not None
            and record.status is not FileStatus.NAME_ONLY
            and (record.size, record.mtime_ns) == (found.size, found.mtime_ns)
        ):
            self.report.unchanged += 1
            return None
        priority = self._priority(found.path, found.mtime_ns, self._recent_since_ns())
        return NewJob(str(found.path), priority, found.size)

    def _recent_since_ns(self) -> float:
        """A file changed since this time (Unix nanoseconds) counts as changed lately."""
        return self._wall_clock() * 1e9 - RECENT_DAYS * NS_PER_DAY

    def _priority(self, path: Path, mtime_ns: int, recent_since_ns: float) -> Priority:
        """Where a file waits in the queue: changed lately, in the user's folders, or neither.
        The embedding pass follows the same order."""
        if mtime_ns >= recent_since_ns:
            return Priority.RECENT
        if any(is_within(path, folder) for folder in self._first_folders):
            return Priority.USER_FOLDER
        return Priority.OTHER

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

    def _missing_files(
        self,
        records: dict[str, FileRecord],
        seen: set[str],
        scanned: list[Path],
        online_only_folders: list[Path],
    ) -> list[int]:
        """The files that are gone from the folders scanned to the end. Files inside an
        online-only folder stay: listing the folder would download it, so we can't tell."""
        return [
            record.id
            for path, record in records.items()
            if path not in seen
            and any(is_within(Path(path), root) for root in scanned)
            and not any(is_within(Path(path), folder) for folder in online_only_folders)
        ]

    def _delete_gone(self) -> None:
        """Remove the files the scan didn't find (a job may have removed some already)."""
        if not self._gone:
            return
        with self._timed("db_write"):
            gone = catalog.existing_files(self._conn, self._gone)
            removed = catalog.delete_files(self._conn, gone)
        self._forget(removed)
        self.report.deleted += len(gone)
        self._gone = []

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

    # --- the keyword pass: "index this file" ----------------------------------------------------

    def _keyword_pass(self) -> None:
        """Do every job that is due, in the queue's order."""
        while True:
            job = jobs.next_job(self._conn, clock=self._wall_clock, skip=self._left)
            if job is None:
                return
            if self._do_job(job):
                if job.from_path is not None:
                    self._moved_from(job.from_path)
                jobs.done(self._conn, job)
            self._stop_if_asked()

    def _do_job(self, job: Job) -> bool:
        """Bring one path up to date. Returns ``False`` if the job stays in the queue: it waits
        for another try, or for its drive, or for a run over its folder.

        A file is read only if the scan's rules let it (sensitive, hidden, excluded...): a job
        queued earlier may name a file excluded since. A file this run's scan didn't find (the
        watcher queued it, maybe after its folder was listed) is checked on its own."""
        found = self._found.get(job.path)
        if found is None:
            checked = self._check_one(job)
            if not isinstance(checked, FoundFile):
                return checked
            found = checked
        try:
            if job.action is Action.READ:
                self._read(found, self._hash(found))
            else:
                self._update(found, catalog.file_record_at(self._conn, job.path))
        except FileNotFoundError:  # deleted since the scan
            self._remove(job.path)
        except _Locked as exc:
            return self._try_later(job, _facts(found, None), exc.error)
        return True

    def _moved_from(self, old_path: str) -> None:
        """The watcher saw a file move: its new path is done (sharing the stored content, so
        nothing is read again), and now the old path leaves the index, if nothing is there."""
        if not os.path.lexists(fs_path(Path(old_path))):
            self._remove(old_path)

    def _check_one(self, job: Job) -> FoundFile | bool:
        """The file of a job the scan didn't find, checked with the scan's rules
        (:func:`check_file`): the file to bring up to date, or else whether the job is finished
        (``False``: it waits for its drive, or for a run over its folder)."""
        path = Path(job.path)
        root = self._root_of(path)
        if root is None or root in self.report.missing_roots:
            self._left.add(job.id)  # another run's folder, or an unplugged drive
            return False
        if not _is_folder(root):
            self._missing(root)
            self._left.add(job.id)
            return False
        checked = check_file(path, root, self._rules)
        if isinstance(checked, FoundFile):
            self.report.found += 1
            if self._on_file is not None:
                self._on_file(checked, self.report)
            return checked
        if checked is None:
            self._remove(job.path)  # gone
        elif checked.is_dir:
            # In an online-only folder it stays as it was (listing it would download it); in a
            # folder left out (hidden, excluded...) it leaves the index, as the scan does.
            if checked.reason is not SkipReason.CLOUD_ONLY:
                self._remove(job.path)
        elif checked.reason in NAME_ONLY_REASONS:
            self._keep_name(checked, catalog.file_record_at(self._conn, job.path))
        else:
            self._remove(job.path)  # left out: may hold secrets, hidden, excluded...
        return True

    def _try_later(self, job: Job, facts: FileFacts, error: str) -> bool:
        """The file can't be opened now: the job waits for another try, or after the last try
        the file is recorded as failed. Returns whether the job is finished."""
        if jobs.retry_later(self._conn, job, error, clock=self._wall_clock):
            log.info("Can't open %s now; trying again later", job.path)
            return False
        self._fail(facts, f"Can't read the file: {error}")
        return True

    def _root_of(self, path: Path) -> Path | None:
        """The folder of this run that holds ``path``, or ``None``."""
        return next((root for root in self._roots if is_within(path, root)), None)

    def _update(self, found: FoundFile, record: FileRecord | None) -> None:
        """Bring one file's rows up to date (the keyword pass)."""
        # A file kept by name only whose text can now be read (its type was added, say) is read.
        done = record if record is not None and record.status is not FileStatus.NAME_ONLY else None
        if done is not None and (done.size, done.mtime_ns) == (found.size, found.mtime_ns):
            self.report.unchanged += 1  # queued, then changed back before its turn
            return
        content_hash = self._hash(found)
        if done is not None and done.content_hash == content_hash:
            with self._timed("db_write"):
                catalog.update_stat(self._conn, done.id, found.size, found.mtime_ns)
            self.report.touched += 1
            return
        with self._timed("db_write"):
            stored = catalog.find_content(self._conn, content_hash, other_than=str(found.path))
        if stored is not None:
            self._share(found, content_hash, stored.id)
            return
        self._read(found, content_hash)

    def _hash(self, found: FoundFile) -> str:
        try:
            with self._timed("hash"):
                return _sha256(found.path)
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise _Locked(exc.strerror or str(exc)) from exc

    def _share(self, found: FoundFile, content_hash: str, content_id: int) -> None:
        """Store a copy of a stored content: no reading, no embedding (ADR-016). If the content
        still waits for its vectors, the embedding pass marks the copy with it."""
        # A copy is not read: it has the language of the stored file it is a copy of.
        row = self._conn.execute(
            "SELECT lang FROM files WHERE content_hash = ? AND lang IS NOT NULL LIMIT 1",
            (content_hash,),
        ).fetchone()
        facts = _facts(found, content_hash, row[0] if row else "en")
        with self._timed("db_write"):
            written = catalog.link_file(self._conn, facts, content_id)
        self._forget(written.removed_chunk_ids)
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

    def _read(self, found: FoundFile, content_hash: str, *, again: bool = False) -> None:
        """Read the file, cut it into chunks and store them as ``pending``: keyword search finds
        it from now on, and the embedding pass gives its first chunks a vector. A PDF's scanned
        pages that were read before are part of its text. ``again``: the scan pass stores the
        file a second time, which the report doesn't count."""
        facts = _facts(found, content_hash)
        if reading.deaths(self._conn, facts.path, _version(found)) >= MAX_DEATHS:
            self._fail(facts, f"Skipped: DeepSearch stopped {MAX_DEATHS} times while reading it")
            reading.finish(self._conn, facts.path)
            return
        reading.start(self._conn, facts.path, _version(found))
        try:
            with self._timed("extract"):
                # A list: the file is fully read here.
                segments = extract(found.path, table_rows=self._settings.index.table_rows)
                if found.ext == "pdf" and self._settings.ocr.enabled:
                    sure = self._settings.ocr.min_confidence
                    segments = with_scans(segments, scans.texts(self._conn, content_hash, sure))
            with self._timed("chunk"):
                chunks, cut = self._chunk(segments)
            ocr = self._settings.ocr
            if found.ext in IMAGE_EXTENSIONS and ocr.enabled and ocr.photos:
                chunks = [*chunks, *self._photo_text(content_hash)]
        except PermissionError as exc:  # locked between the hash and the reading
            raise _Locked(exc.strerror or str(exc)) from exc
        except Exception as exc:  # a damaged or unusual file: record it and go on (CLAUDE.md)
            self._fail(facts, _describe(exc))
            return
        finally:  # not reached when the process dies: then the mark stays
            reading.finish(self._conn, facts.path)
        if cut:
            self.report.text_cut += 1
        if chunks:  # a file without text keeps the default
            facts = replace(facts, lang=detect(" ".join(chunk.text for chunk in chunks)))
        cap = self._settings.chunking.max_chunks_per_file
        with_vector = len(chunks) if cap is None else min(cap, len(chunks))
        rows = [
            _new_chunk(chunk, vector=ordinal < with_vector) for ordinal, chunk in enumerate(chunks)
        ]
        with self._timed("db_write"):
            written = catalog.write_file(self._conn, facts, rows, text_store=self._text_store)
        self._reuse(written.reusable)  # before the old vectors go
        self._forget(written.removed_chunk_ids)
        if again:
            return
        self.report.read += 1
        if not chunks:
            self.report.empty += 1
        elif len(chunks) > with_vector:
            self.report.capped += 1
            self.report.keyword_only += len(chunks) - with_vector

    def _remove(self, path: str) -> None:
        """Forget a file that is gone, with the chunks and vectors no other file holds."""
        reading.finish(self._conn, path)
        record = catalog.file_record_at(self._conn, path)
        if record is None:
            return
        with self._timed("db_write"):
            removed = catalog.delete_files(self._conn, [record.id])
        self._forget(removed)
        self.report.deleted += 1

    def _fail(self, facts: FileFacts, error: str) -> None:
        log.warning("Can't index %s: %s", facts.path, error)
        with self._timed("db_write"):
            written = catalog.write_failure(self._conn, facts, error)
        self._forget(written.removed_chunk_ids)
        self.report.failed += 1

    # --- the embedding pass -----------------------------------------------------------------------

    def _embedding_pass(self) -> None:
        """Embed the stored chunks of the ``pending`` files under this run's folders, in the
        queue's order (:meth:`_priority`, then the smallest); a content shared by copies once."""
        embedded: set[int] = set()
        recent_since = self._recent_since_ns()
        waiting = sorted(
            catalog.pending_files(self._conn),
            key=lambda file: (
                self._priority(Path(file.path), file.mtime_ns, recent_since),
                file.size,
                file.path,
            ),
        )
        later_step = {"pdf", *IMAGE_EXTENSIONS}
        plain = Counter(
            file.content_id
            for file in waiting
            if Path(file.path).suffix.lower().lstrip(".") not in later_step
        )
        self.report.left_to_embed = plain.total()
        for pending in waiting:
            if pending.content_id in embedded:
                continue
            root = self._root_of(Path(pending.path))
            if root is None:  # a folder this run doesn't cover; a copy elsewhere may be
                continue
            embedded.add(pending.content_id)
            self._embed(pending, root)
            self.report.left_to_embed -= plain[pending.content_id]
            if self._on_embedded is not None:
                self._on_embedded(Path(pending.path), self.report)
            self._stop_if_asked()
            if self._save_due():
                self._save()
        self._retitle(done=embedded)

    def _retitle(self, done: set[int]) -> None:
        """Embed again the first chunk of each content whose vector carries the name of a file
        that is gone (renamed, moved, or a copy's original deleted), with a remaining file's
        name: the rest of the file keeps its vectors. ``done``: contents embedded whole in this
        run."""
        for stale in catalog.stale_titles(self._conn):
            if stale.content_id in done or stale.content_id in self._titles:
                continue
            path = Path(stale.path)
            root = self._root_of(path)
            if root is None:
                continue
            with self._timed("chunk"):  # the tokenizer
                title = _fit_title(name_and_folder(path, root), stale.text, self._embedder)
            self._forget([stale.chunk_id])
            with self._timed("embed"):
                vectors = self._embedder.embed_documents([Passage(stale.text, title)])
            with self._timed("vector_save"):
                self._index.add([stale.chunk_id], vectors)
            self._note_added([stale.chunk_id])
            self._titles[stale.content_id] = stale.path
            self.report.retitled += 1
            self._stop_if_asked()
            if self._save_due():
                self._save()

    def _reuse(self, pairs: Sequence[tuple[int, int]]) -> None:
        """Copy the vectors of a changed file's unchanged chunks to their new ids (ADR-017):
        ``(new id, old id)`` pairs from :func:`catalog.write_file`. Old chunks without a vector
        (not embedded yet) are left out; their new chunks are embedded as usual."""
        found = [(new, old) for new, old in pairs if old in self._index]
        if not found:
            return
        new_ids = [new for new, _ in found]
        with self._timed("vector_save"):
            # ``restore``: the stored vectors are already rounded to the index's precision, so
            # their length is a little off 1, and rounding them again changes nothing.
            self._index.restore(new_ids, self._index.vectors([old for _, old in found]))
        self._note_added(new_ids)
        self._reused.update(new_ids)
        self.report.reused += len(new_ids)

    def _has_vector(self, chunk: catalog.ChunkToEmbed) -> bool:
        """Whether a pending chunk already has its vector: copied by :meth:`_reuse`, or saved by
        an earlier run cut short before its file was marked. A first chunk's saved vector may
        carry another file's name (a copy's), so only one this run copied counts."""
        if chunk.id not in self._index:
            return False
        return chunk.ordinal != 0 or chunk.id in self._reused

    def _embed(self, pending: PendingFile, root: Path) -> None:
        with self._timed("db_write"):
            chunks = catalog.chunks_to_embed(self._conn, pending.content_id)
        stored = chunks
        chunks = [chunk for chunk in chunks if not self._has_vector(chunk)]
        if not chunks:  # nothing to embed: searchable as it is
            self._unsaved.append(pending.id)
            if stored:  # every vector was reused, the first one with this file's name
                self._titles[pending.content_id] = pending.path
            return
        path = Path(pending.path)
        title = None
        if chunks[0].ordinal == 0:
            with self._timed("chunk"):  # the tokenizer
                title = _fit_title(name_and_folder(path, root), chunks[0].text, self._embedder)
        passages = [Passage(chunk.text, title if chunk.ordinal == 0 else None) for chunk in chunks]
        ids = [chunk.id for chunk in chunks]
        # A first chunk's vector may be saved already (a crash after a save, before the files
        # were marked): replaced, not added twice.
        self._forget(ids)
        with self._timed("embed"):
            vectors = self._embedder.embed_documents(passages)
        with self._timed("vector_save"):
            self._index.add(ids, vectors)
        self._note_added(ids)
        self._unsaved.append(pending.id)
        self._titles[pending.content_id] = pending.path
        self.report.embedded += 1
        self.report.chunks += len(chunks)

    # --- the vector index -------------------------------------------------------------------------

    def _stop_if_asked(self) -> None:
        if self._should_stop is not None and self._should_stop():
            raise IndexingStopped

    def _forget(self, chunk_ids: Sequence[int]) -> int:
        """Remove these chunks' vectors from the index in memory. Returns how many were there."""
        with self._timed("vector_save"):
            removed = self._index.remove(chunk_ids) if chunk_ids else 0
        if removed:
            self._added.difference_update(chunk_ids)
            self._removed.update(chunk_ids)
            self._mark_dirty()
        return removed

    def _note_added(self, chunk_ids: Sequence[int]) -> None:
        self._added.update(chunk_ids)
        self._removed.difference_update(chunk_ids)  # an added vector replaces the old one anyway
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._dirty_since is None:
            self._dirty_since = self._clock()

    def _save_due(self) -> bool:
        return (
            self._dirty_since is not None and self._clock() - self._dirty_since >= self._save_every
        )

    def _save(self, *, last: bool = False) -> None:
        """Save the vectors if they changed, then mark the files they now hold ``indexed``.

        A save appends the changes to the changes file (``store/delta.py``). The whole index is
        written instead when it is new or a merge is due; the changes file is then deleted, after
        the index is on the disk (replaying changes the index already holds changes nothing).

        ``last``: the run's last save. If its changes made a merge due, the merge is done now, by
        the run that made the changes, and not at the next save, which is often one small edit
        that would pay for it (measured: 2.8 MB written for a one-line edit, 2026-12-16)."""
        if self._dirty_since is not None:
            with self._timed("vector_save"):
                if self._merge_next or not self._path.exists() or self._merge_due():
                    self._merge()
                else:
                    added, removed = sorted(self._added), sorted(self._removed)
                    delta.append(self._delta, self._index, added, removed, clock=self._wall_clock)
                    if last and self._merge_due():
                        self._merge()
            self._added.clear()
            self._removed.clear()
            self._dirty_since = None
            self.report.saves += 1
        if self._unsaved:
            with self._timed("db_write"):
                catalog.mark_indexed(self._conn, self._unsaved, self._embedder.spec.name)
            self._unsaved = []
        if self._titles:
            with self._timed("db_write"):
                catalog.set_title_paths(self._conn, list(self._titles.items()))
            self._titles = {}

    def _merge_due(self) -> bool:
        return delta.merge_due(self._path, self._settings.vector_index, clock=self._wall_clock)

    def _merge(self) -> None:
        """Write the whole index, then delete the changes file it now holds."""
        self._index.save(self._path)
        delta.discard(self._delta)
        self._merge_next = False
        self.report.merges += 1


def _vector_settings(embedder: Embedder, settings: Settings) -> dict[str, str]:
    """Everything the stored vectors depend on: if one of these changes, they must be redone."""
    model = IndexModel(
        embedder.spec.name, embedder.spec.revision, embedder.dims, settings.models.engine
    )
    return {
        **model.as_meta(),
        CHUNK_KEYS[0]: str(settings.chunking.max_tokens),
        CHUNK_KEYS[1]: str(settings.chunking.overlap_tokens),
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


def _fit_title(title: str, first_chunk: str, embedder: Embedder) -> str | None:
    """The title, shortened if needed so that prompt + title + first chunk's text fit in what
    the model reads.

    Words are dropped from the end, so the folder goes before the file name. Usually the whole
    title fits: chunks are at most ``chunking.max_tokens`` (400 of e5's 512).
    """
    spec = embedder.spec
    limit = spec.max_tokens - SPECIAL_TOKENS
    words = title.split()
    while words:
        candidate = " ".join(words)
        if embedder.count_tokens(spec.format_document(first_chunk, candidate)) <= limit:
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
        category="image" if found.ext in IMAGE_EXTENSIONS else "document",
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


def _changed(found: FoundFile, file: scans.Waiting) -> bool:
    """Whether the file changed since it was indexed: the next run reads it first."""
    return (found.size, found.mtime_ns) != (file.size, file.mtime_ns)


def _version(found: FoundFile) -> str:
    return f"{found.size} {found.mtime_ns}"


def _sha256(path: Path) -> str:
    with open(fs_path(path), "rb") as file:  # noqa: PTH123 - fs_path gives a str (long paths)
        return hashlib.file_digest(file, "sha256").hexdigest()


def _describe(exc: Exception) -> str:
    """The error as stored in ``files.error``: the message alone for the errors we raise."""
    return str(exc) if isinstance(exc, ExtractionError) else f"{type(exc).__name__}: {exc}"


def _is_folder(path: Path) -> bool:
    return Path(fs_path(path)).is_dir()
