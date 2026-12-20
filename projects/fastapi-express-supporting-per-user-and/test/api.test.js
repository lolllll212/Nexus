import assert from 'node:assert/strict';
import test from 'node:test';
import { createServer } from '../src/index.js';

test('health and item creation', async () => {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, resolve));
  const { port } = server.address();
  try {
    const health = await fetch(`http://127.0.0.1:${port}/health`);
    assert.equal(health.status, 200);
    const created = await fetch(`http://127.0.0.1:${port}/items`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ name: 'First' }) });
    assert.equal(created.status, 201);
  } finally { server.close(); }
});
