import {test,expect} from '@playwright/test';

const TOKEN='public-browser-test-fixture-token-only';
const auth={Authorization:'Bearer '+TOKEN};
const auditURL=key=>'/tasks/'+key+'/events';
const seenRows=page=>page.getByRole('region',{name:'Task audit'}).locator('summary span');
const status=page=>page.getByRole('region',{name:'Task audit'}).getByRole('status');
const openAudit=page=>page.getByRole('button',{name:'View task audit'});
const continueAudit=page=>page.getByRole('button',{name:'Continue audit'});
const openTask=(page,key)=>page.getByRole('button',{name:'Open task '+key,exact:true}).click();
async function task(request,allow_file_write=false){
  const response=await request.post('/tasks',{headers:auth,data:{prompt:'Synthetic browser audit task',allow_file_write}});
  expect(response.status()).toBe(201);
  return (await response.json()).id;
}
async function unlock(page){
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await expect(page.getByRole('button',{name:'Lock console'})).toBeEnabled();
}

test('explicitly continues the same task audit without replay or background audit reads',async({page,request})=>{
  const first=await task(request,true), second=await task(request);
  const seen=[];
  page.on('request',r=>{if(r.url().endsWith('/events'))seen.push(r);});
  await page.goto('/console/');
  await unlock(page);
  await openTask(page,first);
  await expect(openAudit(page)).toBeEnabled();
  expect(seen).toHaveLength(0);

  await openAudit(page).click();
  await expect(status(page)).toHaveText('Audit read finished.');
  await expect(seenRows(page)).toHaveText(['#1']);
  await page.getByRole('button',{name:'Run / resume'}).click();
  await expect(page.getByText('APPROVAL REQUIRED',{exact:true})).toBeVisible();
  expect(seen).toHaveLength(1);

  await continueAudit(page).click();
  await expect(status(page)).toHaveText('Audit read finished.');
  expect(await seen[1].headerValue('Last-Event-ID')).toBe('1');
  const ids=await seenRows(page).allTextContents();
  expect(ids).toEqual(Array.from({length:ids.length},(_,i)=>'#'+(i+1)));
  expect(ids.length).toBeGreaterThan(3);

  await continueAudit(page).click();
  await expect(status(page)).toHaveText('No new audit events.');
  expect(await seen[2].headerValue('Last-Event-ID')).toBe(ids.at(-1).slice(1));
  await expect(seenRows(page)).toHaveText(ids);
  await openTask(page,second);
  await expect(continueAudit(page)).toHaveCount(0);
  await expect(page.getByRole('region',{name:'Task audit'})).toHaveCount(0);
  expect(seen).toHaveLength(3);
  await openAudit(page).click();
  await expect(seenRows(page)).toHaveText(['#1']);
  expect(await seen[3].headerValue('Last-Event-ID')).toBe(null);
  await expect(status(page)).toHaveText('Audit read finished.');
  await page.getByRole('button',{name:'Lock console'}).click();
  await unlock(page);
  await openTask(page,second);
  await expect(continueAudit(page)).toHaveCount(0);
  expect(seen).toHaveLength(4);
  expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
  console.log('Chromium continued only explicit same-task audit reads without replay and cleared the cursor on selection and lock');
});

test('malformed audit preserves the last complete ID and lock aborts a pending continuation',async({page,request})=>{
  const key=await task(request);
  const endpoint='**'+auditURL(key);
  await page.goto('/console/');
  await unlock(page);
  await openTask(page,key);
  await openAudit(page).click();
  await expect(status(page)).toHaveText('Audit read finished.');
  await page.route(endpoint,route=>route.fulfill({contentType:'text/event-stream',
    body:'id: 2\nevent: audit\ndata: {"seq":99,"kind":"mismatch","payload":{"text":"WRONG_AUDIT"}}\n\n'}),{times:1});
  await continueAudit(page).click();
  await expect(status(page)).toHaveText('Audit read interrupted. Continue audit to retry from the last event.');
  await expect(seenRows(page)).toHaveText(['#1']);
  await expect(page.getByText('WRONG_AUDIT')).toHaveCount(0);

  let release;
  const held=new Promise(resolve=>{release=resolve;});
  await page.route(endpoint,async route=>{
    await held;
    await route.abort().catch(()=>{});
  },{times:1});
  try{
    const started=page.waitForRequest(r=>r.url().endsWith(auditURL(key)));
    await continueAudit(page).click();
    expect(await (await started).headerValue('Last-Event-ID')).toBe('1');
    await expect(status(page)).toHaveText('Reading task audit…');
    const aborted=page.waitForEvent('requestfailed',r=>r.url().endsWith(auditURL(key)));
    await page.getByRole('button',{name:'Lock console'}).click();
    expect((await aborted).failure()?.errorText).toContain('ABORTED');
    await expect(page.getByRole('heading',{name:'Unlock the console'})).toBeVisible();
    await expect(page.getByRole('region',{name:'Task audit'})).toHaveCount(0);
  }finally{release();}
  console.log('Chromium kept the last complete audit ID after a malformed frame and aborted a pending read on lock');
});

test('an expired audit session relocks the console and clears visible history',async({page,request})=>{
  const key=await task(request);
  await page.goto('/console/');
  await unlock(page);
  await openTask(page,key);
  await openAudit(page).click();
  await expect(status(page)).toHaveText('Audit read finished.');
  await page.route('**'+auditURL(key),route=>route.fulfill({status:401,contentType:'application/json',
    body:JSON.stringify({detail:'operator authentication required'})}),{times:1});
  await continueAudit(page).click();
  await expect(page.getByRole('heading',{name:'Unlock the console'})).toBeVisible();
  await expect(page.getByText('Operator session ended. Unlock the console to continue.')).toBeVisible();
  await expect(page.getByRole('region',{name:'Task audit'})).toHaveCount(0);
  await unlock(page);
  await openTask(page,key);
  await expect(continueAudit(page)).toHaveCount(0);
});
