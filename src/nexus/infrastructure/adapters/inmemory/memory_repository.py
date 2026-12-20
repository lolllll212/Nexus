"""In-memory MemoryRepository - the vector store of the brain, in process.

Exposes the same port as QdrantMemoryRepository but keeps everything in a
dict. Recall is a flat match over content/concepts, which is enough for
offline dreaming, evals, and local demos.
"""

from __future__ import annotations

import datetime
import re

from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.memory_repository import MemoryRepository

# Words that carry no retrieval signal. Without this filter every memory
# matched every query: "the" is a substring of nearly every sentence, so the
# recall returned eight unrelated facts and the relevant one never made it
# into the context.
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "also",
        "and",
        "any",
        "are",
        "because",
        "been",
        "before",
        "being",
        "but",
        "can",
        "could",
        "did",
        "does",
        "doing",
        "done",
        "for",
        "from",
        "give",
        "had",
        "has",
        "have",
        "her",
        "here",
        "his",
        "how",
        "into",
        "its",
        "just",
        "like",
        "make",
        "many",
        "may",
        "might",
        "more",
        "most",
        "much",
        "must",
        "need",
        "not",
        "now",
        "one",
        "only",
        "our",
        "out",
        "over",
        "please",
        "same",
        "shall",
        "she",
        "should",
        "since",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "things",
        "this",
        "those",
        "through",
        "tell",
        "than",
        "under",
        "until",
        "very",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9_]+")

# A turn that asks for something is not a fact. "Which editor do I prefer?"
# matches a later "which editor do I prefer?" almost perfectly, so a past
# question used to outrank every fact the user had actually stated - and the
# agent answered from the echo of its own earlier question.
_QUESTION_RE = re.compile(
    r"^\s*(?:who|what|which|when|where|why|how|do|does|did|is|are|was|were|can|could|will|"
    r"would|should|have|has|had|tell\s+me|give\s+me|remind\s+me|list|show\s+me|find|"
    r"summari[sz]e|explain)\b",
    re.I,
)


def _looks_like_a_question(text: str) -> bool:
    """Whether the text asks for something rather than stating something.

    A question mark is the strong signal; a request that only asks for
    something ("summarize what we built") counts too, because those are
    instructions to the agent, not knowledge about the user.
    """
    stripped = str(text or "").strip()
    if not stripped:
        return True
    if "?" in stripped:
        return True
    return bool(_QUESTION_RE.match(stripped))


def _tokens(text: str) -> list[str]:
    """Content words of a text: no stopwords, no one-letter noise."""
    return [
        token
        for token in _TOKEN_RE.findall(str(text or "").lower())
        if len(token) > 2 and token not in _STOPWORDS
    ]


class InMemoryMemoryRepository(MemoryRepository):
    def __init__(self) -> None:
        self.memories: dict[str, Memory] = {}
        self._tenant: dict[str, str] = {}

    async def ensure_collection(self, tenant_id: str = "default") -> None:
        return None

    async def close(self) -> None:
        return None

    async def store(self, memory: Memory, tenant_id: str = "default") -> None:
        existing = self.memories.get(memory.id)
        if existing is not None and _recency(existing) < _recency(memory):
            # An upsert must not make an old fact look new. The knowledge seed
            # re-stores the same deterministic id on every start, so without
            # this the curated facts would outrank whatever the user said
            # after them - the moment the agent restarted.
            memory.created_at = existing.created_at
        self.memories[memory.id] = memory
        self._tenant[memory.id] = tenant_id

    async def retrieve(
        self, query: str, limit: int = 10, memory_types: list | None = None, tenant_id: str = "default"
    ) -> list[Memory]:
        results = [m for m in self.memories.values() if self._tenant.get(m.id) == tenant_id]
        if memory_types:
            results = [m for m in results if m.memory_type in memory_types]
        if query:
            q = query.lower()
            # A question the user asked before is not knowledge about them.
            # The raw episodic turns are the only place a question can end
            # up, so only those are filtered - the semantic memories are
            # facts (a seeded knowledge fact, an extracted entity) and are
            # kept even if their wording contains a question mark.
            candidates = [
                m
                for m in results
                if m.memory_type is not MemoryType.EPISODIC or not _looks_like_a_question(m.content)
            ]
            # Score first, recency second. Two memories that match the query
            # equally well are usually a fact and its correction - the user
            # said "Neovim", then said "Helix" - and the later one is the
            # answer. Without the tie-break the older one won, because the
            # sort was stable and the store kept the memories in the order
            # they arrived.
            scored = sorted(
                candidates,
                key=lambda m: (_score(m, q), _recency(m)),
                reverse=True,
            )
            return [m for m in scored if _score(m, q) > 0][:limit]
        return list(reversed(results))[:limit]

    async def get_by_id(self, memory_id: str) -> Memory | None:
        return self.memories.get(memory_id)

    async def find_stale(
        self, threshold_days: int, limit: int = 100, min_accesses: int = 1, tenant_id: str = "default"
    ) -> list[Memory]:
        cutoff = _now() - datetime.timedelta(days=threshold_days)
        stale = []
        for m in self.memories.values():
            if self._tenant.get(m.id) != tenant_id:
                continue
            last = m.last_accessed_at
            if last.tzinfo is None:
                last = last.replace(tzinfo=datetime.timezone.utc)
            if last < cutoff and m.access_count < min_accesses:
                stale.append(m)
        return stale[:limit]

    async def delete(self, memory_id: str, tenant_id: str = "default") -> None:
        self.memories.pop(memory_id, None)
        self._tenant.pop(memory_id, None)

    async def delete_many(self, memory_ids: list[str], tenant_id: str = "default") -> None:
        for memory_id in memory_ids:
            self.memories.pop(memory_id, None)
            self._tenant.pop(memory_id, None)

    async def record_access(self, memory_id: str, tenant_id: str = "default") -> None:
        if memory_id in self.memories:
            self.memories[memory_id].accessed()

    async def find_by_emotional_weight(
        self, min_intensity: float, limit: int = 100, tenant_id: str = "default"
    ) -> list[Memory]:
        charged = [
            m
            for m in self.memories.values()
            if self._tenant.get(m.id) == tenant_id
            and m.emotional_weight
            and m.emotional_weight.intensity >= min_intensity
        ]
        charged.sort(key=lambda m: m.emotional_weight.intensity, reverse=True)
        return charged[:limit]


def _score(memory: Memory, query: str) -> float:
    """Token overlap between the query and the memory.

    Tokens are compared as whole words, not as substrings: the old scoring
    counted a query term as a hit whenever it appeared *inside* another word
    ("the" inside "teacher"), so unrelated memories scored above zero and
    crowded the relevant one out of the context.
    """
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    haystack = " ".join(
        [memory.content.lower(), memory.memory_type.value.lower(), *[c.lower() for c in memory.concepts]]
    )
    haystack_tokens = set(_tokens(haystack))
    if not haystack_tokens:
        return 0.0
    hits = sum(1 for token in query_tokens if token in haystack_tokens)
    if not hits:
        return 0.0
    score = hits / len(query_tokens)
    # A verbatim phrase is a much stronger signal than a shared word.
    phrase = " ".join(query.strip().lower().split())
    if phrase and phrase in memory.content.lower():
        score += 0.5
    return score


def _recency(memory: Memory) -> float:
    """When a memory was written, as a comparable number.

    Naive timestamps are treated as UTC: a memory written by a test without
    a timezone must not make the sort raise.
    """
    created = memory.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=datetime.timezone.utc)
    return created.timestamp()


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)
