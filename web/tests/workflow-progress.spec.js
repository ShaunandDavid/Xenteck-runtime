import {test,expect} from '@playwright/test';

const TOKEN='public-browser-test-fixture-token-only';
const headers={Authorization:'Bearer '+TOKEN};
const panel=page=>page.getByRole('region',{name:'Workflow progress'});
const explain=page=>page.getByRole('button',{name:'Explain progress'});
const pick=(page,key)=>page.getByRole('button',{name:'Open workflow '+key,exact:true});

async function fixture(request,label){
  const nodes=[
    {label,prompt:'PRIVATE_WORKFLOW_PROGRESS_FIXTURE',profile:'worker',scopes:['files:write'],output:'output.txt'},
    {label:label+'-dependent',prompt:'PRIVATE_WORKFLOW_PROGRESS_DEPENDENT',
      profile:'summarizer',depends_on:[label]},
  ];
  const reply=await request.post('/workflows',{headers,data:{nodes,parallel:2}});
  expect(reply.status()).toBe(201);
  return (await reply.json()).id;
}
async function unlock(page){
  await page.goto('/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await page.getByRole('button',{name:/^Workflows/}).click();
}
async function state(request,key){
  const snapshot=await request.get('/workflows/'+key,{headers});
  expect(snapshot.status()).toBe(200);
  return await snapshot.json();
}
function watch(page){
  const events=[];
  page.on('request',req=>{
    const path=new URL(req.url()).pathname;
    if(path.startsWith('/workflows/'))events.push([req.method(),path]);
  });
  return events;
}

test('phone inspection explains real workflow prerequisites and approval without changing graph state',async({page,request})=>{
  await page.setViewportSize({width:390,height:844});
  const key=await fixture(request,'part-demo');
  const events=watch(page);
  await unlock(page);
  await pick(page,key).click();
  await expect(explain(page)).toBeVisible();
  expect(events.filter(([,path])=>path.endsWith('/progress'))).toEqual([]);
  const before=await state(request,key);
  const path='/workflows/'+key+'/progress';
  const received=page.waitForResponse(response=>new URL(response.url()).pathname===path);
  await explain(page).click();
  const response=await received;
  expect(response.status()).toBe(200);
  expect(response.headers()['cache-control']).toBe('no-store');
  const payload=await response.text();
  expect(payload).not.toMatch(/PRIVATE_WORKFLOW|output\.txt|task_id|operation/);
  await expect(panel(page).getByText('Eligible on the next valid tick',{exact:false})).toBeVisible();
  await expect(panel(page).getByText('Waiting for a prerequisite',{exact:false})).toBeVisible();
  expect(await state(request,key)).toEqual(before);
  expect(events.filter(([,route])=>route.endsWith('/progress'))).toEqual([['GET',path]]);
  expect(events.every(([method])=>method==='GET')).toBe(true);

  await page.getByRole('button',{name:'Run next node'}).click();
  await expect(page.getByText('NODE APPROVAL REQUIRED',{exact:true})).toBeVisible();
  await expect(panel(page)).toHaveCount(0);
  const waiting=await state(request,key);
  await explain(page).click();
  await expect(panel(page).getByText('Waiting for approval',{exact:false})).toBeVisible();
  await expect(panel(page).getByText('Waiting for a prerequisite',{exact:false})).toBeVisible();
  expect(await state(request,key)).toEqual(waiting);
  expect(events.filter(([method])=>method!=='GET')).toEqual([['POST','/workflows/'+key+'/run']]);
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(explain(page)).toBeEnabled();
  await expect(panel(page)).toHaveCount(0);
  expect(events.filter(([,route])=>route.endsWith('/progress'))).toEqual([['GET',path],['GET',path]]);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  console.log('Chromium explained real workflow prerequisites and approval without running or approving nodes');
});

test('workflow inspection discards delayed snapshots on selection, lock, and expired session',async({page,request})=>{
  const first=await fixture(request,'first-choice');
  const second=await fixture(request,'second-choice');
  const events=watch(page);
  await unlock(page);
  await pick(page,first).click();
  const routePattern='**/workflows/*/progress';
  async function delayOne(){
    let release, ready, done;
    const stop=new Promise(resolve=>{release=resolve;});
    const started=new Promise(resolve=>{ready=resolve;});
    const settled=new Promise(resolve=>{done=resolve;});
    const handler=async route=>{
      const result=await route.fetch();
      ready();await stop;
      try{await route.fulfill({response:result});}catch{/* The obsolete request was aborted. */}
      done();
    };
    await page.route(routePattern,handler,{times:1});
    await explain(page).click();
    await started;
    return async()=>{release();await settled;};
  }
  const settleFirst=await delayOne();
  await expect(panel(page).getByRole('status')).toHaveText('Checking this workflow…');
  await pick(page,second).click();
  await expect(page.getByRole('heading',{name:'Workflow '+second.slice(0,8)})).toBeVisible();
  await settleFirst();
  await expect(panel(page)).toHaveCount(0);
  const settleSecond=await delayOne();
  await page.getByRole('button',{name:'Lock console'}).click();
  await settleSecond();
  await expect(panel(page)).toHaveCount(0);
  await expect(page.getByLabel('Operator token')).toBeEmpty();
  await unlock(page);
  await pick(page,second).click();
  await page.route(routePattern,async route=>{
    const result=await (await route.fetch()).json();
    result.nodes[0].reason='PRIVATE_UNEXPECTED_REASON';
    await route.fulfill({status:200,json:result});
  },{times:1});
  await explain(page).click();
  await expect(panel(page).getByRole('status')).toHaveText('Could not check progress for this workflow.');
  await expect(page.getByText('PRIVATE_UNEXPECTED_REASON')).toHaveCount(0);
  await page.route(routePattern,route=>route.fulfill({status:401,json:{detail:'synthetic expiration'}}),{times:1});
  await explain(page).click();
  await expect(page.getByLabel('Operator token')).toBeEmpty();
  await expect(panel(page)).toHaveCount(0);
  expect(events.filter(([,path])=>path.endsWith('/progress'))).toEqual([
    ['GET','/workflows/'+first+'/progress'],['GET','/workflows/'+second+'/progress'],
    ['GET','/workflows/'+second+'/progress'],['GET','/workflows/'+second+'/progress']
  ]);
  expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
  console.log('Chromium discarded delayed workflow progress on selection and lock and relocked on expiration');
});
