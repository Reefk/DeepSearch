"""DeepSearch's models on this computer: which are in use, and which are old (Phase 13).

Models live in the Hugging Face cache, a folder other programs share. So nothing in it is ever
judged by its looks: a model counts as DeepSearch's only if it is on :func:`known`, at exactly the
version DeepSearch pins. Anything else in the cache, another version of the same model included,
belongs to someone else and is never listed.

"Old" is a known model the current settings don't use: the model of an earlier version, or one
that was tried and turned off again.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from deepsearch.core.config import Settings
from deepsearch.models import hebrew_lemmas
from deepsearch.models.image_model import IMAGE_MODELS
from deepsearch.models.page_reader import PAGE_READERS
from deepsearch.models.registry import MODELS
from deepsearch.models.reranker import RERANKERS
from deepsearch.models.translator import HEBREW_TO_ENGLISH

log = logging.getLogger(__name__)


class Version(NamedTuple):
    """A model at a pinned version."""

    name: str
    """Hugging Face repository."""
    revision: str
    """The commit, 40 hex characters."""


LEMMAS = Version(hebrew_lemmas.MODEL, hebrew_lemmas.REVISION)
TRANSLATOR = Version(HEBREW_TO_ENGLISH.name, HEBREW_TO_ENGLISH.revision)
RETIRED: dict[Version, str] = {}
"""Versions an earlier release downloaded that no registry pins any more, and what each was for.
**When a pinned version changes, add the one it replaces here**, or it stays on users' disks."""


@dataclass(frozen=True, slots=True)
class Installed:
    name: str
    revision: str
    purpose: str
    """What it does in DeepSearch, in plain words."""
    size: int
    """Bytes on the disk."""


@dataclass(frozen=True, slots=True)
class Models:
    used: list[Installed]
    old: list[Installed]
    """Known, and not used with the current settings."""

    @property
    def used_size(self) -> int:
        return sum(model.size for model in self.used)

    @property
    def old_size(self) -> int:
        return sum(model.size for model in self.old)


def known() -> dict[Version, str]:
    """Every model version DeepSearch ever downloads, and what it is for."""
    listed: list[tuple[str, Iterable[tuple[str, str]]]] = [
        ("Text search", ((m.name, m.revision) for m in MODELS.values())),
        ("Photo search", ((m.name, m.revision) for m in IMAGE_MODELS.values())),
        ("Hebrew photo searches", [TRANSLATOR]),
        ("Text in scans and photos", ((m.name, m.revision) for m in PAGE_READERS.values())),
        ("Reordering results", ((m.name, m.revision) for m in RERANKERS.values())),
        ("Hebrew base forms", [LEMMAS]),
    ]
    now = {Version(*version): purpose for purpose, versions in listed for version in versions}
    return RETIRED | now


def in_use(settings: Settings) -> set[str]:
    """The names of the models ``settings`` choose. Photo search and scan reading count even while
    they are switched off: turning a switch back on shouldn't mean a new download."""
    used = {settings.models.embedder, settings.images.model, TRANSLATOR.name, settings.ocr.model}
    if settings.rerank.enabled:
        used.add(settings.rerank.model)
    if settings.search.hebrew_prefixes == "model":
        used.add(LEMMAS.name)
    return used


def find(settings: Settings) -> Models:
    """What is on this computer, biggest first."""
    purposes, chosen = known(), in_use(settings)
    used: list[Installed] = []
    old: list[Installed] = []
    for version, size in _cached().items():
        if version in purposes:
            model = Installed(version.name, version.revision, purposes[version], size)
            current = version.name in chosen and version not in RETIRED
            (used if current else old).append(model)
    for models in (used, old):
        models.sort(key=lambda model: (-model.size, model.name))
    return Models(used, old)


def remove_old(settings: Settings) -> tuple[list[Installed], int]:
    """Delete the old models: what was removed, and the bytes given back. A file also used by a
    version that stays is kept. One held open by a program can't be deleted on Windows; that
    model is still there afterwards, and isn't in the answer."""
    from huggingface_hub import constants, scan_cache_dir

    old = find(settings).old
    if not old:
        return [], 0
    wanted = {Version(model.name, model.revision) for model in old}
    before = _cached()
    cache = scan_cache_dir(constants.HF_HUB_CACHE)
    cache.delete_revisions(*(version.revision for version in wanted)).execute()
    after = _cached()
    removed = [model for model in old if Version(model.name, model.revision) not in after]
    log.info("Removed %d old models", len(removed))
    return removed, sum(before.values()) - sum(after.values())


def _cached() -> dict[Version, int]:
    """Every model version in the cache, other programs' too, with its size in bytes."""
    from huggingface_hub import CacheNotFound, constants, scan_cache_dir  # slow to import

    try:
        cache = scan_cache_dir(constants.HF_HUB_CACHE)
    except (CacheNotFound, OSError):  # nothing was ever downloaded
        return {}
    return {
        Version(repo.repo_id, revision.commit_hash): revision.size_on_disk
        for repo in cache.repos
        if repo.repo_type == "model"
        for revision in repo.revisions
    }
