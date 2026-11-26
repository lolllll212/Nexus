"""The small inspection tools: hashes, history, ports, archives, environment."""

from __future__ import annotations

import hashlib
import socket
import tarfile
import zipfile

from nexus.infrastructure.adapters.execution import extended_tools as et


async def test_hash_file_matches_hashlib(tmp_path):
    path = tmp_path / "payload.bin"
    path.write_bytes(b"hello")

    result = await et._hash_file({"path": str(path)})
    assert result["algorithm"] == "sha256"
    assert result["hash"] == hashlib.sha256(b"hello").hexdigest()
    assert result["digest"].startswith("sha256:")
    assert result["size"] == 5


async def test_hash_file_supports_other_algorithms(tmp_path):
    path = tmp_path / "payload.bin"
    path.write_bytes(b"hello")
    result = await et._hash_file({"path": str(path), "algorithm": "md5"})
    assert result["hash"] == hashlib.md5(b"hello").hexdigest()


async def test_hash_file_rejects_missing_and_unknown(tmp_path):
    assert "error" in await et._hash_file({"path": str(tmp_path / "missing.bin")})
    path = tmp_path / "payload.bin"
    path.write_bytes(b"x")
    assert "error" in await et._hash_file({"path": str(path), "algorithm": "crc32"})


async def test_git_log_parses_rows(monkeypatch):
    async def fake_run(args, *, cwd, timeout=30, max_chars=12_000, extra_env=None):
        assert args[:3] == ["git", "log", "-n5"]
        return {
            "passed": True,
            "stdout": "abc123\t2026-11-26\tAda\tfix the parser\n",
            "stderr": "",
        }

    monkeypatch.setattr(et, "_run_confined_command", fake_run)
    result = await et._git_log({"limit": 5})

    assert result["commits"] == [
        {"sha": "abc123", "date": "2026-11-26", "author": "Ada", "subject": "fix the parser"}
    ]
    assert result["text"] == "abc123 fix the parser"


async def test_git_log_surfaces_a_failure(monkeypatch):
    async def fake_run(args, *, cwd, timeout=30, max_chars=12_000, extra_env=None):
        return {"passed": False, "stdout": "", "stderr": "not a git repository"}

    monkeypatch.setattr(et, "_run_confined_command", fake_run)
    result = await et._git_log({})
    assert "not a git repository" in result["error"]


async def test_port_check_finds_a_listening_socket():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        result = await et._port_check({"ports": [port], "timeout": 0.5})

    assert result["any_open"] is True
    assert result["open_ports"] == [port]


async def test_port_check_rejects_bad_input():
    assert "error" in await et._port_check({})
    assert "error" in await et._port_check({"ports": [70_000]})
    assert "error" in await et._port_check({"ports": ["nope"]})


async def test_archive_list_reads_zip_and_tar(tmp_path):
    zpath = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zpath, "w") as archive:
        archive.writestr("a.txt", "hello")
        archive.writestr("dir/b.txt", "world")

    zresult = await et._archive_list({"path": str(zpath)})
    assert zresult["format"] == "zip"
    assert {entry["name"] for entry in zresult["entries"]} == {"a.txt", "dir/b.txt"}
    assert zresult["total"] == 2

    payload = tmp_path / "payload.txt"
    payload.write_text("hello", encoding="utf-8")
    tpath = tmp_path / "bundle.tar"
    with tarfile.open(tpath, "w") as archive:
        archive.add(payload, arcname="payload.txt")

    tresult = await et._archive_list({"path": str(tpath)})
    assert tresult["format"] == "tar"
    assert tresult["entries"][0]["name"] == "payload.txt"


async def test_archive_list_rejects_a_plain_file(tmp_path):
    path = tmp_path / "plain.txt"
    path.write_text("x", encoding="utf-8")
    assert "error" in await et._archive_list({"path": str(path)})


async def test_env_inspect_redacts_secrets(monkeypatch):
    monkeypatch.setenv("NEXUS_DOCTOR_VISIBLE", "yes")
    monkeypatch.setenv("NEXUS_DOCTOR_SECRET", "do-not-print")

    result = await et._env_inspect({"prefix": "NEXUS_DOCTOR_"})
    by_name = {row["name"]: row for row in result["variables"]}

    assert by_name["NEXUS_DOCTOR_VISIBLE"]["value"] == "yes"
    assert by_name["NEXUS_DOCTOR_SECRET"]["value"] == "***"
    assert by_name["NEXUS_DOCTOR_SECRET"]["redacted"] is True


async def test_env_inspect_can_hide_values(monkeypatch):
    monkeypatch.setenv("NEXUS_DOCTOR_VISIBLE", "yes")
    result = await et._env_inspect(
        {"names": ["NEXUS_DOCTOR_VISIBLE"], "include_values": False}
    )
    assert result["variables"] == [
        {"name": "NEXUS_DOCTOR_VISIBLE", "value": None, "redacted": False}
    ]
