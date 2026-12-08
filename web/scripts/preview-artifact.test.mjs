import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {createHash} from 'node:crypto';
import {once} from 'node:events';
import {lstat, mkdir, mkdtemp, readFile, readdir, rename, rm, symlink, writeFile} from 'node:fs/promises';
import http from 'node:http';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {promisify} from 'node:util';
import {inspectPreview} from './inspect-preview.mjs';
import {readArtifact, selectArtifact} from './preview-artifact.mjs';

const run = promisify(execFile);
const entry = fileURLToPath(new URL('./inspect-preview.mjs', import.meta.url));
const pin = body => createHash('sha256').update(body).digest('hex');
const zeros = '0'.repeat(64);
const binary = Buffer.from([255,0,128,88,69,78,84,69,67,75,10]);

async function directories(t) {
  const root = await mkdtemp(join(tmpdir(), 'xenteck-preview-artifact-'));
  t.after(() => rm(root,{recursive:true,force:true}));
  const work = join(root,'work'), store = join(root,'private');
  await Promise.all([work,store].map(path=>mkdir(path,{mode:0o700})));
  return {root,work,store};
}

async function serve(t, handle) {
  const server = http.createServer(handle);
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  return 'http://127.0.0.1:' + server.address().port;
}

test('artifact selection refuses crossed modes and origins without requesting a page', async t => {
  const {work,store} = await directories(t);
  const requests = [];
  const root = await serve(t, (req,res)=>{requests.push(req.url); res.end();});
  const output = join(store,'capture.bin');
  const options = {downloadLink:'Artifact', destination:root+'/file', sourceSha256:zeros,
    destinationSha256:zeros, workspace:work, artifact:output};
  for (const [from,overrides] of [
    ['/start',{destination:undefined}], ['/start',{artifact:undefined}], ['/start',{workspace:undefined}],
    ['/start',{destination:'http://127.0.0.1:1/file'}], ['/start',{destination:root+'/file?private=1'}],
    ['/start',{destination:root+'/x/../file'}], ['/start?secret=1',{}],
    ['/start',{destination:root+'/start'}], ['/start',{sourceSha256:'short'}],
    ['/start',{followLink:'Artifact'}], ['/start',{screenshot:output}],
    ['/start',{extractTable:'artifact'}], ['/start',{waitFor:'Artifact'}],
    ['/start',{clickButton:'Run',expectVisible:'Done'}],
  ]) await assert.rejects(inspectPreview(root+from,{...options,...overrides}));
  assert.deepEqual(requests,[]);
  assert.deepEqual(await readdir(store),[]);
});

test('artifact publication preserves other files and refuses unsafe or changed storage', async t => {
  const {root,work,store} = await directories(t);
  const alias = join(root,'alias'), publicDir = join(root,'public');
  await symlink(store,alias);
  await mkdir(publicDir,{mode:0o755});
  for (const file of [join(alias,'x.bin'), join(work,'x.bin'), join(root,'x.bin'),
    join(publicDir,'x.bin'), join(store,'unsafe.sh')]) {
    await assert.rejects(selectArtifact(file,work));
  }
  const target = join(store,'capture.bin');
  const publish = await selectArtifact(target,work);
  await assert.rejects(publish(Buffer.alloc(0)),/byte budget/);
  await assert.rejects(publish(Buffer.alloc(4*1024*1024+1)),/byte budget/);
  const second = await selectArtifact(target,work);
  const results = await Promise.allSettled([publish(binary),second(binary)]);
  assert.equal(results.filter(r=>r.status==='fulfilled').length,1);
  assert.match(results.find(r=>r.status==='rejected').reason.message,/already exists/);
  assert.deepEqual(await readFile(target),binary);
  assert.equal((await lstat(target)).mode & 0o777,0o600);
  assert.deepEqual(await readdir(store),['capture.bin']);
  const afterMove = await selectArtifact(join(store,'after.bin'),work);
  const old = join(root,'old');
  await rename(store,old);
  await mkdir(store,{mode:0o700});
  await writeFile(join(store,'keep.bin'),'keep');
  await assert.rejects(afterMove(binary),/binding changed/);
  assert.deepEqual(await readdir(store),['keep.bin']);
  assert.deepEqual(await readdir(old),['capture.bin']);
});

