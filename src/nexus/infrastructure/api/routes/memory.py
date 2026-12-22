"""Memory introspection routes - peek inside the brain.

Tenant-scoped: every query runs against the caller's tenant via Identity.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/v1/memory", tags=["memory"], dependencies=[Depends(require_identity)])


class ConceptOut(BaseModel):
    id: str
    label: str
    concept_type: str
    strength: float
    access_count: int


class MemoryOut(BaseModel):
    id: str
    content: str
    memory_type: str
    access_count: int


class MemoryCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=8000)
    memory_type: str = Field(default="semantic")
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryStatsOut(BaseModel):
    total_items: int
    by_type: dict[str, int]
    total_concepts: int
    concept_types: dict[str, int]
    total_conversations: int


@router.get("/concepts", response_model=list[ConceptOut])
async def list_concepts(
    query: str = "",
    limit: int = 20,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> list[ConceptOut]:
    concepts = await container.concept_repo.find_by_label(query, limit, tenant_id=identity.tenant_id)
    return [
        ConceptOut(
            id=c.id,
            label=c.label,
            concept_type=c.concept_type,
            strength=c.strength,
            access_count=c.access_count,
        )
        for c in concepts
    ]


@router.get("/concepts/{concept_id}", response_model=ConceptOut)
async def get_concept(
    concept_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    concept = await container.concept_repo.get(concept_id, tenant_id=identity.tenant_id)
    if concept is None:
        raise HTTPException(status_code=404, detail="Concept not found")
    return ConceptOut(
        id=concept.id,
        label=concept.label,
        concept_type=concept.concept_type,
        strength=concept.strength,
        access_count=concept.access_count,
    )


@router.get("/search", response_model=list[MemoryOut])
async def search_memory(
    query: str,
    limit: int = 10,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    memories = await container.memory_repo.retrieve(query, limit=limit, tenant_id=identity.tenant_id)
    return [
        MemoryOut(id=m.id, content=m.content, memory_type=m.memory_type.value, access_count=m.access_count)
        for m in memories
    ]


@router.get("/stats", response_model=MemoryStatsOut)
async def memory_stats(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> MemoryStatsOut:
    """Return aggregate memory and concept counts for the caller's tenant."""
    memories = await container.memory_repo.retrieve("", limit=500, tenant_id=identity.tenant_id)
    by_type: dict[str, int] = {}
    for mem in memories:
        key = mem.memory_type.value
        by_type[key] = by_type.get(key, 0) + 1

    concepts = await container.concept_repo.find_by_label("", limit=500, tenant_id=identity.tenant_id)
    concept_types: dict[str, int] = {}
    for concept in concepts:
        ctype = str(concept.concept_type or "concept")
        concept_types[ctype] = concept_types.get(ctype, 0) + 1

    total_conversations = 0
    history_store = getattr(container, "history_store", None)
    if history_store is not None:
        try:
            total_conversations = len(
                history_store.list_sessions(identity.user_id, identity.tenant_id, limit=200)
            )
        except Exception:
            total_conversations = 0

    return MemoryStatsOut(
        total_items=len(memories),
        by_type=by_type,
        total_concepts=len(concepts),
        concept_types=concept_types,
        total_conversations=total_conversations,
    )


@router.post("", response_model=MemoryOut, status_code=201)
async def create_memory(
    req: MemoryCreateRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> MemoryOut:
    """Persist a curated operator memory entry scoped to the caller's tenant."""
    content = req.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="content must not be empty")
    try:
        mem_type = MemoryType(req.memory_type.strip().lower())
    except ValueError as exc:
        valid = ", ".join(t.value for t in MemoryType)
        raise HTTPException(status_code=422, detail=f"memory_type must be one of: {valid}") from exc

    embedding: list[float] | None = None
    embedder = getattr(container, "embedder", None)
    if embedder is not None and callable(getattr(embedder, "embed", None)):
        try:
            embedding = await embedder.embed(content)
        except Exception:
            embedding = None

    memory = Memory(
        content=content,
        memory_type=mem_type,
        embedding=embedding,
        metadata={**dict(req.metadata), "source": "operator_api"},
    )
    await container.memory_repo.store(memory, tenant_id=identity.tenant_id)
    return MemoryOut(
        id=memory.id,
        content=memory.content,
        memory_type=memory.memory_type.value,
        access_count=memory.access_count,
    )


@router.delete("/{memory_id}")
async def delete_memory(
    memory_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Delete a memory entry owned by the caller's tenant."""
    existing = await container.memory_repo.get_by_id(memory_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    await container.memory_repo.delete(memory_id, tenant_id=identity.tenant_id)
    return {"deleted": True, "id": memory_id}


class GraphNodeOut(BaseModel):
    id: str
    label: str
    concept_type: str
    strength: float


class GraphEdgeOut(BaseModel):
    source: str
    target: str
    weight: float
    connection_type: str


class GraphOut(BaseModel):
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]


@router.get("/graph", response_model=GraphOut)
async def concept_graph(
    limit: int = 80,
    min_weight: float = 0.0,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """The synaptic graph as nodes + edges for visualization.

    Seeds from the strongest concepts (empty label matches all) then follows
    their synapses, so the dashboard gets a living view of the knowledge graph.
    """
    repo = container.concept_repo
    seed = await repo.find_by_label("", limit=limit, tenant_id=identity.tenant_id)
    nodes: list[GraphNodeOut] = []
    edges: list[GraphEdgeOut] = []
    seen: set = set()
    node_by_id = {}

    async def add_node(concept) -> None:
        if concept.id in seen:
            return
        seen.add(concept.id)
        node = GraphNodeOut(
            id=concept.id,
            label=concept.label,
            concept_type=concept.concept_type,
            strength=concept.strength,
        )
        node_by_id[concept.id] = node
        nodes.append(node)

    for concept in seed:
        await add_node(concept)

    # Follow connections to surface the graph shape beyond the seed set.
    targets: set = set()
    for concept in seed:
        try:
            conns = await repo.get_connections(
                concept.id, min_weight=min_weight, tenant_id=identity.tenant_id
            )
        except Exception:
            continue
        for conn in conns:
            targets.add(conn.target_id)
            edges.append(
                GraphEdgeOut(
                    source=conn.source_id,
                    target=conn.target_id,
                    weight=conn.weight,
                    connection_type=conn.connection_type.value,
                )
            )

    for target_id in targets:
        if target_id not in seen:
            try:
                concept = await repo.get(target_id, tenant_id=identity.tenant_id)
            except Exception:
                concept = None
            if concept is not None:
                await add_node(concept)

    edges.sort(key=lambda e: e.weight, reverse=True)
    return GraphOut(nodes=nodes, edges=edges)
