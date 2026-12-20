"""
FastAPI implementation with per-user rate limiting and audit logging.
"""
from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Dict, Optional

import redis.asyncio as redis
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


# =============================================================================
# Configuration
# =============================================================================

@dataclass
class RateLimitConfig:
    capacity: int = 100
    refill_rate: float = 10.0  # tokens per second
    key_prefix: str = "ratelimit:"
    tokens_per_request: int = 1


@dataclass
class AppConfig:
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    redis_url: Optional[str] = None
    audit_log_file: str = "audit.log"
    log_level: str = "INFO"


config = AppConfig(
    redis_url=os.getenv("REDIS_URL"),
    audit_log_file=os.getenv("AUDIT_LOG_FILE", "audit.log"),
    log_level=os.getenv("LOG_LEVEL", "INFO"),
)


# =============================================================================
# Models
# =============================================================================

class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = ""


class Item(ItemCreate):
    id: int


class RateLimitInfo(BaseModel):
    limit: int
    remaining: int
    reset: int
    retry_after: Optional[int] = None


# =============================================================================
# In-Memory Token Bucket (fallback)
# =============================================================================

class TokenBucket:
    def __init__(self, capacity: int, refill_rate: float):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = float(capacity)
        self.last_refill = time.time()

    def _refill(self) -> None:
        now = time.time()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now

    def consume(self, tokens: int = 1) -> tuple[bool, float, int]:
        self._refill()
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True, self.tokens, 0
        retry_after = int((tokens - self.tokens) / self.refill_rate * 1000) + 1
        return False, self.tokens, retry_after

    def get_state(self) -> dict:
        self._refill()
        return {
            "capacity": self.capacity,
            "refill_rate": self.refill_rate,
            "tokens": self.tokens,
            "last_refill": self.last_refill,
        }


class InMemoryRateLimitStore:
    def __init__(self):
        self.buckets: Dict[str, TokenBucket] = {}

    def get_bucket(self, key: str, capacity: int, refill_rate: float) -> TokenBucket:
        if key not in self.buckets:
            self.buckets[key] = TokenBucket(capacity, refill_rate)
        return self.buckets[key]

    async def consume(
        self, key: str, tokens: int, capacity: int, refill_rate: float
    ) -> tuple[bool, float, int]:
        bucket = self.get_bucket(key, capacity, refill_rate)
        return bucket.consume(tokens)

    async def get_state(self, key: str, capacity: int, refill_rate: float) -> dict:
        bucket = self.get_bucket(key, capacity, refill_rate)
        return bucket.get_state()

    async def reset(self, key: str) -> None:
        self.buckets.pop(key, None)


# =============================================================================
# Redis Token Bucket (distributed)
# =============================================================================

LUA_SCRIPT = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local tokens_requested = tonumber(ARGV[3])
local now = tonumber(ARGV[4])

local bucket = redis.call('HMGET', key, 'tokens', 'last_refill')
local tokens = tonumber(bucket[1])
local last_refill = tonumber(bucket[2])

if tokens == nil then
    tokens = capacity
    last_refill = now
else
    local elapsed = (now - last_refill) / 1000
    tokens = math.min(capacity, tokens + elapsed * refill_rate)
    last_refill = now
end

local allowed = 0
local retry_after = 0
if tokens >= tokens_requested then
    tokens = tokens - tokens_requested
    allowed = 1
else
    retry_after = math.ceil((tokens_requested - tokens) / refill_rate * 1000)
end

redis.call('HMSET', key, 'tokens', tokens, 'last_refill', last_refill)
redis.call('EXPIRE', key, math.ceil(capacity / refill_rate) + 60)