test('native HTTP transfer refuses redirect, encoding, wrong type, truncation, timeout, and oversize', async t => {
  const calls = [];
  const common = {'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="ignored.bin"'};
  const root = await serve(t,(req,res)=>{
    calls.push([req.method, req.url, req.headers.cookie, req.headers.authorization, req.headers.referer, req.headers['accept-encoding']]);
    switch(req.url) {
      case '/good': res.writeHead(200,common).end(binary); break;
      case '/redirect': res.writeHead(302,{location:'/elsewhere'}).end(); break;
      case '/encoded': res.writeHead(200,{...common,'content-encoding':'gzip'}).end(binary); break;
      case '/wrong': res.writeHead(200,{...common,'content-type':'text/html'}).end(binary); break;
      case '/inline': res.writeHead(200,{'content-type':'application/octet-stream'}).end(binary); break;
      case '/duplicate': res.writeHead(200,{...common,'Content-Disposition':['attachment','attachment']}).end(binary); break;
      case '/big': res.writeHead(200,common); res.write(Buffer.alloc(4*1024*1024)); res.end(Buffer.alloc(1)); break;
      case '/cut': res.writeHead(200,{...common,'Content-Length':'100'}); res.end(binary); res.socket.end(); break;
      case '/slow': res.writeHead(200,common); res.write(binary); break;
      default: res.writeHead(500).end();
    }
  });
  const get = (path,ms=3000) => readArtifact(new URL(root+path),AbortSignal.timeout(ms));
  assert.deepEqual(await get('/good'),binary);
  for (const path of ['/redirect','/encoded','/wrong','/inline','/duplicate','/big','/cut','/slow']) {
    await assert.rejects(get(path,path==='/slow'?200:3000),/artifact response/);
  }
  assert.deepEqual(calls.map(c=>c[1]),['/good','/redirect','/encoded','/wrong','/inline','/duplicate','/big','/cut','/slow']);
  assert.ok(calls.every(([verb,,cookie,auth,ref,encoding]) =>
    verb==='GET' && cookie===undefined && auth===undefined && ref===undefined && encoding==='identity'));
});

test('real Chromium gates one private exact-byte artifact without browser network or clicks',
  {skip:process.env.XENTECK_PREVIEW_ARTIFACT_TEST !== '1',timeout:60000},async t => {
    const {work,store} = await directories(t);
    const seen = [], foreign = [];
    const second = await serve(t,(req,res)=>{foreign.push(req.url);res.end();});
    const pages = new Map([
      ['/start','<title>Synthetic</title><a href="/binary" download>Save report</a><script>fetch("/side-effect")</script>'+
        '<img src="'+second+'/not-allowed">'],
      ['/ambiguous','<a href="/binary" download>Save report</a><a href="/binary" download>Save report</a>'],
      ['/hidden','<a href="/binary" download hidden>Save report</a>'],
      ['/plain','<a href="/binary">Save report</a>'],
      ['/named','<a href="/binary" download="not-selected">Save report</a>'],
      ['/click','<a href="/binary" download onclick="fetch(\'/side-effect\')">Save report</a>'],
      ['/wrong-link','<a href="/different" download>Save report</a>'],
      ['/redirect-link','<a href="/redirect" download>Save report</a>'],
    ]);
    const root = await serve(t,(req,res)=>{
      seen.push([req.method,req.url,req.headers.cookie,req.headers.authorization,req.headers.referer]);
      if (pages.has(req.url)) {
        res.writeHead(200,{'Content-Type':'text/html','Set-Cookie':'synthetic=1'}).end(pages.get(req.url));
      } else if (req.url === '/binary') {
        res.writeHead(200,{'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="ignored.bin"'}).end(binary);
      } else if (req.url === '/redirect') {
        res.writeHead(302,{location:second+'/redirected'}).end();
      } else res.writeHead(404).end();
    });
    const opts = (from,to='/binary',file='denied.bin') => ({downloadLink:'Save report',destination:root+to,
      sourceSha256:pin(pages.get(from)),destinationSha256:pin(binary),artifact:join(store,file),workspace:work});
    const use = (from,to='/binary',override={}) => inspectPreview(root+from,{...opts(from,to),...override});
    const selected = opts('/start','/binary','selected.bin');
    const child = await run(process.execPath,[entry,root+'/start','--download-link',selected.downloadLink,
      '--destination',selected.destination,'--source-sha256',selected.sourceSha256,
      '--destination-sha256',selected.destinationSha256,'--artifact',selected.artifact,'--workspace',work],{timeout:14000});
    const report = JSON.parse(child.stdout);
    assert.deepEqual(report,{origin:root,from:{path:'/start',sha256:pin(pages.get('/start'))},
      artifact:{path:'/binary',sha256:pin(binary),bytes:binary.length,contentType:'application/octet-stream'},
      status:200,untrusted:true});
    assert.deepEqual(await readFile(selected.artifact),binary);
    assert.equal((await lstat(selected.artifact)).mode & 0o777,0o600);
    assert.deepEqual(seen.splice(0),[
      ['GET','/start',undefined,undefined,undefined],['GET','/binary',undefined,undefined,undefined],
    ]);
    await assert.rejects(use('/start','/binary',{artifact:selected.artifact}),/already exists/);
    assert.deepEqual(seen,[]);
    for (const from of ['/ambiguous','/hidden','/plain','/named','/click','/wrong-link']) {
      await assert.rejects(use(from),/Artifact review refused/);
      assert.deepEqual(seen.splice(0).map(row=>row[1]),[from]);
    }
    await assert.rejects(use('/start','/binary',{sourceSha256:zeros}),/Artifact review refused/);
    assert.deepEqual(seen.splice(0).map(row=>row[1]),['/start']);
    await assert.rejects(use('/start','/binary',{destinationSha256:zeros}),/Artifact review refused/);
    assert.deepEqual(seen.splice(0).map(row=>row[1]),['/start','/binary']);
    await assert.rejects(use('/redirect-link','/redirect'),/Artifact review refused/);
    assert.deepEqual(seen.splice(0).map(row=>row[1]),['/redirect-link','/redirect']);
    assert.deepEqual(await readdir(store),['selected.bin']);
    assert.deepEqual(foreign,[]);
    console.log('Pinned Chromium gated one private exact-byte artifact via only two selected anonymous GETs');
  });
