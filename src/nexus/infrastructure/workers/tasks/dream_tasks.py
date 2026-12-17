"""Dreaming tasks - the scheduled nightly consolidation cycle."""

from __future__ import annotations

import asyncio
from typing import Any

from nexus.infrastructure.di.container import Container
from nexus.infrastructure.workers.celery_app import celery_app


async def _run_with_container(action):
    """Run one async action against a fresh, started container.

    A fresh container per task avoids cross-loop event-bus listener leaks
    and guarantees every run starts cleanly and shuts down its connections.
    """
    container = Container()
    await container.start()
    try:
        return await action(container)
    finally:
        await container.shutdown()


def _persist_run(container: Container, kind: str, report: dict[str, Any]) -> None:
    """Best-effort persistence of a run report to durable history + activity."""
    store = getattr(container, "autonomy_run_store", None)
    record = getattr(store, f"record_{kind}", None)
    if callable(record):
        try:
            record(report)
        except Exception:
            pass
    feed = getattr(container, "activity_feed", None)
    feed_record = getattr(feed, "record", None)
    if callable(feed_record):
        try:
            feed_record(kind, report)
        except Exception:
            pass


@celery_app.task(name="dreaming.run")
def run_dream() -> dict:
    """The full 3 AM dream cycle: compress, prune, simulate, consolidate."""

    async def _run(container: Container) -> dict:
        result = await container.dream_session.run()
        to_dict = getattr(result, "to_dict", None)
        report = to_dict() if callable(to_dict) else {}
        # The event listener persists DREAM_COMPLETED; recording here too is
        # idempotent (the store dedupes on session_id + started_at) and keeps
        # the Celery path durable even if listeners were not registered.
        store = getattr(container, "autonomy_run_store", None)
        record = getattr(store, "record_dream", None)
        if callable(record):
            try:
                record(report)
            except Exception:
                pass
        return {
            "session_id": result.session_id,
            "duration_seconds": result.duration_seconds,
            "status": report.get("status", "completed"),
            "summary": report.get("summary"),
            "semantic_fragments_created": (
                result.compression.semantic_fragments_created if result.compression else 0
            ),
            "vectors_pruned": result.pruning.vectors_pruned if result.pruning else 0,
            "solutions_verified": len(result.simulation.solutions_verified) if result.simulation else 0,
            "clusters_identified": (
                len(result.consolidation.clusters_identified) if result.consolidation else 0
            ),
        }

    return asyncio.run(_run_with_container(_run))


@celery_app.task(name="dreaming.self_heal_tools")
def self_heal_tools() -> dict:
    """Run the tool self-healing pass and persist its diagnostics."""

    async def _run(container: Container) -> dict:
        result = await container.self_heal.run()
        to_dict = getattr(result, "to_dict", None)
        if callable(to_dict):
            report = to_dict()
        else:
            report = {
                "status": getattr(result, "status", "ok"),
                "checked": int(getattr(result, "checked", 0)),
                "regenerated": list(getattr(result, "regenerated", [])),
                "healthy": list(getattr(result, "healthy", [])),
                "blocked": list(getattr(result, "blocked", [])),
                "failed": list(getattr(result, "failed", [])),
                "denied_reason": str(getattr(result, "denied_reason", "")),
            }
        _persist_run(container, "self_heal", report)
        return {
            "run_id": report.get("run_id", ""),
            "status": report.get("status", "ok"),
            "message": report.get("message", ""),
            "checked": report.get("checked", 0),
            "regenerated": len(report.get("regenerated", [])),
            "healthy": len(report.get("healthy", [])),
            "blocked": len(report.get("blocked", [])),
            "failed": len(report.get("failed", [])),
        }

    return asyncio.run(_run_with_container(_run))
