import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {once} from 'node:events';
import http from 'node:http';
import {test} from 'node:test';
import {inspectPreview} from './inspect-preview.mjs';

const pin = value => createHash('sha256').update(value).digest('hex');
const enabled = process.env.XENTECK_PREVIEW_FIELDS_TEST === '1';

test('refuses noncanonical URLs, unbounded IDs, and combined modes before the selected GET', async () => {
  const root='http://127.0.0.1:32177/';
  const options={extractFields:'sku,status',sourceSha256:'a'.repeat(64)};
  for (const [url, changes] of [
    [root+'?x=1',{}], [root+'?',{}], [root+'a/../b',{}], [root+'%70in',{}],
    ['http://localhost:32177/',{}], [root,{sourceSha256:undefined}], [root,{sourceSha256:'A'.repeat(64)}],
    [root,{extractFields:'sku,sku'}], [root,{extractFields:'sku, status'}], [root,{extractFields:'sku,[]'}],
    [root,{extractFields:'a,b,c,d,e,f,g,h,i'}], [root,{waitFor:'cue'}], [root,{extractTable:'data'}],
    [root,{followLink:'Open'}], [root,{downloadLink:'Download'}], [root,{screenshot:'/tmp/never.png'}],
    [root,{clickButton:'Click',expectVisible:'new'}], [root,{destinationSha256:'0'.repeat(64)}],
  ]) await assert.rejects(inspectPreview(url,{...options,...changes}), error => {
    assert.doesNotMatch(error.message,/Field review refused/);
    return true;
  });
});

test('real Chromium CLI extracts only pinned visible fields with one anonymous document request',
  {skip:!enabled,timeout:60000}, async t => {
    const requests=[], foreign=[];
    const pages = new Map();
    const sibling = http.createServer((req,res)=>{foreign.push(req.url);res.end('unexpected');});
    const main = http.createServer((req,res)=>{
      requests.push([req.method,req.url,req.headers.cookie,req.headers.authorization,req.headers.referer]);
      if (req.url === '/redirect') return res.writeHead(302,{location:'/good'}).end();
      res.setHeader('content-type', req.url === '/wrong-type' ? 'text/plain' : 'text/html; charset=utf-8');
      res.setHeader('set-cookie','test=synthetic');
      if (req.url === '/attachment') res.setHeader('content-disposition','attachment; filename=fixture.html');
      return res.end(pages.get(req.url));
    });
    t.after(async()=>{await Promise.all([main,sibling].map(s=>new Promise(resolve=>s.close(resolve))));});
    await Promise.all([main,sibling].map(async s=>{s.listen(0,'127.0.0.1');await once(s,'listening');}));
    const root='http://127.0.0.1:'+main.address().port;
    const other='http://127.0.0.1:'+sibling.address().port;
    const sku='<div id="sku"> XT-42 </div>';
    const status='<output id="state"> Ready\n now </output>';
    const good='<title>Unselected title</title>'+sku+status+'<div id="private">DO_NOT_DISCLOSE</div>'+
      '<script>document.getElementById("sku").innerText="Changed";fetch("/not-called")</script>'+
      '<img src="'+other+'/no-image"><link rel="stylesheet" href="/not-loaded.css">';
    for (const [name, body] of Object.entries({
      good,duplicate:sku+status+'<span hidden id="sku">duplicate</span>', hidden:sku+'<div hidden>'+status+'</div>',
      transparent:sku+'<div style="opacity:0">'+status+'</div>', aria:sku+'<div aria-hidden="TRUE">'+status+'</div>',
      nested:'<div id="sku"><span>nested</span></div>'+status, form:'<form>'+sku+'</form>'+status,
      missing:sku, oversized:'<div id="sku">'+'é'.repeat(129)+'</div>'+status,
      control:'<div id="sku">Control&#8238;</div>'+status,
      frame:sku+status+'<iframe src="'+other+'/no-frame"></iframe>',
      refresh:'<meta http-equiv="refresh" content="0; url=/good">'+sku+status,
      attachment:good, 'wrong-type':good, malformed:Buffer.from([0xff,0xfe]), redirect:good,
      tooLarge:' '.repeat(256*1024+1)+sku+status,
    })) pages.set('/'+name,body);
    const options=path=>({extractFields:'state,sku',sourceSha256:pin(pages.get(path))});
    const args=['scripts/inspect-preview.mjs',root+'/good','--extract-fields','state,sku',
      '--source-sha256',pin(good)];
    const child=spawn(process.execPath,args,{cwd:new URL('..',import.meta.url),stdio:['ignore','pipe','pipe']});
    let stdout='',stderr='';
    child.stdout.setEncoding('utf8').on('data',chunk=>{stdout+=chunk;});
    child.stderr.setEncoding('utf8').on('data',chunk=>{stderr+=chunk;});
    assert.deepEqual(await once(child,'close'),[0,null],stderr);
    assert.doesNotMatch(stdout,/DO_NOT_DISCLOSE|Changed|Unselected/);
    assert.deepEqual(JSON.parse(stdout),{origin:root,document:{path:'/good',sha256:pin(good)},
      fields:[{id:'state',text:'Ready now'},{id:'sku',text:'XT-42'}],status:200,untrusted:true});
    assert.deepEqual(requests.splice(0),[['GET','/good',undefined,undefined,undefined]]);
    for (const path of [...pages.keys()].filter(path=>path!=='/good')) {
      await assert.rejects(inspectPreview(root+path,options(path)),/Field review refused/);
      assert.deepEqual(requests.splice(0),[['GET',path,undefined,undefined,undefined]]);
    }
    await assert.rejects(inspectPreview(root+'/good',{...options('/good'),sourceSha256:'0'.repeat(64)}),
      /Field review refused/);
    assert.deepEqual(requests,[['GET','/good',undefined,undefined,undefined]]);
    assert.deepEqual(foreign,[]);
    console.log('Pinned Chromium extracted only two exact visible local fields after one anonymous document GET');
  });
