"""Runtime skills: manifest parsing, progressive disclosure, and the use_skill tool.

A skill package is ``<root>/<name>/SKILL.md`` with frontmatter. The tests
pin the contract that matters for safety and context cost:

* only name/description reach the standing prompt, never the body,
* the body arrives only when the model asks for it by exact name,
* invalid packages are skipped instead of breaking startup,
* names are validated, so ``../`` lookups cannot escape the manifest set.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.skills.skill_service import SkillNotFoundError, SkillService
from nexus.domain.value_objects.skill import Skill, SkillError
from nexus.infrastructure.adapters.skills.filesystem_skills import (
    FileSystemSkillRegistry,
    InMemorySkillRegistry,
)

MANIFEST = """---
name: {name}
description: {description}
allowed-tools: [read_file, run_python]
---

# {name}

Do the thing carefully.

- step one
- step two
"""


def _write_skill(root: Path, name: str, description: str = "Use when testing.") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    manifest = directory / "SKILL.md"
    manifest.write_text(MANIFEST.format(name=name, description=description), encoding="utf-8")
    return manifest


# --------------------------------------------------------------------------- #
# Value object
# --------------------------------------------------------------------------- #


def test_skill_requires_kebab_case_name():
    with pytest.raises(SkillError):
        Skill(name="Bad Name", description="d", instructions="i")
    with pytest.raises(SkillError):
        Skill(name="ok", description="", instructions="i")
    with pytest.raises(SkillError):
        Skill(name="ok", description="d", instructions="   ")


def test_skill_summary_excludes_instructions():
    skill = Skill(name="demo", description="d", instructions="secret body", allowed_tools=("read_file",))
    summary = skill.summary()
    assert summary["name"] == "demo"
    assert "instructions" not in summary
    assert "secret body" not in str(summary)


# --------------------------------------------------------------------------- #
# Filesystem adapter
# --------------------------------------------------------------------------- #


def test_registry_discovers_valid_manifests(tmp_path):
    _write_skill(tmp_path, "alpha")
    _write_skill(tmp_path, "beta")

    registry = FileSystemSkillRegistry(tmp_path)

    assert [skill.name for skill in registry.list_skills()] == ["alpha", "beta"]
    alpha = registry.get_skill("alpha")
    assert alpha is not None
    assert alpha.allowed_tools == ("read_file", "run_python")
    assert "step one" in alpha.instructions


def test_registry_skips_invalid_packages(tmp_path):
    _write_skill(tmp_path, "good")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("no frontmatter here", encoding="utf-8")

    mismatched = tmp_path / "mismatched"
    mismatched.mkdir()
    (mismatched / "SKILL.md").write_text("---\nname: other\ndescription: d\n---\n\nbody\n", encoding="utf-8")

    registry = FileSystemSkillRegistry(tmp_path)

    assert [skill.name for skill in registry.list_skills()] == ["good"]


def test_registry_ignores_missing_root(tmp_path):
    registry = FileSystemSkillRegistry(tmp_path / "nope")
    assert registry.list_skills() == []
    assert registry.get_skill("anything") is None


def test_registry_accepts_nested_frontmatter_metadata(tmp_path):
    """Real skill packages carry a nested metadata block - it must not be fatal."""
    directory = tmp_path / "nested"
    directory.mkdir()
    (directory / "SKILL.md").write_text(
        "---\n"
        "name: nested\n"
        "description: A skill with nested metadata.\n"
        "metadata:\n"
        '  version: "42"\n'
        "  author: someone\n"
        "---\n"
        "\n"
        "body\n",
        encoding="utf-8",
    )

    registry = FileSystemSkillRegistry(tmp_path)

    skill = registry.get_skill("nested")
    assert skill is not None
    assert skill.description == "A skill with nested metadata."
    assert "body" in skill.instructions


def test_registry_parses_nested_allowed_tools_list(tmp_path):
    directory = tmp_path / "listed"
    directory.mkdir()
    (directory / "SKILL.md").write_text(
        "---\n"
        "name: listed\n"
        "description: A skill whose tool list is a YAML block.\n"
        "allowed-tools:\n"
        "  - read_file\n"
        '  - "run_python"\n'
        "---\n"
        "\n"
        "body\n",
        encoding="utf-8",
    )

    registry = FileSystemSkillRegistry(tmp_path)

    skill = registry.get_skill("listed")
    assert skill is not None
    assert skill.allowed_tools == ("read_file", "run_python")


def test_registry_accepts_block_scalar_description(tmp_path):
    directory = tmp_path / "folded"
    directory.mkdir()
    (directory / "SKILL.md").write_text(
        "---\n"
        "name: folded\n"
        "description: >\n"
        "  A description that spans\n"
        "  more than one line.\n"
        "---\n"
        "\n"
        "body\n",
        encoding="utf-8",
    )

    registry = FileSystemSkillRegistry(tmp_path)

    skill = registry.get_skill("folded")
    assert skill is not None
    assert "more than one line" in skill.description


def test_registry_rejects_traversal_names(tmp_path):
    _write_skill(tmp_path, "alpha")
    registry = FileSystemSkillRegistry(tmp_path)

    assert registry.get_skill("../alpha") is None
    assert registry.get_skill("alpha/../alpha") is None
    assert registry.get_skill("ALPHA") is None


def test_registry_refresh_picks_up_new_packages(tmp_path):
    registry = FileSystemSkillRegistry(tmp_path)
    assert registry.list_skills() == []

    _write_skill(tmp_path, "late")
    registry.refresh()

    assert [skill.name for skill in registry.list_skills()] == ["late"]


# --------------------------------------------------------------------------- #
# Skill service
# --------------------------------------------------------------------------- #


def test_service_load_returns_full_body(tmp_path):
    _write_skill(tmp_path, "alpha")
    service = SkillService(FileSystemSkillRegistry(tmp_path))

    skill = service.load("alpha")

    assert "step one" in skill.instructions


def test_service_load_unknown_raises(tmp_path):
    service = SkillService(FileSystemSkillRegistry(tmp_path))
    with pytest.raises(SkillNotFoundError):
        service.load("missing")


def test_prompt_section_lists_names_not_bodies(tmp_path):
    _write_skill(tmp_path, "alpha", description="Use when testing the thing.")
    service = SkillService(FileSystemSkillRegistry(tmp_path))

    section = service.prompt_section()

    assert "alpha" in section
    assert "Use when testing the thing." in section
    assert "step one" not in section
    assert "use_skill" in section


def test_prompt_section_is_bounded(tmp_path):
    for index in range(10):
        _write_skill(tmp_path, f"skill-{index}", description="D" * 400)
    service = SkillService(FileSystemSkillRegistry(tmp_path))

    section = service.prompt_section(max_skills=3, max_chars=600)

    assert len(section) <= 600
    assert "more skill" in section


def test_prompt_section_empty_without_skills():
    service = SkillService(InMemorySkillRegistry())
    assert service.prompt_section() == ""


# --------------------------------------------------------------------------- #
# use_skill tool
# --------------------------------------------------------------------------- #


def test_use_skill_tool_returns_body(tmp_path):
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_skill_service,
    )

    _write_skill(tmp_path, "alpha")
    set_skill_service(SkillService(FileSystemSkillRegistry(tmp_path)))
    try:
        result = asyncio.run(EXTENDED_HANDLERS["use_skill"]({"name": "alpha"}))
    finally:
        set_skill_service(None)

    assert result["name"] == "alpha"
    assert "step one" in result["instructions"]


def test_use_skill_tool_reports_unknown_name(tmp_path):
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_skill_service,
    )

    _write_skill(tmp_path, "alpha")
    set_skill_service(SkillService(FileSystemSkillRegistry(tmp_path)))
    try:
        result = asyncio.run(EXTENDED_HANDLERS["use_skill"]({"name": "nope"}))
    finally:
        set_skill_service(None)

    assert "error" in result
    assert result["available_skills"] == ["alpha"]


def test_use_skill_is_a_registered_builtin_tool():
    from nexus.infrastructure.adapters.execution.builtin_tools import default_builtin_tools

    tools = {tool.id: tool for tool in default_builtin_tools()}
    assert "use_skill" in tools
    assert tools["use_skill"].input_schema.required == ["name"]


# --------------------------------------------------------------------------- #
# ReAct context + container wiring
# --------------------------------------------------------------------------- #


def test_process_message_injects_skill_catalog():
    from nexus.application.cortex.process_message import ProcessMessageUseCase
    from nexus.application.cortex.session_manager import SessionManager
    from tests.fakes import (
        FakeConceptRepository,
        FakeEventBus,
        FakeExecutor,
        FakeLLM,
        FakeMemoryRepository,
        FakeShortTermMemory,
        FakeToolRegistry,
    )

    service = SkillService(
        InMemorySkillRegistry([Skill(name="alpha", description="Use when testing.", instructions="body")])
    )
    working_memory = FakeShortTermMemory()
    use_case = ProcessMessageUseCase(
        llm=FakeLLM(),
        memory_repo=FakeMemoryRepository(),
        concept_repo=FakeConceptRepository(),
        working_memory=working_memory,
        tools=FakeToolRegistry(),
        executor=FakeExecutor(),
        event_bus=FakeEventBus(),
        session_manager=SessionManager(working_memory),
        skill_service=service,
    )

    section = use_case._skill_prompt_section()
    assert "alpha" in section
    assert "body" not in section


def test_container_wires_skill_service(tmp_path):
    import os
    from unittest import mock

    from nexus.infrastructure.di.container import Container

    _write_skill(tmp_path, "alpha")
    with mock.patch.dict(
        os.environ,
        {"NEXUS_INFRA_BACKEND": "memory", "NEXUS_SKILLS_DIR": str(tmp_path)},
    ):
        container = Container()

    assert [skill.name for skill in container.skill_service.list_skills()] == ["alpha"]


def test_container_can_disable_skills():
    import os
    from unittest import mock

    from nexus.infrastructure.di.container import Container

    with mock.patch.dict(
        os.environ,
        {"NEXUS_INFRA_BACKEND": "memory", "NEXUS_SKILLS_DIR": "none"},
    ):
        container = Container()

    assert container.skill_service.list_skills() == []
