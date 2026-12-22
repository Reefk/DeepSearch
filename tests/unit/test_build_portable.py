"""The portable build's parts (scripts/build_portable.py, scripts/portable/sitecustomize.py,
ADR-025): no download, no install. The whole build runs in CI's release and clean-install jobs."""

import hashlib
import importlib.util
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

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


def test_a_double_click_on_deepsearch_exe_starts_the_app(start: ModuleType, tmp_path: Path) -> None:
    folder = tmp_path / "הורדות" / "DeepSearch"  # this system's paths: the hook runs on Windows
    exe = str(folder / "DeepSearch.exe")

    assert start.is_double_click([exe], exe) is True
    assert start.app_command(exe) == [str(folder / "pythonw.exe"), "-m", "deepsearch", "app"]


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
    assert start.is_double_click(argv, exe) is False


# --- the zip's set-up ----------------------------------------------------------------------------


def test_the_path_file_has_the_library_this_folder_and_the_packages_and_turns_site_on(
    build: ModuleType,
) -> None:
    assert build.pth_text().splitlines() == ["python312.zip", ".", "lib", "import site"]


def test_the_dotnet_config_allows_files_marked_as_downloaded(build: ModuleType) -> None:
    text = build.dotnet_config()

    assert '<loadFromRemoteSources enabled="true"/>' in text
    assert text.startswith('<?xml version="1.0" encoding="utf-8"?>')


def test_the_zip_is_named_by_version(build: ModuleType) -> None:
    assert build.zip_name("0.9.0") == "DeepSearch-0.9.0-windows-x64.zip"
    assert build.project_version().count(".") == 2


def test_the_python_download_is_pinned_to_3_12_10_from_python_org(build: ModuleType) -> None:
    assert build.EMBED_URL == (
        "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
    )
    assert len(build.EMBED_SHA256) == 64


def test_a_cached_download_with_the_right_hash_is_used(build: ModuleType, tmp_path: Path) -> None:
    cached = tmp_path / "python-3.12.10-embed-amd64.zip"
    cached.write_bytes(b"python")
    expected = hashlib.sha256(b"python").hexdigest()

    found = build.fetch_embeddable(tmp_path, url=f"https://example.invalid/{cached.name}",
                                   expected=expected)  # fmt: skip

    assert found == cached  # no download: example.invalid would fail


def test_a_download_with_another_hash_is_never_built(build: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "python.zip").write_bytes(b"changed")

    with pytest.raises(SystemExit, match="SHA-256"):
        build.fetch_embeddable(
            tmp_path, url="https://example.invalid/python.zip", expected="0" * 64
        )


def test_assemble_sets_up_the_embeddable_python(build: ModuleType, tmp_path: Path) -> None:
    embeddable = tmp_path / "embed.zip"
    with zipfile.ZipFile(embeddable, "w") as archive:
        for name in ("python.exe", "pythonw.exe", "python312.dll", "python312.zip"):
            archive.writestr(name, f"bytes of {name}")
        archive.writestr("python312._pth", "python312.zip\n.\n# import site\n")
    folder = tmp_path / "DeepSearch"

    build.assemble(folder, embeddable)
    assert "LESSER GENERAL PUBLIC" in (folder / "licenses" / "LGPL-3.0.txt").read_text("utf-8")
    assert "libheif" in (folder / "licenses" / "README.txt").read_text("utf-8")  # ADR-028

    assert (folder / "DeepSearch.exe").read_bytes() == b"bytes of pythonw.exe"  # an exact copy
    assert (folder / "python312._pth").read_text(encoding="utf-8") == build.pth_text()
    for program in ("python.exe", "pythonw.exe", "DeepSearch.exe"):
        assert (folder / f"{program}.config").read_text(encoding="utf-8") == build.dotnet_config()
    hook = (folder / "sitecustomize.py").read_text(encoding="utf-8")
    assert "def is_double_click" in hook
    read_me = (folder / "Read me.txt").read_text(encoding="utf-8")
    assert "double-click DeepSearch.exe" in read_me
    assert "docs/INSTALL.md" in read_me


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

    freed = build.trim(lib)

    assert freed == 22
    assert not (lib / "deepsearch-0.9.0.dist-info" / "direct_url.json").exists()  # a build path
    assert (lib / "deepsearch-0.9.0.dist-info" / "METADATA").exists()
    assert not (lib / "bin").exists()
    assert not (lib / "numpy" / "__pycache__").exists()
    assert (lib / "numpy" / "__init__.py").exists()
    assert (lib / "somepkg" / "bin" / "data.json").exists()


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
