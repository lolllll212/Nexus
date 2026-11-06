"""Cross-epoch corpus index: citable concepts and their typed bridges.

A ``ConceptRecord`` is a *claim about a source*, not a claim that the source is
true. Rejected and superseded frameworks are first-class citizens: a dead
theory often contains the exact mathematical kernel that a modern formalism
reuses (epicycles -> Fourier series, phlogiston -> redox, caloric -> entropy).

The index is a pure in-memory structure. Persistence (Neo4j nodes, Qdrant
vectors) is an adapter concern built on top of it.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

ERAS = ("ancient", "classical", "medieval", "early_modern", "modern", "contemporary", "speculative")
DOMAINS = (
    "mathematics",
    "physics",
    "chemistry",
    "biology",
    "medicine",
    "astronomy",
    "logic",
    "computer_science",
)
STATUSES = ("accepted", "rejected", "superseded", "open", "unverified")
RELATIONS = (
    "generalizes",
    "reinterprets",
    "supersedes",
    "contradicts",
    "formalizes",
    "independent_discovery",
    "analogy",
)
VERIFICATIONS = ("literature", "symbolic", "numeric", "none")

_WORD = re.compile(r"[^a-z0-9]+")


def normalize_term(value: str) -> str:
    """Casefold + strip diacritics + collapse punctuation for cross-era matching.

    ``Śulba Sūtra``, ``shulba sutra`` and ``sulbasutra`` normalise differently
    (the last has no separator), so aliases remain explicit in the corpus;
    this function makes all *term* comparisons punctuation/diacritic-insensitive.
    """
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return _WORD.sub(" ", ascii_text.casefold()).strip()


@dataclass(frozen=True)
class ConceptRecord:
    """One citable concept, theorem, text or rejected framework."""

    id: str
    label: str
    statement: str
    source: str
    era: str = "modern"
    tradition: str = "other"
    domain: str = "mathematics"
    status: str = "accepted"
    thinker: str = "unknown"
    year: int | None = None
    aliases: tuple[str, ...] = ()
    terms: tuple[str, ...] = ()
    verification: str = "literature"
    notes: str = ""

    @property
    def is_rejected(self) -> bool:
        return self.status in ("rejected", "superseded")

    @property
    def is_open(self) -> bool:
        return self.status in ("open", "unverified")

    @property
    def names(self) -> tuple[str, ...]:
        return (self.label, *self.aliases)

    def search_text(self) -> str:
        return " ".join((self.label, self.statement, self.thinker, *self.aliases, *self.terms))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ConceptRecord:
        return cls(
            id=str(raw["id"]),
            label=str(raw["label"]),
            statement=str(raw["statement"]),
            source=str(raw["source"]),
            era=str(raw.get("era", "modern")),
            tradition=str(raw.get("tradition", "other")),
            domain=str(raw.get("domain", "mathematics")),
            status=str(raw.get("status", "accepted")),
            thinker=str(raw.get("thinker", "unknown")),
            year=raw.get("year"),
            aliases=tuple(raw.get("aliases", ())),
            terms=tuple(raw.get("terms", ())),
            verification=str(raw.get("verification", "literature")),
            notes=str(raw.get("notes", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "statement": self.statement,
            "source": self.source,
            "era": self.era,
            "tradition": self.tradition,
            "domain": self.domain,
            "status": self.status,
            "thinker": self.thinker,
            "year": self.year,
            "aliases": list(self.aliases),
            "terms": list(self.terms),
            "verification": self.verification,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class CrossEpochLink:
    """A typed, weighted bridge between two corpus concepts."""

    source: str
    target: str
    relation: str
    rationale: str = ""
    confidence: float = 0.5

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CrossEpochLink:
        return cls(
            source=str(raw["source"]),
            target=str(raw["target"]),
            relation=str(raw.get("relation", "analogy")),
            rationale=str(raw.get("rationale", "")),
            confidence=float(raw.get("confidence", 0.5)),
        )


@dataclass
class TermCluster:
    """Every mathematical term mapped to the concepts that use it, across eras."""

    term: str
    record_ids: set[str] = field(default_factory=set)

    def with_index(self, index: CorpusIndex) -> dict[str, Any]:
        records: list[ConceptRecord] = []
        for record_id in sorted(self.record_ids):
            record = index.get(record_id)
            if record is not None:
                records.append(record)
        eras = sorted({r.era for r in records})
        years = [r.year for r in records if r.year is not None]
        return {
            "term": self.term,
            "concepts": [r.id for r in records],
            "eras": eras,
            "is_cross_epoch": len(eras) > 1,
            "statuses": sorted({r.status for r in records}),
            "year_span": [min(years), max(years)] if years else [],
        }


class CorpusIndex:
    """Deterministic, validated index over records and cross-epoch links."""

    def __init__(
        self,
        records: Iterable[ConceptRecord] = (),
        links: Iterable[CrossEpochLink] = (),
    ) -> None:
        self._records: dict[str, ConceptRecord] = {r.id: r for r in records}
        self._links: list[CrossEpochLink] = list(links)
        self._term_map: dict[str, set[str]] = defaultdict(set)
        self._out: dict[str, list[CrossEpochLink]] = defaultdict(list)
        self._in: dict[str, list[CrossEpochLink]] = defaultdict(list)
        for record in self._records.values():
            for name in (*record.names, *record.terms):
                key = normalize_term(name)
                if key:
                    self._term_map[key].add(record.id)
        for link in self._links:
            self._out[link.source].append(link)
            self._in[link.target].append(link)

    @classmethod
    def from_manifest(cls, raw: dict[str, Any]) -> CorpusIndex:
        return cls(
            (ConceptRecord.from_dict(r) for r in raw.get("records", [])),
            (CrossEpochLink.from_dict(x) for x in raw.get("links", [])),
        )

    @property
    def records(self) -> list[ConceptRecord]:
        return [self._records[k] for k in sorted(self._records)]

    @property
    def links(self) -> list[CrossEpochLink]:
        return list(self._links)

    def __len__(self) -> int:
        return len(self._records)

    def get(self, record_id: str) -> ConceptRecord | None:
        return self._records.get(record_id)

    def by_term(self, term: str) -> list[ConceptRecord]:
        """Exact-or-alias lookup; a term may span several eras and statuses."""
        key = normalize_term(term)
        ids = self._term_map.get(key)
        if not ids:
            # Fall back to a token match so "trigonometry" finds "sine tables".
            ids = {rid for name, group in self._term_map.items() if key and key in name for rid in group}
        return [self._records[rid] for rid in sorted(ids)]

    def links_for(self, record_id: str, min_confidence: float = 0.0) -> list[CrossEpochLink]:
        links = [*self._out.get(record_id, []), *self._in.get(record_id, [])]
        seen: set[tuple[str, str, str]] = set()
        unique = []
        for link in links:
            key = (link.source, link.target, link.relation)
            if key not in seen and link.confidence >= min_confidence:
                seen.add(key)
                unique.append(link)
        return unique

    def related(self, record_id: str) -> list[tuple[ConceptRecord, CrossEpochLink]]:
        out = []
        for link in self.links_for(record_id):
            other_id = link.target if link.source == record_id else link.source
            other = self.get(other_id)
            if other is not None:
                out.append((other, link))
        return out

    def cross_epoch_pairs(
        self, min_confidence: float = 0.0
    ) -> list[tuple[ConceptRecord, ConceptRecord, CrossEpochLink]]:
        """Bridges whose endpoints come from different eras - the discovery surface."""
        pairs = []
        for link in self._links:
            src, dst = self.get(link.source), self.get(link.target)
            if src and dst and src.era != dst.era and link.confidence >= min_confidence:
                pairs.append((src, dst, link))
        return pairs

    def rejected_bridges(self) -> list[tuple[ConceptRecord, ConceptRecord, CrossEpochLink]]:
        """Rejected/superseded theories still connected to living formalism."""
        return [
            (src, dst, link)
            for src, dst, link in self.cross_epoch_pairs()
            if src.is_rejected or dst.is_rejected
        ]

    def term_clusters(self) -> dict[str, TermCluster]:
        return {term: TermCluster(term, set(ids)) for term, ids in self._term_map.items()}

    def eras_for(self, record_ids: set[str]) -> set[str]:
        """Eras of the resolvable records in ``record_ids`` (missing ids ignored)."""
        eras: set[str] = set()
        for record_id in record_ids:
            record = self.get(record_id)
            if record is not None:
                eras.add(record.era)
        return eras

    def cross_epoch_terms(self) -> dict[str, dict[str, Any]]:
        """Every mathematical term -> concepts in more than one era."""
        return {
            term: cluster.with_index(self)
            for term, cluster in sorted(self.term_clusters().items())
            if len(self.eras_for(cluster.record_ids)) > 1
        }

    def search(self, query: str, limit: int = 10) -> list[ConceptRecord]:
        tokens = [normalize_term(t) for t in query.split() if normalize_term(t)]
        scored: list[tuple[int, str]] = []
        for record in self._records.values():
            text = normalize_term(record.search_text())
            score = sum(1 for token in tokens if token in text)
            if score:
                scored.append((score, record.id))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        return [self._records[rid] for _, rid in scored[:limit]]

    def stats(self) -> dict[str, Any]:
        records = self.records

        def tally(field_name: str) -> dict[str, int]:
            out: dict[str, int] = defaultdict(int)
            for record in records:
                out[getattr(record, field_name)] += 1
            return dict(sorted(out.items()))

        return {
            "records": len(records),
            "links": len(self._links),
            "rejected_or_superseded": sum(1 for r in records if r.is_rejected),
            "open": sum(1 for r in records if r.is_open),
            "eras": tally("era"),
            "domains": tally("domain"),
            "statuses": tally("status"),
            "traditions": tally("tradition"),
            "terms": len(self._term_map),
            "cross_epoch_terms": len(self.cross_epoch_terms()),
            "cross_epoch_bridges": len(self.cross_epoch_pairs()),
        }

    def validate(self) -> list[str]:
        """Structural integrity problems; an empty list means the corpus is sound."""
        problems: list[str] = []
        if len(self._records) != len(list(self._records)):
            problems.append("duplicate record ids")
        for record in self._records.values():
            if record.era not in ERAS:
                problems.append(f"{record.id}: unknown era {record.era!r}")
            if record.domain not in DOMAINS:
                problems.append(f"{record.id}: unknown domain {record.domain!r}")
            if record.status not in STATUSES:
                problems.append(f"{record.id}: unknown status {record.status!r}")
            if record.verification not in VERIFICATIONS:
                problems.append(f"{record.id}: unknown verification {record.verification!r}")
            if not record.source.strip():
                problems.append(f"{record.id}: missing source")
        for link in self._links:
            if link.source not in self._records or link.target not in self._records:
                problems.append(f"dangling link {link.source} -> {link.target}")
            if link.relation not in RELATIONS:
                problems.append(f"unknown relation {link.relation!r}")
            if not 0.0 <= link.confidence <= 1.0:
                problems.append(f"confidence out of range on {link.source} -> {link.target}")
        return problems
