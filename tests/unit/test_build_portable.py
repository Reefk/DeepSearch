"""The portable build's parts (scripts/build_portable.py, scripts/portable/sitecustomize.py,
ADR-025): no download, no install. The whole build runs in CI's release and clean-install jobs."""

import hashlib
import importlib.util
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

from deepsearch.cli.doctor import has_wal_reset_bug
from deepsearch.desktop import program_files

SCRIPTS = Path(__file__).parents[2] / "scripts"


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def build() -> ModuleType:
    return load("build_portable", SCRIPTS / "build_portable.py")


@pytest.fixture(scope="module")
def start() -> ModuleType:
    # Loaded under another name: this test run's own Python must not take it as its hook. Its
    # check runs on loading, and is false here (pytest's command line has arguments).
    return load("portable_sitecustomize", SCRIPTS / "portable" / "sitecustomize.py")


# --- sitecustomize -------------------------------------------------------------------------------


def test_a_double_click_starts_the_installer_or_the_app(start: ModuleType, tmp_path: Path) -> None:
    folder = tmp_path / "הורדות" / "DeepSearch"  # this system's paths: the hook runs on Windows
    installer, app = str(folder / "DeepSearch Installer.exe"), str(folder / "app/DeepSearch.exe")
    program = str(folder / "app" / "pythonw.exe")

    assert start.command([installer], installer) == [program, "-m", "deepsearch", "install"]
    assert start.command([app], app) == [program, "-m", "deepsearch", "app"]


@pytest.mark.parametrize(
    ("argv", "exe"),
    [
        (["DeepSearch.exe", "-m", "deepsearch", "app"], "DeepSearch.exe"),  # its own relaunch
        (["python.exe"], "python.exe"),  # Python's own prompt
        (["pythonw.exe", "-m", "deepsearch", "app"], "pythonw.exe"),
        (["python.exe", "-m", "deepsearch.ingest.worker"], "python.exe"),  # the indexing worker
    ],
)
def test_every_other_start_goes_on_as_usual(start: ModuleType, argv: list[str], exe: str) -> None:
    assert start.command(argv, exe) is None


# --- the zip's set-up ----------------------------------------------------------------------------


def test_the_path_file_has_the_library_this_folder_and_the_packages_and_turns_site_on(
    build: ModuleType,
) -> None:
    assert build.pth_text().splitlines() == [
        "runtime\\python314.zip",
        "runtime",
        "lib.zip",
        "lib",
        "import site",
    ]


def test_the_dotnet_config_allows_files_marked_as_downloaded(build: ModuleType) -> None:
    text = build.dotnet_config()

    assert '<loadFromRemoteSources enabled="true"/>' in text
    assert text.startswith('<?xml version="1.0" encoding="utf-8"?>')


def test_the_zip_is_named_by_version(build: ModuleType) -> None:
    assert build.zip_name("0.9.0") == "DeepSearch-0.9.0-windows-x64.zip"
    assert build.project_version().count(".") == 2


def test_the_python_download_is_pinned_to_3_14_11_from_python_org(build: ModuleType) -> None:
    assert build.EMBED_URL == (
        "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embeddable-amd64.zip"
    )
    assert len(build.EMBED_SHA256) == 64


def test_the_sqlite_in_the_zip_has_no_wal_reset_bug(build: ModuleType) -> None:
    major, minor, patch = (int(part) for part in build.SQLITE_VERSION.split("."))

    assert not has_wal_reset_bug(build.SQLITE_VERSION)
    assert f"sqlite-dll-win-x64-{major}{minor:02}{patch:02}00.zip" in build.SQLITE_URL
    assert len(build.SQLITE_SHA256) == 64


def test_a_zip_whose_python_runs_another_sqlite_is_not_built(
    build: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build, "SQLITE_VERSION", "0.0.1")

    with pytest.raises(SystemExit, match=r"not 0\.0\.1"):
        build.check_sqlite(Path(sys.executable))


