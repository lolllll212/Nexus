"""Capability scopes - the coarse permission envelope an actor may operate in.

A scope answers one question: *what kind of effect may this actor cause, and
where?* Effects are deliberately coarse (``READ_ONLY``/``FS_WRITE``/``NET``/
``EXEC``) so the model survives new tools: a tool is classified once, and every
agent/plugin that holds the scope is gated by that classification.

Scopes compose by **intersection only**. :meth:`CapabilityScope.narrow` can
remove grants but never add them, which makes it safe to hand a narrowed view
to a sub-agent or a plugin: the child can never exceed the parent.

Path and host lists are glob patterns. An empty tuple denies that resource
class outright; the explicit ``"*"`` wildcard grants everything. Patterns are
matched on forward-slash-normalised, case-sensitive text so the same scope
behaves identically on every platform.

This module is pure domain: standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Effect(str, Enum):
    """A class of side effect a tool can cause."""

    READ_ONLY = "read_only"
    FS_WRITE = "fs_write"
    NET = "net"
    EXEC = "exec"


ALL_EFFECTS: frozenset[Effect] = frozenset(Effect)

_WILDCARD = "*"


class CapabilityEscalation(ValueError):
    """A request would grant more than the actor already holds."""


def _normalise_path(path: str) -> str:
    text = str(path).strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/") or "/"


def _normalise_host(host: str) -> str:
    return str(host).strip().lower().rstrip(".")


def _path_covers(parent: str, child: str) -> bool:
    """True when every path matched by ``child`` is also matched by ``parent``."""
    if parent == _WILDCARD:
        return True
    p, c = _normalise_path(parent), _normalise_path(child)
    if p == c:
        return True
    if p.endswith("/**"):
        base = p[:-3]
        return c == base or c.startswith(base + "/")
    if p.endswith("*"):
        return c.startswith(p[:-1])
    return False


def _host_covers(parent: str, child: str) -> bool:
    """True when ``parent`` admits every host admitted by ``child``."""
    if parent == _WILDCARD:
        return True
    p, c = _normalise_host(parent), _normalise_host(child)
    if p == c:
        return True
    if p.startswith("*."):
        return c.endswith(p[1:]) or c == p[2:]
    return False


def _covers_any(parents: tuple[str, ...], child: str, covers) -> bool:
    return any(covers(parent, child) for parent in parents)


def _intersect(left: tuple[str, ...], right: tuple[str, ...], covers, normalise) -> tuple[str, ...]:
    """Keep only patterns admitted by both sides, preferring the narrower one."""
    kept: list[str] = []
    for pattern in left:
        if _covers_any(right, pattern, covers):
            kept.append(normalise(pattern))
    for pattern in right:
        if _covers_any(left, pattern, covers) and normalise(pattern) not in kept:
            kept.append(normalise(pattern))
    return tuple(kept)


@dataclass(frozen=True)
class CapabilityScope:
    """An effect envelope with optional path and host bounds.

    ``CapabilityScope()`` is the full envelope (all effects, all paths, all
    hosts). Narrow it with :meth:`narrow` or one of the class helpers before
    handing it to an actor that should not hold the full envelope.
    """

    effects: frozenset[Effect] = field(default_factory=lambda: ALL_EFFECTS)
    read_paths: tuple[str, ...] = (_WILDCARD,)
    write_paths: tuple[str, ...] = (_WILDCARD,)
    net_hosts: tuple[str, ...] = (_WILDCARD,)

    # ---- constructors ------------------------------------------------- #

    @classmethod
    def unrestricted(cls) -> CapabilityScope:
        return cls()

    @classmethod
    def read_only(cls) -> CapabilityScope:
        """Read every path, write nothing, no network, no code execution."""
        return cls(
            effects=frozenset({Effect.READ_ONLY}),
            write_paths=(),
            net_hosts=(),
        )

    @classmethod
    def none(cls) -> CapabilityScope:
        """Deny everything - the starting point for an unknown plugin."""
        return cls(effects=frozenset(), read_paths=(), write_paths=(), net_hosts=())

    @classmethod
    def workspace(cls, root: str, effects: frozenset[Effect] | None = None) -> CapabilityScope:
        """Confine filesystem effects to one directory tree."""
        pattern = f"{_normalise_path(root)}/**"
        return cls(
            effects=ALL_EFFECTS if effects is None else effects,
            read_paths=(pattern,),
            write_paths=(pattern,),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CapabilityScope | None:
        if not data:
            return None
        raw_effects = data.get("effects")
        effects = (
            ALL_EFFECTS if raw_effects is None else frozenset(Effect(str(value)) for value in raw_effects)
        )
        return cls(
            effects=effects,
            read_paths=_tuple_or_wildcard(data.get("read_paths")),
            write_paths=_tuple_or_wildcard(data.get("write_paths")),
            net_hosts=_tuple_or_wildcard(data.get("net_hosts")),
        )

    # ---- serialisation ------------------------------------------------- #

    def to_dict(self) -> dict[str, Any]:
        return {
            "effects": sorted(effect.value for effect in self.effects),
            "read_paths": list(self.read_paths),
            "write_paths": list(self.write_paths),
            "net_hosts": list(self.net_hosts),
        }

    # ---- checks -------------------------------------------------------- #

    def allows_effect(self, effect: Effect) -> bool:
        return effect in self.effects

    def allows_read(self, path: str) -> bool:
        return _covers_any(self.read_paths, path, _path_covers)

    def allows_write(self, path: str) -> bool:
        return Effect.FS_WRITE in self.effects and _covers_any(self.write_paths, path, _path_covers)

    def allows_host(self, host: str) -> bool:
        return Effect.NET in self.effects and _covers_any(self.net_hosts, host, _host_covers)

    def permits(
        self,
        effect: Effect,
        *,
        path: str | None = None,
        host: str | None = None,
    ) -> bool:
        """Check one concrete effect, optionally bounded to a path or host."""
        if effect not in self.effects:
            return False
        if path is not None:
            if effect is Effect.FS_WRITE and not self.allows_write(path):
                return False
            if effect is Effect.READ_ONLY and not self.allows_read(path):
                return False
        if host is not None and not self.allows_host(host):
            return False
        return True

    # ---- composition --------------------------------------------------- #

    def narrow(self, other: CapabilityScope) -> CapabilityScope:
        """Return the intersection of two scopes (never wider than either)."""
        return CapabilityScope(
            effects=self.effects & other.effects,
            read_paths=_intersect(self.read_paths, other.read_paths, _path_covers, _normalise_path),
            write_paths=_intersect(self.write_paths, other.write_paths, _path_covers, _normalise_path),
            net_hosts=_intersect(self.net_hosts, other.net_hosts, _host_covers, _normalise_host),
        )

    def is_subset_of(self, other: CapabilityScope) -> bool:
        """True when this scope grants nothing ``other`` does not already grant."""
        if not self.effects <= other.effects:
            return False
        for mine, theirs, covers, normalise in (
            (self.read_paths, other.read_paths, _path_covers, _normalise_path),
            (self.write_paths, other.write_paths, _path_covers, _normalise_path),
            (self.net_hosts, other.net_hosts, _host_covers, _normalise_host),
        ):
            if any(not _covers_any(theirs, normalise(pattern), covers) for pattern in mine):
                return False
        return True

    def require_within(self, parent: CapabilityScope) -> CapabilityScope:
        """Raise :class:`CapabilityEscalation` unless this scope fits in ``parent``."""
        if not self.is_subset_of(parent):
            raise CapabilityEscalation("capability scope exceeds the parent envelope")
        return self


def _tuple_or_wildcard(value: Any) -> tuple[str, ...]:
    if value is None:
        return (_WILDCARD,)
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)
