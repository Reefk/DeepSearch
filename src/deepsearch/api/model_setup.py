"""The model on a first run: downloaded inside the app, with progress (Phase 9, ADR-025).

Until Phase 9 the model had to be downloaded from a terminal (``deepsearch models download``)
before the app would start. Now the app starts without it: search works by words and file names
at once, and :class:`ModelSetup` downloads the model in the background, then loads it and hands
it to the search service, which adds meaning search. The indexing worker waits for it
(:meth:`ModelSetup.wait`).

**The download runs in a process of its own** (:mod:`deepsearch.models.download`), so it can be
ended. If no byte arrives or is written for :data:`STALL_SECONDS`, or the process fails, it is
ended and tried once more over plain HTTP: Hugging Face's faster Xet transfer has been seen to
hang at 0% on some connections (radar, 2026-12-18), and ``HF_HUB_DISABLE_XET`` turns it off. If
that fails too, the app says why and offers "Try again".

Only the ONNX engine is set up this way (the default, ADR-005). With ``models.backend: torch``
(the optional extra, a developer's choice) the app still loads the model at the start and asks
for ``deepsearch models download`` if it isn't there.
"""

import logging
import os
import queue
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from deepsearch.core.config import Settings
from deepsearch.ingest.worker import Message, WorkerProcess, console_python
from deepsearch.models import download
from deepsearch.models.embedder import Embedder
from deepsearch.models.loader import load_embedder
from deepsearch.models.registry import ModelError, get_model

log = logging.getLogger(__name__)

SetupState = Literal["ready", "downloading", "loading", "failed"]

STALL_SECONDS = 60.0
"""A download that moves no byte for this long is ended and tried again."""
POLL = 1.0
"""How often the stall check looks (seconds)."""
PLAIN_HTTP: Mapping[str, str] = {"HF_HUB_DISABLE_XET": "1"}
"""The second try's environment: Hugging Face's plain HTTP download instead of Xet."""
KILL_WAIT = 10.0
STALLED = (
    "The download of the search model stopped moving. Check the internet connection, then "
    "press Try again."
)
ENDED = "The download of the search model ended unexpectedly."


@dataclass(frozen=True, slots=True)
class SetupStatus:
    state: SetupState
    done: int = 0
    """Bytes downloaded so far (what to show)."""
    total: int = 0
    """Bytes to download in all; 0 until the download knows."""
    message: str = ""
    """Why it failed, in plain words."""

    @property
    def active(self) -> bool:
        return self.state in ("downloading", "loading")


class DownloadProcess(Protocol):
    """A running download (:class:`~deepsearch.ingest.worker.WorkerProcess` in the app)."""

    def messages(self) -> Iterator[Message]: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float | None) -> bool: ...


def needs_download(settings: Settings) -> bool:
    """Whether the model must be downloaded before meaning search and indexing can run: the
    ONNX engine's files aren't in the local cache. Always ``False`` for the PyTorch engine,
    which the app loads (or asks to download) as before."""
    models = settings.models
    if models.backend != "onnx":
        return False
    from deepsearch.models.onnx import local_folder

    try:
        local_folder(get_model(models.embedder), models.onnx_path)
    except ModelError:
        return True
    return False


