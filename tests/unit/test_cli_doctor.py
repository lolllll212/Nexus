"""nexus doctor: the deployment preflight."""

from __future__ import annotations

import json

import dotenv
import pytest

from nexus import cli


@pytest.fixture(autouse=True)
def _no_checkout_dotenv(monkeypatch):
    """The checkout's .env must not leak into a test's controlled environment."""
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: None)


def _ready_env(monkeypatch, tmp_path):
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("NEXUS_TODO_FILE", str(tmp_path / "data" / "todos.json"))
    monkeypatch.setenv("NEXUS_KNOWLEDGE_SEED_DIR", str(knowledge))
    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "memory")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setenv("NEXUS_API_KEYS", '{"sk-test": {"user_id": "u"}}')


def test_the_parser_exposes_doctor():
    args = cli.build_parser().parse_args(["doctor", "--json"])
    assert args.func is cli._cmd_doctor
    assert args.json is True


def test_doctor_reports_ready(monkeypatch, tmp_path, capsys):
    _ready_env(monkeypatch, tmp_path)

    cli._cmd_doctor(cli.build_parser().parse_args(["doctor"]))
    out = capsys.readouterr().out

    assert "doctor: ready" in out
    assert "[fail]" not in out


def test_doctor_fails_without_the_provider_key(monkeypatch, tmp_path, capsys):
    _ready_env(monkeypatch, tmp_path)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("NIM_API_KEY", raising=False)
    monkeypatch.delenv("NEXUS_NVIDIA_API_KEY", raising=False)

    with pytest.raises(SystemExit) as excinfo:
        cli._cmd_doctor(cli.build_parser().parse_args(["doctor"]))

    assert excinfo.value.code == 1
    assert "[fail] llm" in capsys.readouterr().out


def test_doctor_json_is_machine_readable(monkeypatch, tmp_path, capsys):
    _ready_env(monkeypatch, tmp_path)

    cli._cmd_doctor(cli.build_parser().parse_args(["doctor", "--json"]))
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is True
    assert any(check["check"] == "tools" for check in payload["checks"])
    assert any(check["check"] == "state_dir" for check in payload["checks"])
