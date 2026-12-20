"""Storage port for operator-installed skills.

The port is synchronous because discovery reads a small local manifest set;
remote implementations should refresh in their own lifecycle rather than doing
network I/O in the model's context-building path.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from nexus.domain.value_objects.skill import Skill


class SkillRegistry(ABC):
    @abstractmethod
    def list_skills(self) -> list[Skill]:
        """Return all valid skills, sorted by name."""

    @abstractmethod
    def get_skill(self, name: str) -> Skill | None:
        """Return one skill by its manifest name, or None when absent."""
