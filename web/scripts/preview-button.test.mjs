import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { once } from 'node:events';
import http from 'node:http';
import { mkdtemp, mkdir, readdir, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { inspectPreview } from './inspect-preview.mjs';
import { activateButton, interactionFence, selectButton } from './preview-button.mjs';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./inspect-preview.mjs', import.meta.url));
const live = process.env.XENTECK_PREVIEW_BUTTON_TEST !== '1' && 'requires pinned Chromium and local sockets';
const selected = {clickButton: 'Show review', expectVisible: 'Review opened'};
const button = '<button id="selected" type="button" aria-label="Show review">Show</button>';
const display = "document.querySelector('h2').textContent = 'Review opened';";
const render = (control = button, effect = display, cue = '') =>
  `<!doctype html><title>Disposable preview</title><link rel="icon" href="data:,">${control}<h2>${cue}</h2>
  <script>document.querySelector('#selected').addEventListener('click', () => { ${effect} });</script>`;

async function server(handler) {
  const observed = [];
  const instance = http.createServer((req, res) => {
    observed.push([req.method, req.url, req.headers.cookie ?? null]);
    res.writeHead(200, {'Content-Type': 'text/html', 'Set-Cookie':'preview=fixture; Path=/'});
    res.end(handler(req));
  });
  instance.on('upgrade', (req, socket) => {
    observed.push(['UPGRADE', req.url, null]);
    socket.destroy();
  });
  instance.listen(0, '127.0.0.1');
  await once(instance, 'listening');
  return {origin: 'http://127.0.0.1:' + instance.address().port, observed,
    close: () => new Promise(resolve => instance.close(resolve))};
}

test('requires paired, distinct, exact printable texts before any browser initialization', async () => {
  assert.equal(selectButton(undefined, undefined), null);
  assert.deepEqual(selectButton('Open', 'Showing'), {button:'Open',cue:'Showing'});
  for (const args of [['Open'], [undefined, 'Cue'], ['Open', 'Open'], ['', 'Cue'],
    ['Open\t', 'Cue'], ['Open', 'Trailing '], ['x'.repeat(121), 'Cue']]) {
    assert.throws(() => selectButton(...args), /distinct exact/);
  }
  await assert.rejects(inspectPreview('http://127.0.0.1:4560/', {clickButton:'Open'}), /distinct exact/);
});

test('the activation flow uses exact visible locators, acts once and never reopens the fence', async () => {
  let activated = 0;
  const node = {
    tagName:'BUTTON', isConnected:true, form:null, getAttribute: () => 'button',
    closest: () => null, matches: () => false, getClientRects: () => [1],
  };
  const fence = interactionFence();
  const visible = {
    count: async () => activated,
    first: () => ({waitFor: async opts => {
      assert.deepEqual(opts, {state:'visible', timeout:5});
      assert.equal(activated, 1);
    }}),
  };
  const control = {count: async () => 1, elementHandle: async ({timeout}) => {
    assert.equal(timeout, 5);
    return {evaluate: async callback => {
      assert.equal(typeof callback, 'function');
      // Run the fixed DOM predicate using minimal, controlled browser stand-ins.
      const previous = {HTMLElement:globalThis.HTMLElement,getComputedStyle:globalThis.getComputedStyle};
      try {
        globalThis.HTMLElement = {prototype:{click() { assert.equal(this, node); activated++; }}};
        globalThis.getComputedStyle = () => ({visibility:'visible'});
        for (const invalid of [{tagName:'DIV'}, {form:{}}, {isConnected:false},
          {getAttribute:() => 'submit'}, {getClientRects:() => []}]) {
          assert.equal(callback({...node,...invalid}), false);
        }
        return callback(node);
      } finally {
        for (const [key, value] of Object.entries(previous)) {
          if (value === undefined) delete globalThis[key];
          else globalThis[key] = value;
        }
      }
    }, dispose: async () => {}};
  }};
  const page = {
    getByRole(role, opts) {
      assert.equal(role, 'button');
      assert.deepEqual(opts, {name:'Open',exact:true});
      return {filter: opts => {assert.deepEqual(opts, {visible:true}); return control;}};
    },
    getByText(text, opts) {
      assert.equal(text, 'Opened');
      assert.deepEqual(opts, {exact:true});
      return {filter: opts => {assert.deepEqual(opts, {visible:true}); return visible;}};
    },
  };
  assert.equal(fence.refuse(), false);
  assert.deepEqual(await activateButton(page, selectButton('Open', 'Opened'), fence, () => 5),
    {action:'dom_button_activation',cue_observed:true});
  assert.equal(activated, 1);
  assert.equal(fence.refuse(), true);
  assert.throws(() => fence.check(), /prohibited browser activity/);
});

test('real Chromium activates one exact native button and observes a newly visible cue',
  {skip:live, timeout:18000}, async () => {
    const preview = await server(() => render(
      `${button}<button type="button" aria-label="Show review" hidden>Duplicate hidden</button>
       <button type="button" aria-label="Show review details">Different accessible name</button>`,
      `${display} const count = document.createElement('p'); count.textContent = 'activated once'; document.body.append(count);`));
    try {
      const result = await run(process.execPath,
        [entry, preview.origin + '/', '--click-button', 'Show review', '--expect-visible', 'Review opened'],
        {timeout:12000});
      const report = JSON.parse(result.stdout);
      assert.deepEqual(report.interaction, {action:'dom_button_activation',cue_observed:true});
      assert.match(report.text, /Review opened/);
      assert.equal(report.text.match(/activated once/g)?.length, 1);
      assert.deepEqual(preview.observed, [['GET','/',null]]);
      console.log('Chromium observed one button activation and one new cue with no interaction network traffic');
    } finally {
      await preview.close();
    }
  });

test('real Chromium refuses ambiguity, preexisting text, and unsafe controls',
  {skip:live, timeout:30000}, async () => {
    const controls = {
      '/ambiguous': render(button + '<button type="button" aria-label="Show review">Duplicate</button>'),
      '/stale': render(button, display, 'Review opened'),
      '/fake': render('<div id="selected" role="button" aria-label="Show review">Fake</div>'),
      '/submit': render('<form action="/submit-target"><button id="selected" aria-label="Show review">Submit</button></form>'),
      '/inside': render('<form action="/submit-target">' + button + '</form>'),
      '/disabled': render(button.replace('id=', 'disabled id=')),
    };
    const preview = await server(req => controls[req.url] || 'Unexpected');
    try {
      for (const [path, expected] of [
        ['/ambiguous', /exactly one visible/], ['/stale', /already visible/], ['/fake', /native type=button/],
        ['/submit', /native type=button/], ['/inside', /outside forms/], ['/disabled', /enabled native/],
      ]) {
        await assert.rejects(inspectPreview(preview.origin + path, selected), expected);
      }
      assert.deepEqual(preview.observed, Object.keys(controls).map(p => ['GET',p,null]));
    } finally {
      await preview.close();
    }
  });

test('real Chromium denies interaction navigation, popups, sockets, and every new request',
  {skip:live, timeout:30000}, async () => {
    const peer = await server(() => 'Unexpected cross-origin contact');
    const effects = {
      '/get-attempt': "fetch('/would-mutate-via-get').catch(() => {});",
      '/post-attempt': "fetch('/would-write', {method:'POST',body:'fixture'}).catch(() => {});",
      '/cross-origin': `fetch(${JSON.stringify(peer.origin + '/out')}).catch(() => {});`,
      '/navigation': "location.hash = 'should-not-be-observed';",
      '/popup': "window.open('/would-open', '_blank');",
      '/socket': "new WebSocket(location.origin.replace('http:', 'ws:') + '/would-upgrade');",
    };
    const preview = await server(req => effects[req.url] ? render(button, display + effects[req.url]) : 'Unexpected');
    const root = await mkdtemp(join(tmpdir(), 'xenteck-action-test-'));
    const workspace = join(root, 'workspace');
    const output = join(root, 'output');
    await mkdir(workspace, {mode:0o700});
    await mkdir(output, {mode:0o700});
    try {
      for (const path of Object.keys(effects)) {
        const options = path === '/get-attempt' ? {...selected, workspace, screenshot:join(output,'refused.png')} : selected;
        await assert.rejects(inspectPreview(preview.origin + path, options), /prohibited browser activity/);
      }
      assert.deepEqual(await readdir(output), []);
      assert.deepEqual(preview.observed, Object.keys(effects).map(p => ['GET',p,null]));
      assert.deepEqual(peer.observed, []);
    } finally {
      await preview.close();
      await peer.close();
      await rm(root, {recursive:true,force:true});
    }
  });
