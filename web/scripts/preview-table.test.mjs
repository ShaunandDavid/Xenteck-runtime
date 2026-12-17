import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { once } from 'node:events';
import http from 'node:http';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { inspectPreview } from './inspect-preview.mjs';
import { digest, formatTable, tableId } from './preview-table.mjs';

const cli = fileURLToPath(new URL('./inspect-preview.mjs', import.meta.url));
const run = promisify(execFile);
const live = process.env.XENTECK_PREVIEW_TABLE_TEST !== '1' && 'requires pinned Chromium and local sockets';
const subject = '<!doctype html><title>Private test title</title><link rel="icon" href="data:,"><p>Do not copy page prose.</p>';
const table = '<table id="reference"><thead><tr><th>Item</th><th>Meaning</th></tr></thead><tbody></tbody></table>';
const rendered = `<script>
  setTimeout(() => {
    const body = document.querySelector('tbody');
    for (const fields of [['flute', 'cuts material'], ['shank', 'held by toolholder']]) {
      const row = body.insertRow();
      for (const value of fields) row.insertCell().textContent = value;
    }
    const marker = document.createElement('p');
    marker.textContent = 'Table ready';
    document.body.append(marker);
  }, 25);
</script>`;
const chosen = {extractTable:'reference'};

async function server(t, handler) {
  const requests = [];
  const instance = http.createServer((req, res) => {
    requests.push([req.method, req.url, req.headers.cookie ?? null]);
    handler(req, res);
  });
  instance.listen(0,'127.0.0.1');
  await once(instance,'listening');
  t.after(() => new Promise(resolve => instance.close(resolve)));
  return {origin:'http://127.0.0.1:' + instance.address().port, requests};
}

function html(res, contents) {
  res.writeHead(200, {'Content-Type':'text/html', 'Set-Cookie':'fixture=private'});
  res.end(contents);
}

test('validates exact selectors, row contracts and aggregate bounds before sharing records', async () => {
  for (const value of ['', 'a,b', 'A', 'with space', 'x'.repeat(49)]) assert.throws(() => tableId(value), /simple table ID/);
  assert.equal(tableId('doc-reference'), 'doc-reference');
  for (const raw of [null, {headers:['x','X'],rows:[['a','b']]}, {headers:['x'],rows:[['a','b']]},
    {headers:['x'],rows:[['\u202eunsafe']]}, {headers:['x'],rows:[]},
    {headers:['x'],rows:Array.from({length:25}, () => ['a'])}]) {
    assert.throws(() => formatTable(raw, {}), /rectangular table/);
  }
  const excessive = {headers:['A','B','C','D','E','F'],
    rows:Array.from({length:24}, () => Array(6).fill('x'.repeat(150)))};
  assert.throws(() => formatTable(excessive, {}), /output budget/);
  await assert.rejects(inspectPreview('http://127.0.0.1:4569/?private=value', chosen), /query-free/);
  await assert.rejects(inspectPreview('http://127.0.0.1:4569/', {...chosen, screenshot:'/tmp/none.png'}), /cannot click or capture/);
});

test('actual CLI extracts JavaScript-rendered records with independently checked provenance', {skip:live}, async t => {
  const contents = subject + table + rendered;
  const docs = await server(t, (_req, res) => html(res, contents));
  const result = await run(process.execPath, [cli, docs.origin + '/docs', '--extract-table', 'reference',
    '--wait-for', 'Table ready'], {timeout:18_000});
  assert.equal(result.stderr, '');
  const output = JSON.parse(result.stdout);
  const source = {origin:docs.origin, path:'/docs', tableId:'reference', documentSha256:digest(contents)};
  assert.deepEqual(output.source, source);
  assert.equal(output.untrusted, true);
  assert.deepEqual(output.headers, ['Item','Meaning']);
  assert.deepEqual(output.rows.map(row => row.cells), [['flute','cuts material'],['shank','held by toolholder']]);
  for (const [index, row] of output.rows.entries()) {
    assert.equal(row.row, index + 1);
    assert.equal(row.sha256, digest(JSON.stringify({source, headers:output.headers, cells:row.cells,row:row.row})));
  }
  assert.deepEqual(docs.requests, [['GET','/docs',null]]);
  assert.doesNotMatch(result.stdout, /Private test title|page prose|Table ready/);
  console.log('Pinned Chromium extracted rendered table rows with source digests and without importing surrounding page text');
});

