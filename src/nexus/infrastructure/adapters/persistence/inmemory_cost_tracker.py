"""In-memory CostTracker adapter.

Suitable for a single-process deployment (the default) and for tests. It keeps
real provider-reported token counts and computes USD cost only for models whose
price was registered explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock

from nexus.domain.ports.cost_tracker import CostTracker
from nexus.domain.value_objects.token_usage import CostSummary, TokenUsage


@dataclass
class _Price:
    input_per_1m: float
    output_per_1m: float


@dataclass
class _ModelTotals:
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    priced_requests: int = 0
    unpriced_requests: int = 0
    cost_usd: float = 0.0


@dataclass
class _TenantTotals:
    models: dict[str, _ModelTotals] = field(default_factory=dict)


class InMemoryCostTracker(CostTracker):
    """Thread-safe, process-local usage/cost aggregation."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._prices: dict[str, _Price] = {}
        self._tenants: dict[str, _TenantTotals] = {}

    def register_price(self, model: str, input_per_1m: float, output_per_1m: float) -> None:
        if input_per_1m < 0 or output_per_1m < 0:
            raise ValueError("prices cannot be negative")
        with self._lock:
            self._prices[model] = _Price(float(input_per_1m), float(output_per_1m))

    def record(self, tenant_id: str, usage: TokenUsage) -> None:
        with self._lock:
            tenant = self._tenants.setdefault(tenant_id, _TenantTotals())
            totals = tenant.models.setdefault(usage.model, _ModelTotals())
            totals.requests += 1
            totals.prompt_tokens += usage.prompt_tokens
            totals.completion_tokens += usage.completion_tokens
            totals.cached_tokens += usage.cached_tokens

            price = self._prices.get(usage.model)
            if price is None:
                totals.unpriced_requests += 1
                return
            totals.priced_requests += 1
            # Cached prompt tokens are billed at the (discounted) input rate;
            # the provider already reports them inside prompt_tokens.
            totals.cost_usd += (
                usage.prompt_tokens * price.input_per_1m + usage.completion_tokens * price.output_per_1m
            ) / 1_000_000

    def summary(self, tenant_id: str) -> CostSummary:
        with self._lock:
            tenant = self._tenants.get(tenant_id)
            if tenant is None:
                return CostSummary(tenant_id=tenant_id)
            by_model: dict[str, dict[str, float | int]] = {}
            prompt = completion = cached = 0
            requests = priced = unpriced = 0
            cost = 0.0
            for model, totals in tenant.models.items():
                by_model[model] = {
                    "requests": totals.requests,
                    "prompt_tokens": totals.prompt_tokens,
                    "completion_tokens": totals.completion_tokens,
                    "cached_tokens": totals.cached_tokens,
                    "priced_requests": totals.priced_requests,
                    "unpriced_requests": totals.unpriced_requests,
                    "cost_usd": round(totals.cost_usd, 6),
                }
                requests += totals.requests
                prompt += totals.prompt_tokens
                completion += totals.completion_tokens
                cached += totals.cached_tokens
                priced += totals.priced_requests
                unpriced += totals.unpriced_requests
                cost += totals.cost_usd
            return CostSummary(
                tenant_id=tenant_id,
                requests=requests,
                prompt_tokens=prompt,
                completion_tokens=completion,
                cached_tokens=cached,
                priced_requests=priced,
                unpriced_requests=unpriced,
                cost_usd=cost,
                by_model=dict(by_model),
            )
