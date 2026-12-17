// Operator-only inspection of a trusted local preview, not a browser sandbox.
import http from 'node:http';
import { parseArgs } from 'node:util';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';
import { digest, formatTable, readTable, settle, settleRequest, tableId } from './preview-table.mjs';
import { reviewLink, selectLink } from './preview-link.mjs';
import { readArtifact, selectArtifact } from './preview-artifact.mjs';
import { reviewFields, selectFields } from './preview-fields.mjs';
import { selectCapture } from './private-preview-capture.mjs';
import { activateButton, interactionFence, PreviewButtonError, selectButton } from './preview-button.mjs';

const RESOURCE_LIMIT = 1024 * 1024;
const SESSION_LIMIT = 6 * RESOURCE_LIMIT;
const MAX_REQUESTS = 48;
const MIME = /^(?:text\/(?:html|plain|css|javascript)|application\/(?:json|javascript|x-javascript|wasm)|image\/(?:svg\+xml|png|jpeg|webp|gif|x-icon)|font\/(?:woff2?|ttf))(?:\s*;|$)/i;

export function localPreview(value) {
  if (typeof value !== 'string' || value.length > 700 ||
      !/^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}(?:\/[^\s\\#]*)?$/.test(value)) {
    throw new Error('Provide a trusted local preview such as http://127.0.0.1:3000/.');
  }
  const url = new URL(value);
  if (!url.port) throw new Error('Use an explicit non-default local preview port.');
  return url;
}

function localGet(url, signal, consume) {
  return new Promise((resolve, reject) => {
    // Fixed literal destination. No browser headers, cookies, host proxy or redirects.
    const req = http.get({
      hostname: '127.0.0.1', port: url.port, path: url.pathname + url.search,
      agent: false, signal, headers: { 'Accept-Encoding': 'identity' },
    }, (res) => {
      res.on('error', reject);
      const status = res.statusCode;
      const contentType = res.headers['content-type'] || 'text/plain';
      const encoding = res.headers['content-encoding'] || 'identity';
      if (!status || status < 200 || (status >= 300 && status < 400) || encoding !== 'identity' ||
          !MIME.test(contentType) || res.headers['content-disposition']) {
        res.destroy();
        reject(new Error('Unsupported response or redirect.'));
        return;
      }
      const parts = [];
      let size = 0;
      res.on('data', (part) => {
        size += part.length;
        if (size > RESOURCE_LIMIT || !consume(part.length)) {
          res.destroy();
          reject(new Error('Preview exceeded its byte budget.'));
        } else {
          parts.push(part);
        }
      });
      res.on('end', () => resolve({status, contentType, body: Buffer.concat(parts)}));
    });
    req.on('error', reject);
  });
}

const clean = (text, limit) => text.replace(/[\u0000-\u001f\u007f-\u009f]/g, ' ').trim().slice(0, limit);

export async function inspectPreview(raw, {
  waitFor, timeout = 7000, screenshot, workspace, width, height, clickButton, expectVisible, extractTable,
  followLink, downloadLink, artifact, destination, sourceSha256, destinationSha256, extractFields,
} = {}) {
  const target = localPreview(raw);
  const selection = selectButton(clickButton, expectVisible);
  const fence = interactionFence();
  const table = tableId(extractTable);
  if (table && (selection || screenshot !== undefined || target.search)) {
    throw new Error('Table extraction needs a query-free preview and cannot click or capture screenshots.');
  }
  if (!Number.isInteger(timeout) || timeout < 500 || timeout > 12000) {
    throw new Error('Choose a timeout from 500 to 12000 milliseconds.');
  }
  if (extractFields !== undefined) {
    if (selection || table || [waitFor, screenshot, workspace, width, height, followLink, downloadLink,
      artifact, destination, destinationSha256].some(v => v !== undefined)) {
      throw new Error('Field review is a separate mode and cannot wait, click, follow, download, or capture.');
    }
    return reviewFields(selectFields(raw, target, extractFields, sourceSha256), timeout, localGet);
  }
  if (downloadLink !== undefined || artifact !== undefined) {
    if (downloadLink === undefined || artifact === undefined || workspace === undefined ||
        selection || table || [followLink,waitFor,screenshot,width,height].some(v => v !== undefined)) {
      throw new Error('Artifact mode needs --download-link, --artifact and --workspace without other preview modes.');
    }
    const selected = selectLink(raw, target, {followLink:downloadLink, destination, sourceSha256,
      destinationSha256}, localPreview);
    const publish = await selectArtifact(artifact, workspace);
    const {body, report} = await reviewLink(selected, timeout, localGet, readArtifact);
    await publish(body);
    return report;
  }
  const link = selectLink(raw, target, {followLink, destination, sourceSha256, destinationSha256}, localPreview);
  if (link) {
    if (selection || table || [waitFor,screenshot,workspace,width,height].some(v => v !== undefined)) {
      throw new Error('Link review is a separate mode and cannot wait, click, extract, or capture.');
    }
    return reviewLink(link, timeout, localGet);
  }
  if (waitFor != null && (typeof waitFor !== 'string' || !waitFor.trim() || waitFor.length > 120)) {
    throw new Error('Provide a nonempty visible text cue of at most 120 characters.');
  }

  if (screenshot === undefined && [workspace,width,height].some(value => value !== undefined)) {
    throw new Error('Workspace and viewport options require --screenshot.');
  }
  const capture = screenshot === undefined ? null : await selectCapture(screenshot,workspace,width,height);
  let png;
  let inspected;
  let documentHash, navigations = 0, tableEscape = false, settled = false;
  const settleHref = table ? settleRequest(target.origin) : null;
  const browser = await chromium.launch({
    headless: true, timeout,
    // Defense in depth, not a host-level network boundary. The actual allowed
    // HTTP traffic is fulfilled by our fixed-origin Node relay.
    proxy: {server: 'http://127.0.0.1:1', bypass: '<-loopback>'},
    args: ['--disable-background-networking', '--disable-quic',
      '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
  });
  const controller = new AbortController();
  const deadline = performance.now() + timeout;
  const alarm = setTimeout(() => {
    controller.abort();
    void browser.close().catch(() => {});
  }, timeout);
  const errors = [];
  const rememberError = (kind, message) => {
    if (errors.length < 8) errors.push({kind, message: clean(message, 200)});
  };
  let attempted = 0, blocked = 0, totalBytes = 0, failures = 0;
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false,
      ...(capture ? {viewport:capture.viewport,deviceScaleFactor:1} : {}) });
    await context.routeWebSocket('**/*', ws => {
      blocked += 1;
      fence.refuse();
      return ws.close();
    });
    await context.route('**/*', async route => {
      const request = route.request();
      if (settleHref && request.url() === settleHref && request.method() === 'GET' && !request.isNavigationRequest()) {
        settled = true;  // The tool's own settle request: answered here, never relayed or counted.
        await route.fulfill({status: 204, contentType: 'text/plain', body: ''}).catch(() => {});
        return;
      }
      attempted += 1;
      const url = new URL(request.url());
      const tableBlocked = table && (
        request.isNavigationRequest() ? Boolean(documentHash) || request.frame() !== page.mainFrame() :
          !['script', 'stylesheet'].includes(request.resourceType()));
      if (tableBlocked || fence.refuse() || attempted > MAX_REQUESTS || request.method() !== 'GET' ||
          url.origin !== target.origin || url.username || url.password ||
          (request.isNavigationRequest() && url.href !== target.href)) {
        blocked += 1;
        await route.abort('blockedbyclient').catch(() => {});
        return;
      }
      try {
        const response = await localGet(url, controller.signal, amount => {
          totalBytes += amount;
          return totalBytes <= SESSION_LIMIT;
        });
        if (table && request.isNavigationRequest()) {
          if (response.status !== 200 || !/^text\/html(?:\s*;|$)/i.test(response.contentType)) {
            throw new Error('Table extraction requires the selected HTML document.');
          }
          documentHash = digest(response.body);
        }
        if (response.status >= 400) rememberError('http', `${response.status} ${url.pathname}`);
        await route.fulfill(response);
      } catch {
        failures += 1;
        await route.abort('failed').catch(() => {});
      }
    });
    const page = await context.newPage();
    context.on('page', other => {
      if (other !== page) {
        fence.refuse();
        if (table) tableEscape = true;
        void other.close().catch(() => {});
      }
    });
    if (selection) {
      page.on('framenavigated', () => { fence.refuse(); });
      page.on('download', download => { fence.refuse(); void download.cancel().catch(() => {}); });
      page.on('filechooser', () => { fence.refuse(); });
      page.on('dialog', dialog => { fence.refuse(); void dialog.dismiss().catch(() => {}); });
    }
    if (table) {
      page.on('framenavigated', frame => {
        if (frame === page.mainFrame()) navigations += 1;
        else tableEscape = true;
      });
      page.on('download', download => { tableEscape = true; void download.cancel().catch(() => {}); });
      page.on('dialog', dialog => { tableEscape = true; void dialog.dismiss().catch(() => {}); });
    }
    page.on('pageerror', error => rememberError('page', error.message));
    page.on('console', message => {
      if (message.type() === 'error') rememberError('console', message.text());
    });
    const remaining = () => Math.max(1, Math.floor(deadline - performance.now()));
    const response = await page.goto(target.href, {waitUntil: 'load', timeout: remaining()});
    if (!response || page.url() !== target.href) throw new Error('The selected preview did not finish loading.');
    if (waitFor) await page.getByText(waitFor, {exact: false}).first().waitFor({timeout: remaining()});
    let interaction;
    if (selection) {
      if (response.status() < 200 || response.status() >= 300 || page.url() !== target.href) {
        throw new PreviewButtonError('Button activation requires the selected successful preview.');
      }
      interaction = await activateButton(page, selection, fence, remaining);
      if (page.url() !== target.href || controller.signal.aborted) {
        throw new PreviewButtonError('The selected preview changed during button activation.');
      }
    }
    if (table) {
      const rows = await readTable(page, table, remaining());
      if (!await settle(context, page, settleHref) || !settled) throw new Error('The table page did not settle.');
      if (!documentHash || navigations !== 1 || tableEscape || blocked || failures || errors.length ||
          page.url() !== target.href || controller.signal.aborted) throw new Error('Unexpected browser activity.');
      inspected = formatTable(rows, {origin: target.origin, path: target.pathname, tableId: table,
                                    documentSha256: documentHash});
    } else {
      const snapshot = await page.evaluate(() => ({
        title: document.title.slice(0, 160),
        headings: Array.from(document.querySelectorAll('h1,h2,h3')).slice(0, 12)
          .map(node => (node.innerText || '').slice(0, 160)),
        text: (document.body?.innerText || '').slice(0, 1800),
      }));
      if (capture) {
        if (response.status() < 200 || response.status() >= 300 || page.url() !== target.href) {
          throw new Error('Screenshot requires the selected successful preview.');
        }
        png = await page.screenshot({type:'png',fullPage:false,timeout:remaining()});
        if (page.url() !== target.href || controller.signal.aborted) throw new Error('Screenshot preview changed.');
      }
      inspected = {
        origin: target.origin, path: target.pathname, status: response.status(), untrusted: true,
        title: clean(snapshot.title, 160), headings: snapshot.headings.map(value => clean(value, 160)),
        text: clean(snapshot.text, 1800), errors, requests: {attempted, blocked, failures},
        ...(interaction ? {interaction} : {}),
      };
    }
  } catch (error) {
    fence.check();
    if (error instanceof PreviewButtonError) throw error;
    if (table) throw new Error('Table extraction refused: check the exact preview, table shape, or page activity.');
    throw new Error('Preview inspection did not complete; check the local URL, response type, or visible text cue.');
  } finally {
    clearTimeout(alarm);
    controller.abort();
    await browser.close();
  }
  fence.check();
  if (table && (navigations !== 1 || tableEscape || blocked || failures || errors.length)) {
    throw new Error('Table extraction refused: unexpected page activity.');
  }
  if (capture) inspected.screenshot = await capture.publish(png);
  return inspected;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const {values, positionals} = parseArgs({
      allowPositionals: true, options: {'wait-for': {type: 'string'}, timeout: {type: 'string'}, help: {type:'boolean'},
        'click-button': {type:'string'}, 'expect-visible': {type:'string'}, 'extract-table': {type:'string'}, 'extract-fields': {type:'string'},
        'follow-link': {type:'string'}, 'download-link': {type:'string'}, artifact: {type:'string'},
        'destination': {type:'string'},
        'source-sha256': {type:'string'}, 'destination-sha256': {type:'string'},
        screenshot: {type:'string'}, workspace: {type:'string'}, width: {type:'string'}, height: {type:'string'}},
    });
    if (values.help) {
      console.log('Field review: npm run preview:inspect -- SOURCE_URL --extract-fields ID[,ID] --source-sha256 SHA');
      console.log('Artifact: npm run preview:inspect -- SOURCE_URL --download-link LABEL --destination URL --source-sha256 SHA --destination-sha256 SHA --workspace ABS_DIR --artifact ABS.bin');
      console.log('Link review: npm run preview:inspect -- SOURCE_URL --follow-link LABEL --destination URL --source-sha256 SHA --destination-sha256 SHA');
      console.log('Usage: npm run preview:inspect -- http://127.0.0.1:PORT/PATH [--wait-for TEXT] [--extract-table ID] [--click-button NAME --expect-visible TEXT] [--timeout MS] [--screenshot ABS.png --workspace ABS_DIR [--width PX --height PX]]');
    } else {
      if (positionals.length !== 1) throw new Error('Specify exactly one trusted local preview URL.');
      const result = await inspectPreview(positionals[0], {
        waitFor: values['wait-for'], timeout: values.timeout === undefined ? undefined : Number(values.timeout),
        extractTable: values['extract-table'], extractFields: values['extract-fields'], clickButton: values['click-button'], expectVisible: values['expect-visible'],
        followLink:values['follow-link'], downloadLink:values['download-link'], artifact:values.artifact,
        destination:values.destination,
        sourceSha256:values['source-sha256'], destinationSha256:values['destination-sha256'],
        screenshot:values.screenshot, workspace:values.workspace,
        width:values.width === undefined ? undefined : Number(values.width),
        height:values.height === undefined ? undefined : Number(values.height),
      });
      console.log(JSON.stringify(result));
    }
  } catch (error) {
    console.error(error.message.split('\n')[0]);
    process.exitCode = 2;
  }
}
