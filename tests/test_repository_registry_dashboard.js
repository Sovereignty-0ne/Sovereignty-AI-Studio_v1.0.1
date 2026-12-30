'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { createDashboardServer } = require('../server_9898.js');

function request(port, pathname) {
  return new Promise((resolve, reject) => {
    http.get({ hostname: '127.0.0.1', port, path: pathname }, response => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', chunk => { body += chunk; });
      response.on('end', () => resolve({ status: response.statusCode, headers: response.headers, body }));
    }).on('error', reject);
  });
}

test('registry endpoint serves the real catalog as a no-store JSON projection', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sg-registry-'));
  fs.mkdirSync(path.join(root, 'registry', 'catalog'), { recursive: true });
  fs.mkdirSync(path.join(root, 'registry'), { recursive: true });
  fs.writeFileSync(path.join(root, 'registry', 'catalog', 'repositories.json'), JSON.stringify({
    schema_version: '1.0.0', contract: 'SOVEREIGNTY_REPOSITORY_REGISTRY/1.0',
    generated_at: '2026-12-26T00:00:00.000Z',
    discovery: { remote_refresh: 'NOT_CONNECTED', local_checkout_scan: 'NOT_OBSERVED' },
    repositories: [{ repository: 'AppelJr/example' }]
  }));
  fs.writeFileSync(path.join(root, 'repository-registry.html'), '<!doctype html><title>Registry</title>');
  fs.writeFileSync(path.join(root, 'registry', 'repository-registry.js'), '/* safe static asset */');
  const app = createDashboardServer({ root, upstreamPort: 1 });
  t.after(async () => { await app.close(); fs.rmSync(root, { recursive: true, force: true }); });
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  const port = app.server.address().port;
  const response = await request(port, '/registry/api/catalog');
  assert.equal(response.status, 200);
  assert.match(response.headers['content-type'], /application\/json/);
  assert.equal(response.headers['cache-control'], 'no-store');
  assert.equal(JSON.parse(response.body).repositories[0].repository, 'AppelJr/example');
});

test('catalog backing file is not directly served as a static asset', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sg-registry-static-'));
  fs.mkdirSync(path.join(root, 'registry', 'catalog'), { recursive: true });
  fs.writeFileSync(path.join(root, 'registry', 'catalog', 'repositories.json'), '{"private":"catalog"}');
  const app = createDashboardServer({ root, upstreamPort: 1 });
  t.after(async () => { await app.close(); fs.rmSync(root, { recursive: true, force: true }); });
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  const response = await request(app.server.address().port, '/registry/catalog/repositories.json');
  assert.equal(response.status, 404);
});

test('registry page uses external script and does not permit inline script execution', () => {
  const root = PathForTest();
  const html = fs.readFileSync(root, 'utf8');
  assert.match(html, /script-src 'self'/);
  assert.match(html, /src="\/registry\/repository-registry.js"/);
  assert.doesNotMatch(html, /<script>(?!\s*<\/script>)/i);
  assert.doesNotMatch(html, /innerHTML/);
});
function PathForTest() { return path.join(__dirname, '..', 'repository-registry.html'); }
