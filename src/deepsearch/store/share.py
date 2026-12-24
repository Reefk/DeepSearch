"""How much of the files is fully indexed: the green bar at the bottom of the window.

Counted from the database, not from a run's messages, so it is right whichever process indexes, and
between runs. A file counts as done when nothing is left to do for it: it isn't queued, its text has
vectors, and, for a PDF or a photo, it was looked at for text in pictures.
Photos have their vectors in a file of their own, so the photo pass writes down how many still wait
(:func:`set_photos_waiting`). A file kept by its name only, or that can't be read, has
nothing left to do either.
"""

import sqlite3
from dataclasses import dataclass

from deepsearch.store.db import get_meta, set_meta, transaction

PHOTOS_WAITING = "photos_waiting"
PHOTOS_OUT_OF_REACH = "photo_text_out_of_reach"


@dataclass(frozen=True, slots=True)
class Share:
    done: int
    total: int

    @property
    def percent(self) -> int:
        """Rounded down, so 100 means every file."""
        return self.done * 100 // self.total if self.total else 0

    @property
    def last_few(self) -> int:
        """The files left once less than one percent is: too few for the bar to show moving."""
        return self.total - self.done if self.percent == 99 else 0


def read(
    conn: sqlite3.Connection,
    *,
    scans: bool,
    photos: bool,
    photo_text: bool = False,
    left_to_embed: int | None = None,
) -> Share:
    """``scans``, ``photos`` and ``photo_text``: whether scanned pages are read, photos searched by
    what they show, and the text in photos read; if not, nothing waits for that.
    ``left_to_embed``: what a run says it still has to embed. A finished file is ``pending`` here
    until the next save, up to ten minutes later, so without this the number would stand still."""
    waiting = (
        "SELECT id FROM files WHERE status = 'pending'"
        " UNION SELECT files.id FROM jobs JOIN files ON files.path = jobs.path"
    )
    if scans:
        waiting += (
            " UNION SELECT files.id FROM files LEFT JOIN scans"
            " ON scans.content_id = files.content_id WHERE files.ext = 'pdf'"
            " AND files.content_id IS NOT NULL AND scans.content_id IS NULL"
        )
    known, new, left = conn.execute(
        "SELECT (SELECT count(*) FROM files),"
        " (SELECT count(*) FROM jobs LEFT JOIN files ON files.path = jobs.path"
        "  WHERE files.id IS NULL),"
        f" (SELECT count(*) FROM ({waiting}))"
    ).fetchone()
    done = int(known) - int(left)
    pictures = int(get_meta(conn, PHOTOS_WAITING) or 0) if photos else 0
    if photo_text:
        [unread] = conn.execute(
            "SELECT count(*) FROM files LEFT JOIN scans ON scans.content_id = files.content_id"
            " WHERE files.category = 'image' AND files.content_id IS NOT NULL"
            f"  AND scans.content_id IS NULL AND files.id NOT IN ({waiting})"
        ).fetchone()
        # A photo gets its vector first, so those still without one are among the unread ones.
        pictures = max(pictures, int(unread) - int(get_meta(conn, PHOTOS_OUT_OF_REACH) or 0))
    done -= pictures
    if left_to_embed is not None:
        # PDFs and photos aren't done yet once embedded: they are looked at for text in pictures.
        [pending] = conn.execute(
            "SELECT count(*) FROM files WHERE status = 'pending' AND ext != 'pdf'"
            " AND category != 'image' AND path NOT IN (SELECT path FROM jobs)"
        ).fetchone()
        done += max(int(pending) - left_to_embed, 0)  # after a save they agree again
    return Share(max(done, 0), int(known) + int(new))


def set_photos_waiting(conn: sqlite3.Connection, count: int) -> None:
    with transaction(conn):
        set_meta(conn, PHOTOS_WAITING, str(count))


def set_photos_out_of_reach(conn: sqlite3.Connection, count: int) -> None:
    """Photos that can't be read for text because they are online-only, say: they would hold the
    bar under 100% for good."""
    with transaction(conn):
        set_meta(conn, PHOTOS_OUT_OF_REACH, str(count))
