const { describe, it, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('http');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { WebSocket } = require('ws');

const testLogDir = fs.mkdtempSync(path.join(os.tmpdir(), 'node-bridge-scar-'));
const testSigningKey = 'test-owner-session-signing-key-32-bytes-minimum';
process.env.SOVEREIGN_OWNER_ID = 'owner:test';
process.env.SOVEREIGN_SESSION_SIGNING_KEY = testSigningKey;
process.env.SCAR_LOG_PATH = path.join(testLogDir, 'bridge.scar.jsonl');
process.env.GATEWAY_URL = 'http://gateway:9001';

function ownerSession(capabilities, overrides = {}) {
  const payload = {
    session_id: 'test-session',
    identity_id: 'owner:test',
    capabilities,
    mode: 'offline',
    expires_at: Math.floor(Date.now() / 1000) + 300,
    ...overrides,
  };
  const encoded = Buffer.from(JSON.stringify(payload)).toString('base64url');
  const signature = crypto.createHmac('sha256', testSigningKey).update(encoded, 'ascii').digest('base64url');
  return encoded + '.' + signature;
}

function ownerHeaders(capabilities) {
  return { 'X-Sovereignty-Owner-Session': ownerSession(capabilities) };
}

const { app, server, wss, scarLedger } = require('../server');

let baseUrl;

before(async () => {
  await new Promise((resolve) => {
    server.listen(0, () => {
      const addr = server.address();
      baseUrl = `http://localhost:${addr.port}`;
      resolve();
    });
  });
});

after(async () => {
  for (const c of wss.clients) c.terminate();
  await new Promise((resolve) => server.close(resolve));
  fs.rmSync(testLogDir, { recursive: true, force: true });
});

function request(path, opts = {}) {
  const url = new URL(path, baseUrl);
  return new Promise((resolve, reject) => {
    const req = http.request(url, {
      method: opts.method || 'GET',
      headers: opts.headers || {},
    }, (res) => {
      let body = '';
      res.on('data', (d) => (body += d));
      res.on('end', () => {
        try { resolve({ status: res.statusCode, body: JSON.parse(body) }); }
        catch { resolve({ status: res.statusCode, body }); }
      });
    });
    req.on('error', reject);
    if (opts.body) req.write(opts.body);
    req.end();
  });
}

describe('Node Bridge – Health', () => {
  it('GET /health returns status and backend info', async () => {
    const r = await request('/health');
    assert.equal(r.status, 200);
    assert.equal(r.body.status, 'healthy');
    assert.equal(r.body.service, 'node-bridge');
    assert.ok(/^http:\/\/(localhost|127\.0\.0\.1):8002$/.test(r.body.backends.api));
    assert.ok(/^http:\/\/(localhost|127\.0\.0\.1):8001$/.test(r.body.backends.weather));
    assert.ok(r.body.timestamp);
  });

  it('reports offline mode and local CA as the default transport policy', async () => {
    const r = await request('/api/network/status', { headers: ownerHeaders(['network.status.read']) });
    assert.equal(r.status, 200);
    assert.equal(r.body.offline_mode, true);
    assert.equal(r.body.network_mode, 'offline');
    assert.equal(r.body.remote_network_enabled, false);
    assert.equal(r.body.tls_mode, 'local-ca');
  });

  it('blocks an external proxy target without opening an outbound connection', async () => {
    const r = await request('/proxy/fetch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: 'https://example.com/?token=must-not-enter-scar' }),
    });
    assert.equal(r.status, 503);
    assert.equal(r.body.code, 'OFFLINE_NETWORK_BLOCKED');
    const rawLedger = fs.readFileSync(process.env.SCAR_LOG_PATH, 'utf8');
    assert.equal(rawLedger.includes('must-not-enter-scar'), false);
    assert.equal(scarLedger.verifyChain().ok, true);
  });
});

describe('Node Bridge – Notify', () => {
  it('rejects unauthenticated notification requests', async () => {
    const r = await request('/api/bridge/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: 'test', title: 'No session' }),
    });
    assert.equal(r.status, 401);
  });

  it('rejects a valid session that lacks the requested capability', async () => {
    const r = await request('/api/bridge/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...ownerHeaders(['health.read']) },
      body: JSON.stringify({ type: 'test', title: 'Wrong scope' }),
    });
    assert.equal(r.status, 403);
    assert.equal(r.body.code, 'OWNER_CAPABILITY_MISSING');
  });

  it('rejects a tampered owner-session signature', async () => {
    const proof = ownerSession(['alerts.broadcast']).split('.');
    const r = await request('/api/bridge/notify', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Sovereignty-Owner-Session': proof[0] + '.' + Buffer.alloc(32).toString('base64url'),
      },
      body: JSON.stringify({ type: 'test', title: 'Forged' }),
    });
    assert.equal(r.status, 401);
    assert.equal(r.body.code, 'SESSION_PROOF_SIGNATURE_INVALID');
  });

  it('rejects missing fields after owner authorization', async () => {
    const r = await request('/api/bridge/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...ownerHeaders(['alerts.broadcast']) },
      body: JSON.stringify({ message: 'no type' }),
    });
    assert.equal(r.status, 400);
  });

  it('accepts valid payload', async () => {
    const r = await request('/api/bridge/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...ownerHeaders(['alerts.broadcast']) },
      body: JSON.stringify({ type: 'test', title: 'Hello', secret: 'must-not-be-broadcast' }),
    });
    assert.equal(r.status, 200);
    assert.equal(r.body.alert.type, 'test');
    assert.equal(r.body.alert.title, 'Hello');
    assert.equal(r.body.alert.severity, 'info');
    assert.equal(r.body.alert.secret, undefined);
  });
});

