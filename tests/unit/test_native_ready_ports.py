"""The native-ready retrieval ports: the contract, and the parity between two answers.

Three capabilities sit behind ports because they are worth swapping out:
the search that finds the passage, the graph that says what is near what,
and the scoring that decides which remembered thing matters. Each port is
*data in, data out*, with a contract version and a deterministic order.

This file does two things:

* a **contract suite** - the rules every implementation has to obey, run
  against the reference adapter and against a second implementation, and
* a **parity check** - the same request answered by both implementations,
  with the answers compared answer for answer.

The second implementations below are written from the contract, not from the
reference's code: they do not import a single helper from the adapters.
That is the point. If a native core replaces the Python reference, the
parity test is what says "the agent will not notice".
"""

from __future__ import annotations

import math
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.retrieval.graph_index_service import GraphIndexService
from nexus.application.retrieval.memory_scoring_service import MemoryScoringService
from nexus.application.retrieval.repo_search_service import RepoSearchService
from nexus.domain.ports.graph_index import GraphIndexPort
from nexus.domain.ports.memory_scoring import MemoryScoringPort
from nexus.domain.ports.repo_search import RepoSearchPort
from nexus.domain.value_objects.graph_index import (
    GraphDocument,
    GraphIndexReport,
    GraphNode,
    GraphQueryHit,
    GraphQueryRequest,
    GraphQueryResponse,
)
from nexus.domain.value_objects.memory_scoring import (
    MemoryCandidate,
    MemoryScoringRequest,
    MemoryScoringResponse,
    ScoredMemory,
)
from nexus.domain.value_objects.repo_search import (
    RepoDocument,
    RepoSearchHit,
    RepoSearchRequest,
    RepoSearchResponse,
)
from nexus.infrastructure.adapters.graph.concept_graph_index import ConceptGraphIndex
from nexus.infrastructure.adapters.memory.tfidf_memory_scorer import TfidfMemoryScorer
from nexus.infrastructure.adapters.search.tfidf_repo_search import TfidfRepoSearch

# --------------------------------------------------------------------------- #
# A second implementation of each contract, written from the specification.
# --------------------------------------------------------------------------- #

_PARITY_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "then",
        "there",
        "these",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
    }
)

_PARITY_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_PARITY_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

#: The exact-match bonus the contract promises.
_PARITY_BONUS = 0.05

#: How many terms of a document become graph nodes.
_PARITY_KEY_TERMS = 5

#: The relation every graph edge carries.
_PARITY_RELATION = "mentions"


def _parity_tokens(text: str) -> list[str]:
    """The contract's tokenizer: whole words, camelCase parts, no stop words."""
    result: list[str] = []
    for match in _PARITY_WORD.finditer(text or ""):
        word = match.group(0)
        folded = word.lower()
        if folded in _PARITY_STOP_WORDS:
            continue
        result.append(folded)
        pieces = _PARITY_CAMEL.split(word)
        if len(pieces) < 2:
            continue
        for piece in pieces:
            lowered = piece.lower()
            if lowered in _PARITY_STOP_WORDS or lowered == folded:
                continue
            result.append(lowered)
    return result


def _parity_identifiers(text: str) -> set[str]:
    """The contract's identifiers: underscores, digits or an internal capital."""
    found: set[str] = set()
    for match in _PARITY_WORD.finditer(text or ""):
        word = match.group(0)
        if "_" in word or any(char.isdigit() for char in word):
            found.add(word.lower())
        elif len(_PARITY_CAMEL.split(word)) > 1:
            found.add(word.lower())
    return found


def _parity_vector(
    tokens: list[str],
    document_frequency: Counter[str],
    document_count: int,
) -> tuple[dict[str, float], float]:
    """A TF-IDF vector and its norm, with the norm summed in token order."""
    if not tokens:
        return {}, 1.0
    counts = Counter(tokens)
    length = len(tokens)
    vector = {
        token: (counts[token] / length)
        * (math.log((document_count + 1) / (document_frequency.get(token, 0) + 1)) + 1.0)
        for token in sorted(counts)
    }
    norm = math.sqrt(sum(vector[token] ** 2 for token in sorted(vector)))
    return vector, (norm if norm else 1.0)


