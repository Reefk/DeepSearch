"""The local service's security checks (api/security.py, ADR-019) and its service file."""

import os
from pathlib import Path

import pytest

from deepsearch.api import service_file
from deepsearch.api.security import host_ok, inside_roots, new_token, origin_ok, token_ok

PORT = 47615


@pytest.mark.parametrize("host", ["127.0.0.1:47615", "localhost:47615", "LOCALHOST:47615"])
def test_the_service_answers_its_own_local_address(host: str) -> None:
    assert host_ok(host, PORT)


@pytest.mark.parametrize(
    "host",
    [
        None,
        "evil.example:47615",  # DNS rebinding: a site's own name pointed at 127.0.0.1
        "127.0.0.1",  # no port
        "127.0.0.1:8000",  # another port
        "127.0.0.1.evil.example:47615",
        "192.168.1.5:47615",  # the computer's address on the network
    ],
)
def test_any_other_host_is_refused(host: str | None) -> None:
    assert not host_ok(host, PORT)


def test_requests_from_other_websites_are_refused() -> None:
    assert origin_ok(None, PORT)  # the CLI and same-site requests send no Origin
    assert origin_ok("http://127.0.0.1:47615", PORT)
    assert origin_ok("http://localhost:47615", PORT)
    assert not origin_ok("https://evil.example", PORT)
    assert not origin_ok("http://127.0.0.1:3000", PORT)  # another local server
    assert not origin_ok("null", PORT)  # sandboxed frames and file:// pages


def test_the_token_is_new_each_time_and_compared_exactly() -> None:
    token = new_token()

    assert token != new_token() and len(token) >= 40
    assert token_ok(token, token)
    assert not token_ok(token[:-1], token)
    assert not token_ok(None, token)
    assert not token_ok("", token)


def test_paths_outside_the_indexed_folders_are_refused(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    (root / "sub").mkdir(parents=True)

    assert inside_roots(root, [root])
    assert inside_roots(root / "sub" / "a.txt", [root])
    assert not inside_roots(tmp_path / "other.txt", [root])
    assert not inside_roots(root / ".." / "other.txt", [root])  # ".." is resolved first
    assert not inside_roots(tmp_path / "docs-old" / "a.txt", [root])  # a name that starts alike
    assert not inside_roots(root / "a.txt", [])  # no indexed folders: nothing is allowed


def test_the_service_file_records_and_removes_this_service() -> None:
    path = service_file.write(47615, "secret")

    assert service_file.read() == service_file.ServiceInfo(47615, "secret", os.getpid())
    service_file.remove()
    assert not path.exists()
    assert service_file.read() is None


def test_a_newer_service_s_file_is_left_alone() -> None:
    path = service_file.write(47615, "secret")
    path.write_text('{"port": 1, "token": "t", "pid": 1}', encoding="utf-8")  # another process

    service_file.remove()

    assert path.exists()


def test_a_broken_service_file_reads_as_no_service() -> None:
    service_file.service_file().write_text("not json", encoding="utf-8")

    assert service_file.read() is None
