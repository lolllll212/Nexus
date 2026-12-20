"""Minimal JWS (RFC 7515) compact serialization with HS256.

A2A peers need to know that an agent card was produced by the operator they
trust, not by whoever answered the socket. Signing the card's canonical bytes
gives that guarantee without a public-key dependency: ``cryptography`` is not a
runtime dependency of this project, so the peer tier uses HMAC-SHA256 over a
shared cluster key distributed out of band.

The implementation is deliberately small and strict:

* compact serialization only (``header.payload.signature``),
* ``alg`` is pinned - a token claiming any other algorithm is rejected rather
  than negotiated, so an attacker cannot downgrade verification to ``none``,
* signatures are compared in constant time,
* the signing key must be at least 256 bits of entropy.

If asymmetric signatures are ever required, add a signer implementing the same
``alg``/``sign``/``verify`` surface; nothing else has to change.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re

__all__ = ["HS256Signer", "JWSError", "b64url_encode", "b64url_decode"]

_B64URL = re.compile(r"[A-Za-z0-9_-]*")


class JWSError(ValueError):
    """Raised for malformed tokens and failed verification."""


def b64url_encode(data: bytes) -> str:
    """Base64url without padding, as required by the compact serialization."""
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(text: str) -> bytes:
    """Inverse of :func:`b64url_encode`; padding is restored, never required."""
    if not isinstance(text, str):
        raise JWSError("base64url segment must be text")
    # urlsafe_b64decode silently discards characters outside the alphabet,
    # which would let a corrupted token verify against different bytes than it
    # displays. Reject them instead of normalizing them away.
    if not _B64URL.fullmatch(text):
        raise JWSError("invalid base64url character")
    padding = "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(text + padding)
    except (ValueError, TypeError) as exc:  # binascii.Error subclasses ValueError
        raise JWSError("invalid base64url segment") from exc


class HS256Signer:
    """Signs and verifies JWS compact tokens with a shared HMAC key."""

    alg = "HS256"

    def __init__(self, key: bytes, *, kid: str | None = None) -> None:
        if not isinstance(key, (bytes, bytearray)):
            raise TypeError("key must be bytes")
        if len(key) < 32:
            raise ValueError("HS256 keys need at least 32 bytes of entropy")
        self._key = bytes(key)
        self._kid = kid

    @property
    def kid(self) -> str | None:
        return self._kid

    def sign(self, payload: bytes) -> str:
        """Return the compact JWS for *payload* bytes."""
        if not isinstance(payload, (bytes, bytearray)):
            raise TypeError("payload must be bytes")
        header: dict[str, str] = {"alg": self.alg, "typ": "JWS"}
        if self._kid:
            header["kid"] = self._kid
        # The header is fixed by construction, so plain JSON with sorted keys
        # is canonical enough here; only the payload needs the JCS profile.
        encoded_header = b64url_encode(
            json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        signing_input = f"{encoded_header}.{b64url_encode(bytes(payload))}"
        signature = self._mac(signing_input.encode("ascii"))
        return f"{signing_input}.{b64url_encode(signature)}"

    def verify(self, token: str) -> bytes:
        """Return the payload of a valid token, or raise :class:`JWSError`.

        Any structural or cryptographic mismatch raises; callers never get a
        partially trusted payload back.
        """
        if not isinstance(token, str):
            raise JWSError("token must be text")
        parts = token.split(".")
        if len(parts) != 3:
            raise JWSError("compact JWS must have exactly three segments")
        encoded_header, encoded_payload, encoded_signature = parts
        if not all(parts):
            raise JWSError("compact JWS segments must not be empty")

        header = self._decode_header(encoded_header)
        if header.get("alg") != self.alg:
            raise JWSError(f"unexpected alg {header.get('alg')!r}")
        if header.get("typ") not in (None, "JWS"):
            raise JWSError(f"unexpected typ {header.get('typ')!r}")
        if self._kid and header.get("kid") not in (None, self._kid):
            raise JWSError("token was signed by a different key id")

        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        expected = self._mac(signing_input)
        if not hmac.compare_digest(expected, b64url_decode(encoded_signature)):
            raise JWSError("signature verification failed")
        return b64url_decode(encoded_payload)

    def _decode_header(self, encoded_header: str) -> dict:
        try:
            header = json.loads(b64url_decode(encoded_header))
        except (JWSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise JWSError("malformed JWS header") from exc
        if not isinstance(header, dict):
            raise JWSError("JWS header must be a JSON object")
        return header

    def _mac(self, signing_input: bytes) -> bytes:
        return hmac.new(self._key, signing_input, hashlib.sha256).digest()
