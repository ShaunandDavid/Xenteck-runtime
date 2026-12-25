import {test,expect} from '@playwright/test';
// Plan v9 item 20: what the operator sees of a hosted seat. The task's status here is the shape the API
// returns for a hosted task stopped at its cap (tests/test_hosted_caps.py checks the API itself against a
// stand-in provider); this test checks the console shows it.
const TOKEN='public-browser-test-fixture-token-only';

test('hosted seat: the console shows provider, model, caps, usage and the cap reached',async({page})=>{
  await page.route(/\/tasks\/[0-9a-f]{32}$/,async route=>{
    if(route.request().method()!=='GET')return route.fallback();
    const id=new URL(route.request().url()).pathname.split('/').pop();
    await route.fulfill({contentType:'application/json',body:JSON.stringify({
      id,state:'CAP_REACHED',turns:1,profile:'hosted',
      usage:{model_calls:1,seconds:0.5,prompt_tokens:120,output_tokens:30,tokens_complete:true},
      seat:{seat:'HOSTED',provider:'standin',model:'stand-in-model',protocol:'openai',host:'provider.test',
            caps:{tokens_per_task:150,tokens_per_day:100000}},
      cap_reached:{provider:'standin',model:'stand-in-model',cap:'task',used:150,limit:150}})});
  });
  await page.goto('/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await expect(page.getByRole('heading',{name:'What needs doing?'})).toBeVisible();
  await page.getByLabel('Task instructions').fill('Hosted seat console fixture');
  await page.getByRole('button',{name:'Create task'}).click();
  const inspector=page.locator('.panel.detail');
  await expect(inspector.getByText('cap reached',{exact:true})).toBeVisible();
  await expect(inspector.getByText(/Hosted seat standin · model stand-in-model · sent to provider\.test · caps 150 tokens per task, 100,000 per day/)).toBeVisible();
  await expect(inspector.getByText('Model usage: 120 prompt + 30 output tokens over 1 call')).toBeVisible();
  await expect(inspector.getByText('TOKEN CAP REACHED',{exact:true})).toBeVisible();
  await expect(inspector.getByText(/This task's cap: 150 used of 150\. It goes on only after you raise the cap \(xenteck raise-cap\), then run or resume\./)).toBeVisible();
  console.log('Hosted seat in the console: provider label, model, caps, usage and the cap reached were shown');
});

// Plan v11 item 37: a hosted task whose provider was in trouble, in the shape the API returns
// (tests/test_hosted_trouble.py checks the status itself against a stand-in provider).
test('hosted seat: the console shows a provider in trouble and that the task can go on',async({page})=>{
  await page.route(/\/tasks\/[0-9a-f]{32}$/,async route=>{
    if(route.request().method()!=='GET')return route.fallback();
    const id=new URL(route.request().url()).pathname.split('/').pop();
    await route.fulfill({contentType:'application/json',body:JSON.stringify({
      id,state:'PROVIDER_STOPPED',turns:1,profile:'hosted',
      usage:{model_calls:2,seconds:0.9,prompt_tokens:120,output_tokens:30,tokens_complete:false,cost:0.0125},
      seat:{seat:'HOSTED',provider:'standin',model:'stand-in-model',protocol:'openai',host:'provider.test',
            caps:{tokens_per_task:150000,tokens_per_day:1000000}},
      provider_stopped:{provider:'standin',model:'stand-in-model',kind:'broke',http:500,code:'servererror',
                        reason:'the provider at provider.test answered HTTP 500',may_be_billed:true}})});
  });
  await page.goto('/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await expect(page.getByRole('heading',{name:'What needs doing?'})).toBeVisible();
  await page.getByLabel('Task instructions').fill('Provider trouble console fixture');
  await page.getByRole('button',{name:'Create task'}).click();
  const inspector=page.locator('.panel.detail');
  await expect(inspector.getByText('provider stopped',{exact:true})).toBeVisible();
  await expect(inspector.getByText('Model usage: 120 prompt + 30 output tokens over 2 calls (some counts not reported) · cost $0.0125 as the provider reported it')).toBeVisible();
  await expect(inspector.getByText('PROVIDER STOPPED',{exact:true})).toBeVisible();
  await expect(inspector.getByText('The task stopped because the provider at provider.test answered HTTP 500 (code servererror). That call may have been billed. The work so far is kept: run or resume asks the model again, which may be billed again.')).toBeVisible();
  await expect(inspector.getByRole('button',{name:'Run / resume'})).toBeEnabled();
  console.log('Provider trouble in the console: the reason, the code, the cost and the way on were shown');
});
