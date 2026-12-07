// Exact rendered text from reviewed local HTML, not general browsing.
import {chromium} from '@playwright/test';
import {digest} from './preview-table.mjs';

const PATH = /^\/[A-Za-z0-9_./~-]*$/;
const ID = /^[a-zA-Z][a-zA-Z0-9_-]{0,39}$/;
const SHA = /^[0-9a-f]{64}$/;

export function selectFields(raw, target, ids, sha256) {
  if (typeof ids !== 'string' || typeof sha256 !== 'string' || !SHA.test(sha256) ||
      raw !== target.href || raw.includes('?') || !PATH.test(target.pathname)) {
    throw new Error('Field review requires an exact query-free loopback URL and lowercase SHA-256 pin.');
  }
  const fields = ids.split(',');
  if (!fields.length || fields.length > 8 || new Set(fields).size !== fields.length ||
      fields.some(id => !ID.test(id))) {
    throw new Error('Select one to eight distinct comma-separated field IDs.');
  }
  return {target, fields, sha256};
}

export async function reviewFields({target, fields, sha256}, timeout, localGet) {
  const controller = new AbortController();
  const deadline = performance.now() + timeout;
  const remaining = () => Math.max(1, Math.floor(deadline - performance.now()));
  let browser, served = 0, navigations = 0, rejected = false;
  const timer = setTimeout(() => {
    controller.abort();
    void browser?.close().catch(() => {});
  }, timeout);
  try {
    // Only Node performs the exact preselected anonymous GET. Chromium receives
    // no server headers such as cookies and may never make another request.
    let bytes = 0;
    const {status, contentType, body} = await localGet(target, controller.signal,
      size => (bytes += size) <= 256 * 1024);
    if (status !== 200 || !/^text\/html(?:\s*;\s*charset\s*=\s*(?:"utf-8"|utf-8))?$/i.test(contentType) ||
        !body.length || digest(body) !== sha256 || controller.signal.aborted) throw new Error();
    new TextDecoder('utf-8', {fatal:true}).decode(body);
    browser = await chromium.launch({
      headless:true, timeout:remaining(),
      proxy:{server:'http://127.0.0.1:1', bypass:'<-loopback>'},
      args:['--disable-background-networking','--disable-quic',
        '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
    });
    if (controller.signal.aborted) throw new Error();
    const context = await browser.newContext({
      javaScriptEnabled:false, serviceWorkers:'block', acceptDownloads:false,
    });
    await context.routeWebSocket('**/*', ws => { rejected = true; return ws.close(); });
    const page = await context.newPage();
    context.on('page', other => { rejected = true; void other.close().catch(() => {}); });
    page.on('framenavigated', frame => {
      if (++navigations !== 1 || frame !== page.mainFrame() || frame.url() !== target.href) rejected = true;
    });
    page.on('download', download => { rejected = true; void download.cancel().catch(() => {}); });
    page.on('dialog', dialog => { rejected = true; void dialog.dismiss().catch(() => {}); });
    await context.route('**/*', async route => {
      const request = route.request();
      let frame;
      try { frame = request.frame(); } catch { /* not the selected document */ }
      if (rejected || served || !request.isNavigationRequest() || frame !== page.mainFrame() ||
          request.method() !== 'GET' || request.url() !== target.href) {
        rejected = true;
        await route.abort('blockedbyclient').catch(() => {});
        return;
      }
      served += 1;
      await route.fulfill({status:200, contentType:'text/html; charset=utf-8', body, headers:{
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        'Referrer-Policy':'no-referrer', 'Cache-Control':'no-store',
      }});
    });
    const response = await page.goto(target.href,{waitUntil:'load',timeout:remaining()});
    if (!response || response.status() !== 200 || page.url() !== target.href ||
        navigations !== 1 || served !== 1 || rejected) throw new Error();
    const extracted = await page.evaluate(ids => {
      if (document.querySelector('base, meta[http-equiv="refresh" i], iframe, frame, object, embed')) return null;
      const allowed = new Set(['DIV','P','SPAN','H1','H2','H3','H4','DT','DD','TD','TH','LI','OUTPUT']);
      const out = [];
      for (const id of ids) {
        // IDs contain only literal ASCII identifiers validated outside the browser.
        const matches = document.querySelectorAll('[id="' + id + '"]');
        if (matches.length !== 1) return null;
        const item = matches[0];
        const size = item.getBoundingClientRect();
        if (item.namespaceURI !== 'http://www.w3.org/1999/xhtml' || !allowed.has(item.tagName) ||
            item.children.length || !(size.width > 0 && size.height > 0) ||
            item.closest('[hidden], [inert], [aria-hidden="true" i], form') ||
            !item.checkVisibility({opacityProperty:true, visibilityProperty:true, contentVisibilityAuto:true})) return null;
        const text = item.innerText.replace(/[\t\r\n ]+/g, ' ').trim();
        if (!text || new TextEncoder().encode(text).length > 256 || /\p{C}/u.test(text)) return null;
        out.push({id, text});
      }
      return out;
    },fields);
    await context.close();
    if (!extracted || rejected || controller.signal.aborted || deadline <= performance.now() || navigations !== 1) {
      throw new Error();
    }
    return {origin:target.origin,document:{path:target.pathname,sha256},fields:extracted,status:200,untrusted:true};
  } catch {
    throw new Error('Field review refused: check the exact document, selected visible fields, and preview activity.');
  } finally {
    clearTimeout(timer);
    controller.abort();
    await browser?.close();
  }
}
