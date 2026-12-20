"""Resolve which SearXNG instances the ``web_search`` chain should try.

Why this module exists
----------------------
``SEARXNG_URL`` is read from the *ambient* process environment first, because
``di/container.py`` loads ``.env`` with ``override=False`` on purpose - a
deployment must be able to win over the file. The side effect is that a stale
value left behind in a long-lived shell silently out-ranks the project's own
``.env``.

That is exactly how search dies: the stale value points at a public mirror,
the mirror answers HTTP 429, and because an instance is "configured" the chain
gives up instead of trying anything else. One stale variable takes the whole
search capability down.

A stale value must not be able to do that. So instead of reading a single
instance, the resolver collects *every* operator-declared instance - the
ambient environment and the project's ``.env`` - and ranks them:

1. **operator-private instances** (anything that is not a known public mirror),
   ambient first so a deployment still wins, then the one declared in ``.env``;
2. **public mirrors**, last.

A private, self-hosted instance is therefore always preferred, and a stale
ambient public URL only ever costs one fallback attempt instead of the whole
capability.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

# Public SearXNG mirrors. They serve CAPTCHA challenges and rate-limit hard,
# so they are the last resort - never ahead of an operator's own instance.
PUBLIC_SEARXNG_INSTANCES = [
    "https://searx.be",
    "https://search.bus-hit.me",
    "https://searx.tiekoetter.com",
    "https://search.projectsegfau.lt",
    "https://searx.space",
]

_URL_VARS = ("SEARXNG_URL", "NEXUS_SEARXNG_URL")
_API_KEY_VARS = ("SEARXNG_API_KEY", "NEXUS_SEARXNG_API_KEY")

PRIVATE = "private"
PUBLIC = "public"


@dataclass(frozen=True)
class SearxngInstance:
    """One candidate SearXNG endpoint and how much it is trusted."""

    url: str
    api_key: str | None = None
    kind: str = PRIVATE

    @property
    def allow_local(self) -> bool:
        """Private instances may live on localhost or the LAN - trust the operator.

        Public mirrors keep the SSRF guard active.
        """
        return self.kind == PRIVATE


def repo_env_path() -> Path | None:
    """Path to the project's ``.env`` file, if this checkout has one.

    ``src/nexus/infrastructure/adapters/execution/searxng_instances.py`` -> the
    repository root is five levels up. Installed wheels have no ``.env``, which
    is fine: deployments set the environment instead.
    """
    candidate = Path(__file__).resolve().parents[5] / ".env"
    return candidate if candidate.is_file() else None


@lru_cache(maxsize=4)
def _read_env_file(path: str) -> dict[str, str | None]:
    """Parse one ``.env`` file into a plain mapping (cached per path)."""
    try:
        from dotenv import dotenv_values

        return {k: v for k, v in dotenv_values(path).items() if v is not None}
    except Exception:
        return {}


def file_env_values() -> dict[str, str | None]:
    """The values declared in the project's ``.env`` (empty when there is none)."""
    path = repo_env_path()
    if path is None:
        return {}
    return _read_env_file(str(path))


def _first(values: Mapping[str, str | None], *names: str) -> str | None:
    for name in names:
        value = values.get(name)
        if value and value.strip():
            return value.strip()
    return None


def _normalize(url: str) -> str:
    """Normalize a URL for comparison: host + path, no scheme, no trailing slash."""
    parts = urlsplit(url if "//" in url else f"//{url}")
    host = parts.netloc.lower()
    path = parts.path.rstrip("/")
    return f"{host}{path}"


def is_public_mirror(url: str) -> bool:
    """Whether ``url`` is one of the known public mirrors."""
    target = _normalize(url)
    return any(_normalize(mirror) == target for mirror in PUBLIC_SEARXNG_INSTANCES)


def resolve_instances(
    env: Mapping[str, str | None] | None = None,
    file_env: Mapping[str, str | None] | None = None,
) -> list[SearxngInstance]:
    """Return the ordered SearXNG candidates to try.

    Private operator instances come first (ambient before ``.env`` so a
    deployment still wins), public mirrors last. The list is deduplicated by
    host + path, so the same instance declared twice is only tried once.
    """
    environ: Mapping[str, str | None] = os.environ if env is None else env
    declared: Mapping[str, str | None] = file_env_values() if file_env is None else file_env

    ambient_url = _first(environ, *_URL_VARS)
    ambient_key = _first(environ, *_API_KEY_VARS)
    file_url = _first(declared, *_URL_VARS)
    file_key = _first(declared, *_API_KEY_VARS)

    instances: list[SearxngInstance] = []
    seen: set[str] = set()

    def add(url: str | None, api_key: str | None, kind: str) -> None:
        if not url:
            return
        normalized = _normalize(url)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        instances.append(SearxngInstance(url=url.strip(), api_key=api_key or None, kind=kind))

    # 1. Operator-private instances. The ambient value is the deployment's
    #    choice, so it goes first; the project's .env is the local operator's.
    for url, api_key in ((ambient_url, ambient_key), (file_url, file_key)):
        if url and not is_public_mirror(url):
            add(url, api_key or file_key, PRIVATE)

    # 2. Public mirrors, with the ambient one ahead of the hard-coded list.
    if ambient_url and is_public_mirror(ambient_url):
        add(ambient_url, ambient_key, PUBLIC)
    for mirror in PUBLIC_SEARXNG_INSTANCES:
        add(mirror, None, PUBLIC)

    return instances


def private_instances(
    env: Mapping[str, str | None] | None = None,
    file_env: Mapping[str, str | None] | None = None,
) -> list[SearxngInstance]:
    """Only the operator's own instances."""
    return [i for i in resolve_instances(env, file_env) if i.kind == PRIVATE]


def public_instances(
    env: Mapping[str, str | None] | None = None,
    file_env: Mapping[str, str | None] | None = None,
) -> list[SearxngInstance]:
    """Only the public mirrors."""
    return [i for i in resolve_instances(env, file_env) if i.kind == PUBLIC]
