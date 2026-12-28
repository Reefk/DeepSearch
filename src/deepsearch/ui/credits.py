"""What Settings, "About and licenses" shows: the models in use and the libraries in the app, each
with its license. Some licenses ask for this: the Hebrew translator's (CC BY 4.0) needs a visible
credit with links to the original and the license, and a word on what was changed.

The libraries come from the installed packages' own records, starting at DeepSearch's and
following what each one needs, so the list is right in the zip and leaves out developer tools.
"""

import re
from dataclasses import dataclass
from importlib.metadata import Distribution, PackageNotFoundError, distribution

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from deepsearch.core.config import Settings
from deepsearch.models import hebrew_lemmas, installed
from deepsearch.models.image_model import IMAGE_MODELS
from deepsearch.models.page_reader import PAGE_READERS
from deepsearch.models.registry import MODELS
from deepsearch.models.reranker import RERANKERS
from deepsearch.models.translator import HEBREW_TO_ENGLISH

HUGGING_FACE = "https://huggingface.co/"
LICENSE_LINKS = {
    "Apache-2.0": "https://www.apache.org/licenses/LICENSE-2.0",
    "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
    "MIT": "https://opensource.org/license/mit",
}
AUTHORS = {
    "google": "Google",
    "Helsinki-NLP": "Helsinki-NLP (OPUS-MT; Tiedemann and Thottingal, 2020)",
    "dicta-il": "DICTA (Shmidman et al., 2024)",
    "Rivok": "Rivok Labs",
}
"""Names to credit, by Hugging Face account; any other account is credited by its own name."""
CONVERTED = "Used in a converted, smaller version (ONNX)"


@dataclass(frozen=True, slots=True)
class ModelCredit:
    purpose: str
    title: str
    author: str
    license: str
    license_link: str | None
    link: str
    """The original model's page."""
    changes: str = ""


@dataclass(frozen=True, slots=True)
class Component:
    name: str
    version: str
    license: str


NOT_PACKAGES = (
    Component("htmx", "2.0.11", "0BSD"),
    Component("Python", "", "PSF-2.0"),
    Component("SQLite", "", "Public domain"),
)
"""Parts of the app that Python has no package record of."""
CORRECTED = {
    "clr-loader": "MIT",
    "pi-heif": "BSD-3-Clause; includes libheif and libde265 (LGPL-3.0)",
}
"""Packages whose own record leaves out their license, or that of a part inside them (ADR-028)."""


def models(settings: Settings) -> list[ModelCredit]:
    """The models ``settings`` choose, credited to who made the original."""
    purposes = {version.name: purpose for version, purpose in installed.known().items()}
    originals = _originals()
    credits: list[ModelCredit] = []
    for name in sorted(installed.in_use(settings) & originals.keys(), key=lambda n: purposes[n]):
        original, license_name = originals[name]
        account, _, title = original.partition("/")
        credits.append(
            ModelCredit(
                purpose=purposes[name],
                title=title,
                author=AUTHORS.get(account, account),
                license=license_name,
                license_link=LICENSE_LINKS.get(license_name),
                link=HUGGING_FACE + original,
                changes=CONVERTED if original != name else "",
            )
        )
    return credits


def _originals() -> dict[str, tuple[str, str]]:
    """Each known model's original and license. The page reader is its own original: it was
    trained further from PaddleOCR, not only converted."""
    specs = (*MODELS.values(), *RERANKERS.values(), *PAGE_READERS.values())
    found = {spec.name: (spec.name, spec.license) for spec in specs}
    for spec in (*IMAGE_MODELS.values(), HEBREW_TO_ENGLISH):
        found[spec.name] = (spec.base_model, spec.license)
    found[hebrew_lemmas.MODEL] = (hebrew_lemmas.MODEL, "CC-BY-4.0")
    return found


def components(package: str = "deepsearch") -> list[Component]:
    """The libraries ``package`` runs with, by name."""
    found: dict[str, Component] = {}
    seen, waiting = {canonicalize_name(package)}, [package]
    while waiting:
        try:
            record = distribution(waiting.pop())
        except PackageNotFoundError:  # not needed on this system, or left out of the zip
            continue
        name = record.metadata["Name"]
        found[canonicalize_name(name)] = Component(name, record.version, license_of(record))
        for line in record.requires or []:
            needed = Requirement(line)
            key = canonicalize_name(needed.name)
            if key in seen or (needed.marker and not needed.marker.evaluate({"extra": ""})):
                continue
            seen.add(key)
            waiting.append(needed.name)
    found.pop(canonicalize_name(package), None)
    return sorted([*found.values(), *NOT_PACKAGES], key=lambda part: part.name.lower())


def license_of(record: Distribution) -> str:
    """The license as the package states it: newer packages have an SPDX expression, older ones a
    free text (some paste the whole license; its first line names it) or a classifier."""
    about = record.metadata
    name = canonicalize_name(about["Name"])
    if name in CORRECTED:
        return CORRECTED[name]
    stated = about.get("License-Expression") or about.get("License") or ""
    lines = stated.strip().splitlines()
    if lines and not re.match(r"copyright|permission", lines[0], re.IGNORECASE):
        return lines[0].strip()
    classifiers = about.get_all("Classifier") or []
    named = [c.rpartition(" :: ")[2] for c in classifiers if c.startswith("License :: ")]
    return ", ".join(named) or "See the package's own page"
