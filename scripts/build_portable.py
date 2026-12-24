"""Build the portable Windows zip (Phase 9, ADR-025).

    uv run python scripts/build_portable.py     # -> dist/DeepSearch-<version>-windows-x64.zip

The zip holds one folder, ``DeepSearch`` (ADR-030):

- ``DeepSearch Installer.exe``, a copy of Python's signed ``pythonw.exe``, and ``Read me.txt``. The
  three files Windows wants beside the installer are there too, hidden.
- ``app``: the whole program, and all that is installed. It holds the python.org embeddable Python
  (signed by the PSF, so Smart App Control lets it run) with its parts in ``runtime``, the
  locked packages without PyTorch and DeepSearch itself in ``lib`` and ``lib.zip``, and the
  ``licenses``.

Nothing in it is a program of ours. The model is downloaded on the first run, in the app.

Steps:

1. Download the embeddable Python and SQLite's own library once (kept in ``build/``) and check
   their SHA-256.
2. Unpack it; ``python314._pth`` puts ``lib`` on the path and turns ``site`` on (for
   ``sitecustomize``). The ``._pth`` file also keeps the user's own site-packages and
   ``PYTHONPATH`` out: the app runs only what is in its folder. SQLite's library replaces
   Python's older one, which has a bug that can damage the index (:data:`SQLITE_VERSION`).
3. ``.config`` files beside each program let .NET load pywebview's ``Python.Runtime.dll``, which
   Explorer's "Extract All" marks as downloaded and .NET would refuse (measured).
4. Install the locked packages (``uv export --no-dev``: no PyTorch) and DeepSearch's wheel into
   ``lib`` with ``--link-mode copy`` (uv's default hard links would share files with uv's cache).
5. Drop what a user never runs (launcher ``.exe``s, caches, tests, and transformers' model code,
   which needs PyTorch) and compile the ``.pyc`` files so the first start is quick.
6. Pack the packages that are only Python code into one file, ``lib.zip``, and zip the folder.
   Windows unpacks thousands of small files slowly, one by one (13,004 files in v0.12.1).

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
LIST_NAME = "files.txt"
"""The installer's list, read by ``deepsearch.desktop.program_files`` (not imported here: the
release builds the zip without the project's environment)."""

