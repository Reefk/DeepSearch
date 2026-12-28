"""The credits in Settings: right for the models in use, and complete for the libraries."""

from email.message import Message
from importlib.metadata import Distribution

import pytest

from deepsearch.core.config import Settings
from deepsearch.models import installed
from deepsearch.ui import credits


class Record(Distribution):
    """An installed package with just these fields."""

    def __init__(self, **fields: str) -> None:
        self.message = Message()
        self.message["Name"] = "example"
        for key, value in fields.items():
            self.message[key.replace("_", "-")] = value

    @property
    def metadata(self) -> Message:  # type: ignore[override]
        return self.message

    def read_text(self, filename: str) -> str | None:
        return None

    def locate_file(self, path: object) -> object:  # type: ignore[override]
        raise NotImplementedError


def test_every_model_in_use_is_credited_with_a_linked_license() -> None:
    settings = Settings()

    found = credits.models(settings)

    assert len(found) == len(installed.in_use(settings))
    assert all(model.license_link and model.author for model in found)


def test_the_original_is_credited_not_the_account_that_converted_it() -> None:
    by_title = {model.title: model for model in credits.models(Settings())}

    translator = by_title["opus-mt-tc-big-he-en"]
    assert translator.author.startswith("Helsinki-NLP")
    assert translator.license == "CC-BY-4.0"
    assert translator.changes
    assert by_title["siglip2-large-patch16-256"].author == "Google"


def test_the_libraries_are_the_apps_own_and_what_they_need() -> None:
    names = {part.name.lower() for part in credits.components()}

    assert {"fastapi", "starlette", "onnxruntime", "htmx", "python", "sqlite"} <= names
    assert not {"deepsearch", "pytest", "ruff"} & names
    assert all("own page" not in part.license for part in credits.components())


def test_the_lgpl_parts_of_the_heic_reader_are_named() -> None:
    [reader] = [part for part in credits.components() if "heif" in part.name.lower()]

    assert "LGPL-3.0" in reader.license


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"License_Expression": "MIT"}, "MIT"),
        ({"License": "BSD 3-Clause License\n\nCopyright (c) someone"}, "BSD 3-Clause License"),
        (
            {
                "License": "Copyright (c) someone",
                "Classifier": "License :: OSI Approved :: MIT License",
            },
            "MIT License",
        ),
        ({}, "See the package's own page"),
    ],
)
def test_a_license_is_read_however_the_package_states_it(
    fields: dict[str, str], expected: str
) -> None:
    assert credits.license_of(Record(**fields)) == expected