def _parity_cosine(
    left: tuple[dict[str, float], float],
    right: tuple[dict[str, float], float],
) -> float:
    """The cosine of two TF-IDF vectors, summed in token order."""
    left_vector, left_norm = left
    right_vector, right_norm = right
    shared = sorted(set(left_vector) & set(right_vector))
    if not shared:
        return 0.0
    dot = sum(left_vector[token] * right_vector[token] for token in shared)
    return dot / (left_norm * right_norm)


def _parity_snippet(text: str, query_tokens: list[str]) -> str:
    """The contract's snippet: the first line that mentions a query term."""
    lines = text.splitlines()
    for line in lines:
        if any(token in line.lower() for token in query_tokens):
            excerpt = line.strip()
            if len(excerpt) > 240:
                excerpt = excerpt[:237] + "..."
            return excerpt
    for line in lines:
        if line.strip():
            return line.strip()[:240]
    return ""


class ParityRepoSearch(RepoSearchPort):
    """A second repo-search implementation, written from the contract."""

    async def search(self, request: RepoSearchRequest) -> RepoSearchResponse:
        documents = request.documents
        if not documents:
            return RepoSearchResponse(query=request.query, hits=(), total_matches=0, documents_scored=0)

        query_tokens = _parity_tokens(request.query)
        if not query_tokens:
            return RepoSearchResponse(
                query=request.query,
                hits=(),
                total_matches=0,
                documents_scored=len(documents),
            )

        per_document = [_parity_tokens(document.text) for document in documents]
        frequency: Counter[str] = Counter()
        for tokens in per_document:
            frequency.update(set(tokens))

        query_side = _parity_vector(query_tokens, frequency, len(documents))
        wanted = set(request.exact_terms) | _parity_identifiers(request.query)

        found: list[tuple[float, str, RepoSearchHit]] = []
        for document, tokens in zip(documents, per_document, strict=True):
            if not tokens:
                continue
            document_side = _parity_vector(tokens, frequency, len(documents))
            score = _parity_cosine(query_side, document_side)
            if score <= 0.0:
                continue
            if wanted & set(tokens):
                score = min(1.0, score + _PARITY_BONUS)
            found.append(
                (
                    score,
                    document.document_id,
                    RepoSearchHit(
                        document_id=document.document_id,
                        score=score,
                        path=document.path,
                        line=document.line,
                        snippet=_parity_snippet(document.text, query_tokens),
                        lexical_score=score,
                    ),
                )
            )

        found.sort(key=lambda item: (-item[0], item[1]))
        return RepoSearchResponse(
            query=request.query,
            hits=tuple(hit for _, _, hit in found[: request.limit]),
            total_matches=len(found),
            documents_scored=len(documents),
        )

    def describe(self) -> dict[str, str]:
        return {"implementation": "parity", "language": "python"}


