"""Refresh ``data/curriculum/repositories.json`` from the GitHub search API.

The manifest must describe 110 *real* repositories (30 coding + 8 x 10 domain
tracks). Hand-written URLs rot, and invented ones are worse than useless to an
ingester, so this script resolves them with ``gh api /search/repositories`` and
filters out link collections / course material that carry no source to learn
from.

Usage (requires an authenticated ``gh``)::

    python scripts/build_curriculum.py [--output data/curriculum/repositories.json]

The committed manifest is the source of truth for the ingester; this script is
only needed when the curriculum is refreshed after the board-exam phase gate.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# (track, queries, target count, learning objectives, ingest patterns, keywords)
TRACKS = [
    (
        "coding",
        [
            "stars:>20000 language:python",
            "topic:compilers stars:>3000",
            "topic:distributed-systems stars:>3000",
            "topic:databases stars:>5000",
            "topic:programming-language stars:>3000",
        ],
        30,
        ["architecture patterns", "type-safe design", "test discipline", "performance engineering"],
        ["*.py", "*.rs", "*.go"],
        [
            "framework",
            "library",
            "compiler",
            "runtime",
            "database",
            "engine",
            "language",
            "system",
            "tool",
            "server",
            "implementation",
            "platform",
            "code",
        ],
    ),
    (
        "biology",
        [
            "topic:bioinformatics stars:>300",
            "topic:genomics stars:>300",
            "topic:systems-biology stars:>100",
            "topic:structural-biology",
        ],
        10,
        ["sequence analysis", "genome assembly", "pathway modelling"],
        ["*.py", "*.ipynb", "*.md"],
        ["bio", "genom", "sequence", "protein", "cell", "dna", "rna", "gene", "molecular", "omics"],
    ),
    (
        "cyber_osint",
        [
            "topic:osint stars:>300",
            "topic:cybersecurity stars:>3000",
            "topic:reverse-engineering stars:>500",
            "topic:threat-intelligence",
        ],
        10,
        ["indicator triage", "attack-surface mapping", "defensive tooling"],
        ["*.py", "*.md", "*.yara"],
        [
            "security",
            "osint",
            "threat",
            "vulnerab",
            "malware",
            "forensic",
            "pentest",
            "reverse",
            "exploit",
            "intelligence",
            "audit",
            "attack",
            "defen",
        ],
    ),
    (
        "physics",
        [
            "topic:physics-simulation stars:>200",
            "topic:computational-physics stars:>100",
            "topic:astrophysics stars:>300",
            "topic:quantum-physics stars:>100",
        ],
        10,
        ["numerical integration", "conservation laws", "N-body dynamics"],
        ["*.py", "*.cpp", "*.md"],
        [
            "physic",
            "simulat",
            "dynam",
            "quantum",
            "astro",
            "particle",
            "fluid",
            "mechanic",
            "n-body",
            "relativ",
            "cosmolog",
            "finite element",
        ],
    ),
    (
        "chemistry",
        [
            "topic:cheminformatics stars:>200",
            "topic:computational-chemistry stars:>100",
            "topic:molecular-dynamics stars:>100",
            "topic:chemistry stars:>200",
        ],
        10,
        ["reaction kinetics", "molecular graphs", "stoichiometry"],
        ["*.py", "*.md", "*.xyz"],
        ["chem", "molecul", "reaction", "atom", "crystal", "dft", "kinetic", "force field", "compound"],
    ),
    (
        "new_life",
        [
            "topic:synthetic-biology stars:>50",
            "topic:artificial-life stars:>50",
            "topic:cellular-automata stars:>100",
            "topic:astrobiology",
            "topic:origin-of-life",
        ],
        10,
        ["open problems in abiogenesis", "self-replication", "open-ended evolution"],
        ["*.py", "*.md", "*.ipynb"],
        [
            "life",
            "evol",
            "cellular",
            "self-replic",
            "origin",
            "abiogenesis",
            "automat",
            "artificial",
            "astrobiology",
            "agent",
            "emergen",
            "synthetic biology",
        ],
    ),
    (
        "ai_ml",
        [
            "topic:reinforcement-learning stars:>2000",
            "topic:large-language-models stars:>2000",
            "topic:deep-learning stars:>5000",
            "topic:machine-learning stars:>10000",
        ],
        10,
        ["representation learning", "policy optimisation", "evaluation harnesses"],
        ["*.py", "*.md"],
        [
            "learning",
            "neural",
            "model",
            "transformer",
            "inference",
            "training",
            "llm",
            "deep",
            "diffusion",
            "gradient",
            "agent",
            "machine learning",
        ],
    ),
    (
        "radio_frequency",
        [
            "topic:software-defined-radio stars:>200",
            "topic:gnuradio",
            "topic:signal-processing stars:>500",
            "topic:radio stars:>100",
        ],
        10,
        ["IQ sampling", "modulation/demodulation", "spectrum analysis"],
        ["*.py", "*.cpp", "*.md"],
        [
            "radio",
            "sdr",
            "signal",
            "spectrum",
            "antenna",
            "wireless",
            "modulat",
            "rf ",
            "frequency",
            "fourier",
            "wave",
            "radar",
            "iq ",
        ],
    ),
    (
        "math_synthesis",
        [
            "topic:theorem-proving stars:>200",
            "topic:computer-algebra stars:>100",
            "topic:proof-assistant stars:>100",
            "topic:symbolic-mathematics",
        ],
        10,
        ["formal proof", "symbolic identities", "cross-epoch formalisation"],
        ["*.py", "*.lean", "*.md"],
        [
            "math",
            "theorem",
            "proof",
            "algebra",
            "symbolic",
            "formal",
            "lean",
            "category",
            "logic",
            "geometry",
            "number theory",
            "coq",
            "prover",
        ],
    ),
]

NOISE_NAMES = (
    "awesome",
    "course",
    "tutorial",
    "beginner",
    "roadmap",
    "interview",
    "books",
    "cheatsheet",
    "resources",
    "prompts.chat",
    "worldmonitor",
    "public-apis",
    "list",
    "curated",
    "collections",
    "notes",
    "examples",
    "cs-video",
)

# Topic search is noisy: a high-star repo can mention "signal" or "formal" in
# its README without being a source codebase for that track. These slots are
# pinned to well-known, *verified* domain repositories. Metadata is resolved
# from the core repository API, so a rename or transfer is caught at build time.
PINNED: dict[str, str] = {
    "coding-08": "psf/requests",
    "coding-10": "rust-lang/rust",
    "coding-13": "pytest-dev/pytest",
    "coding-16": "pandas-dev/pandas",
    "coding-17": "ray-project/ray",
    "coding-21": "numpy/numpy",
    "coding-26": "django/django",
    "biology-01": "samtools/samtools",
    "biology-09": "broadinstitute/gatk",
    "cyber_osint-03": "mitre-attack/attack-stix-data",
    "cyber_osint-05": "VirusTotal/yara",
    "cyber_osint-07": "zaproxy/zaproxy",
    "cyber_osint-09": "rapid7/metasploit-framework",
    "chemistry-04": "rdkit/rdkit",
    "new_life-08": "The-Powder-Toy/The-Powder-Toy",
    "new_life-10": "mxgmn/MarkovJunior",
    "ai_ml-05": "openai/gym",
    "ai_ml-08": "keras-team/keras",
    "ai_ml-09": "Lightning-AI/pytorch-lightning",
    "radio_frequency-05": "daniestevez/gr-satellites",
    "math_synthesis-01": "leanprover/lean4",
    "math_synthesis-06": "leanprover-community/mathlib4",
    "math_synthesis-07": "gap-system/gap",
    "math_synthesis-08": "flintlib/flint2",
    "math_synthesis-09": "sagemath/sage",
}


def repo_metadata(full_name: str) -> dict:
    """Resolve a pinned repo via the core API (separate, higher rate limit)."""
    proc = subprocess.run(["gh", "api", f"repos/{full_name}"], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"pinned repo {full_name!r} not resolvable: {proc.stderr[:200]}")
    return json.loads(proc.stdout)


def apply_pins(manifest: dict) -> dict:
    """Replace noisy search hits with verified repositories, keeping the shape."""
    by_id = {r["id"]: r for r in manifest["repositories"]}
    for entry_id, full_name in PINNED.items():
        entry = by_id.get(entry_id)
        if entry is None:
            raise RuntimeError(f"pin target {entry_id} missing from manifest")
        meta = repo_metadata(full_name)
        entry["repo"] = meta["full_name"]
        entry["url"] = meta.get("html_url")
        entry["description"] = (meta.get("description") or "")[:300]
        entry["stars"] = int(meta.get("stargazers_count", 0))
        entry["language"] = meta.get("language") or "mixed"
        license_info = meta.get("license")
        entry["license"] = license_info.get("spdx_id") if isinstance(license_info, dict) else None
        entry["topics"] = (meta.get("topics") or [])[:8]
        entry["pinned"] = True
    return manifest


def search(query: str, per_page: int = 40) -> list[dict]:
    """One GitHub repository search; failures are reported and skipped."""
    url = (
        (f"/search/repositories?q={query}&sort=stars&order=desc&per_page={per_page}")
        .replace(" ", "%20")
        .replace(">", "%3E")
    )
    proc = subprocess.run(
        ["gh", "api", "-H", "Accept: application/vnd.github+json", url],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(f"[warn] query failed: {query}: {proc.stderr[:200]}", file=sys.stderr)
        return []
    try:
        return json.loads(proc.stdout).get("items", [])
    except json.JSONDecodeError as exc:
        print(f"[warn] bad JSON for {query}: {exc}", file=sys.stderr)
        return []


def _relevant(repo: dict, keywords: tuple[str, ...] | list[str]) -> bool:
    name = (repo.get("full_name") or "").lower()
    if any(noise in name for noise in NOISE_NAMES):
        return False
    if repo.get("archived") or repo.get("fork"):
        return False
    text = f"{name} {repo.get('description') or ''}".lower()
    return any(word in text for word in keywords)


def build() -> dict:
    seen: set[str] = set()
    entries: list[dict] = []
    for track, queries, target, objectives, patterns, keywords in TRACKS:
        pool: list[dict] = []
        for query in queries:
            pool.extend(search(query))
            time.sleep(0.4)
        pool.sort(key=lambda r: (-int(r.get("stargazers_count", 0)), r.get("full_name", "")))
        picked: list[dict] = []
        for repo in pool:
            name = repo.get("full_name")
            if not name or name in seen or not _relevant(repo, keywords):
                continue
            seen.add(name)
            picked.append(repo)
            if len(picked) >= target:
                break
        if len(picked) < target:
            raise RuntimeError(f"track {track!r} found only {len(picked)}/{target} relevant repos")
        print(f"{track:16s} {len(picked):3d}/{target} (from {len(pool)} hits)")
        for rank, repo in enumerate(picked, 1):
            license_info = repo.get("license")
            entries.append(
                {
                    "id": f"{track}-{rank:02d}",
                    "track": track,
                    "repo": repo["full_name"],
                    "url": repo.get("html_url"),
                    "description": (repo.get("description") or "")[:300],
                    "stars": int(repo.get("stargazers_count", 0)),
                    "language": repo.get("language") or "mixed",
                    "license": license_info.get("spdx_id") if isinstance(license_info, dict) else None,
                    "topics": (repo.get("topics") or [])[:8],
                    "learning_objectives": objectives,
                    "ingest_patterns": patterns,
                    "difficulty": "advanced" if rank <= target // 2 else "research",
                    "mode": "passive-indexing",
                    "phase": "pre_board",
                }
            )
    if len(entries) != 110:
        raise RuntimeError(f"expected 110 repositories, built {len(entries)}")
    return {
        "schema_version": 1,
        "title": "NEXUS 110-repository multi-domain curriculum",
        "generated_by": "scripts/build_curriculum.py (GitHub repository search API)",
        "targets": {
            "coding": 30,
            "biology": 10,
            "cyber_osint": 10,
            "physics": 10,
            "chemistry": 10,
            "new_life": 10,
            "ai_ml": 10,
            "radio_frequency": 10,
            "math_synthesis": 10,
        },
        "repositories": entries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(REPO_ROOT / "data/curriculum/repositories.json"))
    parser.add_argument(
        "--curate-only",
        action="store_true",
        help="re-apply the pinned corrections to an existing manifest without re-running search",
    )
    args = parser.parse_args()
    out = Path(args.output)
    if args.curate_only:
        manifest = apply_pins(json.loads(out.read_text(encoding="utf-8")))
    else:
        manifest = apply_pins(build())
    out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(manifest['repositories'])} repositories to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
