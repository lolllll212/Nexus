"""A skill is an operator-installed instruction package.

Only the name and description belong in the standing prompt. The full
instructions are loaded on demand, which keeps a large skill library from
consuming the model's context on every turn.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
MAX_INSTRUCTION_CHARS = 64_000


class SkillError(ValueError):
    """Raised when a skill package violates the portable SKILL.md contract."""


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    description: str
    instructions: str
    allowed_tools: tuple[str, ...] = ()
    source: str = ""

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise SkillError("skill name must be lowercase kebab-case (1-64 chars)")
        if not self.description.strip():
            raise SkillError("skill description cannot be empty")
        if not self.instructions.strip():
            raise SkillError("skill instructions cannot be empty")
        if len(self.instructions) > MAX_INSTRUCTION_CHARS:
            raise SkillError(f"skill instructions exceed {MAX_INSTRUCTION_CHARS} characters")
        if any(not tool or not isinstance(tool, str) for tool in self.allowed_tools):
            raise SkillError("allowed_tools entries must be non-empty strings")

    def summary(self) -> dict[str, object]:
        """The small, prompt-safe advertisement; never includes the body."""
        return {
            "name": self.name,
            "description": self.description,
            "allowed_tools": list(self.allowed_tools),
        }

    def as_dict(self) -> dict[str, object]:
        return {**self.summary(), "instructions": self.instructions, "source": self.source}


@dataclass(frozen=True, slots=True)
class SkillCatalog:
    """Bounded view used by the prompt builder and the use_skill tool."""

    skills: tuple[Skill, ...] = field(default_factory=tuple)

    def names(self) -> tuple[str, ...]:
        return tuple(skill.name for skill in self.skills)
