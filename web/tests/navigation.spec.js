import {test,expect} from '@playwright/test';

const TOKEN='public-browser-test-fixture-token-only';
const headers={Authorization:'Bearer '+TOKEN};

for(const viewport of [{width:1280,height:720},{width:390,height:844}]){
  test(`keyboard navigation preserves the exact pending task at ${viewport.width}px`,async({page,request})=>{
    await page.setViewportSize(viewport);
    await page.goto('/console/');
    const jump=page.locator('.console-jump > summary');
    await expect(jump).toHaveCount(0);
    await page.getByLabel('Operator token').fill(TOKEN);
    await page.getByRole('button',{name:'Unlock console'}).click();
    await expect(jump).toBeVisible();

    const draft=page.getByLabel('Task instructions');
    await draft.fill('Synthetic workspace task');
    await page.getByLabel('Request workspace writes').check();
    await page.getByRole('button',{name:'Create task'}).click();
    await page.getByRole('button',{name:'Run / resume'}).click();
    await expect(page.getByText('APPROVAL REQUIRED',{exact:true})).toBeVisible();
    const inspector=page.locator('.detail h2');
    const approve=page.getByRole('button',{name:'Approve operation'});
    const ack=page.getByLabel('I reviewed this exact operation.');
    await expect(approve).toBeDisabled();
    const heading=await inspector.textContent();
    const history=page.getByLabel('Task ID prefix');
    await draft.fill('Unsubmitted draft to preserve');
    await history.fill('abcd');

    async function snapshot(){
      const tasks=await request.get('/tasks',{headers});
      expect(tasks.ok()).toBe(true);
      const rows=await tasks.json();
      const task=rows.find(row=>'Task '+row.id.slice(0,8)===heading.trim());
      expect(task?.id).toBeTruthy();
      const status=await request.get('/tasks/'+task.id,{headers});
      const audit=await request.get('/tasks/'+task.id+'/events',{headers});
      expect(status.ok()&&audit.ok()).toBe(true);
      return {rows,status:await status.json(),audit:await audit.text()};
    }
    const before=await snapshot();
    expect(before.status.approval.operation).toMatch(/^[0-9a-f]{64}$/);
    const outgoing=[];
    // Observe only this browser page, not the independent HTTP witness above.
    page.on('request',request=>outgoing.push(request.method()));
    async function navigate(option,tabs,target){
      await jump.focus();
      await page.keyboard.press('Enter');
      for(let i=0;i<tabs;i++)await page.keyboard.press('Tab');
      await expect(page.getByRole('button',{name:option,exact:true})).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(target).toBeFocused();
      await expect(page.getByRole('button',{name:option,exact:true})).toBeHidden();
    }
    await navigate('Task instructions',1,draft);
    await navigate('Task history search',2,history);
    await navigate('Workspace inspector',3,inspector);
    await expect(ack).not.toBeChecked();
    await expect(approve).toBeDisabled();

    await ack.check(); // Local checkbox, still not approval.
    await navigate('Task instructions',1,draft);
    await navigate('Workspace inspector',3,inspector);
    await expect(ack).toBeChecked();
    await expect(approve).toBeEnabled();
    await expect(draft).toHaveValue('Unsubmitted draft to preserve');
    await expect(history).toHaveValue('abcd');
    await jump.focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Escape');
    await expect(jump).toBeFocused();
    await expect(page.getByRole('button',{name:'Workspace inspector',exact:true})).toBeHidden();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
    expect(outgoing).toEqual([]);
    expect(await snapshot()).toEqual(before);

    await page.getByRole('button',{name:'Lock console'}).click();
    await expect(jump).toHaveCount(0);
    await expect(page.getByLabel('Operator token')).toBeEmpty();
    await expect(draft).toHaveCount(0);
    expect(outgoing).toEqual([]);
    console.log(`Real Chromium keyboard jumps at ${viewport.width}px sent no requests and preserved the exact pending review`);
  });
}

test('workflow jumps stay in the visible tab and preserve the plan draft',async({page})=>{
  await page.goto('/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await page.getByRole('button',{name:/^Workflows/}).click();
  const plan=page.getByLabel('Workflow plan (JSON)');
  await plan.fill('Unsubmitted workflow draft');
  const jump=page.locator('.console-jump > summary');
  const outgoing=[];
  page.on('request',request=>outgoing.push(request.method()));
  for(const [label,steps,target] of [
    ['Workflow plan',1,plan],
    ['Workflow history',2,page.getByRole('heading',{name:'Workflow history'})],
    ['Workspace inspector',3,page.getByRole('heading',{name:'Choose a workflow'})],
  ]){
    await jump.focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('button',{name:'Task history search'})).toHaveCount(0);
    for(let i=0;i<steps;i++)await page.keyboard.press('Tab');
    await expect(page.getByRole('button',{name:label,exact:true})).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(target).toBeFocused();
  }
  await expect(plan).toHaveValue('Unsubmitted workflow draft');
  await expect(page.getByRole('button',{name:/^Workflows/})).toHaveAttribute('aria-pressed','true');
  expect(outgoing).toEqual([]);
  console.log('Real Chromium workflow keyboard jumps preserved the plan draft without sending requests');
});
