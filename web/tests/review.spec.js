import {createHash} from 'node:crypto';
import {writeFile} from 'node:fs/promises';
import {test,expect} from '@playwright/test';

const BASE='http://127.0.0.1:8878';
const TOKEN='public-browser-review-fixture-token-only';
const OPTIONS={viewport:{width:390,height:844},hasTouch:true,isMobile:true,deviceScaleFactor:2};
const DEDICATED_FILES={
  'src/pricing.py':'from settings import DEFAULT_RATE\ndef charge(amount, rate=None):\n    return amount + amount * (rate or DEFAULT_RATE) // 100\n',
  'src/settings.py':'DEFAULT_RATE = 10\n',
};
const CHANGES={
  'src/pricing.py':'from settings import DEFAULT_RATE\ndef charge(amount, rate=None):\n    return amount + amount * (DEFAULT_RATE if rate is None else rate) // 100\n',
  'src/settings.py':'DEFAULT_RATE = 15\n',
};

async function unlock(page) {
  await page.goto(BASE+'/console/');
  await page.getByLabel('Operator token').fill(TOKEN);
  await page.getByRole('button',{name:'Unlock console'}).click();
  await expect(page.getByRole('heading',{name:'What needs doing?'})).toBeVisible();
}

async function review(page,path) {
  const card=page.locator('.approval');
  await expect(card.getByText('APPROVAL REQUIRED',{exact:true})).toBeVisible();
  await expect(card.getByText('file.patch',{exact:true})).toBeVisible();
  const args=JSON.parse(await card.locator('pre').textContent());
  expect(args).toEqual({path,old:DEDICATED_FILES[path],new:CHANGES[path],
                       expected_sha256:createHash('sha256').update(DEDICATED_FILES[path]).digest('hex')});
  await card.getByText('Operation fingerprint',{exact:true}).click();
  const digest=await card.locator('code').textContent();
  expect(digest).toMatch(/^[a-f0-9]{64}$/);
  return digest;
}

async function approve(page) {
  const button=page.getByRole('button',{name:'Approve operation'});
  await expect(button).toBeDisabled();
  await page.getByLabel('I reviewed this exact operation.').check();
  await button.click();
  await expect(page.getByText('Approval allow. Run or resume to continue.')).toBeVisible();
}

test('reopens the exact two-file review in a new phone-sized session',async({browser,request},testInfo)=>{
  const observe=async()=>{
    const res=await request.get(BASE+'/_fixture/observations',{headers:{Authorization:'Bearer '+TOKEN}});
    expect(res.ok()).toBe(true);
    return res.json();
  };
  expect((await request.get(BASE+'/_fixture/observations')).status()).toBe(401);
  const firstSession=await browser.newContext(OPTIONS);
  let task, first;
  try {
    const page=await firstSession.newPage();
    await unlock(page);
    await page.getByLabel('Task instructions').fill('Change the default pricing surcharge to 15 percent and honor explicit zero overrides.');
    await page.getByLabel('Request workspace writes').check();
    await page.getByRole('button',{name:'Create task'}).click();
    await page.getByRole('button',{name:'Run / resume'}).click();
    first=await review(page,'src/pricing.py');
    const witness=await observe();
    task=witness.task;
    expect(task).toMatch(/^[a-f0-9]{32}$/);
    expect(witness).toEqual({task,files:{'src/pricing.py':'baseline','src/settings.py':'baseline'},
                            other_files_unchanged:true,approved:[],applied:[],completions:0});
    // A checked box is not a submitted approval. Locking clears it.
    await page.getByLabel('I reviewed this exact operation.').check();
    await page.getByRole('button',{name:'Lock console'}).click();
    await expect(page.getByLabel('Operator token')).toBeEmpty();
    expect(await page.evaluate(()=>[localStorage.length,sessionStorage.length])).toEqual([0,0]);
  } finally {
    await firstSession.close();
  }

  const resumed=await browser.newContext(OPTIONS);
  try {
    const page=await resumed.newPage();
    await unlock(page);
    await page.getByRole('button',{name:new RegExp(task.slice(0,8))}).click();
    expect(await review(page,'src/pricing.py')).toBe(first);
    expect((await observe()).applied).toEqual([]);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
    await approve(page);
    let witness=await observe();
    expect(witness.approved).toEqual([first]);
    expect(witness.files).toEqual({'src/pricing.py':'baseline','src/settings.py':'baseline'});
    await page.getByRole('button',{name:'Run / resume'}).click();
    const second=await review(page,'src/settings.py');
    expect(second).not.toBe(first);
    witness=await observe();
    expect(witness.files).toEqual({'src/pricing.py':'expected','src/settings.py':'baseline'});
    expect(witness.applied).toEqual([first]);
    await approve(page);
    expect((await observe()).applied).toEqual([first]);
    await page.getByRole('button',{name:'Run / resume'}).click();
    await expect(page.locator('.detail').getByText('complete',{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Refresh'}).click();
    const final=await observe();
    expect(final).toEqual({task,files:{'src/pricing.py':'expected','src/settings.py':'expected'},
                           other_files_unchanged:true,approved:[first,second],applied:[first,second],completions:1});
    await page.getByRole('button',{name:'View task audit'}).click();
    await expect(page.getByRole('heading',{name:'Task audit'})).toBeVisible();
    const evidence=testInfo.outputPath('two-file-review.json');
    await writeFile(evidence,JSON.stringify(final,null,2)+'\n',{mode:0o600});
    await testInfo.attach('reopened-review-evidence',{path:evidence,contentType:'application/json'});
  } finally {
    await resumed.close();
  }
});
