"""SecretStore adapters - environment, JSON file, and chained composition.

Production hardening: the composition root resolves secrets through a store
instead of business code reading process env directly. Swap the backend by
changing NEXUS_SECRET_BACKEND (env | json:<path> | vault[:<mount/path>]).
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from nexus.domain.ports.secrets import SecretStore

logger = logging.getLogger(__name__)


class EnvSecretStore(SecretStore):
    """Reads secrets from the process environment."""

    def get(self, name: str) -> str | None:
        return os.getenv(name)


class JsonFileSecretStore(SecretStore):
    """Reads secrets from a JSON file, falling back to env."""

    def __init__(self, path: str) -> None:
        self._data: dict[str, str] = {}
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
            if isinstance(parsed, dict):
                self._data = {str(k): str(v) for k, v in parsed.items()}

    def get(self, name: str) -> str | None:
        value = self._data.get(name)
        if value is not None:
            return value
        return os.getenv(name)


class VaultSecretStore(SecretStore):
    """Reads secrets from HashiCorp Vault KV v2 HTTP API with a bounded cache."""

    def __init__(
        self,
        addr: str | None = None,
        token: str | None = None,
        secret_path: str | None = None,
        *,
        cache_ttl_seconds: float = 300.0,
        timeout_seconds: float = 5.0,
        fallback_to_env: bool = True,
        opener: Callable[[urllib.request.Request, float], Any] | None = None,
    ) -> None:
        self._addr = (addr or os.getenv("VAULT_ADDR", "")).rstrip("/")
        self._token = token if token is not None else self._read_token()
        raw_path = secret_path or os.getenv("NEXUS_VAULT_SECRET_PATH", "secret/data/nexus")
        self._secret_path = raw_path.strip("/")
        self._cache_ttl = max(0.0, float(cache_ttl_seconds))
        self._timeout = max(0.5, float(timeout_seconds))
        self._fallback_to_env = fallback_to_env
        self._opener = opener
        self._cache: dict[str, str] | None = None
        self._cache_loaded_at: float = 0.0

    @staticmethod
    def _read_token() -> str:
        env_token = os.getenv("VAULT_TOKEN", "").strip()
        if env_token:
            return env_token
        token_file = os.getenv("VAULT_TOKEN_FILE", "").strip()
        if token_file and os.path.isfile(token_file):
            try:
                with open(token_file, "r", encoding="utf-8") as fh:
                    return fh.read().strip()
            except OSError:
                logger.warning("Failed to read VAULT_TOKEN_FILE=%s", token_file)
        return ""

    def _load_bundle(self) -> dict[str, str]:
        now = time.monotonic()
        if self._cache is not None and (now - self._cache_loaded_at) < self._cache_ttl:
            return self._cache
        if not self._addr or not self._token:
            return {}
        url = f"{self._addr}/v1/{self._secret_path}"
        req = urllib.request.Request(
            url,
            headers={"X-Vault-Token": self._token, "Accept": "application/json"},
            method="GET",
        )
        try:
            if self._opener is not None:
                raw = self._opener(req, self._timeout)
            else:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # nosec B310
                    raw = resp.read()
            body = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
            data = body.get("data", {})
            # KV v2 nests key/value pairs inside data.data; KV v1 stores them in data.
            nested = data.get("data") if isinstance(data, dict) else None
            mapping = nested if isinstance(nested, dict) else (data if isinstance(data, dict) else {})
            self._cache = {str(k): str(v) for k, v in mapping.items()}
            self._cache_loaded_at = now
            return self._cache
        except (OSError, ValueError, urllib.error.URLError) as exc:
            logger.warning("Vault secret fetch failed for %s: %s", self._secret_path, exc)
            return self._cache or {}

    def get(self, name: str) -> str | None:
        value = self._load_bundle().get(name)
        if value is not None:
            return value
        if self._fallback_to_env:
            return os.getenv(name)
        return None


class ChainedSecretStore(SecretStore):
    """Tries each store in order; returns the first configured value."""

    def __init__(self, stores: list[SecretStore]) -> None:
        self._stores = stores

    def get(self, name: str) -> str | None:
        for store in self._stores:
            value = store.get(name)
            if value is not None:
                return value
        return None