class ParityGraphIndex(GraphIndexPort):
    """A second graph-index implementation, written from the contract."""

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._neighbours: dict[str, dict[str, float]] = {}

    async def index(self, documents: tuple[GraphDocument, ...]) -> GraphIndexReport:
        term_documents: dict[str, list[str]] = {}
        term_weights: dict[str, int] = {}
        pair_counts: Counter[tuple[str, str]] = Counter()
        skipped: list[str] = []

        for document in documents:
            counts = Counter(_parity_tokens(document.text))
            if not counts:
                skipped.append(document.document_id)
                continue
            ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            key_terms = [term for term, _ in ranked[:_PARITY_KEY_TERMS]]
            for term in key_terms:
                term_documents.setdefault(term, []).append(document.document_id)
                term_weights[term] = term_weights.get(term, 0) + counts[term]
            for position, left in enumerate(key_terms):
                for right in key_terms[position + 1 :]:
                    pair_counts[(left, right)] += 1

        nodes = tuple(
            GraphNode(
                label=term,
                kind="concept",
                document_ids=tuple(sorted(term_documents[term])),
                weight=float(term_weights[term]),
            )
            for term in sorted(term_documents)
        )
        edges = tuple(
            GraphEdgeLike(source=source, target=target, relation=_PARITY_RELATION, weight=float(count))
            for (source, target), count in sorted(pair_counts.items())
        )

        neighbours: dict[str, dict[str, float]] = {}
        for edge in edges:
            neighbours.setdefault(edge.source, {})[edge.target] = edge.weight
            neighbours.setdefault(edge.target, {})[edge.source] = edge.weight

        self._nodes = {node.label: node for node in nodes}
        self._neighbours = neighbours

        return GraphIndexReport(
            indexed_documents=len(documents) - len(skipped),
            nodes=nodes,
            edges=edges,
            skipped_documents=tuple(skipped),
        )

    async def query(self, request: GraphQueryRequest) -> GraphQueryResponse:
        seed = (request.label or "").strip().lower()
        if seed not in self._nodes:
            tokens = _parity_tokens(seed)
            seed = tokens[0] if tokens and tokens[0] in self._nodes else ""
        if not seed:
            return GraphQueryResponse(label=request.label, hits=())

        hits = [
            GraphQueryHit(
                label=seed,
                kind=self._nodes[seed].kind,
                weight=self._nodes[seed].weight,
                distance=0,
                relation="",
            )
        ]

        seen = {seed}
        frontier = {seed}
        for distance in range(1, request.depth + 1):
            found: dict[str, float] = {}
            for label in frontier:
                for neighbour, weight in self._neighbours.get(label, {}).items():
                    if neighbour in seen:
                        continue
                    found[neighbour] = max(found.get(neighbour, 0.0), weight)
            if not found:
                break
            frontier = set()
            for neighbour in found:
                seen.add(neighbour)
                frontier.add(neighbour)
                node = self._nodes[neighbour]
                hits.append(
                    GraphQueryHit(
                        label=neighbour,
                        kind=node.kind,
                        weight=node.weight,
                        distance=distance,
                        relation=_PARITY_RELATION,
                    )
                )

        hits.sort(key=lambda hit: (hit.distance, -hit.weight, hit.label))
        return GraphQueryResponse(label=request.label, hits=tuple(hits[: request.limit]))

    def describe(self) -> dict[str, str]:
        return {"implementation": "parity", "language": "python"}


class ParityMemoryScorer(MemoryScoringPort):
    """A second memory-scoring implementation, written from the contract."""

    async def score(self, request: MemoryScoringRequest) -> MemoryScoringResponse:
        candidates = request.candidates
        if not candidates:
            return MemoryScoringResponse(query=request.query, scored=(), total_matches=0, candidates_scored=0)

        query_tokens = _parity_tokens(request.query)
        if not query_tokens:
            return MemoryScoringResponse(
                query=request.query,
                scored=(),
                total_matches=0,
                candidates_scored=len(candidates),
            )

        per_candidate = [_parity_tokens(candidate.text) for candidate in candidates]
        frequency: Counter[str] = Counter()
        for tokens in per_candidate:
            frequency.update(set(tokens))

        query_side = _parity_vector(query_tokens, frequency, len(candidates))
        wanted = _parity_identifiers(request.query)

        found: list[tuple[float, str]] = []
        for candidate, tokens in zip(candidates, per_candidate, strict=True):
            if not tokens:
                continue
            candidate_side = _parity_vector(tokens, frequency, len(candidates))
            score = _parity_cosine(query_side, candidate_side)
            if score <= 0.0:
                continue
            if wanted & set(tokens):
                score = min(1.0, score + _PARITY_BONUS)
            found.append((score, candidate.memory_id))

        found.sort(key=lambda item: (-item[0], item[1]))
        return MemoryScoringResponse(
            query=request.query,
            scored=tuple(
                ScoredMemory(
                    memory_id=memory_id,
                    score=score,
                    lexical_score=score,
                    rank=position,
                )
                for position, (score, memory_id) in enumerate(found[: request.limit], start=1)
            ),
            total_matches=len(found),
            candidates_scored=len(candidates),
        )

    def describe(self) -> dict[str, str]:
        return {"implementation": "parity", "language": "python"}


