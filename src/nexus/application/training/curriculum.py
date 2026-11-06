"""The 110-repository multi-domain curriculum (pure application model).

The brief lists 30 coding + 7 x 10 domain repos = 100. To reach the stated
total of 110 we add a tenth track of 10 **mathematics & cross-epoch synthesis**
repositories, which is also the track Section 1's theorem work needs. The
arithmetic is pinned here and in ``tests/eval/test_curriculum.py`` so a future
edit cannot quietly change the total.

All manifest entries are resolved by ``scripts/build_curriculum.py`` against
the GitHub search API, and are *indexed passively* in the pre-board phase: the
ingester only reads repositories that are already cloned locally. It never
clones, never fetches from the network and never trains a model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

TRACK_TARGETS: dict[str, int] = {
    "coding": 30,
    "biology": 10,
    "cyber_osint": 10,
    "physics": 10,
    "chemistry": 10,
    "new_life": 10,
    "ai_ml": 10,
    "radio_frequency": 10,
    "math_synthesis": 10,  # the tenth track, added to reach 110
}
TOTAL_REPOSITORIES = sum(TRACK_TARGETS.values())  # 110


@dataclass(frozen=True)
class CurriculumEntry:
    id: str
    track: str
    repo: str
    url: str
    description: str = ""
    stars: int = 0
    language: str = "mixed"
    license: str | None = None
    topics: tuple[str, ...] = ()
    learning_objectives: tuple[str, ...] = ()
    ingest_patterns: tuple[str, ...] = ()
    difficulty: str = "advanced"
    mode: str = "passive-indexing"
    phase: str = "pre_board"
    pinned: bool = False

    @property
    def clone_slug(self) -> str:
        """Filesystem-safe directory name for an already-cloned repository."""
        return self.repo.replace("/", "__")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CurriculumEntry:
        return cls(
            id=str(raw["id"]),
            track=str(raw["track"]),
            repo=str(raw["repo"]),
            url=str(raw["url"]),
            description=str(raw.get("description", "")),
            stars=int(raw.get("stars", 0)),
            language=str(raw.get("language", "mixed")),
            license=raw.get("license"),
            topics=tuple(raw.get("topics", ())),
            learning_objectives=tuple(raw.get("learning_objectives", ())),
            ingest_patterns=tuple(raw.get("ingest_patterns", ())),
            difficulty=str(raw.get("difficulty", "advanced")),
            mode=str(raw.get("mode", "passive-indexing")),
            phase=str(raw.get("phase", "pre_board")),
            pinned=bool(raw.get("pinned", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "track": self.track,
            "repo": self.repo,
            "url": self.url,
            "description": self.description,
            "stars": self.stars,
            "language": self.language,
            "license": self.license,
            "topics": list(self.topics),
            "learning_objectives": list(self.learning_objectives),
            "ingest_patterns": list(self.ingest_patterns),
            "difficulty": self.difficulty,
            "mode": self.mode,
            "phase": self.phase,
            "pinned": self.pinned,
        }


class CurriculumIndex:
    """Validated, deterministic view of the curriculum manifest."""

    def __init__(self, entries: list[CurriculumEntry], targets: dict[str, int] | None = None) -> None:
        self._entries = sorted(entries, key=lambda e: e.id)
        self.targets = dict(targets or TRACK_TARGETS)

    @classmethod
    def from_manifest(cls, raw: dict[str, Any]) -> CurriculumIndex:
        return cls(
            [CurriculumEntry.from_dict(d) for d in raw.get("repositories", [])],
            raw.get("targets"),
        )

    @property
    def entries(self) -> list[CurriculumEntry]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def by_track(self, track: str) -> list[CurriculumEntry]:
        return [e for e in self._entries if e.track == track]

    def counts(self) -> dict[str, int]:
        return {track: len(self.by_track(track)) for track in sorted(self.targets)}

    def validate(self) -> list[str]:
        """Structural + policy problems. Empty list means the manifest is sound."""
        problems: list[str] = []
        if len(self._entries) != TOTAL_REPOSITORIES:
            problems.append(f"expected {TOTAL_REPOSITORIES} repositories, got {len(self._entries)}")
        if len({e.id for e in self._entries}) != len(self._entries):
            problems.append("duplicate entry ids")
        if len({e.repo for e in self._entries}) != len(self._entries):
            problems.append("duplicate repository names")
        counts = self.counts()
        for track, target in self.targets.items():
            if counts.get(track, 0) != target:
                problems.append(f"track {track}: {counts.get(track, 0)} entries, expected {target}")
        for entry in self._entries:
            if entry.track not in self.targets:
                problems.append(f"{entry.id}: unknown track {entry.track!r}")
            if not entry.url.startswith("https://github.com/"):
                problems.append(f"{entry.id}: url is not a GitHub URL")
            if not entry.ingest_patterns:
                problems.append(f"{entry.id}: no ingest patterns")
            if entry.mode != "passive-indexing":
                problems.append(f"{entry.id}: pre-board mode must be passive-indexing, got {entry.mode!r}")
        return problems

    def stats(self) -> dict[str, Any]:
        return {
            "total": len(self._entries),
            "targets": dict(self.targets),
            "counts": self.counts(),
            "tracks": len(self.targets),
            "languages": sorted({e.language for e in self._entries}),
            "pinned": sum(1 for e in self._entries if e.pinned),
            "mode": "passive-indexing",
            "phase": "pre_board",
        }