def test_a_cached_download_with_the_right_hash_is_used(build: ModuleType, tmp_path: Path) -> None:
    cached = tmp_path / "python-3.14.11-embeddable-amd64.zip"
    cached.write_bytes(b"python")
    expected = hashlib.sha256(b"python").hexdigest()

    found = build.fetch(tmp_path, url=f"https://example.invalid/{cached.name}",
                                   expected=expected)  # fmt: skip

    assert found == cached  # no download: example.invalid would fail


def test_a_download_with_another_hash_is_never_built(build: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "python.zip").write_bytes(b"changed")

    with pytest.raises(SystemExit, match="SHA-256"):
        build.fetch(tmp_path, url="https://example.invalid/python.zip", expected="0" * 64)


def test_assemble_sets_up_the_embeddable_python(build: ModuleType, tmp_path: Path) -> None:
    embeddable = tmp_path / "embed.zip"
    with zipfile.ZipFile(embeddable, "w") as archive:
        for name in ("python.exe", "pythonw.exe", "python314.dll", "python314.zip", "sqlite3.dll",
                     "vcruntime140.dll", "python.cat", "LICENSE.txt"):  # fmt: skip
            archive.writestr(name, f"bytes of {name}")
        archive.writestr("python314._pth", "python314.zip\n.\n# import site\n")
    sqlite = tmp_path / "sqlite.zip"
    with zipfile.ZipFile(sqlite, "w") as archive:
        archive.writestr("sqlite3.dll", "the newer SQLite")
        archive.writestr("sqlite3.def", "for compilers")
    top = tmp_path / "DeepSearch"
    folder = top / "app"

    build.assemble(folder, embeddable, sqlite)
    build.add_installer(top)

    assert {path.name for path in top.iterdir()} == {
        "app", "DeepSearch Installer.exe", "Read me.txt",
        "python314._pth", "python314.dll", "vcruntime140.dll",
    }  # fmt: skip
    assert {path.name for path in folder.iterdir()} == {
        "runtime", "licenses", "DeepSearch.exe", "python314._pth", "python314.dll",
        "vcruntime140.dll", "python.exe", "python.exe.config", "pythonw.exe", "pythonw.exe.config",
    }  # fmt: skip
    assert not (folder / "runtime" / "python.cat").exists()  # never used
    assert (top / "DeepSearch Installer.exe").read_bytes() == b"bytes of pythonw.exe"
    assert (top / "python314._pth").read_text("utf-8") == build.installer_pth_text()
    assert (folder / "licenses" / "Python.txt").is_file()
    assert (folder / "runtime" / "sqlite3.dll").read_text(encoding="utf-8") == "the newer SQLite"
    assert not (folder / "runtime" / "sqlite3.def").exists()
    assert "LESSER GENERAL PUBLIC" in (folder / "licenses" / "LGPL-3.0.txt").read_text("utf-8")
    assert "libheif" in (folder / "licenses" / "README.txt").read_text("utf-8")  # ADR-028

    assert (folder / "DeepSearch.exe").read_bytes() == b"bytes of pythonw.exe"  # an exact copy
    assert (folder / "python314._pth").read_text(encoding="utf-8") == build.pth_text()
    for program in ("python.exe", "pythonw.exe"):
        assert (folder / f"{program}.config").read_text(encoding="utf-8") == build.dotnet_config()
    hook = (folder / "runtime" / "sitecustomize.py").read_text(encoding="utf-8")
    assert "def command" in hook
    read_me = (top / "Read me.txt").read_text(encoding="utf-8")
    assert "double-click DeepSearch Installer.exe" in read_me
    assert "docs/INSTALL.md" in read_me