return {allowed, tokens, retry_after}
"""


class RedisRateLimitStore:
    def __init__(self, redis_client: redis.Redis, key_prefix: str = "ratelimit:"):
        self.client = redis_client
        self.key_prefix = key_prefix
        self._sha: Optional[str] = None

    async def init(self) -> None:
        self._sha = await self.client.script_load(LUA_SCRIPT)

    async def consume(
        self, key: str, tokens: int, capacity: int, refill_rate: float
    ) -> tuple[bool, float, int]:
        full_key = f"{self.key_prefix}{key}"
        now = int(time.time() * 1000)
        try:
            result = await self.client.evalsha(
                self._sha,
                1,
                full_key,
                str(capacity),
                str(refill_rate),
                str(tokens),
                str(now),
            )
            return bool(result[0]), float(result[1]), int(result[2])
        except redis.exceptions.NoScriptError:
            self._sha = await self.client.script_load(LUA_SCRIPT)
            return await self.consume(key, tokens, capacity, refill_rate)

    async def get_state(self, key: str, capacity: int, refill_rate: float) -> dict:
        full_key = f"{self.key_prefix}{key}"
        bucket = await self.client.hmget(full_key, "tokens", "last_refill")
        now = time.time() * 1000
        tokens = float(bucket[0]) if bucket[0] is not None else capacity
        last_refill = float(bucket[1]) if bucket[1] is not None else now

        elapsed = (now - last_refill) / 1000
        tokens = min(capacity, tokens + elapsed * refill_rate)

        return {
            "capacity": capacity,
            "refill_rate": refill_rate,
            "tokens": tokens,
            "last_refill": last_refill / 1000,
        }

    async def reset(self, key: str) -> None:
        full_key = f"{self.key_prefix}{key}"
        await self.client.delete(full_key)

    async def close(self) -> None:
        await self.client.aclose()


# =============================================================================
# Audit Logger
# =============================================================================

import json
import logging
from logging.handlers import RotatingFileHandler

LOG_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
}


class AuditLogger:
    def __init__(
        self,
        log_file: str = "audit.log",
        level: str = "INFO",
        json_format: bool = True,
        max_bytes: int = 10_000_000,
        backup_count: int = 5,
    ):
        self.logger = logging.getLogger("audit")
        self.logger.setLevel(LOG_LEVELS.get(level.upper(), logging.INFO))
        self.logger.propagate = False

        # Clear existing handlers
        self.logger.handlers.clear()

        # File handler with rotation
        file_handler = RotatingFileHandler(
            log_file, maxBytes=max_bytes, backupCount=backup_count
        )
        file_handler.setLevel(self.logger.level)

        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(self.logger.level)

        # Formatter
        if json_format:
            formatter = logging.Formatter(
                '{"timestamp": "%(asctime)s", "level": "%(levelname)s", "message": "%(message)s", %(extra)s}'
            )
        else:
            formatter = logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s %(extra)s"
            )

        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)

        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)

    def _log(self, level: int, message: str, **extra) -> None:
        extra_str = json.dumps(extra, default=str)
        self.logger.log(level, message, extra={"extra": extra_str})

    def debug(self, message: str, **extra) -> None:
        self._log(logging.DEBUG, message, **extra)

    def info(self, message: str, **extra) -> None:
        self._log(logging.INFO, message, **extra)

    def warn(self, message: str, **extra) -> None:
        self._log(logging.WARNING, message, **extra)

    def error(self, message: str, **extra) -> None:
        self._log(logging.ERROR, message, **extra)

    # Rate limiter specific methods
    def log_rate_limit_check(
        self,
        key: str,
        allowed: bool,
        remaining: float,
        limit: int,
        retry_after: int,
        **extra,
    ) -> None:
        self.info(
            "Rate limit check",
            event="rate_limit_check",
            key=key,
            allowed=allowed,
            remaining=remaining,
            limit=limit,
            retry_after=retry_after,
            **extra,
        )

    def log_rate_limit_exceeded(
        self, key: str, limit: int, retry_after: int, **extra
    ) -> None:
        self.warn(
            "Rate limit exceeded",
            event="rate_limit_exceeded",
            key=key,
            limit=limit,
            retry_after=retry_after,
            **extra,
        )

    def log_config_change(
        self, key: str, old_config: dict, new_config: dict, **extra
    ) -> None:
        self.info(
            "Rate limit config changed",
            event="config_change",
            key=key,
            old_config=old_config,
            new_config=new_config,
            **extra,
        )

    def log_redis_connection(self, status: str, **extra) -> None:
        level = logging.INFO if status == "connected" else logging.ERROR
        self._log(
            level,
            f"Redis {status}",
            event="redis_connection",
            status=status,
            **extra,
        )


# =============================================================================
# Rate Limiter
# =============================================================================

class RateLimiter:
    def __init__(self, config: RateLimitConfig, audit_logger: AuditLogger):
        self.config = config
        self.audit = audit_logger
        self.store: InMemoryRateLimitStore | RedisRateLimitStore
        self.redis_client: Optional[redis.Redis] = None
        self.use_redis = False

    async def init(self, redis_url: Optional[str] = None) -> None:
        if redis_url:
            try:
                self.redis_client = redis.from_url(redis_url, decode_responses=True)
                await self.redis_client.ping()
                self.store = RedisRateLimitStore(self.redis_client, self.config.key_prefix)
                await self.store.init()
                self.use_redis = True
                self.audit.log_redis_connection("connected")
            except Exception as e:
                self.audit.log_redis_connection("failed", error=str(e))
                self.store = InMemoryRateLimitStore()
                self.use_redis = False
        else:
            self.store = InMemoryRateLimitStore()
            self.use_redis = False

    async def close(self) -> None:
        if self.redis_client:
            await self.redis_client.aclose()

    def get_key(self, request: Request) -> str:
        # Per-user rate limiting: use x-user-id header, fallback to IP
        user_id = request.headers.get("x-user-id")
        if user_id:
            return f"user:{user_id}"
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return f"ip:{forwarded.split(',')[0].strip()}"
        client_host = request.client.host if request.client else "unknown"
        return f"ip:{client_host}"

    async def check_rate_limit(self, request: Request) -> tuple[bool, RateLimitInfo]:
        key = self.get_key(request)
        allowed, remaining, retry_after = await self.store.consume(
            key,
            self.config.tokens_per_request,
            self.config.capacity,
            self.config.refill_rate,
        )

        reset_time = int(time.time() + (retry_after / 1000 if retry_after > 0 else self.config.capacity / self.config.refill_rate))

        info = RateLimitInfo(
            limit=self.config.capacity,
            remaining=max(0, int(remaining)),
            reset=reset_time,
            retry_after=retry_after if retry_after > 0 else None,
        )

        self.audit.log_rate_limit_check(
            key=key,
            allowed=allowed,
            remaining=remaining,
            limit=self.config.capacity,
            retry_after=retry_after,
        )

        if not allowed:
            self.audit.log_rate_limit_exceeded(
                key=key, limit=self.config.capacity, retry_after=retry_after
            )

        return allowed, info


# =============================================================================
# Application State
# =============================================================================

class AppState:
    def __init__(self):
        self.items: Dict[int, Item] = {}
        self.next_id = 1
        self.rate_limiter: Optional[RateLimiter] = None
        self.audit_logger: Optional[AuditLogger] = None


app_state = AppState()


# =============================================================================
# Lifespan
# =============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    app_state.audit_logger = AuditLogger(
        log_file=config.audit_log_file,
        level=config.log_level,
    )
    app_state.rate_limiter = RateLimiter(config.rate_limit, app_state.audit_logger)
    await app_state.rate_limiter.init(config.redis_url)
    app_state.audit_logger.info("Application started", redis=config.redis_url is not None)
    yield
    # Shutdown
    if app_state.rate_limiter:
        await app_state.rate_limiter.close()
    app_state.audit_logger.info("Application stopped")


# =============================================================================
# FastAPI App
# =============================================================================

app = FastAPI(
    title="FastAPI Express Supporting Per User And",
    version="0.2.0",
    lifespan=lifespan,
)


# =============================================================================
# Middleware
# =============================================================================

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    # Skip rate limiting for health checks
    if request.url.path in ("/health", "/"):
        return await call_next(request)

    if app_state.rate_limiter:
        allowed, info = await app_state.rate_limiter.check_rate_limit(request)

        response = await call_next(request)

        # Add rate limit headers
        response.headers["X-RateLimit-Limit"] = str(info.limit)
        response.headers["X-RateLimit-Remaining"] = str(info.remaining)
        response.headers["X-RateLimit-Reset"] = str(info.reset)
        if info.retry_after:
            response.headers["Retry-After"] = str(info.retry_after // 1000)

        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": "Too Many Requests",
                    "retryAfter": info.retry_after,
                    "limit": info.limit,
                    "remaining": 0,
                },
                headers={
                    "X-RateLimit-Limit": str(info.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(info.reset),
                    "Retry-After": str(info.retry_after // 1000),
                },
            )

        return response

    return await call_next(request)


# =============================================================================
# Routes
# =============================================================================

@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "FastAPI Express Supporting Per User And API is running"}


@app.get("/items", response_model=list[Item])
async def list_items() -> list[Item]:
    return list(app_state.items.values())


@app.post("/items", response_model=Item, status_code=201)
async def create_item(payload: ItemCreate) -> Item:
    item = Item(id=app_state.next_id, **payload.model_dump())
    app_state.items[item.id] = item
    app_state.next_id += 1
    return item


@app.get("/items/{item_id}", response_model=Item)
async def get_item(item_id: int) -> Item:
    if item_id not in app_state.items:
        raise HTTPException(status_code=404, detail="Item not found")
    return app_state.items[item_id]


@app.delete("/items/{item_id}", status_code=204)
async def delete_item(item_id: int) -> None:
    app_state.items.pop(item_id, None)


@app.get("/rate-limit/status")
async def rate_limit_status(request: Request) -> dict:
    """Get current rate limit status for the requesting user."""
    if not app_state.rate_limiter:
        raise HTTPException(status_code=503, detail="Rate limiter not initialized")

    key = app_state.rate_limiter.get_key(request)
    state = await app_state.rate_limiter.store.get_state(
        key, config.rate_limit.capacity, config.rate_limit.refill_rate
    )
    return {"key": key, **state}


@app.post("/rate-limit/reset")
async def rate_limit_reset(request: Request) -> dict:
    """Reset rate limit for the requesting user (admin only in production)."""
    if not app_state.rate_limiter:
        raise HTTPException(status_code=503, detail="Rate limiter not initialized")

    key = app_state.rate_limiter.get_key(request)
    await app_state.rate_limiter.store.reset(key)
    return {"key": key, "message": "Rate limit reset"}


# =============================================================================
# Entry Point
# =============================================================================

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)