# The parity graph index builds its edges through the same value object as
# the reference - the alias keeps the intent readable.
from nexus.domain.value_objects.graph_index import GraphEdge as GraphEdgeLike  # noqa: E402

# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

SEARCH_DOCUMENTS = (
    RepoDocument(
        document_id="ui/button.py:1",
        text="class CheckoutButton:\n    def on_click(self):\n        return 'paid'\n",
        path="ui/button.py",
        line=1,
        language="py",
    ),
    RepoDocument(
        document_id="ui/page.md:4",
        text="The checkout page shows a button and a total.\n",
        path="ui/page.md",
        line=4,
        language="md",
    ),
    RepoDocument(
        document_id="misc/util.py:9",
        text="def unrelated():\n    return 42\n",
        path="misc/util.py",
        line=9,
        language="py",
    ),
    RepoDocument(
        document_id="ui/other.py:1",
        text="A helper for the checkout_button component and the button style.\n",
        path="ui/other.py",
        line=1,
        language="py",
    ),
)

GRAPH_DOCUMENTS = (
    GraphDocument(
        document_id="trust.py",
        text="trust boundary pins refuted and unknown verdicts",
        path="trust.py",
    ),
    GraphDocument(
        document_id="gate.py",
        text="trust gate verifies a plugin before it runs",
        path="gate.py",
    ),
    GraphDocument(
        document_id="cake.md",
        text="the kitchen sink recipe for lemon cake",
        path="cake.md",
    ),
    GraphDocument(
        document_id="empty.md",
        text="the and of",
        path="empty.md",
    ),
)

MEMORY_CANDIDATES = (
    MemoryCandidate(
        memory_id="m1",
        text="the trust boundary pins REFUTED verdicts",
        kind="episodic",
    ),
    MemoryCandidate(
        memory_id="m2",
        text="pizza and pasta recipes from the weekend",
        kind="semantic",
    ),
    MemoryCandidate(
        memory_id="m3",
        text="trust_gate decides whether a plugin may run",
        kind="episodic",
    ),
)

REPO_SEARCH_IMPLEMENTATIONS = {
    "reference": TfidfRepoSearch,
    "parity": ParityRepoSearch,
}
GRAPH_INDEX_IMPLEMENTATIONS = {
    "reference": ConceptGraphIndex,
    "parity": ParityGraphIndex,
}
MEMORY_SCORING_IMPLEMENTATIONS = {
    "reference": TfidfMemoryScorer,
    "parity": ParityMemoryScorer,
}


