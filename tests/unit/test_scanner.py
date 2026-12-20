"""The scanner: which files are found, which are skipped, and why."""

import os
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from deepsearch.core.config import IndexSettings
from deepsearch.ingest import fs
from deepsearch.ingest.scanner import (
    FoundFile,
    ScanRules,
    SkippedEntry,
    SkipReason,
    check_file,
    scan,
    skip_reason,
)

RULES = ScanRules.from_settings(IndexSettings())
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows file attributes")


def make(root: Path, *relative_paths: str, size: int = 5) -> None:
    for relative in relative_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)


def found(
    root: Path, rules: ScanRules = RULES, skipped: Counter[SkipReason] | None = None
) -> list[str]:
    return [f.path.relative_to(root).as_posix() for f in scan([root], rules, skipped)]


def set_windows_attributes(path: Path, attributes: int) -> None:
    assert sys.platform == "win32"
    import ctypes

    assert ctypes.windll.kernel32.SetFileAttributesW(fs.fs_path(path), attributes)


def make_folder_link(link: Path, target: Path) -> None:
    """A junction on Windows (no admin rights needed), a symlink elsewhere."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


# ---------------------------------------------------------------- what is found


def test_finds_supported_files_in_name_order(tmp_path: Path) -> None:
    make(tmp_path, "b.txt", "a.md", "sub/c.docx", "sub/deeper/d.pdf", "z.txt")
    assert found(tmp_path) == ["a.md", "b.txt", "z.txt", "sub/c.docx", "sub/deeper/d.pdf"]


def test_reports_size_time_extension_and_root(tmp_path: Path) -> None:
    make(tmp_path, "Report.PDF", size=42)
    [file] = scan([tmp_path], RULES)
    st = (tmp_path / "Report.PDF").stat()
    assert file == FoundFile(tmp_path / "Report.PDF", tmp_path, "pdf", 42, st.st_mtime_ns)


def test_other_file_types_are_skipped(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", "photo.heic", "setup.exe", "README")
    skipped: Counter[SkipReason] = Counter()
    assert found(tmp_path, skipped=skipped) == ["keep.txt"]
    assert skipped[SkipReason.UNSUPPORTED] == 3


def test_files_over_the_size_limit_are_skipped(tmp_path: Path) -> None:
    make(tmp_path, "small.txt", size=10)
    make(tmp_path, "big.txt", size=11)
    rules = ScanRules(RULES.extensions, RULES.exclude, RULES.system_folders, max_file_size=10)
    assert found(tmp_path, rules) == ["small.txt"]


def test_settings_are_normalized() -> None:
    rules = ScanRules.from_settings(
        IndexSettings(extensions=[".PDF", "Txt"], exclude=["Node_Modules"], max_file_size_mb=1.5)
    )
    assert rules.extensions == {"pdf", "txt"}
    assert rules.is_excluded("NODE_MODULES")
    assert rules.max_file_size == 1_572_864


def test_non_ascii_names_are_found(tmp_path: Path) -> None:
    make(tmp_path, "סיכומים/מבחן.txt", "café/résumé.md")
    assert sorted(found(tmp_path)) == ["café/résumé.md", "סיכומים/מבחן.txt"]


# ---------------------------------------------------------------- what is skipped


def test_dot_files_and_dot_folders_are_skipped(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", ".secret.txt", ".config/notes.txt")
    assert found(tmp_path) == ["keep.txt"]


def test_excluded_names_are_skipped_anywhere_ignoring_case(tmp_path: Path) -> None:
    make(
        tmp_path, "keep.md", "app/node_modules/pkg/readme.md", "NODE_MODULES/x.md", "~$report.docx"
    )
    make(tmp_path, "Users/me/AppData/Roaming/notes.txt")
    assert found(tmp_path) == ["keep.md"]


def file_reason(name: str, rules: ScanRules = RULES) -> SkipReason | None:
    return skip_reason(
        name, attributes=0, size=0, is_dir=False, is_link=False, at_drive_root=False, rules=rules
    )


@pytest.mark.parametrize(
    "name",
    [
        "server.pem",
        "SERVER.KEY",
        "cert.pfx",
        "cert.p12",
        "putty.ppk",
        "id_rsa",
        "id_ed25519.pub",
        "Passwords.kdbx",
        ".env",
        ".env.local",
        "prod.env",
        "credentials",
        "credentials.json",
        "client_secret_1234.apps.googleusercontent.com.json",
        "_netrc",
        ".git-credentials",
    ],
)
def test_files_that_usually_hold_secrets_are_skipped(name: str) -> None:
    assert file_reason(name) == SkipReason.SENSITIVE


@pytest.mark.parametrize(
    "name",
    [
        "password policy.docx",
        "my credentials guide.pdf",
        "environment notes.md",
        "keynote ideas.txt",
        "id_card.pdf",
        "secrets of the trade.pdf",
    ],
)
def test_documents_that_only_mention_secrets_are_kept(name: str) -> None:
    assert file_reason(name) is None


def test_sensitive_names_stay_skipped_with_a_custom_exclude_list(tmp_path: Path) -> None:
    make(tmp_path, "notes.txt", "server.pem", "keys/client_secret_1.json", "deploy/prod.env")
    custom = IndexSettings(extensions=["txt", "pem", "json", "env"], exclude=["build"])
    skipped: Counter[SkipReason] = Counter()

    assert found(tmp_path, ScanRules.from_settings(custom), skipped) == ["notes.txt"]
    assert skipped[SkipReason.SENSITIVE] == 3


def test_each_skipped_entry_is_reported_with_its_reason(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", "server.pem", "node_modules/pkg/readme.md", "photo.heic")
    entries: list[SkippedEntry] = []

    assert [f.path.name for f in scan([tmp_path], RULES, on_skip=entries.append)] == ["keep.txt"]
    reported = [(e.path.relative_to(tmp_path).as_posix(), e.reason, e.is_dir) for e in entries]
    assert sorted(reported) == [
        ("node_modules", SkipReason.EXCLUDED, True),
        ("photo.heic", SkipReason.UNSUPPORTED, False),
        ("server.pem", SkipReason.SENSITIVE, False),
    ]


def test_folders_set_to_skip_are_left_out_with_everything_in_them(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", "פרטי/secret.txt", "פרטי/deep/more.txt", "work/פרטי/kept.txt")
    rules = ScanRules.from_settings(IndexSettings(exclude_folders=[tmp_path / "פרטי"]))
    entries: list[SkippedEntry] = []

    files = [
        f.path.relative_to(tmp_path).as_posix()
        for f in scan([tmp_path], rules, None, entries.append)
    ]

    assert files == ["keep.txt", "work/פרטי/kept.txt"]  # the same name elsewhere is kept
    assert [(e.path.name, e.reason, e.is_dir) for e in entries] == [
        ("פרטי", SkipReason.EXCLUDED_FOLDER, True)
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows compares paths ignoring case")
def test_a_folder_to_skip_matches_in_any_case_on_windows(tmp_path: Path) -> None:
    make(tmp_path, "Private/notes.txt", "keep.txt")
    rules = ScanRules.from_settings(IndexSettings(exclude_folders=[tmp_path / "PRIVATE"]))

    assert found(tmp_path, rules) == ["keep.txt"]


def test_sensitive_names_can_be_turned_off(tmp_path: Path) -> None:
    make(tmp_path, "notes.txt", "server.pem")
    allowed = IndexSettings(extensions=["txt", "pem"], sensitive=[])
    assert found(tmp_path, ScanRules.from_settings(allowed)) == ["notes.txt", "server.pem"]


def test_python_environments_are_skipped(tmp_path: Path) -> None:
    make(
        tmp_path,
        "project/notes.md",
        "project/venv/Lib/site-packages/pkg/LICENSE.txt",
        "Python312/Lib/site-packages/other/README.md",
    )
    assert found(tmp_path) == ["project/notes.md"]


def test_system_folder_names_are_skipped_only_at_a_drive_root(tmp_path: Path) -> None:
    def reason(name: str, at_drive_root: bool) -> SkipReason | None:
        return skip_reason(
            name, attributes=0, size=0, is_dir=True, is_link=False,
            at_drive_root=at_drive_root, rules=RULES,
        )  # fmt: skip

    assert reason("Windows", at_drive_root=True) == SkipReason.SYSTEM_FOLDER
    assert reason("program files (x86)", at_drive_root=True) == SkipReason.SYSTEM_FOLDER
    assert reason("Windows", at_drive_root=False) is None
    make(tmp_path, "Windows/notes about windows.txt")  # a user's own folder
    assert found(tmp_path) == ["Windows/notes about windows.txt"]


# ---------------------------------------------------------------- build output of code projects


def test_build_folders_are_skipped_only_inside_a_code_project(tmp_path: Path) -> None:
    make(
        tmp_path,
        "app/build.gradle",  # an Android project
        "app/build/outputs/mapping.txt",
        "app/notes.md",
        "site/package.json",
        "site/dist/readme.md",
        "mine/build/plan.txt",  # the user's own folders called "build" and "out"
        "mine/out/report.md",
    )
    skipped: Counter[SkipReason] = Counter()
    assert found(tmp_path, skipped=skipped) == [
        "app/notes.md",
        "mine/build/plan.txt",
        "mine/out/report.md",
    ]
    assert skipped[SkipReason.BUILD_OUTPUT] == 2


def test_project_files_match_wildcards_and_any_case(tmp_path: Path) -> None:
    make(tmp_path, "Tool/Tool.csproj", "Tool/bin/readme.txt", "Tool/OBJ/x.txt")
    make(tmp_path, "Crate/CARGO.TOML", "Crate/Target/doc/a.txt", "Crate/README.md")
    assert found(tmp_path) == ["Crate/README.md"]


def test_only_build_folders_right_next_to_the_project_file_are_skipped(tmp_path: Path) -> None:
    make(tmp_path, "app/package.json", "app/docs/build/guide.md")
    assert found(tmp_path) == ["app/docs/build/guide.md"]


def test_an_empty_build_folders_list_indexes_them(tmp_path: Path) -> None:
    make(tmp_path, "app/package.json", "app/build/log.txt")
    rules = ScanRules.from_settings(IndexSettings(build_folders=[]))
    assert found(tmp_path, rules) == ["app/build/log.txt"]


def test_a_file_named_like_a_build_folder_is_kept() -> None:
    def reason(name: str, *, is_dir: bool) -> SkipReason | None:
        return skip_reason(
            name, attributes=0, size=0, is_dir=is_dir, is_link=False,
            at_drive_root=False, rules=RULES, in_project=True,
        )  # fmt: skip

    assert reason("build", is_dir=True) == SkipReason.BUILD_OUTPUT
    assert reason("build", is_dir=False) == SkipReason.UNSUPPORTED  # no extension: not a document
    assert reason("out.txt", is_dir=False) is None


@pytest.mark.parametrize(
    "attribute",
    [
        fs.FILE_ATTRIBUTE_OFFLINE,
        fs.FILE_ATTRIBUTE_RECALL_ON_OPEN,
        fs.FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    ],
)
@pytest.mark.parametrize("is_dir", [False, True])
def test_cloud_only_placeholders_are_skipped(attribute: int, is_dir: bool) -> None:
    reason = skip_reason(
        "report.pdf", attributes=attribute | 0x20, size=0, is_dir=is_dir, is_link=False,
        at_drive_root=False, rules=RULES,
    )  # fmt: skip
    assert reason == SkipReason.CLOUD_ONLY


def test_links_are_skipped_before_anything_else() -> None:
    reason = skip_reason(
        "docs", attributes=0, size=0, is_dir=True, is_link=True, at_drive_root=False, rules=RULES
    )
    assert reason == SkipReason.LINK


def test_a_folder_link_back_to_a_parent_does_not_loop(tmp_path: Path) -> None:
    make(tmp_path, "docs/a.txt")
    make_folder_link(tmp_path / "docs" / "loop", tmp_path)
    skipped: Counter[SkipReason] = Counter()
    assert found(tmp_path, skipped=skipped) == ["docs/a.txt"]
    assert skipped[SkipReason.LINK] == 1


@windows_only
def test_windows_hidden_and_system_files_are_skipped(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", "hidden.txt", "system.txt", "hidden folder/inside.txt")
    set_windows_attributes(tmp_path / "hidden.txt", fs.FILE_ATTRIBUTE_HIDDEN)
    set_windows_attributes(tmp_path / "system.txt", fs.FILE_ATTRIBUTE_SYSTEM)
    set_windows_attributes(tmp_path / "hidden folder", fs.FILE_ATTRIBUTE_HIDDEN | 0x10)
    assert found(tmp_path) == ["keep.txt"]


@windows_only
def test_windows_offline_files_are_skipped_without_being_opened(tmp_path: Path) -> None:
    make(tmp_path, "keep.txt", "in the cloud.pdf")
    set_windows_attributes(tmp_path / "in the cloud.pdf", fs.FILE_ATTRIBUTE_OFFLINE)
    skipped: Counter[SkipReason] = Counter()
    assert found(tmp_path, skipped=skipped) == ["keep.txt"]
    assert skipped[SkipReason.CLOUD_ONLY] == 1


# ---------------------------------------------------------------- paths and errors


def test_paths_longer_than_260_characters_work(tmp_path: Path) -> None:
    deep = tmp_path.joinpath(*["a-folder-with-a-long-name-" + "x" * 24] * 6)
    file = deep / "deep.txt"
    assert len(str(file)) > 260
    Path(fs.fs_path(deep)).mkdir(parents=True)
    Path(fs.fs_path(file)).write_text("found me", encoding="utf-8")

    [result] = scan([tmp_path], RULES)
    assert result.path == file
    assert Path(fs.fs_path(result.path)).read_text(encoding="utf-8") == "found me"


def test_an_unreadable_folder_is_skipped_and_the_scan_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make(tmp_path, "a.txt", "locked/b.txt", "open/c.txt")
    real_scandir = os.scandir

    def scandir(path: str) -> Iterator[os.DirEntry[str]]:
        if path.endswith("locked"):
            raise PermissionError(13, "Access is denied")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    skipped: Counter[SkipReason] = Counter()
    assert found(tmp_path, skipped=skipped) == ["a.txt", "open/c.txt"]
    assert skipped[SkipReason.UNREADABLE] == 1


def test_a_missing_root_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError, match="Not a folder"):
        list(scan([tmp_path / "missing"], RULES))


def test_a_root_inside_another_root_is_scanned_once(tmp_path: Path) -> None:
    make(tmp_path, "a.txt", "sub/b.txt")
    roots = [tmp_path / "sub", tmp_path, tmp_path / "sub"]
    assert [f.path.name for f in scan(roots, RULES)] == ["a.txt", "b.txt"]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("C:\\Users\\me\\a.txt", "\\\\?\\C:\\Users\\me\\a.txt"),
        ("\\\\server\\share\\a.txt", "\\\\?\\UNC\\server\\share\\a.txt"),
        ("\\\\?\\C:\\already.txt", "\\\\?\\C:\\already.txt"),
    ],
)
def test_extended_length_form(path: str, expected: str) -> None:
    assert fs.extended_length(path) == expected


def test_fs_path_is_absolute(tmp_path: Path) -> None:
    result = fs.fs_path(tmp_path / "x" / ".." / "a.txt")
    assert result.endswith(str(tmp_path / "a.txt"))
    assert result.startswith("\\\\?\\") == (sys.platform == "win32")


# ---------------------------------------------------------------- one file at a time (the watcher)


def every_path(root: Path) -> list[Path]:
    """Every file under ``root``, links not followed: what the watcher can report."""
    paths: list[Path] = []
    for folder, _, files in os.walk(root):
        paths.extend(Path(folder) / name for name in files)
    return paths


def test_check_file_agrees_with_the_scan_on_every_file(tmp_path: Path) -> None:
    """The watcher's jobs are checked one file at a time: each file gets the scan's answer, so a
    file the scan leaves out (secret, hidden, excluded...) is never read through the watcher."""
    root = (tmp_path / "מסמכים").resolve()
    make(
        root,
        "notes.txt",
        "deep/er/report.md",
        "photo.heic",  # kept by name only
        ".hidden/inside.txt",
        "id_rsa",
        "secrets/.env",
        "node_modules/pkg/readme.md",
        "app/pyproject.toml",
        "app/build/out.txt",  # build output inside a project
        "not-a-project/build/kept.txt",
        "skipped/inside.txt",
        "big.txt",
    )
    (root / "big.txt").write_bytes(b"x" * 2048)
    rules = ScanRules.from_settings(
        IndexSettings(exclude_folders=[root / "skipped"], max_file_size_mb=0.001)
    )
    skipped: list[SkippedEntry] = []
    by_scan = {str(f.path): f for f in scan([root], rules, on_skip=skipped.append)}
    skipped_files = {str(entry.path): entry.reason for entry in skipped if not entry.is_dir}

    for path in every_path(root):
        checked = check_file(path, root, rules)
        if str(path) in by_scan:
            assert checked == by_scan[str(path)], path
        elif str(path) in skipped_files:
            assert isinstance(checked, SkippedEntry), path
            assert (checked.reason, checked.is_dir) == (skipped_files[str(path)], False), path
        else:  # left out with a folder on its way
            assert isinstance(checked, SkippedEntry), path
            assert checked.is_dir, path
    assert set(by_scan) == {
        str(root / "notes.txt"),
        str(root / "deep/er/report.md"),
        str(root / "not-a-project/build/kept.txt"),
    }


def test_check_file_of_a_missing_file_or_a_folder_is_none(tmp_path: Path) -> None:
    make(tmp_path, "folder/a.txt")

    assert check_file(tmp_path / "gone.txt", tmp_path, RULES) is None
    assert check_file(tmp_path / "folder", tmp_path, RULES) is None
    assert check_file(tmp_path / "gone" / "a.txt", tmp_path, RULES) is None
    assert check_file(tmp_path / "folder" / "a.txt", tmp_path / "other", RULES) is None


def test_check_file_skips_a_file_behind_a_link(tmp_path: Path) -> None:
    make(tmp_path, "real/a.txt")
    (tmp_path / "root").mkdir()
    make_folder_link(tmp_path / "root" / "link", tmp_path / "real")

    checked = check_file(tmp_path / "root" / "link" / "a.txt", tmp_path / "root", RULES)

    assert isinstance(checked, SkippedEntry)
    assert checked.reason is SkipReason.LINK


@windows_only
def test_check_file_skips_a_file_in_a_windows_hidden_folder(tmp_path: Path) -> None:
    make(tmp_path, "hidden folder/inside.txt")
    set_windows_attributes(tmp_path / "hidden folder", fs.FILE_ATTRIBUTE_HIDDEN | 0x10)

    checked = check_file(tmp_path / "hidden folder" / "inside.txt", tmp_path, RULES)

    assert isinstance(checked, SkippedEntry)
    assert checked.reason is SkipReason.HIDDEN
