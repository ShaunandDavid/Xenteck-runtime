import { createHash, randomUUID } from 'node:crypto';

export const tableId = value => {
  if (value === undefined) return null;
  if (typeof value !== 'string' || !/^[a-z][a-z0-9-]{0,47}$/.test(value)) {
    throw new Error('Provide a simple table ID of at most 48 lowercase letters, digits, or hyphens.');
  }
  return value;
};

export const digest = value => createHash('sha256').update(value).digest('hex');

export async function readTable(page, id, timeout) {
  return page.locator('#' + id).evaluate(table => {
    // Return only a small rectangular visible text matrix. No HTML, raw
    // scripts, hrefs, form values, custom selectors, or frame snapshots.
    const visible = node => {
      const style = getComputedStyle(node);
      return node.getClientRects().length && style.visibility === 'visible' && style.display !== 'none';
    };
    if (!(table instanceof HTMLTableElement) || !visible(table) ||
        table.tHead?.rows.length !== 1 || table.tBodies.length !== 1 || table.tFoot) return null;
    const columns = table.tHead.rows[0].cells;
    const body = table.tBodies[0].rows;
    if (columns.length < 1 || columns.length > 6 || body.length < 1 || body.length > 24) return null;
    const cells = (row, tag) => {
      if (row.cells.length !== columns.length) return null;
      const values = [];
      for (const cell of row.cells) {
        if (cell.tagName !== tag || !visible(cell) || cell.rowSpan !== 1 || cell.colSpan !== 1 ||
            cell.querySelector('input,textarea,select,table,script,iframe,object,embed')) return null;
        const raw = cell.innerText;
        if (!raw || raw.length > 320) return null;
        values.push(raw.replace(/[\t\n\r ]+/g, ' ').trim());
      }
      return values;
    };
    return {headers: cells(table.tHead.rows[0], 'TH'), rows: Array.from(body, row => cells(row, 'TD'))};
  }, undefined, {timeout});
}

// A page's request reaches the tool's request handler by another path than the page's answers,
// so on a busy machine the table can be read before a request the page sent earlier is counted
// (hosted CI, 2026-12-17). After reading the table the tool sends one settle request of its own,
// from an isolated world of the page's main frame, and judges the page only once it has come
// back: it travels the frame's one request path behind every request the page sent before it.
// The page cannot see or replace that world's fetch. The handler answers it without relaying it.
export const settleRequest = origin => `${origin}/.xenteck-settle-${randomUUID()}`;

export async function settle(context, page, href) {
  const session = await context.newCDPSession(page);
  try {
    const {frameTree} = await session.send('Page.getFrameTree');
    const {executionContextId} = await session.send('Page.createIsolatedWorld',
      {frameId: frameTree.frame.id, worldName: 'xenteck-table-settle'});
    const {result, exceptionDetails} = await session.send('Runtime.evaluate', {
      contextId: executionContextId, awaitPromise: true, returnByValue: true,
      expression: `fetch(${JSON.stringify(href)}, {cache: 'no-store', credentials: 'omit'}).then(r => r.status, () => 0)`,
    });
    return !exceptionDetails && result?.value === 204;
  } finally {
    await session.detach().catch(() => {});
  }
}

export function formatTable(raw, source) {
  const validText = value => typeof value === 'string' && value.length > 0 && value.length <= 160 &&
    Buffer.byteLength(value, 'utf8') <= 400 && !/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/.test(value);
  if (!raw || !Array.isArray(raw.headers) || raw.headers.length < 1 || raw.headers.length > 6 ||
      !raw.headers.every(validText) || new Set(raw.headers.map(h => h.toLowerCase())).size !== raw.headers.length ||
      !Array.isArray(raw.rows) || raw.rows.length < 1 || raw.rows.length > 24 ||
      !raw.rows.every(row => Array.isArray(row) && row.length === raw.headers.length && row.every(validText))) {
    throw new Error('The selected table is not a supported visible rectangular table.');
  }
  let bytes = 0;
  const rows = raw.rows.map((cells, index) => {
    const row = {cells, row: index + 1};
    bytes += Buffer.byteLength(JSON.stringify(row), 'utf8');
    if (bytes > 12_000) throw new Error('The selected table exceeds the output budget.');
    return {...row, sha256: digest(JSON.stringify({source, headers: raw.headers, ...row}))};
  });
  return {untrusted: true, basis: 'rendered_dom_table', source, headers: raw.headers, rows};
}
