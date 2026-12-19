"""
Password Hashing Utilities.

Enterprise-grade password hashing with Argon2id.
"""

from __future__ import annotations

import secrets
from typing import Any

import argon2
from argon2 import PasswordHasher


class PasswordManager:
    """Password hashing and verification using Argon2id."""

    def __init__(
        self,
        time_cost: int = 3,
        memory_cost: int = 65536,  # 64 MB
        parallelism: int = 4,
        hash_len: int = 32,
        salt_len: int = 16,
    ):
        self.ph = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            hash_len=hash_len,
            salt_len=salt_len,
        )

    def hash(self, password: str) -> str:
        """Hash a password."""
        return self.ph.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        """Verify a password against its hash."""
        try:
            return self.ph.verify(password_hash, password)
        except argon2.exceptions.VerificationError:
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        """Check if hash needs to be updated to current parameters."""
        try:
            return self.ph.check_needs_rehash(password_hash)
        except Exception:
            return True

    def generate_password(self, length: int = 16) -> str:
        """Generate a secure random password."""
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*"
        return "".join(secrets.choice(alphabet) for _ in range(length))


# Global instance
_password_manager: PasswordManager | None = None


def get_password_manager() -> PasswordManager:
    """Get global password manager instance."""
    global _password_manager
    if _password_manager is None:
        _password_manager = PasswordManager()
    return _password_manager


def hash_password(password: str) -> str:
    """Hash a password."""
    return get_password_manager().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password."""
    return get_password_manager().verify(password_hash, password)


def check_password_strength(password: str) -> dict[str, Any]:
    """Check password strength and return feedback."""
    issues = []
    score = 0

    if len(password) < 12:
        issues.append("Password should be at least 12 characters")
    else:
        score += 1

    if not any(c.islower() for c in password):
        issues.append("Password should contain lowercase letters")
    else:
        score += 1

    if not any(c.isupper() for c in password):
        issues.append("Password should contain uppercase letters")
    else:
        score += 1

    if not any(c.isdigit() for c in password):
        issues.append("Password should contain numbers")
    else:
        score += 1

    if not any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in password):
        issues.append("Password should contain special characters")
    else:
        score += 1

    # Check for common patterns
    common_patterns = ["password", "123456", "qwerty", "admin", "nexus"]
    if any(pattern in password.lower() for pattern in common_patterns):
        issues.append("Password contains common patterns")
        score -= 1

    return {
        "score": max(0, min(5, score)),
        "strength": ["very weak", "weak", "fair", "good", "strong", "very strong"][min(5, max(0, score))],
        "issues": issues,
    }
