"""Canonical JSON for signed A2A documents (an RFC 8785 / JCS profile).

Two peers can only verify the same signature if they serialize the document
byte-for-byte identically. ``json.dumps`` is not that serializer: key order,
spacing and unicode escaping all vary between producers, so signing a card and
verifying it elsewhere would be luck rather than protocol.

This module implements the parts of JCS that A2A agent cards actually need:

* object keys sorted by code unit, emitted with no insignificant whitespace,
* strings escaped by the JSON rules, left unescaped otherwise
  (``ensure_ascii=False`` - the bytes are UTF-8),
* ``null``/``true``/``false`` and integer numbers verbatim,
* arrays and nested objects recursively.

Floats are **rejected**, not approximated. RFC 8785 mandates ECMAScript
``Number::toString`` semantics for doubles, which Python does not reproduce
exactly; silently emitting ``repr(float)`` would produce documents another
implementation cannot verify. Agent cards carry no fractional numbers, so the
honest option is to fail loudly at the boundary instead of shipping a subtly
non-interoperable canonicalizer.

The domain layer owns this because canonicalization is a protocol invariant,
not a transport detail: an HTTP adapter, a stdio adapter and a test must all
produce the very same bytes for the same card.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["canonical_json", "canonical_bytes", "CanonicalizationError"]


class CanonicalizationError(TypeError):
    """Raised when a value has no canonical form in this JCS profile."""


def canonical_json(value: Any) -> str:
    """Return the canonical JSON text for *value*."""
    return _canonical(value, path="$")


def canonical_bytes(value: Any) -> bytes:
    """Canonical UTF-8 bytes - exactly what a JWS signature covers."""
    return canonical_json(value).encode("utf-8")


def _canonical(value: Any, *, path: str) -> str:
    if value is None:
        return "null"
    # bool must precede int: bool is an int subclass, and ``True`` must never
    # be serialized as ``1``.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        raise CanonicalizationError(
            f"{path}: floats have no canonical form in this JCS profile; "
            "use an integer, a string, or a scaled integer instead"
        )
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        items = ",".join(_canonical(item, path=f"{path}[{index}]") for index, item in enumerate(value))
        return f"[{items}]"
    if isinstance(value, dict):
        keys = []
        for key in value:
            if not isinstance(key, str):
                raise CanonicalizationError(f"{path}: object keys must be strings, got {type(key).__name__}")
            keys.append(key)
        # RFC 8785 sorts members by UTF-16 code unit, not by code point: the
        # two orderings disagree once a key mixes a supplementary character
        # with U+E000..U+FFFF. Encoding to UTF-16BE makes a plain lexicographic
        # byte sort exactly the required code-unit sort.
        members = ",".join(
            f"{json.dumps(key, ensure_ascii=False)}:{_canonical(value[key], path=f'{path}.{key}')}"
            for key in sorted(keys, key=lambda name: name.encode("utf-16-be"))
        )
        return f"{{{members}}}"
    raise CanonicalizationError(f"{path}: unsupported type {type(value).__name__}")
