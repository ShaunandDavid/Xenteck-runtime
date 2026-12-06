import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import http from 'node:http';
import {once} from 'node:events';
import {spawn} from 'node:child_process';
import {test} from 'node:test';
import {inspectPreview} from './inspect-preview.mjs';

const pin = bytes => createHash('sha256').update(bytes).digest('hex');
const untouched = '0'.repeat(64);
const enabled = process.env.XENTECK_PREVIEW_LINK_TEST === '1';

test('link mode refuses incomplete, foreign, noncanonical or combined selections before a browser starts', async () => {
  const root = 'http://127.0.0.1:32177/';
  const options = {followLink:'Details', destination:root+'details',
    sourceSha256:untouched, destinationSha256:untouched};
  for (const [source, overrides] of [
    [root,{destination:undefined}], [root,{destination:root}],
    [root,{destination:'http://127.0.0.1:32178/details'}],
    [root,{destination:root+'details?'}], [root,{destination:root+'a/../details'}],
    [root,{destination:root+'details#end'}], [root,{destination:root+'%64etails'}],
    [root,{destination:root+'details?q=yes'}], [root+'?q=yes',{}],
    [root,{sourceSha256:'a'.repeat(63)}], [root,{followLink:' Details'}],
    [root,{extractTable:'one'}], [root,{waitFor:'Details'}],
    [root,{screenshot:'/tmp/never.png'}], [root,{clickButton:'One',expectVisible:'Two'}],
  ]) await assert.rejects(inspectPreview(source,{...options,...overrides}));
});

test('real Chromium reviews a pinned native link without clicking or authorizing page requests',
  {skip:!enabled,timeout:60000}, async t => {
    const requests = [], foreign = [];
    const main = http.createServer((req,res)=>{
      requests.push([req.method, req.url, req.headers.cookie, req.headers.authorization, req.headers.referer]);
      if (req.url === '/redirect') {
        res.writeHead(302,{location:'/details'}).end();
      } else {
        res.setHeader('content-type','text/html; charset=utf-8');
        res.setHeader('set-cookie','private=synthetic');
        if (req.url === '/download') res.setHeader('content-disposition','attachment; filename="file.html"');
        res.end(pages.get(req.url) ?? 'undeclared');
      }
    });
    const sibling = http.createServer((req,res)=>{foreign.push(req.url);res.end('unexpected');});
    t.after(async()=>{ await Promise.all([main,sibling].map(server=>new Promise(resolve=>server.close(resolve)))); });
    await Promise.all([main,sibling].map(async server=>{server.listen(0,'127.0.0.1');await once(server,'listening');}));
    const root = 'http://127.0.0.1:'+main.address().port;
    const second = 'http://127.0.0.1:'+sibling.address().port;
    const landing = '<title>Fixture details</title><h1>Details</h1><script>fetch("/should-not-run")</script>';
    const pages = new Map([
      ['/start','<title>Fixture start</title><a href="/details">Details</a>'+
        '<img src="'+second+'/no"><script>fetch("/should-not-run")</script>'],
      ['/details',landing], ['/download',landing],
      ['/ambiguous','<a href="/details">Details</a><a href="/details">Details</a>'],
      ['/hidden','<div hidden><a href="/details">Details</a></div>'],
      ['/opaque','<div style="opacity:0"><a href="/details">Details</a></div>'],
      ['/external','<a href="'+second+'/details">Details</a>'],
      ['/ping','<a href="/details" ping="/side-effect">Details</a>'],
      ['/handler','<a href="/details" onclick="fetch(\'/side-effect\')">Details</a>'],
      ['/popup','<a href="/details" target="_blank">Details</a>'],
      ['/file','<a href="/download" download>Details</a>'],
      ['/download-link','<a href="/download">Details</a>'],
      ['/redirect-link','<a href="/redirect">Details</a>'],
      ['/base','<base href="'+second+'/"><a href="/details">Details</a>'],
      ['/fragment','<a href="/details#fragment">Details</a>'],
      ['/refresh','<meta http-equiv="refresh" content="0; url=/details"><a href="/details">Details</a>'],
    ]);
    const use = (from,to='/details',overrides={}) => inspectPreview(root+from,{
      followLink:'Details',destination:root+to,sourceSha256:pin(pages.get(from)),
      destinationSha256:pin(pages.get(to) ?? landing), ...overrides,
    });
    const report = await use('/start');
    assert.deepEqual(report,{origin:root,from:{path:'/start',sha256:pin(pages.get('/start'))},
      to:{path:'/details',sha256:pin(landing),title:'Fixture details'},status:200,untrusted:true});
    assert.deepEqual(requests.splice(0),[
      ['GET','/start',undefined,undefined,undefined], ['GET','/details',undefined,undefined,undefined],
    ]);

    for (const from of ['/ambiguous','/hidden','/opaque','/external','/ping','/handler','/popup','/file','/base','/fragment','/refresh']) {
      await assert.rejects(use(from),/Link review refused/);
      assert.deepEqual(requests.splice(0).map(x=>x[1]),[from]);
    }
    await assert.rejects(use('/start','/details',{sourceSha256:untouched}),/Link review refused/);
    assert.deepEqual(requests.splice(0).map(x=>x[1]),['/start']);
    await assert.rejects(use('/start','/details',{destinationSha256:untouched}),/Link review refused/);
    assert.deepEqual(requests.splice(0).map(x=>x[1]),['/start','/details']);
    for (const name of ['redirect','download']) {
      await assert.rejects(use('/'+name+'-link','/'+name),/Link review refused/);
      assert.deepEqual(requests.splice(0).map(x=>x[1]),['/'+name+'-link','/'+name]);
    }

    const child = spawn(process.execPath, ['scripts/inspect-preview.mjs',root+'/start','--follow-link','Details',
      '--destination',root+'/details','--source-sha256',pin(pages.get('/start')),
      '--destination-sha256',pin(landing)],{cwd:new URL('..',import.meta.url),stdio:['ignore','pipe','pipe']});
    let stdout='',stderr='';
    child.stdout.setEncoding('utf8').on('data',chunk=>{stdout+=chunk;});
    child.stderr.setEncoding('utf8').on('data',chunk=>{stderr+=chunk;});
    assert.deepEqual(await once(child,'close'),[0,null],stderr);
    assert.deepEqual(JSON.parse(stdout),report);
    assert.deepEqual(requests.map(x=>x[1]),['/start','/details']);
    assert.deepEqual(foreign,[]);
    console.log('Pinned Chromium reviewed one exact local link with only the two selected anonymous document GETs');
  });
