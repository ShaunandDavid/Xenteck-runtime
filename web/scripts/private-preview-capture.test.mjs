import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFile } from 'node:child_process';
import { once } from 'node:events';
import { lstat, mkdir, mkdtemp, readFile, readdir, rm, symlink, writeFile } from 'node:fs/promises';
import http from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import { selectCapture } from './private-preview-capture.mjs';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./inspect-preview.mjs', import.meta.url));
const outputMode = async path => (await lstat(path)).mode & 0o777;

async function dirs(t) {
  const root = await mkdtemp(join(tmpdir(),'xenteck-capture-'));
  t.after(() => rm(root,{force:true,recursive:true}));
  const work = join(root,'work');
  const store = join(root,'private');
  await mkdir(work,{mode:0o700});
  await mkdir(store,{mode:0o700});
  return {root,work,store};
}

function header() {
  // A synthetic buffer for publication tests only, not an image decoder fixture.
  const data = Buffer.alloc(45);
  Buffer.from([137,80,78,71,13,10,26,10]).copy(data);
  data.writeUInt32BE(13,8);
  data.write('IHDR',12);
  data.writeUInt32BE(320,16);
  data.writeUInt32BE(240,20);
  return data;
}

test('private capture refuses linked, public, overlapping and oversized destinations',async t => {
  const {root,work,store} = await dirs(t);
  const alias = join(root,'alias');
  await symlink(store,alias);
  const published = join(store,'capture.png');
  const world = join(root,'world');
  await mkdir(world,{mode:0o755});
  await writeFile(published,'untouched');
  await assert.rejects(selectCapture(published,work),/already exists/);
  await assert.rejects(selectCapture(join(work,'capture.png'),work),/separate/);
  await assert.rejects(selectCapture(join(root,'capture.png'),work),/separate/);
  await assert.rejects(selectCapture(join(alias,'capture.png'),work),/without aliases/);
  await assert.rejects(selectCapture(join(world,'capture.png'),work),/owner-private/);
  await assert.rejects(selectCapture(join(store,'new.png'),work,1281,240),/viewport/);
  const newCapture = await selectCapture(join(store,'new.png'),work,320,240);
  await assert.rejects(newCapture.publish(Buffer.alloc(4*1024*1024+1)),/bounded viewport PNG/);
  assert.deepEqual(await readdir(store),['capture.png']);
  assert.equal(await readFile(published,'utf-8'),'untouched');
});

test('private capture publishes once and retains a competing file',async t => {
  const {work,store} = await dirs(t);
  const output = join(store,'capture.png');
  const captures = await Promise.all([1,2].map(() => selectCapture(output,work,320,240)));
  const results = await Promise.allSettled(captures.map(c => c.publish(header())));
  assert.equal(results.filter(r => r.status === 'fulfilled').length,1);
  assert.match(results.find(r => r.status === 'rejected').reason.message,/already exists/);
  assert.deepEqual(await readdir(store),['capture.png']);
  assert.equal(await outputMode(output),0o600);
  assert.equal((await readFile(output)).length,45);
});

test('Chromium renders JavaScript into a private bounded PNG and never publishes a redirect',
  {skip:process.env.XENTECK_PREVIEW_CAPTURE_TEST !== '1', timeout:25000},async t => {
    const {work,store} = await dirs(t);
    const records = [];
    let color = 'orange';
    const crossOrigin = [];
    const peer = http.createServer((req,res) => { crossOrigin.push(req.url); res.end('not selected'); });
    peer.listen(0,'127.0.0.1');
    await once(peer,'listening');
    t.after(() => new Promise(resolve => peer.close(resolve)));
    const external = 'http://127.0.0.1:'+peer.address().port+'/forbidden';
    const service = http.createServer((req,res) => {
      records.push([req.method,req.url,req.headers.cookie]);
      if (req.url === '/redirect') {
        res.writeHead(302,{Location:'/must-not-follow'}); res.end(); return;
      }
      if (req.url === '/render') {
        res.writeHead(200,{'Content-Type':'application/json'});
        res.end(JSON.stringify({color})); return;
      }
      res.writeHead(200,{'Content-Type':'text/html','Set-Cookie':'synthetic=1'});
      res.end(`<body style="min-height:4000px"><script>
        fetch(${JSON.stringify(external)}).catch(()=>{});
        fetch("/render").then(r=>r.json()).then(data=>{
          document.body.style.background=data.color;document.body.textContent="Rendered fixture";
        });
      </script></body>`);
    });
    service.listen(0,'127.0.0.1');
    await once(service,'listening');
    t.after(() => new Promise(resolve => service.close(resolve)));
    const origin = 'http://127.0.0.1:' + service.address().port;
    const shot = (path,url='/?private-sentinel') => run(process.execPath,[entry,origin+url,'--wait-for','Rendered fixture',
      '--screenshot',path,'--workspace',work,'--width','390','--height','300'],{timeout:10000});
    const firstPath = join(store,'first.png');
    const first = JSON.parse((await shot(firstPath)).stdout);
    color = 'purple';
    const secondPath = join(store,'second.png');
    const second = JSON.parse((await shot(secondPath)).stdout);
    assert.match(first.text,/Rendered fixture/);
    assert.equal(first.path,'/');
    assert.equal(first.origin,origin);
    assert.ok(!JSON.stringify(first).includes('private-sentinel'));
    assert.notEqual(first.screenshot.sha256,second.screenshot.sha256);
    for (const [path,report] of [[firstPath,first],[secondPath,second]]) {
      const bytes = await readFile(path);
      assert.deepEqual(
        [bytes.readUInt32BE(16),bytes.readUInt32BE(20),report.screenshot.width,report.screenshot.height],
        [390,300,390,300]);
      assert.equal(report.screenshot.bytes,bytes.length);
      assert.equal(report.screenshot.sha256,createHash('sha256').update(bytes).digest('hex'));
      assert.equal(report.screenshot.authenticity,'not_attested');
      assert.equal(await outputMode(path),0o600);
    }
    const denied = join(store,'denied.png');
    await assert.rejects(shot(denied,'/redirect'),/did not complete/);
    await assert.rejects(lstat(denied),{code:'ENOENT'});
    assert.ok(records.some(([,path]) => path === '/render'));
    assert.deepEqual(crossOrigin,[]);
    assert.ok(first.requests.blocked >= 1);
    assert.ok(records.every(([verb,path,cookie]) => verb === 'GET' && path !== '/must-not-follow' && cookie === undefined));
    await assert.rejects(shot(firstPath),/already exists/);
    assert.deepEqual((await readdir(store)).sort(),['first.png','second.png']);
    console.log('Chromium captured two distinct JavaScript-rendered private viewport PNGs and refused redirect');
  });
