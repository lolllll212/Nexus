"""Redis-backed CostTracker adapter for multi-replica token/cost accounting."""

from __future__ import annotations

import json
from typing import Any

from nexus.domain.ports.cost_tracker import CostTracker
from nexus.domain.value_objects.token_usage import CostSummary, TokenUsage


class RedisCostTracker(CostTracker):
    """Shared per-tenant token and USD cost aggregation backed by Redis hashes."""

    PRICES_KEY = "nexus:cost:prices"
    TENANT_PREFIX = "nexus:cost:tenant:"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._client = client

    def _redis(self) -> Any:
        if self._client is None:
            import redis

            self._client = redis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _tenant_key(self, tenant_id: str) -> str:
        return f"{self.TENANT_PREFIX}{tenant_id}"

    def register_price(self, model: str, input_per_1m: float, output_per_1m: float) -> None:
        if input_per_1m < 0 or output_per_1m < 0:
            raise ValueError("prices cannot be negative")
        client = self._redis()
        client.hset(
            self.PRICES_KEY,
            model,
            json.dumps({"input_per_1m": float(input_per_1m), "output_per_1m": float(output_per_1m)}),
        )

    def record(self, tenant_id: str, usage: TokenUsage) -> None:
        client = self._redis()
        tkey = self._tenant_key(tenant_id)
        model = usage.model
        client.hincrby(tkey, f"{model}:requests", 1)
        client.hincrby(tkey, f"{model}:prompt_tokens", int(usage.prompt_tokens))
        client.hincrby(tkey, f"{model}:completion_tokens", int(usage.completion_tokens))
        client.hincrby(tkey, f"{model}:cached_tokens", int(usage.cached_tokens))

        raw_price = client.hget(self.PRICES_KEY, model)
        if not raw_price:
            client.hincrby(tkey, f"{model}:unpriced_requests", 1)
            return
        price = json.loads(raw_price)
        delta_usd = (
            usage.prompt_tokens * float(price["input_per_1m"])
            + usage.completion_tokens * float(price["output_per_1m"])
        ) / 1_000_000
        client.hincrby(tkey, f"{model}:priced_requests", 1)
        client.hincrbyfloat(tkey, f"{model}:cost_usd", delta_usd)

    def summary(self, tenant_id: str) -> CostSummary:
        client = self._redis()
        raw = client.hgetall(self._tenant_key(tenant_id)) or {}
        if not raw:
            return CostSummary(tenant_id=tenant_id)

        models: dict[str, dict[str, float | int]] = {}
        for field_key, value in raw.items():
            if ":" not in field_key:
                continue
            model, metric = field_key.rsplit(":", 1)
            bucket = models.setdefault(
                model,
                {
                    "requests": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cached_tokens": 0,
                    "priced_requests": 0,
                    "unpriced_requests": 0,
                    "cost_usd": 0.0,
                },
            )
            if metric == "cost_usd":
                bucket[metric] = float(value)
            elif metric in bucket:
                bucket[metric] = int(value)

        requests = priced = unpriced = prompt = completion = cached = 0
        cost = 0.0
        for bucket in models.values():
            requests += int(bucket["requests"])
            prompt += int(bucket["prompt_tokens"])
            completion += int(bucket["completion_tokens"])
            cached += int(bucket["cached_tokens"])
            priced += int(bucket["priced_requests"])
            unpriced += int(bucket["unpriced_requests"])
            cost += float(bucket["cost_usd"])
            bucket["cost_usd"] = round(float(bucket["cost_usd"]), 6)

        return CostSummary(
            tenant_id=tenant_id,
            requests=requests,
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_tokens=cached,
            priced_requests=priced,
            unpriced_requests=unpriced,
            cost_usd=cost,
            by_model=models,
        )
