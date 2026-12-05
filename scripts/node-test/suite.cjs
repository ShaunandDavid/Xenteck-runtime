'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require("node:os");
const {test} = require('node:test');

const scenario = process.env.XENTECK_NODE_TEST_SCENARIO;
const lineTotal = (items) => items.reduce((sum, item) => sum + item.qty * item.cents, 0);

test('isolated worker', () => {
  assert.equal(process.getuid(), 65534);
  assert.equal(process.getgid(), 65534);
  assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
  const status = fs.readFileSync('/proc/self/status', 'utf8');
  assert.match(status, /^NoNewPrivs:\s+1$/m);
  assert.match(status, /^CapEff:\s+0+$/m);
  assert.throws(() => fs.readFileSync('/etc/passwd'), {code: 'ERR_ACCESS_DENIED'});
  assert.throws(() => fs.writeFileSync('/opt/xenteck-node/write-probe', ''), {code: 'ERR_ACCESS_DENIED'});
});

test('empty order', () => assert.equal(lineTotal([]), 0));

test('mixed order', () => {
  assert.ok(['baseline', 'regression'].includes(scenario));
  const total = lineTotal([{qty: 2, cents: 125}, {qty: 1, cents: 80}]);
  const observed = scenario === 'regression' ? total - 80 : total;
  assert.equal(observed, 330, 'fixture subtotal regression');
});
