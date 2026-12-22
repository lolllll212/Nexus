"""Capability Manifest schema & validator for synthesized tools (pure domain)."""

from __future__ import annotations

import fnmatch
import ipaddress
from dataclasses import dataclass, field
from typing import Any

_FORBIDDEN_GLOB_PATTERNS = (
    "**/.env",
    ".env",
    "*.env",
    "**/secrets/**",
    "**/*.pem",
    "**/*.key",
    "/etc/**",
    "C:\\Windows\\**",
)


@dataclass(frozen=True)
class CapabilityManifest:
    """Explicit least-privilege sandbox contract declared by every synthesized tool."""

    tool_name: str
    allowed_fs_globs: tuple[str, ...] = ()
    allowed_egress_domains: tuple[str, ...] = ()
    max_wall_ms: int = 5000
    max_memory_bytes: int = 128 * 1024 * 1024
    allow_subprocess: bool = False
    version: str = "1.0.0"
    metadata: dict[str, Any] = field(default_factory=dict)

    def permits_path(self, path: str) -> bool:
        normalized = path.replace("\\", "/")
        return any(fnmatch.fnmatch(normalized, g.replace("\\", "/")) for g in self.allowed_fs_globs)

    def permits_domain(self, domain: str) -> bool:
        host = domain.strip().lower().rstrip(".")
        if not host:
            return False
        for allowed in self.allowed_egress_domains:
            pat = allowed.strip().lower().rstrip(".")
            if host == pat or (pat.startswith("*.") and host.endswith(pat[1:])):
                return True
        return False

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "version": self.version,
            "allowed_fs_globs": list(self.allowed_fs_globs),
            "allowed_egress_domains": list(self.allowed_egress_domains),
            "max_wall_ms": self.max_wall_ms,
            "max_memory_bytes": self.max_memory_bytes,
            "allow_subprocess": self.allow_subprocess,
        }


def _is_raw_private_or_loopback_ip(domain: str) -> bool:
    try:
        ip = ipaddress.ip_address(domain.strip("[]"))
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified
    except ValueError:
        return False


def validate_manifest(manifest: CapabilityManifest) -> list[str]:
    """Validate a manifest against hard safety bounds. Empty list == valid."""
    issues: list[str] = []
    if not manifest.tool_name.strip():
        issues.append("tool_name must not be empty")
    if manifest.max_wall_ms <= 0 or manifest.max_wall_ms > 60_000:
        issues.append("max_wall_ms must be between 1 and 60000")
    if manifest.max_memory_bytes <= 0 or manifest.max_memory_bytes > 1024 * 1024 * 1024:
        issues.append("max_memory_bytes must be between 1 byte and 1 GiB")
    if manifest.allow_subprocess:
        issues.append("allow_subprocess is forbidden for synthesized capabilities")

    for glob in manifest.allowed_fs_globs:
        norm = glob.strip().replace("\\", "/")
        if norm in {"*", "**", "/", "/*", "C:/**"}:
            issues.append(f"Overly broad filesystem glob rejected: '{glob}'")
        lower = norm.lower()
        if any(tok in lower for tok in (".env", "id_rsa", ".pem", "secrets/", "/etc/")):
            issues.append(f"Sensitive filesystem glob rejected: '{glob}'")
        if norm in _FORBIDDEN_GLOB_PATTERNS:
            issues.append(f"Forbidden filesystem glob rejected: '{glob}'")

    for domain in manifest.allowed_egress_domains:
        host = domain.strip().lower()
        if host in {"*", "*.*", "localhost"} or _is_raw_private_or_loopback_ip(host):
            issues.append(f"Unsafe egress domain rejected: '{domain}'")
        if host.startswith("http://") or host.startswith("https://"):
            issues.append(f"Egress entry must be a bare hostname, not URL: '{domain}'")
    return issues