test('actual Chromium refuses cross-origin and dynamic GET attempts without sending them', {skip:live}, async t => {
  const other = await server(t, (_req, res) => html(res, 'unexpected'));
  const docs = await server(t, (req, res) => {
    if (req.url === '/cross') return html(res, subject + table + rendered +
      `<script src="${other.origin}/must-not-load"></script>`);
    return html(res, subject + table + rendered + "<script>fetch('/must-not-fetch').catch(()=>{});</script>");
  });
  for (const path of ['/cross','/fetch']) {
    await assert.rejects(inspectPreview(docs.origin + path, {...chosen, waitFor:'Table ready'}), /Table extraction refused/);
  }
  assert.deepEqual(docs.requests, [['GET','/cross',null],['GET','/fetch',null]]);
  assert.deepEqual(other.requests, []);
});

// Found in hosted CI (pull_request run 49991393588, 2026-12-17): the /fetch case above was
// accepted once. The page's request reaches this tool's request handler by a different path
// from the page's answers, so on a busy machine the table could be read, and the browser
// closed, before the request was counted. Extraction now sends one settle request of its own
// from an isolated world of the page after reading the table, and judges the page only once
// that request has come back: the page's earlier requests are counted first.
test('actual Chromium judges page activity only after its own settle request', {skip:live}, async t => {
  // Each page fires a request at a different moment; /patched replaces the page's fetch.
  const during = "<script>const style = getComputedStyle; window.getComputedStyle = (...args) => " +
    "{ fetch('/must-not-fetch').catch(()=>{}); window.getComputedStyle = style; return style(...args); };</script>";
  const late = rendered.replace("document.body.append(marker);",
    "document.body.append(marker); setTimeout(() => fetch('/must-not-fetch').catch(()=>{}), 0);");
  const patched = "<script>window.fetch = () => new Promise(() => {}); " +
    "window.XMLHttpRequest = function () { throw new Error('no requests'); };</script>";
  const docs = await server(t, (req, res) => html(res, subject + table + ({
    '/during': rendered + during, '/late': late, '/patched': rendered + patched}[req.url] ?? rendered)));
  // The refusal must come from the judgment made before any row is shaped ("check the exact
  // preview ..."), not from the last look taken after the browser closed ("unexpected page
  // activity"), which sees a late request only when its count arrives before the browser dies.
  // Without the settle request about one /during run in three was caught only by that last look.
  const paths = [...Array(6).fill('/during'), '/late', '/late'];
  for (const path of paths) {
    await assert.rejects(inspectPreview(docs.origin + path, {...chosen, waitFor:'Table ready'}),
      /^Error: Table extraction refused: check the exact preview, table shape, or page activity\.$/, path);
  }
  const accepted = await inspectPreview(docs.origin + '/patched', {...chosen, waitFor:'Table ready'});
  assert.deepEqual(accepted.rows.map(row => row.cells), [['flute','cuts material'],['shank','held by toolholder']]);
  assert.deepEqual(docs.requests, [...paths, '/patched'].map(path => ['GET', path, null]));
  console.log('Pinned Chromium judged table pages only after its own settle request: requests sent while ' +
              'or after the table was read were refused, and the settle request never reached the preview');
});

test('actual Chromium refuses redirect, hidden cell, and non-rectangular table', {skip:live}, async t => {
  const docs = await server(t, (req, res) => {
    if (req.url === '/redirect') {res.writeHead(302,{location:'/must-not-follow'}); res.end(); return;}
    const malformed = req.url === '/hidden' ? '<td hidden>Private value</td><td>External</td>' : '<td colspan="2">Private value</td>';
    html(res, subject + table.replace('<tbody></tbody>', `<tbody><tr>${malformed}</tr></tbody>`));
  });
  for (const path of ['/redirect','/hidden','/shape']) {
    const refused = await run(process.execPath, [cli, docs.origin + path, '--extract-table', 'reference'],
      {timeout:18_000}).then(() => null, error => error);
    assert.equal(refused?.code, 2);
    assert.equal(refused.stdout, '');
    assert.match(refused.stderr, /^Table extraction refused/);
    assert.doesNotMatch(refused.stderr, /Private value/);
  }
  assert.deepEqual(docs.requests.map(entry => entry[1]), ['/redirect','/hidden','/shape']);
});
