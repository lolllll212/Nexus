import { createServer as createHttpServer } from 'node:http';
import { createRateLimiter } from './rate-limiter.js';
import { AuditLogger } from './audit-logger.js';

const items = new Map();
let nextId = 1;

// Initialize rate limiter and audit logger
const rateLimiter = createRateLimiter({
  capacity: 100,
  refillRate: 10,
  keyPrefix: 'ratelimit:',
  getKey: (req) => req.headers.get('x-user-id') ?? req.headers.get('x-forwarded-for') ?? 'anonymous',
});

const auditLogger = new AuditLogger({
  logFile: 'audit.log',
  level: 'INFO',
  jsonFormat: true,
  consoleOutput: true,
});

async function initializeServices() {
  await rateLimiter.init(process.env.REDIS_URL);
  auditLogger.info('Express server started', { redis: !!process.env.REDIS_URL });
}

function send(response, status, body) {
  const payload = body === undefined ? '' : JSON.stringify(body);
  response.writeHead(status, { 'content-type': 'application/json; charset=utf-8' });
  response.end(payload);
}

async function readJson(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  if (!chunks.length) return {};
  return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}

function getClientKey(request) {
  return request.headers.get('x-user-id') ?? request.headers.get('x-forwarded-for') ?? 'anonymous';
}

export function createServer() {
  return createHttpServer(async (request, response) => {
    const url = new URL(request.url ?? '/', 'http://localhost');
    const key = getClientKey(request);

    try {
      // Rate limiting middleware (skip for health and root)
      if (url.pathname !== '/health' && url.pathname !== '/') {
        const result = await rateLimiter.store.consume(key, rateLimiter.tokensPerRequest, rateLimiter.capacity, rateLimiter.refillRate);

        response.setHeader('X-RateLimit-Limit', rateLimiter.capacity);
        response.setHeader('X-RateLimit-Remaining', Math.max(0, result.remaining));
        response.setHeader('X-RateLimit-Reset', Math.ceil(Date.now() / 1000 + result.retryAfter / 1000));

        auditLogger.logRateLimitCheck(key, result.allowed, result.remaining, rateLimiter.capacity, result.retryAfter);

        if (!result.allowed) {
          response.setHeader('Retry-After', Math.ceil(result.retryAfter / 1000));
          auditLogger.logRateLimitExceeded(key, rateLimiter.capacity, result.retryAfter);
          return send(response, 429, {
            error: 'Too Many Requests',
            retryAfter: result.retryAfter,
            limit: rateLimiter.capacity,
            remaining: 0,
          });
        }
      }

      // Routes
      if (request.method === 'GET' && url.pathname === '/health') {
        return send(response, 200, { status: 'ok' });
      }

      if (request.method === 'GET' && url.pathname === '/') {
        return send(response, 200, { message: 'Fastapi Express Supporting Per User And API is running' });
      }

      if (request.method === 'GET' && url.pathname === '/items') {
        return send(response, 200, [...items.values()]);
      }

      if (request.method === 'POST' && url.pathname === '/items') {
        const body = await readJson(request);
        if (!body.name?.trim()) return send(response, 422, { error: 'name is required' });
        const item = { id: nextId++, name: body.name.trim(), notes: body.notes ?? '' };
        items.set(item.id, item);
        return send(response, 201, item);
      }

      // Rate limit status endpoint
      if (request.method === 'GET' && url.pathname === '/rate-limit/status') {
        const state = await rateLimiter.getStatus(key);
        return send(response, 200, { key, ...state });
      }

      // Rate limit reset endpoint
      if (request.method === 'POST' && url.pathname === '/rate-limit/reset') {
        await rateLimiter.reset(key);
        auditLogger.logConfigChange(key, {}, { action: 'reset' });
        return send(response, 200, { key, message: 'Rate limit reset' });
      }

      return send(response, 404, { error: 'Not found' });
    } catch (err) {
      auditLogger.error('Request error', { error: err.message, path: url.pathname });
      return send(response, 400, { error: 'Invalid JSON' });
    }
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const port = Number(process.env.PORT ?? 3000);
  initializeServices().then(() => {
    createServer().listen(port, '0.0.0.0', () => console.log(`Listening on ${port}`));
  });
}