# --------------------------------------------------------------------------- #
# The contract suite: repository search
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "factory", REPO_SEARCH_IMPLEMENTATIONS.values(), ids=list(REPO_SEARCH_IMPLEMENTATIONS)
)
async def test_search_contract(factory):
    """Every implementation obeys the search contract."""
    implementation = factory()

    empty = await implementation.search(RepoSearchRequest(query="anything"))
    assert empty.hits == ()
    assert empty.total_matches == 0
    assert empty.documents_scored == 0

    response = await implementation.search(
        RepoSearchRequest(query="CheckoutButton", documents=SEARCH_DOCUMENTS, limit=2)
    )
    assert len(response.hits) <= 2
    assert response.total_matches >= len(response.hits)
    assert response.documents_scored == len(SEARCH_DOCUMENTS)

    # Descending score, ties broken by document id.
    keys = [(-hit.score, hit.document_id) for hit in response.hits]
    assert keys == sorted(keys)

    # A document with no matching term is not a hit.
    assert "misc/util.py:9" not in {hit.document_id for hit in response.hits}

    # Every hit points at a document that was asked for.
    known = {document.document_id for document in SEARCH_DOCUMENTS}
    assert all(hit.document_id in known for hit in response.hits)

    # The same request twice gives the same answer.
    again = await implementation.search(
        RepoSearchRequest(query="CheckoutButton", documents=SEARCH_DOCUMENTS, limit=2)
    )
    assert again.to_dict() == response.to_dict()

    assert implementation.describe()


async def test_search_finds_the_document_that_defines_the_identifier():
    """The exact-identifier bonus is what separates the two answers."""
    implementation = TfidfRepoSearch()
    response = await implementation.search(
        RepoSearchRequest(query="CheckoutButton", documents=SEARCH_DOCUMENTS, limit=4)
    )
    order = [hit.document_id for hit in response.hits]

    # The document that defines ``CheckoutButton`` beats the one that only
    # mentions "checkout" and "button", and the one that names a different
    # identifier (``checkout_button``) comes last.
    assert order[0] == "ui/button.py:1"
    assert order.index("ui/button.py:1") < order.index("ui/page.md:4")
    assert order.index("ui/page.md:4") < order.index("ui/other.py:1")


# --------------------------------------------------------------------------- #
# The contract suite: graph index
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "factory", GRAPH_INDEX_IMPLEMENTATIONS.values(), ids=list(GRAPH_INDEX_IMPLEMENTATIONS)
)
async def test_graph_index_contract(factory):
    """Every implementation obeys the graph-index contract."""
    implementation = factory()

    empty = await implementation.index(())
    assert empty.nodes == ()
    assert empty.edges == ()
    assert empty.indexed_documents == 0

    report = await implementation.index(GRAPH_DOCUMENTS)
    assert report.indexed_documents == len(GRAPH_DOCUMENTS) - 1
    assert "empty.md" in report.skipped_documents

    # Nodes by label, edges by (source, target).
    assert [node.label for node in report.nodes] == sorted(node.label for node in report.nodes)
    assert [(edge.source, edge.target) for edge in report.edges] == sorted(
        (edge.source, edge.target) for edge in report.edges
    )

    # Every node says which documents it came from, sorted.
    for node in report.nodes:
        assert list(node.document_ids) == sorted(node.document_ids)

    again = await implementation.index(GRAPH_DOCUMENTS)
    assert again.to_dict() == report.to_dict()

    unknown = await implementation.query(GraphQueryRequest(label="kubernetes"))
    assert unknown.hits == ()

    response = await implementation.query(GraphQueryRequest(label="trust", depth=1, limit=10))
    assert response.hits, "the seed must be found"
    assert response.hits[0].label == "trust"
    assert response.hits[0].distance == 0

    keys = [(hit.distance, -hit.weight, hit.label) for hit in response.hits]
    assert keys == sorted(keys)

    assert implementation.describe()


async def test_graph_index_counts_occurrences_and_shared_documents():
    """The weights say how often a term occurs and how often terms travel together."""
    implementation = ConceptGraphIndex()
    report = await implementation.index(GRAPH_DOCUMENTS)

    nodes = {node.label: node for node in report.nodes}
    assert nodes["trust"].weight == 2.0
    assert nodes["trust"].document_ids == ("gate.py", "trust.py")

    edges = {(edge.source, edge.target): edge.weight for edge in report.edges}
    assert edges[("boundary", "trust")] == 1.0


