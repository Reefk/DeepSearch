"""A made-up Hugging Face cache, laid out as the library does it on each system: the files in
``blobs`` with links to them from ``snapshots/<version>`` (Linux), or, where links need special
rights, the files themselves in ``snapshots`` (Windows)."""

import os
from pathlib import Path


def add_model(cache: Path, name: str, revision: str, files: dict[str, bytes]) -> Path:
    """Put a model version in ``cache``; its snapshot folder. A file with the same bytes as one of
    another version of the model is shared with it (where there are links)."""
    repo = cache / f"models--{name.replace('/', '--')}"
    snapshot = repo / "snapshots" / revision
    for folder in (repo / "blobs", repo / "refs", snapshot):
        folder.mkdir(parents=True, exist_ok=True)
    for file, data in files.items():
        if os.name == "nt":
            (snapshot / file).write_bytes(data)
        else:
            blob = repo / "blobs" / data.hex()[:40]
            blob.write_bytes(data)
            (snapshot / file).symlink_to(blob)
    return snapshot
