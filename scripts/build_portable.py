"""Build the portable Windows zip (Phase 9, ADR-025).

    uv run python scripts/build_portable.py     # -> dist/DeepSearch-<version>-windows-x64.zip

The zip holds one folder, ``DeepSearch``: the python.org embeddable Python (every file signed by
the PSF, so Smart App Control lets it run), ``DeepSearch.exe`` (a copy of its signed
``pythonw.exe``), the locked runtime packages without PyTorch in ``lib``, and DeepSearch itself.
Nothing in it is a program of ours. The model is downloaded on the first run, in the app.

Steps:

1. Download the embeddable Python once (kept in ``build/``) and check its SHA-256.
2. Unpack it; ``python312._pth`` puts ``lib`` on the path and turns ``site`` on (for
   ``sitecustomize``). The ``._pth`` file also keeps the user's own site-packages and
   ``PYTHONPATH`` out: the app runs only what is in its folder.
3. ``.config`` files beside each program let .NET load pywebview's ``Python.Runtime.dll``, which
   Explorer's "Extract All" marks as downloaded and .NET would refuse (measured).
4. Install the locked packages (``uv export --no-dev``: no PyTorch) and DeepSearch's wheel into
   ``lib`` with ``--link-mode copy`` (uv's default hard links would share files with uv's cache).
5. Drop what a user never runs (launcher ``.exe``s, caches), compile the ``.pyc`` files so the
   first start is quick, and zip the folder.

Windows only (the embeddable Python and the wheels are Windows builds).
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_VERSION = "3.12.10"
"""The last 3.12 release with Windows binaries (ADR-025); the move to 3.14 is a later task."""
EMBED_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
)
EMBED_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
"""Measured on the file from python.org, whose programs carry the PSF's signature (2026-12-18)."""
FOLDER = "DeepSearch"
LIB = "lib"
PTH_FILE = "python312._pth"
APP_EXE = "DeepSearch.exe"
PROGRAMS = ("python.exe", "pythonw.exe", APP_EXE)
SITECUSTOMIZE = ROOT / "scripts" / "portable" / "sitecustomize.py"
READ_ME = ROOT / "scripts" / "portable" / "Read me.txt"
"""What to do first, for someone who opens the folder before reading anything else."""
LICENSES = ROOT / "scripts" / "portable" / "licenses"
"""The LGPL (and the GPL it builds on) and a note on the two libraries under it (ADR-028)."""
PLATFORM = "x86_64-pc-windows-msvc"


def pth_text() -> str:
    """The embeddable Python's path: its standard library, the folder itself (for
    ``sitecustomize``), the packages; ``import site`` runs ``sitecustomize``."""
    return f"python312.zip\n.\n{LIB}\nimport site\n"


def dotnet_config() -> str:
    """Lets .NET load assemblies marked as downloaded (pywebview's ``Python.Runtime.dll``)."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<configuration><runtime>"
        '<loadFromRemoteSources enabled="true"/>'
        "</runtime></configuration>\n"
    )


def project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def zip_name(version: str) -> str:
    return f"{FOLDER}-{version}-windows-x64.zip"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_embeddable(cache: Path, url: str = EMBED_URL, expected: str = EMBED_SHA256) -> Path:
    """The embeddable Python's zip, downloaded once into ``cache``; ``SystemExit`` if its SHA-256
    isn't the one measured (a changed or damaged file is never built into the zip)."""
    path = cache / url.rsplit("/", 1)[-1]
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        say(f"Downloading {url}")
        with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as file:
            shutil.copyfileobj(response, file)
        partial.replace(path)
    found = sha256(path)
    if found != expected:
        raise SystemExit(f"{path.name}: SHA-256 {found}, expected {expected}. Not building.")
    return path


def say(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))  # any path, any console code page
    sys.stdout.flush()


def run(command: list[str], cwd: Path = ROOT) -> None:
    say("$ " + " ".join(command))
    subprocess.run(command, check=True, cwd=cwd)


