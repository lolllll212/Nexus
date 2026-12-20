/**
 * Token Bucket Rate Limiter with Redis backend and in-memory fallback
 * Supports per-user rate limiting with dynamic configuration
 */

import { createClient } from 'redis';

const DEFAULT_CAPACITY = 100;
const DEFAULT_REFILL_RATE = 10; // tokens per second
const DEFAULT_KEY_PREFIX = 'ratelimit:';

class TokenBucket {
  constructor(capacity, refillRate) {
    this.capacity = capacity;
    this.refillRate = refillRate;
    this.tokens = capacity;
    this.lastRefill = Date.now();
  }

  consume(tokens = 1) {
    this.refill();
    if (this.tokens >= tokens) {
      this.tokens -= tokens;
      return { allowed: true, remaining: this.tokens, retryAfter: 0 };
    }
    const retryAfter = Math.ceil((tokens - this.tokens) / this.refillRate * 1000);
    return { allowed: false, remaining: this.tokens, retryAfter };
  }

  refill() {
    const now = Date.now();
    const elapsed = (now - this.lastRefill) / 1000;
    this.tokens = Math.min(this.capacity, this.tokens + elapsed * this.refillRate);
    this.lastRefill = now;
  }

  getState() {
    this.refill();
    return {
      capacity: this.capacity,
      refillRate: this.refillRate,
      tokens: this.tokens,
      lastRefill: this.lastRefill
    };
  }
}

class InMemoryStore {
  constructor() {
    this.buckets = new Map();
  }

  getBucket(key, capacity, refillRate) {
    if (!this.buckets.has(key)) {
      this.buckets.set(key, new TokenBucket(capacity, refillRate));
    }
    return this.buckets.get(key);
  }

  async consume(key, tokens, capacity, refillRate) {
    const bucket = this.getBucket(key, capacity, refillRate);
    return bucket.consume(tokens);
  }

  async getState(key, capacity, refillRate) {
    const bucket = this.getBucket(key, capacity, refillRate);
    return bucket.getState();
  }

  async reset(key) {
    this.buckets.delete(key);
  }
}

class RedisStore {
  constructor(client, keyPrefix = DEFAULT_KEY_PREFIX) {
    this.client = client;
    this.keyPrefix = keyPrefix;
    this.luaScript = `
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
    `;
    this.sha = null;
  }

  async init() {
    this.sha = await this.client.scriptLoad(this.luaScript);
  }

  async consume(key, tokens, capacity, refillRate) {
    const fullKey = `${this.keyPrefix}${key}`;
    const now = Date.now();
    try {
      const result = await this.client.evalSha(this.sha, {
        keys: [fullKey],
        arguments: [capacity.toString(), refillRate.toString(), tokens.toString(), now.toString()]
      });
      return {
        allowed: result[0] === 1,
        remaining: result[1],
        retryAfter: result[2]
      };
    } catch (err) {
      if (err.message.includes('NOSCRIPT')) {
        this.sha = await this.client.scriptLoad(this.luaScript);
        return this.consume(key, tokens, capacity, refillRate);
      }
      throw err;
    }
  }

  async getState(key, capacity, refillRate) {
    const fullKey = `${this.keyPrefix}${key}`;
    const bucket = await this.client.hmGet(fullKey, ['tokens', 'last_refill']);
    const now = Date.now();
    let tokens = bucket.tokens ? parseFloat(bucket.tokens) : capacity;
    let lastRefill = bucket.last_refill ? parseInt(bucket.last_refill) : now;
    
    const elapsed = (now - lastRefill) / 1000;
    tokens = Math.min(capacity, tokens + elapsed * refillRate);
    
    return {
      capacity,
      refillRate,
      tokens,
      lastRefill
    };
  }

  async reset(key) {
    const fullKey = `${this.keyPrefix}${key}`;
    await this.client.del(fullKey);
  }

  async close() {
    await this.client.quit();
  }
}

export class RateLimiter {
  constructor(options = {}) {
    this.capacity = options.capacity ?? DEFAULT_CAPACITY;
    this.refillRate = options.refillRate ?? DEFAULT_REFILL_RATE;
    this.keyPrefix = options.keyPrefix ?? DEFAULT_KEY_PREFIX;
    this.getKey = options.getKey ?? ((req) => req.headers.get('x-user-id') ?? req.headers.get('x-forwarded-for') ?? 'anonymous');
    this.tokensPerRequest = options.tokensPerRequest ?? 1;
    this.store = null;
    this.redisClient = null;
    this.useRedis = false;
  }

  async init(redisUrl) {
    if (redisUrl) {
      try {
        this.redisClient = createClient({ url: redisUrl });
        this.redisClient.on('error', (err) => console.error('Redis error:', err));
        await this.redisClient.connect();
        this.store = new RedisStore(this.redisClient, this.keyPrefix);
        await this.store.init();
        this.useRedis = true;
        console.log('Rate limiter: Using Redis backend');
      } catch (err) {
        console.warn('Rate limiter: Redis connection failed, falling back to in-memory:', err.message);
        this.store = new InMemoryStore();
        this.useRedis = false;
      }
    } else {
      this.store = new InMemoryStore();
      this.useRedis = false;
      console.log('Rate limiter: Using in-memory backend');
    }
  }

  async middleware(request, response, next) {
    const key = this.getKey(request);
    const result = await this.store.consume(key, this.tokensPerRequest, this.capacity, this.refillRate);
    
    response.setHeader('X-RateLimit-Limit', this.capacity);
    response.setHeader('X-RateLimit-Remaining', Math.max(0, result.remaining));
    response.setHeader('X-RateLimit-Reset', Math.ceil(Date.now() / 1000 + result.retryAfter / 1000));
    
    if (!result.allowed) {
      response.setHeader('Retry-After', Math.ceil(result.retryAfter / 1000));
      return send(response, 429, { 
        error: 'Too Many Requests', 
        retryAfter: result.retryAfter,
        limit: this.capacity,
        remaining: 0
      });
    }
    
    next();
  }

  async getStatus(key) {
    return this.store.getState(key, this.capacity, this.refillRate);
  }

  async reset(key) {
    return this.store.reset(key);
  }

  async close() {
    if (this.redisClient) {
      await this.redisClient.quit();
    }
  }
}

function send(response, status, body) {
  const payload = body === undefined ? '' : JSON.stringify(body);
  response.writeHead(status, { 'content-type': 'application/json; charset=utf-8' });
  response.end(payload);
}

export function createRateLimiter(options) {
  return new RateLimiter(options);
}