# --------------------------------------------------------------------------- #
# The contract suite: memory scoring
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "factory",
    MEMORY_SCORING_IMPLEMENTATIONS.values(),
    ids=list(MEMORY_SCORING_IMPLEMENTATIONS),
)
async def test_memory_scoring_contract(factory):
    """Every implementation obeys the memory-scoring contract."""
    implementation = factory()

    empty = await implementation.score(MemoryScoringRequest(query="anything"))
    assert empty.scored == ()
    assert empty.total_matches == 0
    assert empty.candidates_scored == 0

    response = await implementation.score(
        MemoryScoringRequest(query="trust gate", candidates=MEMORY_CANDIDATES, limit=2)
    )
    assert len(response.scored) <= 2
    assert response.total_matches >= len(response.scored)
    assert response.candidates_scored == len(MEMORY_CANDIDATES)

    # Ranks are 1-based and contiguous.
    assert [item.rank for item in response.scored] == list(range(1, len(response.scored) + 1))

    # Descending score, ties broken by memory id.
    keys = [(-item.score, item.memory_id) for item in response.scored]
    assert keys == sorted(keys)

    again = await implementation.score(
        MemoryScoringRequest(query="trust gate", candidates=MEMORY_CANDIDATES, limit=2)
    )
    assert again.to_dict() == response.to_dict()

    assert implementation.describe()


# --------------------------------------------------------------------------- #
# Parity: the same question, the same answer
# --------------------------------------------------------------------------- #


async def test_the_two_repo_search_implementations_agree():
    reference = TfidfRepoSearch()
    other = ParityRepoSearch()

    for query in ("CheckoutButton", "checkout button", "trust_gate", "kubernetes"):
        request = RepoSearchRequest(query=query, documents=SEARCH_DOCUMENTS, limit=3)
        mine = await reference.search(request)
        theirs = await other.search(request)
        assert mine.to_dict() == theirs.to_dict(), f"the two disagree about {query!r}"
        for left, right in zip(mine.hits, theirs.hits, strict=True):
            assert left.score == pytest.approx(right.score, abs=1e-12)


async def test_the_two_graph_index_implementations_agree():
    reference = ConceptGraphIndex()
    other = ParityGraphIndex()

    mine = await reference.index(GRAPH_DOCUMENTS)
    theirs = await other.index(GRAPH_DOCUMENTS)
    assert mine.to_dict() == theirs.to_dict()

    for label in ("trust", "cake", "kubernetes", "boundary"):
        request = GraphQueryRequest(label=label, depth=2, limit=25)
        left = await reference.query(request)
        right = await other.query(request)
        assert left.to_dict() == right.to_dict(), f"the two disagree about {label!r}"


async def test_the_two_memory_scorers_agree():
    reference = TfidfMemoryScorer()
    other = ParityMemoryScorer()

    for query in ("trust gate", "trust_gate", "pizza", "kubernetes"):
        request = MemoryScoringRequest(query=query, candidates=MEMORY_CANDIDATES, limit=3)
        mine = await reference.score(request)
        theirs = await other.score(request)
        assert mine.to_dict() == theirs.to_dict(), f"the two disagree about {query!r}"
        for left, right in zip(mine.scored, theirs.scored, strict=True):
            assert left.score == pytest.approx(right.score, abs=1e-12)


# --------------------------------------------------------------------------- #
# The services on top of the ports
# --------------------------------------------------------------------------- #


async def test_the_services_use_the_port_and_only_the_port():
    from nexus.application.retrieval.graph_index_service import GraphIndexService
    from nexus.application.retrieval.memory_scoring_service import MemoryScoringService
    from nexus.application.retrieval.repo_search_service import RepoSearchService

    search = RepoSearchService(ParityRepoSearch())
    response = await search.search_texts("CheckoutButton", [("a.py", "class CheckoutButton: pass")])
    assert response.hits[0].document_id == "a.py"
    assert search.describe()["implementation"] == "parity"

    graph = GraphIndexService(ParityGraphIndex())
    report = await graph.index_texts([("a.py", "trust boundary pins verdicts")])
    assert report.nodes
    assert (await graph.query("trust")).hits

    scoring = MemoryScoringService(ParityMemoryScorer())
    scored = await scoring.score_texts("trust", [("m1", "trust boundary pins verdicts")])
    assert scored.memory_ids == ("m1",)


