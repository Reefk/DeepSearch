"""Read many pictures at once: opening, finding the words and reading them overlap (Phase 12,
ADR-012 amendment).

One picture at a time, the models use the cores badly: a word is a small job, and splitting a small
job over all cores costs more than it gives. Here each core gets a job of its own instead:

* **look**: open one picture and find its words;
* **read**: read one batch of a picture's words.

The caller's thread only hands out the jobs and collects the answers, so everything it does itself
(the database, the marks of the files being read) stays on one thread. Words go before new pictures,
and at most ``OPEN_PER_WORKER`` pictures per worker are open, so memory stays bounded however many
words a picture has. A picture without text never waits for one full of it.
"""

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Protocol

from deepsearch.models.registry import ModelError

OPEN_PER_WORKER = 2
SPARE_JOBS = 2
"""Jobs handed out beyond one per worker, so none waits while the caller stores a result."""


class Work[R](Protocol):
    """A picture whose words were found."""

    @property
    def batches(self) -> int:
        """How many batches of words there are to read; 0 if there is nothing to read."""
        ...

    def read(self, batch: int) -> None:
        """Read one batch, and keep its words (called on a worker's thread)."""
        ...

    def result(self) -> R:
        """The answer, once every batch was read."""
        ...


@dataclass(slots=True, eq=False)
class _Open[T, R]:
    key: T
    work: Work[R] | None = None
    left: int = 0
    error: Exception | None = None
    batches: deque[int] = field(default_factory=deque[int])


def side_by_side[T, R](
    jobs: Iterable[tuple[T, Callable[[], Work[R]]]], *, workers: int
) -> Iterator[tuple[T, R | Exception]]:
    """Each job's key with its answer, or with the error it ended in, as soon as it is ready (so
    not in the order of ``jobs``). ``jobs`` is asked for the next one only when there is room for
    it, on the caller's thread. A :class:`ModelError` isn't one picture's fault: it is raised."""
    source = iter(jobs)
    more = True
    opened = 0
    to_read: deque[_Open[T, R]] = deque()  # with batches not handed out yet
    running: dict[Future[Any], _Open[T, R]] = {}
    pool = ThreadPoolExecutor(workers, thread_name_prefix="photo-text")
    try:
        while True:
            while len(running) < workers + SPARE_JOBS:
                if to_read:
                    item = to_read[0]
                    assert item.work is not None
                    running[pool.submit(item.work.read, item.batches.popleft())] = item
                    if not item.batches:
                        to_read.popleft()
                elif more and opened < workers * OPEN_PER_WORKER:
                    job = next(source, None)
                    if job is None:
                        more = False
                        continue
                    opened += 1
                    running[pool.submit(job[1])] = _Open(job[0])
                else:
                    break
            if not running:
                return
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                item = running.pop(future)
                try:
                    answer: Work[R] | None = future.result()  # None: a batch was read
                except ModelError:
                    raise
                except Exception as exc:  # this picture's own problem: the others go on
                    item.error = item.error or exc
                    if item.batches:  # the rest of it isn't worth reading
                        item.left -= len(item.batches)
                        item.batches.clear()
                        to_read.remove(item)
                    answer = None
                if item.work is None and answer is not None:
                    item.work, item.left = answer, answer.batches
                    if item.left:
                        item.batches.extend(range(item.left))
                        to_read.append(item)
                elif item.work is not None:
                    item.left -= 1
                if item.left:
                    continue
                opened -= 1
                if item.error is not None:
                    yield item.key, item.error
                else:
                    assert item.work is not None
                    yield item.key, item.work.result()
    finally:  # also when the caller stops early: jobs already started end first
        pool.shutdown(wait=True, cancel_futures=True)
