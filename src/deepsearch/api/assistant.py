"""What an AI assistant may see (ADR-031): search, the text around a match, and status, only in the
folders the user shared, and only while the switch in Settings is on.

``deepsearch mcp`` (:mod:`deepsearch.mcp`) passes the assistant's requests here. The limit is
checked here, in the app, on every request, and never by that program:

1. The switch is on and at least one shared folder is still searched; otherwise nothing is answered.
2. Search ranks only files inside those folders (``Scope``), so what is outside can't show, not
   even as a copy or a count.
3. Each path about to be answered is checked again after resolving ``..`` and links: a folder
   replaced by a link since it was indexed leads nowhere.

A file that isn't shared gets the same answer as one that doesn't exist: trying numbers tells
nothing. Photos are given by name only, also when text was read in them.
"""

from collections.abc import Sequence
from pathlib import Path

from deepsearch.api import schemas
from deepsearch.api.security import inside_roots
from deepsearch.api.service import SearchService, ServiceError
from deepsearch.ingest.extract.image import IMAGE_EXTENSIONS
from deepsearch.ingest.scanner import is_within, outermost_roots
from deepsearch.search.filtered import date_label, type_label
from deepsearch.search.results import FileHit
from deepsearch.store import catalog
from deepsearch.text.snippets import make_snippet

SNIPPET_CHARS = 500
"""Longer than on the search page: an assistant can often answer from it without asking again."""
MAX_READ_CHARS = 4000
NEIGHBOURS = 5
"""How many passages on each side of the one asked for may be read with it."""
MIN_OVERLAP = 12
"""Passages repeat the end of the one before. Fewer equal characters than this are a coincidence."""

OFF = (
    "Searching from AI assistants is turned off. The user can turn it on in DeepSearch: Settings, "
    "AI assistants."
)
NO_FOLDERS = (
    "No folder is shared with AI assistants yet. The user can choose folders in DeepSearch: "
    "Settings, AI assistants."
)
NOT_IN_USE = (
    "The folders shared with AI assistants can't be searched right now: their drive isn't "
    "connected, or DeepSearch no longer searches them."
)
NOT_SHARED = "There is no such passage in the folders shared with AI assistants."