async def test_the_services_reject_an_empty_question():
    from nexus.application.retrieval.graph_index_service import GraphIndexService
    from nexus.application.retrieval.memory_scoring_service import MemoryScoringService
    from nexus.application.retrieval.repo_search_service import RepoSearchService

    with pytest.raises(ValueError):
        await RepoSearchService(ParityRepoSearch()).search("  ", [])
    with pytest.raises(ValueError):
        await GraphIndexService(ParityGraphIndex()).query("  ")
    with pytest.raises(ValueError):
        await MemoryScoringService(ParityMemoryScorer()).score("  ", [])


# --------------------------------------------------------------------------- #
# The tools the agent uses
# --------------------------------------------------------------------------- #


@pytest.fixture
def retrieval_tools(tmp_path, monkeypatch):
    """The three tools, wired to the parity implementations over a temp workspace."""
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_graph_index_service,
        set_memory_scoring_service,
        set_repo_search_service,
    )

    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    (tmp_path / "rate_limiter.py").write_text(
        "class RateLimiter:\n    def allow(self):\n        return True\n",
        encoding="utf-8",
    )
    (tmp_path / "cake.md").write_text("A lemon cake recipe with sugar and flour.\n", encoding="utf-8")

    set_repo_search_service(RepoSearchService(ParityRepoSearch()))
    set_graph_index_service(GraphIndexService(ParityGraphIndex()))
    set_memory_scoring_service(MemoryScoringService(ParityMemoryScorer()))
    try:
        yield EXTENDED_HANDLERS
    finally:
        set_repo_search_service(None)
        set_graph_index_service(None)
        set_memory_scoring_service(None)


async def test_the_repo_search_tool_answers_a_question(retrieval_tools):
    result = await retrieval_tools["repo_search"]({"query": "rate limiter", "limit": 3})
    assert result["results"], "the tool found nothing"
    top = result["results"][0]
    assert "rate_limiter.py" in top["path"]
    assert top["score"] > 0
    assert result["total_matches"] >= 1
    assert result["implementation"]["implementation"] == "parity"


async def test_the_repo_search_tool_reads_a_none_extension_as_no_filter(retrieval_tools):
    """A model that writes "None" means "no filter", not "only .none files"."""
    result = await retrieval_tools["repo_search"]({"query": "rate limiter", "extensions": "None"})
    assert result["files_scanned"] >= 1
    assert result["results"], "the tool found nothing"


async def test_the_repo_search_tool_refuses_a_missing_question(retrieval_tools):
    result = await retrieval_tools["repo_search"]({})
    assert "error" in result
    assert result["results"] == []


async def test_the_graph_index_tool_answers_a_question(retrieval_tools):
    result = await retrieval_tools["graph_index"]({"label": "limiter", "depth": 1})
    assert result["hits"], "the graph found nothing"
    assert result["hits"][0]["label"] == "limiter"
    assert result["indexed_documents"] >= 2
    assert result["edge_count"] >= 1


async def test_the_memory_score_tool_ranks_the_candidates(retrieval_tools):
    result = await retrieval_tools["memory_score"](
        {
            "query": "rate limiter",
            "candidates": ["A token bucket rate limiter", "A lemon cake recipe"],
        }
    )
    assert result["scored"]
    assert result["scored"][0]["rank"] == 1
    assert result["scored"][0]["score"] > 0
    assert result["candidates_scored"] == 2


async def test_the_memory_score_tool_needs_candidates(retrieval_tools):
    result = await retrieval_tools["memory_score"]({"query": "anything"})
    assert "error" in result
    assert result["scored"] == []
