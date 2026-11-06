"""Real-time defensive security / OSINT posture for the deep-audit bridge.

Everything here is *passive*: URL safety is checked locally with the existing
SSRF validator, secret configuration is reported as booleans (never values), and
no request is sent to the target. This is intentionally not an active scanner or
an offensive OSINT collector.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

from nexus.infrastructure.adapters.security.ssrf import validate_safe_url

REPO_ROOT = Path(__file__).resolve().parents[5]

# Presence-only checks: values are never read into a report.
WATCHED_ENV_VARS = (
    "NEXUS_API_KEY",
    "OPENAI_API_KEY",
    "NVIDIA_NIM_API_KEY",
    "NEO4J_PASSWORD",
    "QDRANT_API_KEY",
    "REDIS_PASSWORD",
    "NEXUS_REA_NODE",
)

OSINT_FRAMEWORK = {
    "posture": "defensive-passive",
    "network_calls": 0,
    "checks": [
        "url_ssrf_validation",
        "secret_presence_audit",
        "target_confinement",
        "read_only_static_review",
        "no_exploit_execution",
    ],
    "out_of_scope": ["active_scanning", "credential_collection", "deanonymisation"],
}


def _confined(target: str) -> tuple[bool, str]:
    candidate = Path(target)
    resolved = (candidate if candidate.is_absolute() else REPO_ROOT / candidate).resolve()
    try:
        return True, str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return False, "outside repository"


def inspect_target(target: str) -> dict:
    """Posture for one URL or local path, without contacting anything."""
    parsed = urlparse(target if "://" in target else "")
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        safe, reason = validate_safe_url(target)
        return {
            "kind": "url",
            "host": parsed.netloc,
            "scheme": parsed.scheme,
            "safe": safe,
            "reason": reason,
            "network_calls": 0,
            "note": "URL validated locally; no HTTP request was made.",
        }
    confined, detail = _confined(target)
    return {
        "kind": "path",
        "confined": confined,
        "detail": detail,
        "exists": (REPO_ROOT / detail).exists() if confined else False,
        "network_calls": 0,
        "note": "Local static review only; no file was modified.",
    }


def secret_posture() -> dict:
    """Booleans only - never the secret values themselves."""
    configured = sorted(name for name in WATCHED_ENV_VARS if os.environ.get(name))
    return {
        "configured": configured,
        "count": len(configured),
        "values_exposed": False,
        "recommendation": "Rotate any credential that has appeared in a log or diff.",
    }


def security_snapshot(target: str) -> dict:
    """Aggregate passive posture used by ``DeepAuditUseCase``."""
    posture = inspect_target(target)
    return {
        "framework": OSINT_FRAMEWORK,
        "target": posture,
        "secrets": secret_posture(),
        "monitoring": "on-demand (invoked by audit endpoint / heal loop)",
    }


class DefensiveSecurityMonitor:
    """Adapter satisfying the ``Monitor`` callable injected into the use case."""

    def posture(self, target: str) -> dict:
        return security_snapshot(target)

    async def posture_async(self, target: str) -> dict:
        return security_snapshot(target)

    def __call__(self, target: str) -> dict:
        return security_snapshot(target)
