// Explicit, static review of one link on a trusted disposable local app.
// The browser only sees response bytes already selected by the operator.
import { chromium } from '@playwright/test';
import { digest } from './preview-table.mjs';

const SHA = /^[0-9a-f]{64}$/;
const PATH = /^\/[A-Za-z0-9_./~-]*$/;

export function selectLink(raw, target, {followLink, destination, sourceSha256, destinationSha256}, localPreview) {
  if ([followLink, destination, sourceSha256, destinationSha256].every(v => v === undefined)) return null;
  if (typeof followLink !== 'string' || !followLink.length || followLink.length > 120 ||
      followLink !== followLink.trim() || /[\u0000-\u001f\u007f-\u009f]/u.test(followLink) ||
      typeof sourceSha256 !== 'string' || !SHA.test(sourceSha256) ||
      typeof destinationSha256 !== 'string' || !SHA.test(destinationSha256)) {
    throw new Error('Supply an exact link label and both lowercase SHA-256 document pins.');
  }
  const next = localPreview(destination);
  if (raw !== target.href || destination !== next.href || next.origin !== target.origin || next.href === target.href || target.search || next.search ||
      !PATH.test(target.pathname) || !PATH.test(next.pathname)) {
    throw new Error('Link review requires distinct query-free paths on one trusted loopback origin.');
  }
  return {label: followLink, target, next, sourceSha256, destinationSha256};
}

export async function reviewLink(selection, timeout, localGet, readArtifact) {
  const {label, target, next, sourceSha256, destinationSha256} = selection;
  const controller = new AbortController();
  const deadline = performance.now() + timeout;
  let browser, alarm, rejected = false, expected;
  let navigations = 0, served = 0;
  try {
    browser = await chromium.launch({
      headless: true, timeout,
      proxy: {server: 'http://127.0.0.1:1', bypass: '<-loopback>'},
      args: ['--disable-background-networking', '--disable-quic',
        '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
    });
    const remaining = () => Math.max(1, Math.floor(deadline - performance.now()));
    alarm = setTimeout(() => {
      controller.abort();
      void browser.close().catch(() => {});
    }, remaining());
    const context = await browser.newContext({javaScriptEnabled: false, serviceWorkers: 'block', acceptDownloads: false});
    await context.routeWebSocket('**/*', ws => { rejected = true; return ws.close(); });
    const page = await context.newPage();
    context.on('page', other => { rejected = true; void other.close().catch(() => {}); });
    page.on('framenavigated', frame => {
      navigations += 1;
      if (!expected || frame !== page.mainFrame() || frame.url() !== expected.url.href) rejected = true;
    });
    page.on('download', download => { rejected = true; void download.cancel().catch(() => {}); });
    page.on('dialog', dialog => { rejected = true; void dialog.dismiss().catch(() => {}); });
    await context.route('**/*', async route => {
      const request = route.request();
      let frame;
      try { frame = request.frame(); } catch { /* No eligible frame. */ }
      if (!expected?.body || rejected || !request.isNavigationRequest() || frame !== page.mainFrame() ||
          request.method() !== 'GET' || request.url() !== expected.url.href) {
        rejected = true;
        await route.abort('blockedbyclient').catch(() => {});
        return;
      }
      const {body, contentType} = expected;
      expected.body = null;
      served += 1;
      await route.fulfill({status:200, contentType, body, headers:{
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        'Referrer-Policy':'no-referrer', 'Cache-Control':'no-store',
      }});
    });

    async function load(url, pin, number) {
      if (rejected || controller.signal.aborted) throw new Error();
      // The browser route never calls the relay. No redirects, credentials or browser headers.
      const {status, contentType, body} = await localGet(url, controller.signal, () => true);
      if (status !== 200 || !/^text\/html(?:\s*;|$)/i.test(contentType) || digest(body) !== pin ||
          rejected || controller.signal.aborted) throw new Error();
      expected = {url, contentType, body};
      const response = await page.goto(url.href, {waitUntil:'load', timeout:remaining()});
      if (!response || response.status() !== 200 || rejected || page.url() !== url.href ||
          navigations !== number || served !== number || expected.body !== null) throw new Error();
      const unsafe = await page.evaluate(() => Boolean(document.querySelector(
        'base, meta[http-equiv="refresh" i], iframe, frame, object, embed')));
      if (unsafe || rejected) throw new Error();
    }

    await load(target, sourceSha256, 1);
    // Compare rendered label and literal destination, without dispatching a click or event.
    const eligible = await page.evaluate(({label, href, path, isArtifact}) => {
      const matches = [...document.querySelectorAll('a[href]')].filter(anchor =>
        anchor.innerText.trim() === label && anchor.getClientRects().length > 0 &&
        anchor.getBoundingClientRect().width > 0 && anchor.getBoundingClientRect().height > 0 &&
        anchor.checkVisibility({opacityProperty:true, visibilityProperty:true, contentVisibilityAuto:true}) &&
        !anchor.closest('[inert], [hidden], [aria-hidden="true"]'));
      if (matches.length !== 1) return false;
      const anchor = matches[0];
      return anchor.namespaceURI === 'http://www.w3.org/1999/xhtml' &&
        !['ping','target','onclick','accesskey'].some(attr => anchor.hasAttribute(attr)) &&
        (isArtifact ? anchor.getAttribute('download') === '' : !anchor.hasAttribute('download')) &&
        anchor.href === href && [href, path].includes(anchor.getAttribute('href'));
    }, {label, href:next.href, path:next.pathname, isArtifact:Boolean(readArtifact)});
    if (!eligible || rejected || page.url() !== target.href || navigations !== 1) throw new Error();
    if (readArtifact) {
      // Only the reviewed HTML ran through Chromium. Close its routing
      // before the separate anonymous GET; never hand the bytes to a page.
      await context.close();
      if (rejected || controller.signal.aborted || deadline <= performance.now()) throw new Error();
      const body = await readArtifact(next, controller.signal);
      if (controller.signal.aborted || deadline <= performance.now() || digest(body) !== destinationSha256) {
        throw new Error();
      }
      return {body, report:{origin:target.origin, from:{path:target.pathname, sha256:sourceSha256},
        artifact:{path:next.pathname, sha256:destinationSha256, bytes:body.length, contentType:'application/octet-stream'},
        status:200, untrusted:true}};
    }
    await load(next, destinationSha256, 2);
    const title = (await page.title()).replace(/[\u0000-\u001f\u007f-\u009f]/g, ' ').trim().slice(0,160);
    if (rejected || controller.signal.aborted || page.url() !== next.href || navigations !== 2) throw new Error();
    await context.close();
    if (rejected || controller.signal.aborted) throw new Error();
    return {origin:target.origin, from:{path:target.pathname, sha256:sourceSha256},
      to:{path:next.pathname, sha256:destinationSha256, title}, status:200, untrusted:true};
  } catch {
    throw new Error(readArtifact ? 'Artifact review refused: check the exact page, anchor, format and byte pins.' :
      'Link review refused: check the exact documents, link, and preview activity.');
  } finally {
    clearTimeout(alarm);
    controller.abort();
    await browser?.close();
  }
}