class AssistantAccess:
    """The assistant's side of ``service``. Called on the service's own thread, like it."""

    def __init__(self, service: SearchService) -> None:
        self._service = service

    def shared_folders(self) -> list[Path]:
        """The shared folders in use, as the index writes them; an error when there are none, or the
        switch is off. A folder that is no longer searched, or can't be reached, isn't in use."""
        chosen = self._service.settings.assistants
        if not chosen.enabled:
            raise ServiceError(OFF)
        if not chosen.folders:
            raise ServiceError(NO_FOLDERS)
        roots = outermost_roots(self._service.settings.index.roots)
        away = [root for root in roots if not self._service.reachable(root)]
        there = [root for root in roots if root not in away]
        # A folder on a drive that is away isn't looked at: its links can't be checked, and asking a
        # network share that is gone takes long.
        folders = [
            found
            for folder in chosen.folders
            if not any(is_within(folder, root) for root in away)
            for found in _as_indexed(folder, there)
        ]
        if not folders:
            raise ServiceError(NOT_IN_USE)
        return outermost_roots(folders)

    def search(self, request: schemas.AssistantSearch) -> schemas.AssistantFound:
        folders = self.shared_folders()
        found = self._service.search_within(
            request.query, request.top, [str(folder) for folder in folders]
        )
        results, outside = (
            [self._result(hit, found.words, folders) for hit in hits]
            for hits in (found.hits, found.outside)
        )
        filters = [
            type_label(found.asked.ext),
            date_label(found.asked.date_from, found.asked.date_to),
        ]
        return schemas.AssistantFound(
            results=[result for result in results if result is not None],
            filters=[label for label in filters if label],
            meaning_pending=found.meaning_pending,
            outside=[result for result in outside if result is not None],
        )

    def read(self, request: schemas.AssistantRead) -> schemas.AssistantText:
        """The passage and what is around it, up to :data:`MAX_READ_CHARS`, from the stored text:
        the file itself is never opened."""
        folders = self.shared_folders()
        rows = self._service.passages_around(request.passage, NEIGHBOURS + 1)
        at = next((i for i, row in enumerate(rows) if row.id == request.passage), None)
        path = None if at is None else self._allowed(rows[at].paths, folders)
        if at is None or path is None or _is_photo(path, rows[at].locator_kind):
            raise LookupError(NOT_SHARED)
        first, last, text = _widened(rows, at)
        return schemas.AssistantText(
            path=path,
            place=self._service.place_in(
                path, rows[at].locator_kind, rows[first].locator_start, rows[last].locator_end
            ),
            text=text,
            earlier=rows[first - 1].id if first > 0 else None,
            later=rows[last + 1].id if last + 1 < len(rows) else None,
        )

    def status(self) -> schemas.AssistantStatus:
        """Counts only what is shared: how much else is indexed is the user's business."""
        folders = [str(folder) for folder in self.shared_folders()]
        files, last = self._service.count_within(folders)
        return schemas.AssistantStatus(folders=folders, files=files, last_indexed_at=last)

    def _result(
        self, hit: FileHit, words: str, folders: Sequence[Path]
    ) -> schemas.AssistantResult | None:
        path = self._allowed(hit.paths, folders)
        if path is None:
            return None
        photo = _is_photo(path, hit.locator_kind)
        readable = hit.has_text and not photo
        place = "photo" if photo else "name only"
        if readable:
            place = self._service.place_in(
                path, hit.locator_kind, hit.locator_start, hit.locator_end
            )
        return schemas.AssistantResult(
            path=path,
            passage=hit.chunk_id if readable else None,
            place=place,
            text=make_snippet(hit.text, words, limit=SNIPPET_CHARS).text if readable else "",
            modified=self._service.modified(path),
        )

    def _allowed(self, paths: Sequence[str], folders: Sequence[Path]) -> str | None:
        """The first of a content's paths that may be shown; ``None`` when there is none."""
        skipped = self._service.settings.index.exclude_folders
        for text in paths:
            path = Path(text)
            if not any(is_within(path, folder) for folder in folders):
                continue
            if inside_roots(path, folders) and not inside_roots(path, skipped):
                return text
        return None


def _as_indexed(folder: Path, roots: Sequence[Path]) -> list[Path]:
    """``folder`` written as the paths in the index are: they start with the searched folder as the
    user gave it, which may itself be a link. Empty when it isn't inside a searched folder."""
    if not folder.is_absolute():
        return []
    resolved = folder.resolve()
    found: list[Path] = []
    for root in roots:
        real = root.resolve()
        if resolved.is_relative_to(real):
            found.append(root / resolved.relative_to(real))
    return found


def _widened(rows: Sequence[catalog.ChunkRow], at: int) -> tuple[int, int, str]:
    """From passage ``at``, the ones after and before it in turn while they fit: the first and last
    place used, and their text without the parts they repeat."""
    first = last = at
    text = rows[at].text[:MAX_READ_CHARS]
    grown = True
    while grown:
        grown = False
        if last + 1 < len(rows) and last - at < NEIGHBOURS:
            longer = _joined(text, rows[last + 1].text)
            if len(longer) <= MAX_READ_CHARS:
                text, last, grown = longer, last + 1, True
        if first > 0 and at - first < NEIGHBOURS:
            longer = _joined(rows[first - 1].text, text)
            if len(longer) <= MAX_READ_CHARS:
                text, first, grown = longer, first - 1, True
    return first, last, text


def _joined(before: str, after: str) -> str:
    for size in range(min(len(before), len(after)), MIN_OVERLAP - 1, -1):
        if before.endswith(after[:size]):
            return before + after[size:]
    return f"{before}\n{after}"


def _is_photo(path: str, locator_kind: str) -> bool:
    """A photo, also one found by the text read in it."""
    if locator_kind in {"image", "photo_text"}:
        return True
    return Path(path).suffix.lower().lstrip(".") in IMAGE_EXTENSIONS
