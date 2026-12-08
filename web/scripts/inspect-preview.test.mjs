import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { once } from 'node:events';
import http from 'node:http';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { inspectPreview, localPreview } from './inspect-preview.mjs';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./inspect-preview.mjs', import.meta.url));

async function server(handler) {
  const instance = http.createServer(handler);
  instance.listen(0, '127.0.0.1');
  await once(instance, 'listening');
  return { instance, origin: 'http://127.0.0.1:' + instance.address().port,
    close: () => new Promise(resolve => instance.close(resolve)) };
}

function respond(res, body, mime = 'text/html', code = 200, headers = {}) {
  res.writeHead(code, { 'Content-Type': mime, ...headers });
  res.end(body);
}

test('accepts only the explicitly selected literal loopback preview', () => {
  assert.equal(localPreview('http://127.0.0.1:3099/sub').pathname, '/sub');
  for (const bad of ['https://example.com:8080/', 'http://localhost:8080/', 'file:///tmp/site',
    'http://127.0.0.1:8080@localhost/', 'http://0177.0.0.1:8080/', 'http://127.0.0.1:8080/#x',
    'http://127.0.0.1:65536/']) assert.throws(() => localPreview(bad), Error);
});

test('CLI renders a dynamic app; other origins, browser state, POST and sockets are not relayed',
  { timeout: 20000 }, async () => {
    const forbidden = [];
    const peer = await server((req, res) => {
      forbidden.push(req.url);
      respond(res, 'unexpected');
    });
    const observed = [];
    const preview = await server((req, res) => {
      observed.push({method: req.method, url: req.url, cookie: req.headers.cookie});
      if (req.url === '/api/preview') return respond(res, '{"label":"Preview data ready"}', 'application/json');
      if (req.url === '/broken.js') return respond(res, 'missing script', 'text/plain', 404);
      if (req.url !== '/') return respond(res, 'unexpected', 'text/plain', 405);
      respond(res, `<html><head><title>XenTeck fixture</title></head><body>
        <h1>Fixture landing</h1><script src="/broken.js"></script>
        <script>
        console.error('fixture console error');
        fetch(${JSON.stringify(peer.origin + '/not-selected')}).catch(() => {});
        fetch('/write', {method:'POST', body:'fixture'}).catch(() => {});
        const socket = new WebSocket(location.origin.replace('http:', 'ws:') + '/socket');
        socket.onerror = () => {};
        fetch('/api/preview').then(r => r.json()).then(data => {
          const heading = document.createElement('h2');
          heading.textContent = data.label;
          document.body.append(heading);
        });
        </script><img src="${peer.origin}/not-an-image"></body></html>`, 'text/html', 200,
        {'Set-Cookie':'fixture_session=synthetic; Path=/'});
    });
    try {
      const result = await run(process.execPath, [entry, preview.origin + '/', '--wait-for', 'Preview data ready'],
        {timeout: 15000});
      const report = JSON.parse(result.stdout);
      assert.equal(report.status, 200);
      assert.equal(report.title, 'XenTeck fixture');
      assert.deepEqual(report.headings, ['Fixture landing', 'Preview data ready']);
      assert.match(report.text, /Preview data ready/);
      assert.equal(report.untrusted, true);
      assert.ok(report.errors.some(e => e.message === 'fixture console error'));
      assert.ok(report.errors.some(e => e.kind === 'http' && e.message === '404 /broken.js'));
      assert.ok(report.requests.blocked >= 3);
      assert.deepEqual(forbidden, []);
      assert.ok(observed.some(e => e.url === '/api/preview'));
      assert.ok(observed.some(e => e.url === '/broken.js'));
      assert.ok(observed.every(e => e.method === 'GET' && e.cookie === undefined &&
        !['/write','/socket'].includes(e.url)));
    } finally {
      await preview.close();
      await peer.close();
    }
  });

test('does not follow redirects or report a timed-out cue as a successful render', {timeout: 16000}, async () => {
  const seen = [];
  const preview = await server((req, res) => {
    seen.push(req.url);
    if (req.url === '/redirect') return respond(res, '', 'text/plain', 302, {Location: '/not-followed'});
    return respond(res, '<h1>Missing target cue</h1>', 'text/html');
  });
  try {
    await assert.rejects(inspectPreview(preview.origin + '/redirect'), /did not complete/);
    assert.ok(!seen.includes('/not-followed'));
    await assert.rejects(inspectPreview(preview.origin + '/', {waitFor:'never appears',timeout:3500}),
      /did not complete/);
  } finally {
    await preview.close();
  }
});
