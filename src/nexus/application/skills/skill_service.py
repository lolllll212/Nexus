"""Progressive disclosure for skills: advertise little, load on demand."""

from __future__ import annotations

from nexus.domain.ports.skill_registry import SkillRegistry
from nexus.domain.value_objects.skill import Skill


class SkillNotFoundError(LookupError):
    pass


class SkillService:
    def __init__(self, registry: SkillRegistry) -> None:
        self._registry = registry

    def list_skills(self) -> list[Skill]:
        return sorted(self._registry.list_skills(), key=lambda skill: skill.name)

    def load(self, name: str) -> Skill:
        skill = self._registry.get_skill(name)
        if skill is None:
            raise SkillNotFoundError(f"skill {name!r} is not installed")
        return skill

    def prompt_section(self, *, max_skills: int = 40, max_chars: int = 4_000) -> str:
        """A bounded catalog for the system prompt, never the skill bodies."""
        if max_skills <= 0 or max_chars <= 0:
            return ""
        skills = self.list_skills()
        if not skills:
            return ""
        lines = [
            "AVAILABLE SKILLS (operator-installed instruction packages):",
            "When one is relevant, load it with the use_skill tool before following it.",
            "A name or description below is only an advertisement, not loaded instructions.",
        ]
        for skill in skills[:max_skills]:
            description = " ".join(skill.description.split())
            if len(description) > 240:
                description = description[:237] + "..."
            line = f"- {skill.name}: {description}"
            if len("\n".join(lines + [line])) > max_chars:
                break
            lines.append(line)
        omitted = len(skills) - (len(lines) - 3)
        if omitted > 0:
            lines.append(f"- ... {omitted} more skill(s) available by exact name")
        return "\n".join(lines)[:max_chars]
