"""
JWT Token Service Implementation.

Enterprise-grade token management with RS256 signing.
"""

from __future__ import annotations

import logging
import os
import secrets
import time

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from nexus.domain.ports.auth import TokenPayload, TokenService

logger = logging.getLogger(__name__)


class JWTTokenService(TokenService):
    """JWT token service with RS256 asymmetric signing."""

    def __init__(
        self,
        private_key_pem: str | None = None,
        public_key_pem: str | None = None,
        algorithm: str = "RS256",
        access_token_ttl: int = 3600,  # 1 hour
        refresh_token_ttl: int = 604800,  # 7 days
        issuer: str = "nexus",
        audience: str = "nexus-api",
    ):
        self.algorithm = algorithm
        self.access_token_ttl = access_token_ttl
        self.refresh_token_ttl = refresh_token_ttl
        self.issuer = issuer
        self.audience = audience

        # Load or generate keys
        if private_key_pem and public_key_pem:
            self._private_key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
            self._public_key = serialization.load_pem_public_key(public_key_pem.encode())
        else:
            # Generate new key pair (for development only)
            self._private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            self._public_key = self._private_key.public_key()

        self._private_pem = self._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        self._public_pem = self._public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

    def create_access_token(self, payload: TokenPayload) -> str:
        """Create a short-lived access token."""
        now = int(time.time())
        claims = {
            "sub": payload.sub,
            "org_id": payload.org_id,
            "roles": payload.roles or {},
            "permissions": payload.permissions or [],
            "session_id": payload.session_id,
            "type": "access",
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.access_token_ttl,
        }
        return jwt.encode(claims, self._private_pem, algorithm=self.algorithm)

    def create_refresh_token(self, payload: TokenPayload) -> str:
        """Create a long-lived refresh token."""
        now = int(time.time())
        claims = {
            "sub": payload.sub,
            "org_id": payload.org_id,
            "session_id": payload.session_id,
            "type": "refresh",
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.refresh_token_ttl,
        }
        return jwt.encode(claims, self._private_pem, algorithm=self.algorithm)

    def decode_token(self, token: str) -> TokenPayload | None:
        """Decode and validate a token."""
        try:
            payload = jwt.decode(
                token,
                self._public_pem,
                algorithms=[self.algorithm],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub", "type"]},
            )
            return TokenPayload(
                sub=payload["sub"],
                org_id=payload.get("org_id"),
                roles=payload.get("roles", {}),
                permissions=payload.get("permissions", []),
                session_id=payload.get("session_id", ""),
                exp=payload["exp"],
                iat=payload["iat"],
                type=payload.get("type", "access"),
            )
        except jwt.PyJWTError:
            return None

    def verify_token(self, token: str) -> bool:
        """Verify token signature and expiration."""
        return self.decode_token(token) is not None

    def get_public_key_pem(self) -> str:
        """Get public key for external verification."""
        return self._public_pem

    def rotate_keys(self) -> tuple[str, str]:
        """Rotate key pair (call periodically)."""
        self._private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._public_key = self._private_key.public_key()
        self._private_pem = self._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        self._public_pem = self._public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        return self._private_pem, self._public_pem


class HS256TokenService(TokenService):
    """HS256 token service for simpler deployments."""

    def __init__(
        self,
        secret: str | None = None,
        algorithm: str = "HS256",
        access_token_ttl: int = 3600,
        refresh_token_ttl: int = 604800,
        issuer: str = "nexus",
        audience: str = "nexus-api",
    ):
        resolved = secret or os.getenv("NEXUS_JWT_SECRET")
        if not resolved:
            if os.getenv("NEXUS_ENV", "").lower() in {"prod", "production"}:
                raise ValueError("NEXUS_JWT_SECRET must be set in production environments")
            logger.warning("NEXUS_JWT_SECRET is unset; generating ephemeral process-local HS256 secret")
            resolved = secrets.token_urlsafe(32)
        self.secret = resolved
        self.algorithm = algorithm
        self.access_token_ttl = access_token_ttl
        self.refresh_token_ttl = refresh_token_ttl
        self.issuer = issuer
        self.audience = audience

    def create_access_token(self, payload: TokenPayload) -> str:
        now = int(time.time())
        claims = {
            "sub": payload.sub,
            "org_id": payload.org_id,
            "roles": payload.roles or {},
            "permissions": payload.permissions or [],
            "session_id": payload.session_id,
            "type": "access",
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.access_token_ttl,
        }
        return jwt.encode(claims, self.secret, algorithm=self.algorithm)

    def create_refresh_token(self, payload: TokenPayload) -> str:
        now = int(time.time())
        claims = {
            "sub": payload.sub,
            "org_id": payload.org_id,
            "session_id": payload.session_id,
            "type": "refresh",
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.refresh_token_ttl,
        }
        return jwt.encode(claims, self.secret, algorithm=self.algorithm)

    def decode_token(self, token: str) -> TokenPayload | None:
        try:
            payload = jwt.decode(
                token,
                self.secret,
                algorithms=[self.algorithm],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub", "type"]},
            )
            return TokenPayload(
                sub=payload["sub"],
                org_id=payload.get("org_id"),
                roles=payload.get("roles", {}),
                permissions=payload.get("permissions", []),
                session_id=payload.get("session_id", ""),
                exp=payload["exp"],
                iat=payload["iat"],
                type=payload.get("type", "access"),
            )
        except jwt.PyJWTError:
            return None

    def verify_token(self, token: str) -> bool:
        return self.decode_token(token) is not None
