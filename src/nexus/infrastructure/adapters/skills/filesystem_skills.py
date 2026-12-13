"""Discover portable ``SKILL.md`` packages from a local directory.

A package is ``<root>/<skill-name>/SKILL.md`` with YAML-style frontmatter:

    ---
    name: my-skill
    description: What it does and when to use it.
    allowed-tools: [read_file, run_python]
    ---

Only the scalar fields above are parsed; arbitrary YAML is deliberately not
accepted. The manifest name must equal its directory name, names are validated
before lookup, and files are size-capped. Invalid packages are logged and
skipped so one bad download cannot prevent the brain from starting.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Iterable

from nexus.domain.ports.skill_registry import SkillRegistry
from nexus.domain.value_objects.skill import MAX_INSTRUCTION_CHARS, Skill, SkillError

logger = logging.getLogger("nexus.skills")
_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_MAX_FILE_BYTES = MAX_INSTRUCTION_CHARS + 16_384


class InMemorySkillRegistry(SkillRegistry):
    """Small registry for tests and for configuration with skills disabled."""

    def __init__(self, skills: Iterable[Skill] = ()) -> None:
        self._skills = {skill.name: skill for skill in skills}

    def list_skills(self) -> list[Skill]:
        return sorted(self._skills.values(), key=lambda skill: skill.name)

    def get_skill(self, name: str) -> Skill | None:
        return self._skills.get(name)


class FileSystemSkillRegistry(SkillRegistry):
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)
        self._skills: dict[str, Skill] = {}
        self.refresh()

    @property
    def root(self) -> Path:
        return self._root

    def refresh(self) -> None:
        """Reload the bounded manifest set; never recurse into skill resources."""
        loaded: dict[str, Skill] = {}
        if not self._root.is_dir():
            self._skills = {}
            return
        for manifest in sorted(self._root.glob("*/SKILL.md")):
            try:
                if not manifest.is_file() or manifest.stat().st_size > _MAX_FILE_BYTES:
                    continue
                skill = _parse_manifest(manifest)
            except (OSError, UnicodeError, SkillError) as exc:
                logger.warning("skipping invalid skill manifest %s: %s", manifest, exc)
                continue
            if skill.name in loaded:
                logger.warning("skipping duplicate skill %s at %s", skill.name, manifest)
                continue
            loaded[skill.name] = skill
        self._skills = loaded

    def list_skills(self) -> list[Skill]:
        return sorted(self._skills.values(), key=lambda skill: skill.name)

    def get_skill(self, name: str) -> Skill | None:
        if not isinstance(name, str) or not _SAFE_NAME.fullmatch(name):
            return None
        return self._skills.get(name)


def _parse_manifest(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise SkillError("manifest must start with frontmatter delimiter ---")
    try:
        end = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration as exc:
        raise SkillError("frontmatter is not closed") from exc

    metadata: dict[str, str] = {}
    allowed_items: list[str] = []
    current_key = ""
    index = 1
    while index < end:
        line = lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace():
            # A nested block. Only the allowed-tools list is meaningful here;
            # every other nested structure is ignored on purpose.
            item = line.strip()
            if current_key in {"allowed-tools", "allowed_tools"} and item.startswith("- "):
                allowed_items.append(item[2:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            raise SkillError(f"unsupported frontmatter line: {line!r}")
        key, raw_value = line.split(":", 1)
        key = key.strip()
        value = raw_value.strip()
        current_key = key
        if value in {">", "|", ">-", "|-", ">+", "|+"}:
            # A block scalar: the indented lines below belong to this key.
            block: list[str] = []
            while index < end and (not lines[index].strip() or lines[index][:1].isspace()):
                if lines[index].strip():
                    block.append(lines[index].strip())
                index += 1
            value = " ".join(block).strip()
        else:
            value = value.strip('"').strip("'")
        if key in {"name", "description", "allowed-tools", "allowed_tools"}:
            metadata[key] = value
        # Unknown metadata is harmless and may be used by other hosts.

    name = metadata.get("name", "")
    if name != path.parent.name:
        raise SkillError(f"manifest name {name!r} must equal directory name {path.parent.name!r}")
    instructions = "\n".join(lines[end + 1 :]).strip()
    allowed_value = metadata.get("allowed-tools", metadata.get("allowed_tools", ""))
    allowed_tools = _parse_tools(allowed_value)
    if not allowed_tools and allowed_items:
        allowed_tools = tuple(allowed_items)
    return Skill(
        name=name,
        description=metadata.get("description", ""),
        instructions=instructions,
        allowed_tools=allowed_tools,
        source=str(path),
    )


def _parse_tools(value: str) -> tuple[str, ...]:
    value = value.strip()
    if not value:
        return ()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    tools = tuple(item.strip().strip('"').strip("'") for item in value.split(",") if item.strip())
    return tools
