"""Load curated knowledge files into the memory graph at start-up.

NEXUS learns from what it is told, and that learning lives in the memory
repository. With ``NEXUS_INFRA_BACKEND=memory`` the repository is in-process,
so anything learned in one run is gone when the process stops - which is
exactly the wrong behaviour for facts the operator wants NEXUS to *know*
rather than merely to have heard once.

This loader closes that gap. A fact written down in ``config/knowledge/*.json``
is stored as a semantic memory every time the container starts, so the
knowledge survives restarts and is available to the recall path on the very
first question.

The files are the source of truth, not the database: the same fact is
re-stored on every start, with a deterministic id, so seeding is idempotent
and a corrected fact in the file replaces the stored one rather than
duplicating it.

A seed file looks like this::

    {
      "version": 1,
      "sets": [
        {
          "id": "my-set",
          "title": "What this set is about",
          "tenant_id": "default",
          "source": "https://where.the.facts.came.from",
          "facts": [
            {
              "id": "a-fact",
              "subject": "Who or what the fact is about",
              "role": "Their role",
              "aliases": ["Other spellings", "other ways to ask"],
              "statement": "The fact itself, written so it reads well on its own.",
              "concepts": ["searchable", "labels"]
            }
          ]
        }
      ]
    }

``aliases`` and ``concepts`` are what make a fact findable: they are stored
alongside the statement and matched against the question, so a fact written
with one spelling is still recalled when the question uses another.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository

logger = logging.getLogger(__name__)


def _mentions_role(content: str, role: str) -> bool:
    """True when the statement already names the role.

    Compared word by word, so "Chairman and Director" counts as the role
    "Chairman / Director" - the separator differs, the words do not.
    """
    words = [w for w in re.split(r"[^a-z0-9]+", role.lower()) if w]
    if not words:
        return False
    return all(word in content for word in words)


@dataclass
class SeedFact:
    """One fact, as written in a seed file."""

    id: str
    content: str
    concepts: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SeedSet:
    """A named group of facts that belong together."""

    id: str
    title: str = ""
    tenant_id: str = "default"
    source: str = ""
    facts: list[SeedFact] = field(default_factory=list)


class KnowledgeSeedLoader:
    """Read curated knowledge files and store them in the memory graph.

    The loader is deliberately forgiving: a missing directory means "no seed
    configured" and a malformed file is logged and skipped, never raised.
    A broken knowledge file must not stop the brain from starting.
    """

    def __init__(
        self,
        directory: Path | str,
        memory_repo: MemoryRepository,
        concept_repo: ConceptRepository | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.memory_repo = memory_repo
        self.concept_repo = concept_repo

    # ---------------------------------------------------------------- reading

    def load_sets(self) -> list[SeedSet]:
        """Read every seed file in the directory.

        Returns an empty list when the directory does not exist - a
        deployment without curated knowledge is a valid deployment.
        """
        if not self.directory.is_dir():
            logger.debug("Knowledge seed directory %s does not exist; skipping", self.directory)
            return []

        sets: list[SeedSet] = []
        for path in sorted(self.directory.glob("*.json")):
            try:
                sets.extend(self._parse_file(path))
            except Exception as exc:  # noqa: BLE001 - a bad file must not stop the brain
                logger.warning("Skipping malformed knowledge seed %s: %s", path, exc)
        return sets

    def _parse_file(self, path: Path) -> list[SeedSet]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("the file must contain a JSON object")

        parsed: list[SeedSet] = []
        for raw_set in raw.get("sets") or []:
            if not isinstance(raw_set, dict):
                continue
            set_id = str(raw_set.get("id") or path.stem)
            seed_set = SeedSet(
                id=set_id,
                title=str(raw_set.get("title") or set_id),
                tenant_id=str(raw_set.get("tenant_id") or "default"),
                source=str(raw_set.get("source") or ""),
            )
            for raw_fact in raw_set.get("facts") or []:
                fact = self._parse_fact(raw_fact, set_id, seed_set)
                if fact is not None:
                    seed_set.facts.append(fact)
            if seed_set.facts:
                parsed.append(seed_set)
        return parsed

    def _parse_fact(self, raw_fact: Any, set_id: str, seed_set: SeedSet) -> SeedFact | None:
        if not isinstance(raw_fact, dict):
            return None

        statement = str(raw_fact.get("statement") or "").strip()
        if not statement:
            return None

        fact_id = str(raw_fact.get("id") or "").strip()
        if not fact_id:
            return None

        subject = str(raw_fact.get("subject") or "").strip()
        role = str(raw_fact.get("role") or "").strip()
        aliases = [str(a).strip() for a in (raw_fact.get("aliases") or []) if str(a).strip()]
        concepts = [str(c).strip() for c in (raw_fact.get("concepts") or []) if str(c).strip()]

        # The statement is the memory's content: it is what the model reads
        # and what recall matches against, so it has to stand on its own.
        # The subject and the role are part of what makes it findable - a
        # fact whose role is not in the text ("Physics teacher") is missed
        # by the question "who teaches physics?" - so they are prefixed
        # unless the statement already carries them.
        content = statement
        lowered = content.lower()
        if subject and role:
            if not lowered.startswith(subject.lower()) or not _mentions_role(lowered, role):
                content = f"{subject} - {role}: {statement}"
        elif subject and not lowered.startswith(subject.lower()):
            content = f"{subject}: {statement}"

        metadata: dict[str, Any] = {
            "seed_set": set_id,
            "seed_fact": fact_id,
            "source": seed_set.source,
        }
        if subject:
            metadata["subject"] = subject
        if role:
            metadata["role"] = role
        if aliases:
            metadata["aliases"] = aliases

        return SeedFact(
            id=fact_id,
            content=content,
            concepts=concepts,
            metadata=metadata,
        )

    # ---------------------------------------------------------------- writing

    @staticmethod
    def memory_id(set_id: str, fact_id: str) -> str:
        """A deterministic id, so re-seeding replaces the fact instead of
        duplicating it. A UUID5 because Qdrant point ids must be UUIDs."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"nexus:knowledge:{set_id}:{fact_id}"))

    async def load(self) -> int:
        """Store every fact in every seed file. Returns the number stored."""
        stored = 0
        for seed_set in self.load_sets():
            stored += await self._load_set(seed_set)
        if stored:
            logger.info("Loaded %d curated knowledge facts from %s", stored, self.directory)
        return stored

    async def _load_set(self, seed_set: SeedSet) -> int:
        stored = 0
        for fact in seed_set.facts:
            try:
                concept_ids = await self._ensure_concepts(seed_set, fact)
                memory = Memory(
                    id=self.memory_id(seed_set.id, fact.id),
                    content=fact.content,
                    memory_type=MemoryType.SEMANTIC,
                    concepts=concept_ids,
                    metadata={**fact.metadata, "tenant_id": seed_set.tenant_id},
                )
                await self.memory_repo.store(memory, tenant_id=seed_set.tenant_id)
                stored += 1
            except Exception as exc:  # noqa: BLE001 - one bad fact must not stop the rest
                logger.warning("Could not seed knowledge fact %s/%s: %s", seed_set.id, fact.id, exc)
        return stored

    async def _ensure_concepts(self, seed_set: SeedSet, fact: SeedFact) -> list[str]:
        """Create the fact's concepts and link them to the set's own concepts.

        The labels - not the ids - are what a question matches against, so
        they are also kept on the memory's metadata.
        """
        if self.concept_repo is None:
            return []

        concept_ids: list[str] = []
        for label in fact.concepts:
            try:
                concept = await self.concept_repo.get_or_create(
                    label,
                    "knowledge",
                    {"seed_set": seed_set.id, "source": seed_set.source},
                    tenant_id=seed_set.tenant_id,
                )
                concept_ids.append(concept.id)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Could not create concept %r: %s", label, exc)
        return concept_ids