async function connectAlertsWithoutCompression(capabilities = ['alerts.read', 'alerts.broadcast']) {
  const addr = server.address();
  const ws = new WebSocket(`ws://localhost:${addr.port}/ws/alerts`, {
    headers: ownerHeaders(capabilities),
  });
  await new Promise((resolve, reject) => {
    ws.once('open', () => {
      if (ws.extensions !== '') {
        ws.terminate();
        reject(new Error(`unexpected WebSocket extensions: ${ws.extensions}`));
        return;
      }
      resolve();
    });
    ws.once('error', reject);
  });
  return ws;
}

describe('Node Bridge – platform route authorization', () => {
  it('denies platform operations without owner session proof', async () => {
    const r = await request('/api/platforms/twitch/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    assert.equal(r.status, 401);
  });

  it('permits only the scoped internal gateway hop in offline mode', async () => {
    const r = await request('/api/platforms/twitch/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...ownerHeaders(['platform.connect']) },
      body: JSON.stringify({}),
    });
    // The CI process has no gateway service. A 502 means the internal hop was
    // attempted; 503/OFFLINE_NETWORK_BLOCKED would mean internal DNS was denied.
    assert.equal(r.status, 502);
    assert.equal(r.body.code, undefined);
    assert.match(r.body.target, /^http:\/\/gateway:9001$/);
  });
});

describe('Node Bridge – WebSocket', () => {
  it('rejects an alerts WebSocket handshake without a signed owner session', async () => {
    const addr = server.address();
    const ws = new WebSocket(`ws://localhost:${addr.port}/ws/alerts`);
    const status = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('timeout waiting for handshake rejection')), 3000);
      ws.once('unexpected-response', (_request, response) => {
        clearTimeout(timer);
        resolve(response.statusCode);
      });
      ws.once('error', () => {
        clearTimeout(timer);
      });
    });
    assert.equal(status, 401);
  });

  it('requires alerts.broadcast in addition to alerts.read for WebSocket writes', async () => {
    const ws = await connectAlertsWithoutCompression(['alerts.read']);
    const denial = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('timeout waiting for capability denial')), 3000);
      ws.on('message', (raw) => {
        const message = JSON.parse(raw);
        if (message.code !== 'OWNER_CAPABILITY_MISSING') return;
        clearTimeout(timer);
        resolve(message);
        ws.close();
      });
      ws.on('error', (error) => { clearTimeout(timer); reject(error); });
      ws.send(JSON.stringify({ type: 'alert', title: 'unauthorized' }));
    });
    assert.equal(denial.capability, 'alerts.broadcast');
  });

  it('responds to ping with pong', async () => {
    const ws = await connectAlertsWithoutCompression();

    const pong = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('timeout waiting for pong')), 3000);
      ws.on('message', (raw) => {
        const message = JSON.parse(raw);
        if (message.type !== 'pong') return; // Ignore the initial welcome frame.
        clearTimeout(timer);
        resolve(message);
        ws.close();
      });
      ws.on('error', (error) => { clearTimeout(timer); reject(error); });
      ws.send(JSON.stringify({ type: 'ping' }));
    });

    assert.equal(pong.type, 'pong');
    assert.ok(pong.timestamp);
  });

  it('broadcasts notifications to connected clients', async () => {
    const ws = await connectAlertsWithoutCompression();

    const msgPromise = new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('timeout waiting for notification')), 3000);
      ws.on('message', (raw) => {
        const message = JSON.parse(raw);
        if (message.type !== 'alert') return; // Ignore the initial welcome frame.
        clearTimeout(timer);
        resolve(message);
        ws.close();
      });
      ws.on('error', (error) => { clearTimeout(timer); reject(error); });
    });

    await request('/api/bridge/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...ownerHeaders(['alerts.broadcast']) },
      body: JSON.stringify({ type: 'alert', title: 'Broadcast', severity: 'warning' }),
    });

    const msg = await msgPromise;
    assert.equal(msg.type, 'alert');
    assert.equal(msg.title, 'Broadcast');
    assert.equal(msg.severity, 'warning');
  });
});

describe('Node Bridge – Status', () => {
  it('GET /api/bridge/status returns service health', async () => {
    const r = await request('/api/bridge/status', { headers: ownerHeaders(['health.read']) });
    assert.equal(r.status, 200);
    assert.equal(r.body.status, 'healthy');
    assert.ok(r.body.services);
    assert.ok(r.body.timestamp);
    assert.equal(typeof r.body.websocket_clients, 'number');
    assert.equal(typeof r.body.uptime, 'number');
  });
});
