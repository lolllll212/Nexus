"""OpenAI-compatible embedding provider adapter (works with Ollama / LM Studio)."""

from __future__ import annotations

from typing import Any

from nexus.domain.ports.llm_provider import EmbeddingProvider


class OpenAIEmbedder(EmbeddingProvider):
    """Text embedding via an OpenAI-compatible embeddings API.

    `base_url` points at a local server (e.g. Ollama's `/v1`); when None the
    client talks to real OpenAI. `dimension` must match the served model -
    local embedding models like `nomic-embed-text` output 768 dims, not
    OpenAI's 1536, and Qdrant's collection is created from this value.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "text-embedding-3-large",
        dimension: int = 1536,
        base_url: str | None = None,
    ) -> None:
        # Local servers don't check the key; accept any value.
        self._api_key = api_key or "local-no-key"
        self._model = model
        self._dim = dimension
        self._base_url = base_url
        # One client per embedder: the embedding endpoint is called on every
        # recall, and a fresh TLS handshake each time dominated short turns.
        self._client_instance: Any | None = None

    @property
    def dimension(self) -> int:
        return self._dim

    def _client(self):
        from openai import AsyncOpenAI

        if self._client_instance is None:
            if self._base_url:
                self._client_instance = AsyncOpenAI(
                    api_key=self._api_key,
                    base_url=self._base_url,
                    timeout=10.0,
                    max_retries=0,
                )
            else:
                self._client_instance = AsyncOpenAI(
                    api_key=self._api_key, timeout=10.0, max_retries=0
                )
        return self._client_instance

    async def embed(self, text: str) -> list[float]:
        client = self._client()
        resp = await client.embeddings.create(model=self._model, input=text)
        return resp.data[0].embedding

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        client = self._client()
        resp = await client.embeddings.create(model=self._model, input=texts)
        return [d.embedding for d in resp.data]