def test_compiled_files_hold_no_build_path_and_need_no_source_time(
    build: ModuleType, tmp_path: Path
) -> None:
    folder = tmp_path / "someone" / "DeepSearch"
    (folder / "lib").mkdir(parents=True)
    (folder / "runtime").mkdir()
    hook, package = folder / "runtime" / "sitecustomize.py", folder / "lib" / "package.py"
    for source in (hook, package):
        source.write_text("def f(): pass\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "py_compile", str(hook)], check=True)  # as a run does

    subprocess.run(build.compile_command(Path(sys.executable), folder), check=True)

    for source in (hook, package):
        compiled = Path(importlib.util.cache_from_source(source)).read_bytes()
        assert b"someone" not in compiled
        assert int.from_bytes(compiled[4:8], "little") == 0b01  # by hash, never checked


def test_trim_drops_launchers_and_caches_but_keeps_package_folders_named_bin(
    build: ModuleType, tmp_path: Path
) -> None:
    lib = tmp_path / "lib"
    (lib / "bin").mkdir(parents=True)
    (lib / "bin" / "uvicorn.exe").write_bytes(b"x" * 10)
    (lib / "numpy" / "__pycache__").mkdir(parents=True)
    (lib / "numpy" / "__pycache__" / "a.pyc").write_bytes(b"x" * 5)
    (lib / "numpy" / "__init__.py").write_text("", encoding="utf-8")
    (lib / "somepkg" / "bin").mkdir(parents=True)  # a package's own data, not launchers
    (lib / "somepkg" / "bin" / "data.json").write_text("{}", encoding="utf-8")
    (lib / "deepsearch-0.9.0.dist-info").mkdir()
    (lib / "deepsearch-0.9.0.dist-info" / "direct_url.json").write_bytes(b"x" * 7)
    (lib / "deepsearch-0.9.0.dist-info" / "METADATA").write_text(
        "Name: deepsearch", encoding="utf-8"
    )

    freed = build.trim(lib, frozenset())

    assert freed == 22
    assert not (lib / "deepsearch-0.9.0.dist-info" / "direct_url.json").exists()  # a build path
    assert (lib / "deepsearch-0.9.0.dist-info" / "METADATA").exists()
    assert not (lib / "bin").exists()
    assert not (lib / "numpy" / "__pycache__").exists()
    assert (lib / "numpy" / "__init__.py").exists()
    assert (lib / "somepkg" / "bin" / "data.json").exists()


def make(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"name = {name!r}\n", encoding="utf-8")


def test_trim_keeps_only_what_a_tokenizer_needs_of_transformers(
    build: ModuleType, tmp_path: Path
) -> None:
    models = "transformers/models"
    kept = [
        "transformers/modeling_utils.py",  # its own folder stays whole
        f"{models}/__init__.py",
        f"{models}/auto/modeling_auto.py",
        f"{models}/bert/__init__.py",
        f"{models}/bert/configuration_bert.py",
        f"{models}/bert/tokenization_bert.py",
        f"{models}/modernbert/configuration_modernbert.py",  # no tokenizer of its own, but listed
    ]
    dropped = [
        f"{models}/bert/modeling_bert.py",
        f"{models}/modernbert/modeling_modernbert.py",
        f"{models}/vit/__init__.py",
        f"{models}/vit/configuration_vit.py",
    ]
    make(tmp_path, *kept, *dropped)

    build.trim(tmp_path, frozenset({"modernbert"}))

    left = {file.relative_to(tmp_path).as_posix() for file in tmp_path.rglob("*.py")}
    assert left == set(kept)


def test_the_models_to_keep_are_asked_of_the_installed_transformers(build: ModuleType) -> None:
    models = build.tokenizer_models(Path(sys.executable))

    # Gemma's tokenizer (our photo model's) is looked for in every folder listed before Gemma's.
    assert {"gemma", "xlm_roberta", "marian", "modernbert", "encoder_decoder"} <= models
    assert "vit" not in models  # photos only: nothing to split into words


def test_trim_drops_tests_and_developer_files(build: ModuleType, tmp_path: Path) -> None:
    make(tmp_path, "numpy/tests/test_a.py", "numpy/core.pyi", "numpy/include/a.h")
    make(tmp_path, "numpy/testing/__init__.py", "numpy/tests.py")

    build.trim(tmp_path, frozenset())

    left = {file.relative_to(tmp_path).as_posix() for file in tmp_path.rglob("*") if file.is_file()}
    assert left == {"numpy/testing/__init__.py", "numpy/tests.py"}


def test_only_packages_of_pure_code_are_packed_and_python_runs_them_from_there(
    build: ModuleType, tmp_path: Path
) -> None:
    lib = tmp_path / "lib"
    make(lib, "purepkg/__init__.py", "purepkg/part/__init__.py", "purepkg/py.typed")
    make(lib, "withdata/__init__.py", "withdata/page.html")
    make(lib, "transformers/__init__.py", "deepsearch-1.0.dist-info/METADATA", "single.py")
    (lib / "purepkg-1.0.dist-info").mkdir()
    (lib / "purepkg-1.0.dist-info" / "METADATA").write_text("Version: 1.0\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "compileall", "-q", str(lib)], check=True)

    assert build.pack(tmp_path) == ["purepkg"]

    # The installer reads DeepSearch's own version from its record in ``lib``.
    left = {path.name for path in lib.iterdir()}
    assert left == {"withdata", "transformers", "deepsearch-1.0.dist-info"}
    code = (
        "import importlib.metadata as m, single, purepkg.part as p; assert single.__file__;"
        " assert m.version('purepkg') == '1.0'; print(p.name, p.__cached__ or p.__file__)"
    )
    answer = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(tmp_path / "lib.zip")},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert answer.startswith("purepkg/part/__init__.py")
    assert answer.strip().endswith(".pyc")  # the compiled file is used: a quick start


def test_the_zip_holds_one_folder_so_extract_all_gives_one_folder(
    build: ModuleType, tmp_path: Path
) -> None:
    folder = tmp_path / "DeepSearch"
    (folder / "lib" / "deepsearch").mkdir(parents=True)
    (folder / "DeepSearch.exe").write_bytes(b"exe")
    (folder / "lib" / "deepsearch" / "__init__.py").write_text("", encoding="utf-8")
    destination = tmp_path / "dist" / "DeepSearch-0.9.0-windows-x64.zip"

    build.write_zip(folder, destination)

    with zipfile.ZipFile(destination) as archive:
        names = sorted(archive.namelist())
    assert names == ["DeepSearch/DeepSearch.exe", "DeepSearch/lib/deepsearch/__init__.py"]


def test_the_installers_support_files_are_hidden_and_the_apps_are_not(
    build: ModuleType, tmp_path: Path
) -> None:
    folder = tmp_path / "DeepSearch"
    seen = ("DeepSearch Installer.exe", "Read me.txt", "app/python314.dll")
    make(folder, "python314._pth", "python314.dll", "vcruntime140.dll", *seen)

    build.write_zip(folder, tmp_path / "a.zip")

    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        shown = {e.filename for e in archive.infolist() if not e.external_attr & build.HIDDEN}
    assert shown == {f"DeepSearch/{name}" for name in seen}


def test_the_installer_reads_the_builds_list_of_files(build: ModuleType, tmp_path: Path) -> None:
    make(tmp_path, "DeepSearch.exe", "lib/קובץ.txt")

    build.write_list(tmp_path)

    assert set(program_files.read_list(tmp_path)) == {"DeepSearch.exe", "lib/קובץ.txt"}


def test_the_build_needs_nothing_installed(tmp_path: Path) -> None:
    """The release builds the zip without the project's environment."""
    command = [sys.executable, "-S", str(SCRIPTS / "build_portable.py"), "--help"]
    subprocess.run(command, cwd=tmp_path, capture_output=True, check=True, timeout=60)
