"""What the Office readers share: opening the file safely."""

import io
import zipfile
from pathlib import Path

from deepsearch.ingest.extract.base import ExtractionError
from deepsearch.ingest.fs import fs_path

MAX_UNPACKED_BYTES = 500 * 1024 * 1024
"""An Office file is a zip. A small one can unpack to gigabytes, by mistake or on purpose, and
fill the memory; no real document comes near this."""


def office_bytes(path: Path) -> bytes:
    """The file's bytes, once its unpacked size is known to be reasonable."""
    data = Path(fs_path(path)).read_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise ExtractionError("Not an Office file: damaged or password-protected") from exc
    if unpacked > MAX_UNPACKED_BYTES:
        raise ExtractionError(f"Unpacks to {unpacked / 1e6:,.0f} MB, too much to read safely")
    return data
