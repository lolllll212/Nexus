"""CLI contract for scripts/phase_gate.py (nightly workflow + operator gate)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def cli():
    path = REPO_ROOT / "scripts" / "phase_gate.py"
    spec = importlib.util.spec_from_file_location("nexus_phase_gate_cli", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_status_is_json_and_pre_board_by_default(cli, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEXUS_PHASE_OVERRIDE", "pre_board")
    assert cli.main(["--status"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["phase"] == "pre_board"
    assert "nightly_eval" in payload["allowed_capabilities"]
    assert "full_training" in payload["gated_capabilities"]


def test_require_full_training_exits_two_pre_board(cli, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEXUS_PHASE_OVERRIDE", "pre_board")
    assert cli.main(["--require", "full_training"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["allowed"] is False


def test_require_passive_indexing_exits_zero_pre_board(cli, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEXUS_PHASE_OVERRIDE", "pre_board")
    assert cli.main(["--require", "passive_indexing"]) == 0
    assert json.loads(capsys.readouterr().out)["allowed"] is True


def test_unlock_training_needs_both_post_board_and_eval(cli, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEXUS_PHASE_OVERRIDE", "pre_board")
    assert cli.main(["--unlock-training", "--pass-rate", "0.9"]) == 2

    monkeypatch.setenv("NEXUS_PHASE_OVERRIDE", "post_board")
    monkeypatch.setenv("NEXUS_EVAL_MIN_PASS_RATE", "0.5")
    assert cli.main(["--unlock-training", "--pass-rate", "0.4"]) == 2
    capsys.readouterr()
    assert cli.main(["--unlock-training", "--pass-rate", "0.9"]) == 0
    assert json.loads(capsys.readouterr().out)["unlocked"] is True