def install_packages(folder: Path, uv: str, work: Path) -> None:
    """The locked runtime packages (no dev tools, no PyTorch) and DeepSearch's wheel, into
    ``folder/lib``, checked against the lock file's hashes."""
    requirements = work / "requirements.txt"
    export = ["export", "--locked", "--no-dev", "--no-emit-project", "--format", "requirements-txt"]
    run([uv, *export, "--quiet", "--output-file", str(requirements)])
    target = [
        *("--target", str(folder / LIB)),
        *("--python-platform", PLATFORM),
        *("--python-version", PYTHON_VERSION),
        *("--link-mode", "copy"),
    ]
    run([uv, "pip", "install", *target, "--require-hashes", "-r", str(requirements)])
    wheels = work / "wheel"
    run([uv, "build", "--wheel", "--out-dir", str(wheels)])
    (wheel,) = wheels.glob("deepsearch-*.whl")
    run([uv, "pip", "install", *target, "--no-deps", str(wheel)])


def trim(lib: Path) -> int:
    """Drop what a user never needs; the bytes freed. ``lib/bin``: the packages' launcher
    ``.exe``s, unsigned (Smart App Control blocks them) and unused. ``__pycache__``: compiled
    at the build's end by the zip's own Python. ``direct_url.json``: where a package was
    installed from, a path on the build machine (it would name its user)."""
    freed = 0
    for path in [lib / "bin", *lib.rglob("__pycache__")]:
        if path.is_dir():
            freed += sum(file.stat().st_size for file in path.rglob("*") if file.is_file())
            shutil.rmtree(path)
    for path in lib.glob("*.dist-info/direct_url.json"):
        freed += path.stat().st_size
        path.unlink()
    return freed


def write_zip(folder: Path, destination: Path) -> None:
    """``folder`` and everything in it, under its own name, so "Extract All" gives one folder."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, Path(folder.name) / path.relative_to(folder))


def assemble(folder: Path, embeddable: Path) -> None:
    """The embeddable Python, set up to run DeepSearch from ``lib`` (steps 2 and 3)."""
    with zipfile.ZipFile(embeddable) as archive:
        archive.extractall(folder)
    (folder / PTH_FILE).write_text(pth_text(), encoding="utf-8")
    shutil.copy2(folder / "pythonw.exe", folder / APP_EXE)  # the signature stays valid
    for program in PROGRAMS:
        (folder / f"{program}.config").write_text(dotnet_config(), encoding="utf-8")
    shutil.copy2(SITECUSTOMIZE, folder / "sitecustomize.py")
    shutil.copy2(READ_ME, folder / READ_ME.name)
    shutil.copytree(LICENSES, folder / LICENSES.name)


def build(out: Path, cache: Path, *, compile_pyc: bool = True) -> Path:
    if sys.platform != "win32":
        raise SystemExit("The portable build is made on Windows.")
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv is needed: https://docs.astral.sh/uv/")
    embeddable = fetch_embeddable(cache)
    with tempfile.TemporaryDirectory(prefix="deepsearch-build-") as temp:
        work = Path(temp)
        folder = work / FOLDER
        assemble(folder, embeddable)
        install_packages(folder, uv, work)
        say(f"Trimmed {trim(folder / LIB) / 1e6:.0f} MB")
        if compile_pyc:  # with the zip's own Python, so the .pyc files match it
            # -s: the files name their source relative to the folder, not the build machine's path.
            python, lib = str(folder / "python.exe"), str(folder / LIB)
            run([python, "-m", "compileall", "-q", "-j", "0", "-s", str(folder), lib])
        size = sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())
        destination = out / zip_name(project_version())
        write_zip(folder, destination)
    zipped = destination.stat().st_size
    say(f"{destination}: {zipped / 1e6:.0f} MB ({size / 1e6:.0f} MB unpacked)")
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the portable Windows zip (ADR-025).")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="where the zip goes")
    parser.add_argument(
        "--cache", type=Path, default=ROOT / "build", help="where the Python download is kept"
    )
    parser.add_argument(
        "--no-compile", action="store_true", help="skip the .pyc files (a quicker build)"
    )
    args = parser.parse_args(argv)
    build(args.out, args.cache, compile_pyc=not args.no_compile)
    return 0


if __name__ == "__main__":
    sys.exit(main())
