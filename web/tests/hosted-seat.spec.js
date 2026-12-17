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