PYTHON_VERSION = "3.14.11"
EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embeddable-amd64.zip"
EMBED_SHA256 = "516a66eb4ac3e0ae7d3ec16ae637f7857b4e7e50bfd7655a66a3c483cfbc8c47"
"""Measured on the file from python.org, whose programs carry the PSF's signature (2026-12-24)."""
SQLITE_VERSION = "3.55.0"
"""Python 3.14 comes with SQLite 3.50.4, which has the WAL-reset bug: the app and the indexing
worker write at the same time, and a rare race can damage the index (ADR-023). This is SQLite's
own build, from sqlite.org. It isn't signed, but Smart App Control lets it load (measured)."""
SQLITE_URL = "https://sqlite.org/2026/sqlite-dll-win-x64-3550000.zip"
SQLITE_SHA256 = "7a33322371a02704554eace07eeb93d05f424533bd58ca4208c982d944e5e046"
"""Measured on the file whose SHA3-256 is the one sqlite.org's download page gives (2026-12-24)."""
SQLITE_DLL = "sqlite3.dll"
SQLITE_CHECK = """
import sqlite3
sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
print(sqlite3.sqlite_version)
"""
FOLDER = "DeepSearch"
LIB = "lib"
PACKED = "lib.zip"
"""Packages Python runs from inside one file (it reads code from a zip by itself)."""
PTH_FILE = "python314._pth"
APP_EXE = "DeepSearch.exe"
INSTALLER_EXE = "DeepSearch Installer.exe"
PROGRAMS = ("python.exe", "pythonw.exe")
APP = "app"
RUNTIME = "runtime"
"""In ``app``: Python's standard library and its compiled parts."""
BESIDE_PROGRAMS = frozenset(
    {*PROGRAMS, "python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
)
"""Of the embeddable Python, what Windows looks for beside the program; the rest is ``runtime``."""
UNUSED = (
    "__install__.json",
    "python.cat",
    "libtommath.dll",
    "winsound.pyd",
    "_remote_debugging.pyd",
)
"""Of the embeddable Python, what DeepSearch never uses: records for Python's own installer, sounds,
and the debugger's way into another process."""
INSTALLER_NEEDS = ("python314.dll", "vcruntime140.dll")
HIDDEN = 0x02
"""Windows' "hidden" file attribute, as a zip stores it; "Extract All" keeps it (measured)."""
SITECUSTOMIZE = ROOT / "scripts" / "portable" / "sitecustomize.py"
READ_ME = ROOT / "scripts" / "portable" / "Read me.txt"
"""What to do first, for someone who opens the folder before reading anything else."""
LICENSES = ROOT / "scripts" / "portable" / "licenses"
"""The LGPL (and the GPL it builds on) and a note on the two libraries under it (ADR-028)."""
PLATFORM = "x86_64-pc-windows-msvc"
TOKENIZER_CODE = ("__init__", "configuration_", "tokenization_")
"""The files of a model in transformers that work without PyTorch and that a tokenizer needs."""
TOKENIZER_MODELS = """
from transformers.models.auto.configuration_auto import model_type_to_module_name
from transformers.models.auto.tokenization_auto import TOKENIZER_MAPPING_NAMES
print("models:", *{model_type_to_module_name(name) for name in TOKENIZER_MAPPING_NAMES})
"""
"""Asks transformers which models' folders it may open to find a tokenizer. It opens the first one
listed with the tokenizer's name, often another model's: Gemma's, for our photo model."""
DEVELOPER_FILES = frozenset({".pyi", ".h", ".f90", ".lib", ".pyx", ".pxd", ".c"})
"""For type checkers and compilers, never read by a running program."""


def pth_text() -> str:
    """The embeddable Python's path: its standard library, its compiled parts and
    ``sitecustomize``, the packages; ``import site`` runs ``sitecustomize``."""
    return f"{RUNTIME}\\python314.zip\n{RUNTIME}\n{PACKED}\n{LIB}\nimport site\n"


def installer_pth_text() -> str:
    """The installer's path: only enough of ``app`` to run ``sitecustomize``, which starts it."""
    return f"{APP}\\{RUNTIME}\\python314.zip\n{APP}\\{RUNTIME}\nimport site\n"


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


def fetch(cache: Path, url: str, expected: str) -> Path:
    """The file at ``url``, downloaded once into ``cache``; ``SystemExit`` if its SHA-256 isn't
    the one measured (a changed or damaged file is never built into the zip)."""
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


def tokenizer_models(python: Path) -> frozenset[str]:
    """The model folders in transformers that finding a tokenizer needs, asked of the installed
    version. ``encoder_decoder`` is imported by the search itself."""
    answer = subprocess.run(
        [str(python), "-c", TOKENIZER_MODELS], check=True, capture_output=True, encoding="utf-8"
    ).stdout
    (line,) = (line for line in answer.splitlines() if line.startswith("models: "))
    return frozenset(line.split()[1:]) | {"encoder_decoder"}


def trim(lib: Path, models: frozenset[str]) -> int:
    """Drop what a user never needs; the bytes freed. ``lib/bin``: the packages' launcher
    ``.exe``s, unsigned (Smart App Control blocks them) and unused. ``__pycache__``: compiled
    at the build's end by the zip's own Python. ``direct_url.json``: where a package was
    installed from, a path on the build machine (it would name its user). ``models``: see
    :func:`never_run`."""
    freed = 0
    for path in [lib / "bin", *lib.rglob("__pycache__")]:
        if path.is_dir():
            freed += sum(file.stat().st_size for file in path.rglob("*") if file.is_file())
            shutil.rmtree(path)
    for path in [*lib.glob("*.dist-info/direct_url.json"), *never_run(lib, models)]:
        freed += path.stat().st_size
        path.unlink()
    return freed


def never_run(lib: Path, models: frozenset[str]) -> list[Path]:
    """Files the app can't or doesn't run: the packages' own tests, developers' files, and
    transformers' model code. The app uses only its tokenizers; the model code needs PyTorch,
    which the zip doesn't have, yet transformers reads every one of those files as it loads.
    ``models``: the model folders whose tokenizer and settings stay (:func:`tokenizer_models`)."""
    found = {
        file
        for file in lib.rglob("*")
        if file.is_file()
        and (file.suffix in DEVELOPER_FILES or "tests" in file.relative_to(lib).parts[:-1])
    }
    folder = lib / "transformers" / "models"
    for model in folder.iterdir() if folder.is_dir() else ():
        if not model.is_dir() or model.name == "auto":
            continue
        kept = model.name in models or any(model.glob("tokenization_*.py"))
        found.update(
            file
            for file in model.rglob("*")
            if file.is_file() and not (kept and file.name.startswith(TOKENIZER_CODE))
        )
    return sorted(found)


def pack(folder: Path) -> list[str]:
    """Move the packages that are only Python code from ``lib`` into ``lib.zip``; their names.
    A package with other files (programs, templates, data) may open them by path, which doesn't
    work inside a zip, so it stays; so does transformers, which reads its own code that way."""
    lib, packed = folder / LIB, list[str]()
    compiled = lib / "__pycache__"
    # Not compressed: the whole folder is compressed later, and Python reads it faster this way.
    with zipfile.ZipFile(folder / PACKED, "w", zipfile.ZIP_STORED) as archive:
        for package in sorted(lib.iterdir()):
            if package.name == "transformers" or not (package / "__init__.py").is_file():
                continue
            files = sorted(file for file in package.rglob("*") if file.is_file())
            if any(f.suffix not in (".py", ".pyc") and f.name != "py.typed" for f in files):
                continue
            for file in files:
                name = file.relative_to(lib)
                if file.suffix == ".pyc":  # in a zip, Python looks for it beside the .py file
                    name = name.parent.parent / f"{file.name.split('.')[0]}.pyc"
                archive.write(file, name)
            shutil.rmtree(package)
            packed.append(package.name)
        for module in sorted(lib.glob("*.py")):  # packages of one file
            archive.write(module, module.name)
            module.unlink()
            for pyc in compiled.glob(f"{module.stem}.*.pyc"):
                archive.write(pyc, f"{module.stem}.pyc")
                pyc.unlink()
        for record in sorted(lib.glob("*.dist-info")):  # names, versions and licenses of packages
            if record.name.startswith("deepsearch-"):  # read by ``program_files.version``
                continue
            for file in sorted(path for path in record.rglob("*") if path.is_file()):
                archive.write(file, file.relative_to(lib))
            shutil.rmtree(record)
    if compiled.is_dir() and not any(compiled.iterdir()):
        compiled.rmdir()
    return packed


def write_list(folder: Path) -> None:
    """The list of the folder's files, last: installing and uninstalling go by it."""
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    lines = (f"{path.stat().st_size}\t{path.relative_to(folder).as_posix()}\n" for path in files)
    (folder / LIST_NAME).write_text("".join(lines), encoding="utf-8", newline="\n")


def write_zip(folder: Path, destination: Path) -> None:
    """``folder`` and everything in it, under its own name, so "Extract All" gives one folder."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                name = Path(folder.name) / path.relative_to(folder)
                if path.parent == folder and path.name in (PTH_FILE, *INSTALLER_NEEDS):
                    entry = zipfile.ZipInfo.from_file(path, name)
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    entry.create_system, entry.external_attr = 0, HIDDEN  # 0: Windows' attributes
                    archive.writestr(entry, path.read_bytes())
                else:
                    archive.write(path, name)


def assemble(folder: Path, embeddable: Path, sqlite: Path) -> None:
    """``app``: the embeddable Python with SQLite's newer library, set up to run DeepSearch from
    ``lib`` (steps 2 and 3)."""
    runtime = folder / RUNTIME
    with zipfile.ZipFile(embeddable) as archive:
        archive.extractall(runtime)
    with zipfile.ZipFile(sqlite) as archive:
        archive.extract(SQLITE_DLL, runtime)
    for name in UNUSED:
        (runtime / name).unlink(missing_ok=True)
    (runtime / PTH_FILE).unlink(missing_ok=True)
    for name in BESIDE_PROGRAMS:
        if (runtime / name).exists():
            (runtime / name).replace(folder / name)
    (folder / PTH_FILE).write_text(pth_text(), encoding="utf-8")
    shutil.copy2(folder / "pythonw.exe", folder / APP_EXE)  # the signature stays valid
    for program in PROGRAMS:
        (folder / f"{program}.config").write_text(dotnet_config(), encoding="utf-8")
    shutil.copy2(SITECUSTOMIZE, runtime / SITECUSTOMIZE.name)
    shutil.copytree(LICENSES, folder / LICENSES.name)
    if (runtime / "LICENSE.txt").exists():
        (runtime / "LICENSE.txt").replace(folder / LICENSES.name / "Python.txt")


def add_installer(top: Path) -> None:
    """What the user sees beside ``app``: the installer and the read-me."""
    app = top / APP
    shutil.copy2(app / "pythonw.exe", top / INSTALLER_EXE)  # the signature stays valid
    for name in INSTALLER_NEEDS:
        shutil.copy2(app / name, top / name)
    (top / PTH_FILE).write_text(installer_pth_text(), encoding="utf-8")
    shutil.copy2(READ_ME, top / READ_ME.name)


def check_sqlite(python: Path) -> None:
    """``SystemExit`` unless the zip's Python runs the SQLite we put in, with full-text search."""
    found = subprocess.run(
        [str(python), "-c", SQLITE_CHECK], check=True, capture_output=True, encoding="utf-8"
    ).stdout.strip()
    if found != SQLITE_VERSION:
        raise SystemExit(f"The zip's Python runs SQLite {found}, not {SQLITE_VERSION}.")


def compile_command(python: Path, folder: Path) -> list[str]:
    """Compile the packages and the start-up hook in ``folder``.

    ``-s``: the ``.pyc`` files name their source relative to the folder, not the build machine's
    path, which holds a user name. ``-f``: also the hook's, which the build's own Python runs
    have already written with that path. ``unchecked-hash``: Python uses the files as they are.
    By default it compares the source file's time, but a zip keeps times to 2 seconds only, so
    half of them were compiled again on the user's computer."""
    options = ["-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", str(folder)]
    sources = [str(folder / LIB), str(folder / RUNTIME / SITECUSTOMIZE.name)]
    return [str(python), "-m", "compileall", *options, *sources]


def build(out: Path, cache: Path, *, compile_pyc: bool = True) -> Path:
    if sys.platform != "win32":
        raise SystemExit("The portable build is made on Windows.")
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv is needed: https://docs.astral.sh/uv/")
    embeddable = fetch(cache, EMBED_URL, EMBED_SHA256)
    sqlite = fetch(cache, SQLITE_URL, SQLITE_SHA256)
    with tempfile.TemporaryDirectory(prefix="deepsearch-build-") as temp:
        work = Path(temp)
        top = work / FOLDER
        folder = top / APP
        assemble(folder, embeddable, sqlite)
        check_sqlite(folder / "python.exe")
        install_packages(folder, uv, work)
        models = tokenizer_models(folder / "python.exe")
        say(f"Trimmed {trim(folder / LIB, models) / 1e6:.0f} MB")
        if compile_pyc:  # with the zip's own Python, so the .pyc files match it
            run(compile_command(folder / "python.exe", folder))
        say(f"Packed {len(pack(folder))} packages into {PACKED}")
        write_list(folder)
        add_installer(top)
        size = sum(file.stat().st_size for file in top.rglob("*") if file.is_file())
        count = sum(file.is_file() for file in top.rglob("*"))
        destination = out / zip_name(project_version())
        write_zip(top, destination)
    zipped = destination.stat().st_size
    say(f"{destination}: {zipped / 1e6:.0f} MB ({size / 1e6:.0f} MB in {count:,} files unpacked)")
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the portable Windows zip (ADR-025).")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="where the zip goes")
    parser.add_argument(
        "--cache", type=Path, default=ROOT / "build", help="where the downloads are kept"
    )
    parser.add_argument(
        "--no-compile", action="store_true", help="skip the .pyc files (a quicker build)"
    )
    args = parser.parse_args(argv)
    build(args.out, args.cache, compile_pyc=not args.no_compile)
    return 0


if __name__ == "__main__":
    sys.exit(main())