class ModelSetup:
    """Downloads the configured model, loads it and hands it to ``attach``, on a thread of its
    own. ``start_process`` starts a download with extra environment variables (tests give a
    fake); ``load`` loads the downloaded model (tests: a fake model)."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        *,
        attach: Callable[[Embedder], None],
        start_process: Callable[[Settings, Mapping[str, str]], DownloadProcess] | None = None,
        load: Callable[[Settings], Embedder] = load_embedder,
        clock: Callable[[], float] = time.monotonic,
        stall_seconds: float = STALL_SECONDS,
        poll: float = POLL,
    ) -> None:
        self._settings = settings
        self._attach = attach
        self._start_process = start_process or _start_download
        self._load = load
        self._clock = clock
        self._stall_seconds = stall_seconds
        self._poll = poll
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._status = SetupStatus(state="downloading")
        self._thread: threading.Thread | None = None
        self._process: DownloadProcess | None = None
        self._stopped = False

    def status(self) -> SetupStatus:
        with self._lock:
            return self._status

    def start(self) -> None:
        """Start the download, unless it runs or the model is ready. Also "Try again"."""
        with self._lock:
            if self._stopped or self._status.state == "ready":
                return
            if self._thread is not None and self._thread.is_alive():
                return
            self._status = SetupStatus(state="downloading")
            self._thread = threading.Thread(target=self._run, name="deepsearch-model", daemon=True)
            self._thread.start()

    def wait(self, should_stop: Callable[[], bool]) -> str | None:
        """Block until the model is ready (``None``) or the setup failed (its message). Returns
        ``None`` early once ``should_stop`` says so: the caller checks why."""
        with self._changed:
            while True:
                state = self._status.state
                if state == "ready":
                    return None
                if state == "failed":
                    return self._status.message
                if should_stop() or self._stopped:
                    return None
                self._changed.wait(0.2)

    def stop(self) -> None:
        """The app quits: end a download that goes on."""
        with self._changed:
            self._stopped = True
            process = self._process
            self._changed.notify_all()
        if process is not None:
            process.kill()

    # --- the setup's thread ---------------------------------------------------------------------

    def _run(self) -> None:
        problem = ENDED
        for extra in ({}, PLAIN_HTTP):
            problem = self._download(extra)
            if problem is None or self._is_stopped():
                break
            if not extra:
                log.warning("Model download: %s Trying again over plain HTTP.", problem)
        if self._is_stopped():
            return
        if problem is not None:
            self._set(SetupStatus(state="failed", message=problem))
            return
        total = self.status().total
        self._set(SetupStatus(state="loading", done=total, total=total))
        try:
            embedder = self._load(self._settings())
        except (ModelError, OSError) as exc:
            self._set(SetupStatus(state="failed", message=f"The search model can't load: {exc}"))
            return
        self._attach(embedder)
        log.info("The model is downloaded and loaded: meaning search is on")
        self._set(SetupStatus(state="ready"))

    def _download(self, extra: Mapping[str, str]) -> str | None:
        """One try: ``None`` once the files are there, else why not."""
        try:
            process = self._start_process(self._settings(), extra)
        except (OSError, ModelError) as exc:
            return f"The download couldn't start: {exc}"
        with self._lock:
            self._process = process
        try:
            return self._follow(process)
        finally:
            with self._lock:
                self._process = None

    def _follow(self, process: DownloadProcess) -> str | None:
        lines: queue.Queue[Message | None] = queue.Queue()

        def read() -> None:
            for message in process.messages():
                lines.put(message)
            lines.put(None)  # the output ended

        threading.Thread(target=read, name="deepsearch-model-reader", daemon=True).start()
        moved = self._clock()
        seen = (-1, -1)
        while True:
            try:
                message = lines.get(timeout=self._poll)
            except queue.Empty:
                if self._is_stopped():
                    return ENDED
                if self._clock() - moved > self._stall_seconds:
                    process.kill()
                    process.wait(KILL_WAIT)
                    return STALLED
                continue
            if message is None:
                process.wait(KILL_WAIT)
                return ENDED
            kind = message.get("type")
            if kind == "progress":
                now = download.Bytes(
                    _number(message, "done"),
                    _number(message, "total"),
                    _number(message, "received"),
                )
                if (now.done, now.received) != seen:
                    seen, moved = (now.done, now.received), self._clock()
                self._set(SetupStatus(state="downloading", done=now.shown, total=now.total))
            elif kind == "done":
                process.wait(KILL_WAIT)
                return None
            elif kind == "failed":
                process.wait(KILL_WAIT)
                return str(message.get("message", ENDED))

    def _set(self, status: SetupStatus) -> None:
        with self._changed:
            self._status = status
            self._changed.notify_all()

    def _is_stopped(self) -> bool:
        with self._lock:
            return self._stopped


def _start_download(settings: Settings, extra: Mapping[str, str]) -> WorkerProcess:
    models = settings.models
    command = download.command(console_python(), models.embedder, models.onnx_path)
    return WorkerProcess({**os.environ, **extra}, command=command)


def _number(message: Message, key: str) -> int:
    value = message.get(key, 0)
    return value if isinstance(value, int) else 0
