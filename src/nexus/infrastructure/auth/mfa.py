"""
Multi-Factor Authentication Service.

Supports TOTP (Google Authenticator, Authy) and backup codes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import time
from dataclasses import dataclass
from typing import Any

import qrcode
from PIL import Image

from nexus.infrastructure.auth.password import hash_password, verify_password


@dataclass(frozen=True, slots=True)
class MFASetupResult:
    """Result of MFA setup."""

    secret: str
    qr_code_base64: str
    backup_codes: list[str]


@dataclass(frozen=True, slots=True)
class MFAVerificationResult:
    """Result of MFA verification."""

    success: bool
    backup_code_used: bool = False
    remaining_backup_codes: int = 0


class TOTPService:
    """Time-based One-Time Password service (RFC 6238)."""

    def __init__(
        self,
        issuer: str = "Nexus",
        digits: int = 6,
        period: int = 30,
        algorithm: str = "SHA1",
    ):
        self.issuer = issuer
        self.digits = digits
        self.period = period
        self.algorithm = algorithm

    def generate_secret(self, length: int = 20) -> str:
        """Generate a random base32 secret."""
        return base64.b32encode(secrets.token_bytes(length)).decode().rstrip("=")

    def generate_backup_codes(self, count: int = 10, length: int = 8) -> list[str]:
        """Generate backup codes."""
        return [secrets.token_hex(length // 2).upper() for _ in range(count)]

    def get_current_counter(self) -> int:
        """Get current time counter."""
        return int(time.time()) // self.period

    def generate_totp(self, secret: str, counter: int | None = None) -> str:
        """Generate TOTP code for given secret and counter."""
        if counter is None:
            counter = self.get_current_counter()

        # Decode base32 secret
        key = base64.b32decode(secret.upper() + "=" * ((8 - len(secret) % 8) % 8))

        # Create HMAC
        counter_bytes = counter.to_bytes(8, "big")
        if self.algorithm == "SHA1":
            mac = hmac.new(key, counter_bytes, hashlib.sha1).digest()
        elif self.algorithm == "SHA256":
            mac = hmac.new(key, counter_bytes, hashlib.sha256).digest()
        elif self.algorithm == "SHA512":
            mac = hmac.new(key, counter_bytes, hashlib.sha512).digest()
        else:
            raise ValueError(f"Unsupported algorithm: {self.algorithm}")

        # Dynamic truncation
        offset = mac[-1] & 0x0F
        code = (
            ((mac[offset] & 0x7F) << 24)
            | ((mac[offset + 1] & 0xFF) << 16)
            | ((mac[offset + 2] & 0xFF) << 8)
            | (mac[offset + 3] & 0xFF)
        )

        # Modulo 10^digits
        return str(code % (10**self.digits)).zfill(self.digits)

    def verify_totp(self, secret: str, code: str, window: int = 1) -> bool:
        """Verify TOTP code with time window."""
        counter = self.get_current_counter()
        for i in range(-window, window + 1):
            expected = self.generate_totp(secret, counter + i)
            if hmac.compare_digest(expected, code):
                return True
        return False

    def get_provisioning_uri(self, secret: str, account_name: str) -> str:
        """Get otpauth:// URI for QR code."""
        return (
            f"otpauth://totp/{self.issuer}:{account_name}"
            f"?secret={secret}&issuer={self.issuer}"
            f"&algorithm={self.algorithm}&digits={self.digits}&period={self.period}"
        )

    def generate_qr_code(self, uri: str) -> str:
        """Generate QR code as base64 PNG."""
        qr = qrcode.QRCode(version=1, box_size=10, border=4)
        qr.add_data(uri)
        qr.make(fit=True)

        img = qr.make_image(fill_color="black", back_color="white")
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode()


class MFAService:
    """Multi-factor authentication service."""

    def __init__(self, totp_service: TOTPService | None = None):
        self.totp = totp_service or TOTPService()

    def setup_totp(self, user_id: str, email: str) -> MFASetupResult:
        """Set up TOTP for a user."""
        secret = self.totp.generate_secret()
        backup_codes = self.totp.generate_backup_codes()

        # Hash backup codes for storage
        hashed_backup_codes = [hash_password(code) for code in backup_codes]

        uri = self.totp.get_provisioning_uri(secret, email)
        qr_code = self.totp.generate_qr_code(uri)

        return MFASetupResult(
            secret=secret,
            qr_code_base64=qr_code,
            backup_codes=backup_codes,  # Return plaintext only once!
        )

    def verify_totp(self, secret: str, code: str) -> MFAVerificationResult:
        """Verify TOTP code."""
        success = self.totp.verify_totp(secret, code)
        return MFAVerificationResult(success=success)

    def verify_backup_code(self, hashed_codes: list[str], code: str) -> MFAVerificationResult:
        """Verify and consume a backup code."""
        for i, hashed in enumerate(hashed_codes):
            if verify_password(hashed, code):
                # Remove used code
                remaining = [h for j, h in enumerate(hashed_codes) if j != i]
                return MFAVerificationResult(
                    success=True,
                    backup_code_used=True,
                    remaining_backup_codes=len(remaining),
                )
        return MFAVerificationResult(success=False)

    def regenerate_backup_codes(self, count: int = 10) -> tuple[list[str], list[str]]:
        """Generate new backup codes (plaintext and hashed)."""
        plain = self.totp.generate_backup_codes(count)
        hashed = [hash_password(code) for code in plain]
        return plain, hashed