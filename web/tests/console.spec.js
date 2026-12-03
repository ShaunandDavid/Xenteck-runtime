import {test,expect} from '@playwright/test';
const TOKEN='public-browser-test-fixture-token-only';
async function unlock(page){
  await page.goto('/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await expect(page.getByRole('heading',{name:'What needs doing?'})).toBeVisible();
}

test('desktop approval gates a real task and audit is visible',async({page,request})=>{
  const denied=await request.get('/tasks');
  expect(denied.status()).toBe(401);
  await unlock(page);
  await page.getByLabel('Task instructions').fill('Read the fixture and make the specified edit.');
  await page.getByLabel('Request workspace writes').check();
  await page.getByRole('button',{name:'Create task'}).click();
  await page.getByRole('button',{name:'Run / resume'}).click();
  await expect(page.getByText('APPROVAL REQUIRED',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Approve operation'})).toBeDisabled();
  await page.getByLabel('I reviewed this exact operation.').check();
  await page.getByRole('button',{name:'Approve operation'}).click();
  await expect(page.getByText('Approval allow. Run or resume to continue.')).toBeVisible();
  await page.getByRole('button',{name:'Run / resume'}).click();
  await expect(page.getByText('Fixture requested a scoped write and checked the result.')).toBeVisible();
  await page.getByRole('button',{name:'View task audit'}).click();
  await expect(page.getByRole('heading',{name:'Task audit'})).toBeVisible();
  await expect(page.getByText('verified',{exact:false}).first()).toBeVisible();
  await page.getByRole('button',{name:'Lock console'}).click();
  await expect(page.getByLabel('Operator token')).toBeEmpty();
  expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
});

test('phone layout makes a workflow approval and audit accessible',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await unlock(page);
  await page.getByRole('button',{name:/^Workflows/}).click();
  await page.getByRole('button',{name:'Load fixture plan'}).click();
  await page.getByRole('button',{name:'Create workflow'}).click();
  await page.getByRole('button',{name:'Run next node'}).click();
  await expect(page.getByText('NODE APPROVAL REQUIRED',{exact:true})).toBeVisible();
  await page.getByLabel('I reviewed this exact operation.').check();
  await page.getByRole('button',{name:'Approve operation'}).click();
  await page.getByRole('button',{name:'Run next node'}).click();
  await expect(page.getByText('Wrote the child artifact.')).toBeVisible();
  await page.getByRole('button',{name:'View node audit'}).first().click();
  await expect(page.getByRole('heading',{name:'part-a audit'})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.getByRole('button',{name:'Cancel workflow'}).click();
  await expect(page.getByRole('button',{name:'Run next node'})).toBeDisabled();
});
