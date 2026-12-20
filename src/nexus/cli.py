"""NEXUS command-line interface.

Entry points:
    nexus serve                     Run the FastAPI server
    nexus dream                     Run a dreaming cycle (one-shot)
    nexus train <subcommand> ...    Coding-training CLI (add/list/search/...)
    nexus eval                      Run the golden-set eval against the live LLM
    nexus chat                      Chat with NEXUS in the terminal
    nexus backup                    Snapshot Qdrant + dump Neo4j (DR)
    nexus doctor                    Preflight config, state and infrastructure
    nexus version                   Show version info

Installed as the `nexus` console script (see pyproject.toml [project.scripts])
and importable via `python -m nexus`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from importlib.metadata import version as _dist_version


def _version() -> str:
    try:
        return _dist_version("nexus")
    except Exception:
        return "unknown"


def _cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run(
        "nexus.infrastructure.api.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="debug" if getattr(args, "verbose", False) else "info",
    )


async def _run_dream(local: bool = False) -> dict:
    from nexus.infrastructure.di.container import Config, Container

    config = Config()
    if local:
        config.infra_backend = "memory"

    container = Container(config)
    await container.start()
    try:
        from nexus.application.subcortex.dreaming.dream_session import DreamSessionUseCase

        result = await container.dream_session.run(tenant_id="default")
        report = {
            "session_id": result.session_id,
            "compression": bool(result.compression and result.compression.semantic_fragments_created),
            "pruning": bool(
                result.pruning and (result.pruning.vectors_pruned or result.pruning.synapses_pruned)
            ),
            "simulation": bool(result.simulation and result.simulation.solutions_verified),
            "consolidation": bool(
                result.consolidation
                and (
                    result.consolidation.connections_strengthened or result.consolidation.emotionally_charged
                )
            ),
            "recall_probes": result.recall_probes,
            "recall_hit_rate_before": result.recall_hit_rate_before,
            "recall_hit_rate_after": result.recall_hit_rate_after,
            "recall_delta": result.recall_delta,
            "duration_seconds": result.duration_seconds,
            "next_dream_at": DreamSessionUseCase.next_dream_time().isoformat(),
        }
        return report
    finally:
        await container.shutdown()


def _cmd_dream(args: argparse.Namespace) -> None:
    local = bool(getattr(args, "local", False))
    try:
        report = asyncio.run(_run_dream(local=local))
    except Exception as e:
        if not local:
            print(
                f"dream failed against external infra ({e}); retrying with in-memory backend...",
                file=sys.stderr,
            )
            try:
                report = asyncio.run(_run_dream(local=True))
            except Exception as e2:
                print(f"dream failed: {e2}", file=sys.stderr)
                raise SystemExit(1)
        else:
            print(f"dream failed: {e}", file=sys.stderr)
            raise SystemExit(1)
    print(json.dumps(report, indent=2, default=str))


def _cmd_eval(args: argparse.Namespace) -> None:
    from nexus.eval.__main__ import main as eval_main

    eval_args = ["--output", args.output, "--min-pass-rate", str(args.min_pass_rate)]
    if getattr(args, "base_url", None):
        eval_args += ["--base-url", args.base_url]
    if getattr(args, "model", None):
        eval_args += ["--model", args.model]
    if getattr(args, "api_key", None):
        eval_args += ["--api-key", args.api_key]
    raise SystemExit(eval_main(eval_args))


async def _run_chat(message: str, local: bool = False) -> dict:
    from nexus.infrastructure.di.container import Config, Container

    config = Config()
    if local:
        config.infra_backend = "memory"
        config.llm_provider = "auto"
    container = Container(config)
    await container.start()
    try:
        result = await container.process_message.execute(
            user_id="cli-user",
            message=message,
            session_id="cli-session",
            tenant_id="default",
            stream=False,
        )
        return {
            "session_id": result.session_id,
            "response": result.response,
            "tools_used": result.tools_used,
            "memories_recalled": result.memories_recalled,
            "thought_count": len(result.thoughts),
        }
    finally:
        await container.shutdown()


def _cmd_chat(args: argparse.Namespace) -> None:
    import asyncio

    local = bool(getattr(args, "local", False))
    fallback_prompt = (
        "I’m in local fallback mode. Start LM Studio on http://127.0.0.1:1234/v1 for live model responses."
    )

    def _print_fallback(message: str) -> None:
        print(f"nexus> {message}\n{fallback_prompt}")

    if args.message:
        try:
            report = asyncio.run(_run_chat(args.message, local=local))
        except Exception as exc:
            _print_fallback(args.message)
            print(f"details: {exc}", file=sys.stderr)
            raise SystemExit(0)
        print(json.dumps(report, indent=2, default=str))
        return

    print("NEXUS CLI ready. Type a message, or 'exit' to quit.")
    while True:
        try:
            user_input = input("you> ").strip()
        except EOFError:
            print()
            break
        if not user_input or user_input.lower() in {"exit", "quit", "q"}:
            print("Goodbye.")
            break
        try:
            report = asyncio.run(_run_chat(user_input, local=local))
        except Exception as exc:
            _print_fallback(user_input)
            print(f"details: {exc}", file=sys.stderr)
            continue
        print(f"nexus> {report['response']}")


def _cmd_train(args: argparse.Namespace) -> None:
    from nexus.training import cli as training_cli

    rest: list[str] = getattr(args, "command", [])
    if rest:
        training_cli.main(rest)
    else:
        training_cli.main(["--help"])


def _cmd_version(args: argparse.Namespace) -> None:
    print(f"nexus {_version()}")


def _cmd_backup(args: argparse.Namespace) -> None:
    import asyncio

    from nexus.infrastructure.backup import BackupManager, Neo4jBackup, QdrantBackup
    from nexus.infrastructure.di.container import Config

    async def _run() -> dict:
        cfg = Config()
        qdrant = None
        neo4j = None
        if cfg.infra_backend != "memory":
            qdrant = QdrantBackup(host=cfg.qdrant_host, port=cfg.qdrant_port)
            neo4j = Neo4jBackup(uri=cfg.neo4j_uri, user=cfg.neo4j_user, password=cfg.neo4j_password)
        tenants = [t.strip() for t in (args.tenant or "").split(",") if t.strip()] or ["default"]
        mgr = BackupManager(
            qdrant=qdrant,
            neo4j=neo4j,
            retain_snapshots=args.retain,
            dump_dir=args.output_dir,
        )
        combined = {"timestamp": "", "qdrant_snapshots": [], "qdrant_pruned": [], "neo4j": None, "errors": []}
        for tenant in tenants:
            res = await mgr.run(tenant_id=tenant)
            combined["timestamp"] = res.timestamp
            combined["qdrant_snapshots"].extend([s.__dict__ for s in res.qdrant_snapshots])
            combined["qdrant_pruned"].extend(res.qdrant_pruned)
            if res.neo4j is not None:
                combined["neo4j"] = res.neo4j.__dict__
            combined["errors"].extend(res.errors)
        return combined

    result = asyncio.run(_run())
    print(json.dumps(result, indent=2, default=str))
    if result["errors"] and not result["qdrant_snapshots"] and result["neo4j"] is None:
        raise SystemExit(1)


def _cmd_doctor(args: argparse.Namespace) -> None:
    """Preflight configuration, state and infrastructure before `nexus serve`."""
    import os
    import shutil
    import socket
    from pathlib import Path
    from urllib.parse import urlparse

    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    # The server loads the checkout's .env at import time; doctor must see the
    # same configuration or it reports failures the running service does not have.
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if env_file.exists():
        try:
            from dotenv import load_dotenv

            load_dotenv(env_file, override=False)
            add("dotenv", "ok", str(env_file))
        except Exception as exc:  # pragma: no cover - broken dotenv install
            add("dotenv", "warn", f"{env_file}: {exc}")
    else:
        add("dotenv", "warn", f"{env_file} is missing - relying on the process environment")

    # ---- Runtime ----
    if sys.version_info >= (3, 11):
        add("python", "ok", sys.version.split()[0])
    else:
        add("python", "fail", f"{sys.version.split()[0]} (need >= 3.11)")

    root = Path(os.getenv("NEXUS_WORKSPACE_ROOT", ".")).resolve()
    add("workspace", "ok" if root.is_dir() else "fail", str(root))

    todo_path = Path(os.getenv("NEXUS_TODO_FILE", "data/todos.json"))
    if not todo_path.is_absolute():
        todo_path = root / todo_path
    try:
        todo_path.parent.mkdir(parents=True, exist_ok=True)
        probe = todo_path.parent / f".doctor-{os.getpid()}.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("state_dir", "ok", f"{todo_path.parent} (todos: {todo_path.name})")
    except OSError as exc:
        add("state_dir", "fail", f"{todo_path.parent}: {exc}")

    # ---- Auth (fail-closed by design) ----
    raw_keys = os.getenv("NEXUS_API_KEYS", "").strip()
    if not raw_keys:
        add("auth", "warn", "NEXUS_API_KEYS is unset - auth is fail-closed (every request gets 401)")
    else:
        try:
            keys = json.loads(raw_keys.strip("'\""))
        except json.JSONDecodeError:
            add("auth", "fail", "NEXUS_API_KEYS is not valid JSON")
        else:
            if isinstance(keys, dict) and keys:
                add("auth", "ok", f"{len(keys)} API key(s) configured")
            else:
                add("auth", "warn", "NEXUS_API_KEYS is empty - every request gets 401")

    # ---- LLM ----
    provider = os.getenv("NEXUS_LLM_PROVIDER", "openai").lower()
    base_url = os.getenv("NEXUS_LLM_BASE_URL", "")
    is_local = any(host in base_url for host in ("localhost", "127.0.0.1"))
    if provider in ("nvidia", "nim"):
        key = os.getenv("NVIDIA_API_KEY") or os.getenv("NIM_API_KEY") or os.getenv("NEXUS_NVIDIA_API_KEY")
        model = (
            os.getenv("NEXUS_NIM_MODEL")
            or os.getenv("NEXUS_LLM_MODEL")
            or "nvidia/nemotron-3.5-lightning-30b-a3b"
        )
        add(
            "llm",
            "ok" if key else "fail",
            f"{provider} / {model}" + ("" if key else " - NVIDIA_API_KEY is missing"),
        )
    elif provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        model = os.getenv("NEXUS_LLM_MODEL", "gpt-4o")
        status = "ok" if key or is_local else "fail"
        detail = f"{provider} / {model}"
        if not key:
            detail += " - OPENAI_API_KEY is missing" + (" (local base URL, key optional)" if is_local else "")
        add("llm", status, detail)
    else:
        add(
            "llm",
            "ok" if base_url else "warn",
            f"{provider} / {os.getenv('NEXUS_LLM_MODEL', 'default')}"
            + ("" if base_url else " - NEXUS_LLM_BASE_URL is unset"),
        )

    # ---- Embeddings ----
    embed_model = os.getenv("NEXUS_EMBEDDING_MODEL", "text-embedding-3-large")
    embed_url = os.getenv("NEXUS_EMBEDDING_BASE_URL", "")
    embed_local = any(host in embed_url for host in ("localhost", "127.0.0.1"))
    if embed_local or os.getenv("OPENAI_API_KEY") or provider in ("nvidia", "nim"):
        add("embeddings", "ok", f"{embed_model} @ {embed_url or 'OpenAI'}")
    else:
        add("embeddings", "warn", f"{embed_model} - no embedding base URL or OpenAI key")

    # ---- Infrastructure ----
    backend = os.getenv("NEXUS_INFRA_BACKEND", "external").lower()
    if backend == "memory":
        add("infra", "ok", "in-memory adapters (single container)")
    else:
        neo4j = urlparse(os.getenv("NEO4J_URI", "bolt://localhost:7687"))
        try:
            neo4j_port = neo4j.port
        except ValueError:
            neo4j_port = None

        def port_of(name: str, default: int) -> int:
            try:
                return int(os.getenv(name, str(default)))
            except ValueError:
                return default

        targets = [
            ("redis", os.getenv("REDIS_HOST", "localhost"), port_of("REDIS_PORT", 6379)),
            ("qdrant", os.getenv("QDRANT_HOST", "localhost"), port_of("QDRANT_PORT", 6333)),
            ("neo4j", neo4j.hostname or "localhost", neo4j_port or 7687),
        ]
        for name, host, port in targets:
            try:
                with socket.create_connection((host, port), timeout=0.4):
                    add(f"infra:{name}", "ok", f"{host}:{port}")
            except OSError:
                add(
                    f"infra:{name}",
                    "warn",
                    f"{host}:{port} unreachable - start it or set NEXUS_INFRA_BACKEND=memory",
                )

    # ---- Content and tools ----
    seed_dir = Path(
        os.getenv(
            "NEXUS_KNOWLEDGE_SEED_DIR", str(Path(__file__).resolve().parents[2] / "config" / "knowledge")
        )
    )
    if seed_dir.is_dir():
        add("knowledge", "ok", f"{seed_dir} ({len(list(seed_dir.glob('*.json')))} file(s))")
    else:
        add("knowledge", "warn", f"{seed_dir} is missing - seeded facts will not load")

    git = shutil.which("git")
    add("git", "ok" if git else "warn", git or "git not on PATH - git tools will fail")

    try:
        from nexus.infrastructure.adapters.execution.extended_tools import EXTENDED_HANDLERS

        add("tools", "ok" if EXTENDED_HANDLERS else "fail", f"{len(EXTENDED_HANDLERS)} extended tools")
    except Exception as exc:  # pragma: no cover - import-time environment failure
        add("tools", "fail", f"tool registry failed to load: {exc}")

    failures = [check for check in checks if check["status"] == "fail"]
    if getattr(args, "json", False):
        print(json.dumps({"ok": not failures, "checks": checks}, indent=2))
    else:
        for check in checks:
            print(f"[{check['status']:4}] {check['check']}: {check['detail']}")
        print()
        if failures:
            print(f"doctor: {len(failures)} blocking problem(s)")
        else:
            print("doctor: ready")
    if failures:
        raise SystemExit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nexus", description="NEXUS - a new kind of brain.")
    sub = parser.add_subparsers(dest="verb")

    p_serve = sub.add_parser("serve", help="Run the FastAPI server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--reload", action="store_true")
    p_serve.add_argument("--verbose", action="store_true", help="Debug-level logging")
    p_serve.set_defaults(func=_cmd_serve)

    p_dream = sub.add_parser("dream", help="Run a single dreaming cycle")
    p_dream.add_argument(
        "--local",
        action="store_true",
        help="Use the in-memory backend (no Redis/Qdrant/Neo4j needed). "
        "Default: external infra, with automatic fallback if it is unreachable.",
    )
    p_dream.set_defaults(func=_cmd_dream)

    p_eval = sub.add_parser("eval", help="Run the golden-set eval against the live LLM")
    p_eval.add_argument(
        "--base-url", default=None, help="OpenAI-compatible base URL (env NEXUS_EVAL_BASE_URL)"
    )
    p_eval.add_argument("--model", default=None, help="Model id (env NEXUS_EVAL_MODEL)")
    p_eval.add_argument("--api-key", default=None, help="API key (env NEXUS_EVAL_API_KEY)")
    p_eval.add_argument("--output", default=".", help="Directory for eval-report.json/.html")
    p_eval.add_argument(
        "--min-pass-rate",
        type=float,
        default=0.0,
        help="Exit non-zero if pass rate is below this threshold.",
    )
    p_eval.set_defaults(func=_cmd_eval)

    p_chat = sub.add_parser("chat", help="Chat with NEXUS in the terminal")
    p_chat.add_argument("message", nargs="?", default="", help="Single message to send")
    p_chat.add_argument("--local", action="store_true", help="Force the in-memory backend")
    p_chat.set_defaults(func=_cmd_chat)

    p_train = sub.add_parser("train", help="Coding-training CLI (add/list/search/...)")
    p_train.add_argument(
        "command", nargs=argparse.REMAINDER, help="Sub-command forwarded to nexus.training.cli"
    )
    p_train.set_defaults(func=_cmd_train)

    p_backup = sub.add_parser("backup", help="Snapshot Qdrant + dump Neo4j (DR)")
    p_backup.add_argument("--output-dir", default="backups", help="Directory for Neo4j JSONL dumps")
    p_backup.add_argument("--retain", type=int, default=7, help="Qdrant snapshots to retain (newest N)")
    p_backup.add_argument("--tenant", default="", help="Comma-separated tenants (default: all/default)")
    p_backup.set_defaults(func=_cmd_backup)

    p_version = sub.add_parser("version", help="Show NEXUS version")
    p_version.set_defaults(func=_cmd_version)

    p_doctor = sub.add_parser("doctor", help="Preflight config, state and infrastructure")
    p_doctor.add_argument("--json", action="store_true", help="Machine-readable output")
    p_doctor.set_defaults(func=_cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if not hasattr(args, "func"):
        parser.print_help()
        raise SystemExit(0)
    args.func(args)


if __name__ == "__main__":
    main()
