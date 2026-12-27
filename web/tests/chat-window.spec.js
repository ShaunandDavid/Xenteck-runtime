import {test,expect as within} from '@playwright/test';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {existsSync,readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
// Plan v11 item 39: the real chat window, driven the way a person drives it, with a stand-in model behind it
// (scripts/chat_window_fixture.py). Nothing here answers for the runtime: every reply, step, ask and file
// comes from the operator's own server.
const PASS='Chat window: in a real browser a person started a conversation, watched steps appear, allowed one ask, refused another, switched models, stopped a turn, reopened an old conversation and opened a file it made.';
const ROOT=fileURLToPath(new URL('../..',import.meta.url));
// The stand-in model thinks for 3.6 seconds in all before one of its replies, which shows 4.5 seconds after Send on
// a quiet machine: too near Playwright's 5 (hosted CI went red on it once, 2026-12-25). It waits only as long as needed.
const expect=within.configure({timeout:20000});
let fixture, window_;

test.beforeEach(async({},info)=>{
  // The test of a model on this computer starts the window with none connected and a made-up program on offer.
  const mode=info.title.includes('on this computer')?['here']:[];
  fixture=spawn('uv',['run','--locked','--all-extras','python','scripts/chat_window_fixture.py',...mode],
                {cwd:ROOT,stdio:['pipe','pipe','inherit']});
  const lines=createInterface({input:fixture.stdout});
  window_=JSON.parse(await new Promise((resolve,reject)=>{
    lines.once('line',resolve);
    fixture.once('exit',code=>reject(new Error('the chat window fixture ended with '+code)));
  }));
});
test.afterEach(async()=>{
  const ended=new Promise(resolve=>fixture.once('exit',resolve));
  fixture.stdin.end();
  await ended;
});

// Everything the page asks for must stay on this server, and nothing may go wrong quietly.
function watch(page){
  const strange=[], errors=[];
  page.on('request',request=>{if(!/^(blob|data):/.test(request.url())&&!request.url().startsWith(window_.url+'/'))strange.push(request.url());});
  page.on('pageerror',error=>errors.push(String(error)));
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  return ()=>{expect(strange).toEqual([]);expect(errors).toEqual([]);};
}
const enter=async page=>{
  await page.goto(window_.url+'/window/#'+window_.code);
  await expect(page.getByRole('heading',{name:'Ready when you are.'})).toBeVisible();
};
const say=async(page,text)=>{
  await page.getByLabel('Your message').fill(text);
  await page.getByRole('button',{name:'Send'}).click();
  await expect(page.locator('.you',{hasText:text})).toBeVisible();
};
const step=(page,words)=>page.locator('details.step',{hasText:new RegExp(words.replace(/[.]/g,'\\.').replace(' ','\\s*'))});
const looked=()=>existsSync(window_.peer_log)
  ?readFileSync(window_.peer_log,'utf8').trim().split('\n').map(line=>JSON.parse(line)).filter(row=>row[0]==='call').map(row=>row[2].term):[];

test('chat window: a person works in it from the first message to a file it made',async({page})=>{
  test.setTimeout(120000);
  const clean=watch(page);
  await enter(page);
  expect(new URL(page.url()).hash).toBe('');  // the code does not stay in the address bar

  // A conversation starts, and its steps appear one by one while it works.
  await say(page,'Write a small program that greets me');
  await expect(page.getByText(/^Working · \d+s$/)).toBeVisible();
  await expect(page.getByText('I will write it, then check it.')).toBeVisible();
  await expect(page.locator('.you')).toHaveCount(1);  // one message sent, one shown, however long the model thought
  await expect(step(page,'Wrote hello.py')).toHaveClass(/good/);
  await expect(page.getByText('Done.')).toHaveCount(0);  // the first step was on the page before the answer
  await expect(step(page,'Read hello.py')).toHaveClass(/good/);
  const answer=page.locator('.model').last();
  await expect(answer.locator('strong')).toHaveText('hello.py');
  await expect(answer.locator('pre')).toHaveText('print("hello from the window")');
  await expect(answer.locator('li')).toHaveCount(2);
  await expect(answer).toContainText('<img src=x onerror=');  // shown as text, never run
  await expect(answer.locator('img')).toHaveCount(0);
  await expect(page).toHaveTitle('XenTeck');
  await expect(page.getByText(/^Working/)).toHaveCount(0);
  await expect(page.locator('#cost')).toHaveText('$0.04');  // three calls the provider said cost 0.0125 each
  await step(page,'Wrote hello.py').locator('summary').click();
  await expect(step(page,'Wrote hello.py').locator('pre').first()).toHaveText('print("hello from the window")');

  // It stops for what needs a yes: one allowed, one refused.
  await say(page,'Look up two words in the team notes');
  const ask=page.locator('#ask');
  await expect(ask).toContainText('It needs your OK');
  await expect(ask).toContainText('alpha');
  expect(looked()).toEqual([]);  // nothing ran before the yes
  await ask.getByRole('button',{name:'Allow once'}).click();
  await expect(ask).toContainText('beta');
  expect(looked()).toEqual(['alpha']);
  await ask.getByRole('button',{name:'No'}).click();
  await expect(page.getByText('Alpha is in the notes. You said no to beta, so I left it.')).toBeVisible();
  await expect(ask).toBeHidden();
  await expect(step(page,'mcp.notes.lookup').nth(0)).toHaveClass(/good/);
  await expect(step(page,'mcp.notes.lookup').nth(1)).toContainText('not done');
  expect(looked()).toEqual(['alpha']);

  // Another model in the same conversation.
  await expect(page.locator('#model')).toHaveText('maker/one');
  await page.locator('#model').click();
  const models=page.getByRole('dialog',{name:'Pick a model'});
  await expect(models.getByRole('button')).toHaveCount(3);  // two models that can use tools, and Close
  await models.getByPlaceholder('Search by name').fill('two');
  await models.getByRole('button',{name:/Maker: Two/}).click();
  await expect(models).toBeHidden();
  await say(page,'Which model are you?');
  await expect(page.getByText('Now using maker/two')).toBeVisible();
  await expect(page.getByText('I am maker/two.')).toBeVisible();

  // Stop ends the turn, not the conversation.
  await say(page,'Think for a long time');
  await expect(page.getByText(/^Working · \d+s$/)).toBeVisible();
  await page.getByRole('button',{name:'Stop',exact:true}).click();
  await expect(page.getByText('You stopped it here.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Stop',exact:true})).toBeHidden();
  await say(page,'Are you still there?');
  await expect(page.getByText('You said: Are you still there?')).toBeVisible();

  // A second conversation, then back to the first, also after the page is loaded again.
  await page.getByRole('button',{name:'New conversation'}).click();
  await say(page,'Something else entirely');
  await expect(page.getByText('You said: Something else entirely')).toBeVisible();
  await expect(page.getByText('You stopped it here.')).toHaveCount(0);
  await page.reload();
  const list=page.locator('#list');
  await expect(list.locator('.chat')).toHaveCount(2);
  // Its name can be changed here; this window is not the tryout's, so it keeps its conversations.
  await list.getByRole('button',{name:'Rename: Something else entirely'}).click();
  await expect(page.locator('#edit-delete')).toBeHidden();
  await page.getByLabel('Its name').fill('An errand');
  await page.getByRole('button',{name:'Save the name'}).click();
  await expect(list.locator('.chat',{hasText:'An errand'})).toBeVisible();
  await list.locator('.chat',{hasText:'Write a small program that greets me'}).click();
  await expect(page.getByText('You said: Are you still there?')).toBeVisible();
  await expect(page.locator('.you')).toHaveCount(5);
  await expect(page.getByRole('heading',{level:1})).toHaveText('Write a small program that greets me');
  await expect(page.locator('#model')).toHaveText('maker/two');

  // A file it made.
  await page.getByRole('button',{name:'Files',exact:true}).click();
  const files=page.getByRole('complementary',{name:'Files'});
  await files.getByRole('button',{name:/hello\.py/}).click();
  await expect(files.locator('#file-view pre')).toHaveText('print("hello from the window")');
  const saved=page.waitForEvent('download');
  await files.getByRole('link',{name:'Download'}).click();
  expect(readFileSync(await (await saved).path(),'utf8')).toBe('print("hello from the window")\n');
  clean();
  console.log(PASS);
});

test('chat window: a reply appears as it is written, and a stop keeps what was there',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await enter(page);
  await say(page,'Tell me a story');
  const writing=page.locator('.writing');
  await expect(writing).toContainText('Once there');
  const early=await writing.innerText();
  expect(early).not.toContain('nobody had to wait');  // seen before it was finished
  await expect(page.locator('.model')).toContainText('nobody had to wait.');
  await expect(writing).toHaveCount(0);  // the finished reply took its place, once
  await expect(page.locator('.model')).toHaveCount(1);
  expect((await page.locator('.model').innerText()).startsWith(early.trim())).toBe(true);
  await expect(page.locator('.model strong')).toHaveText('window');
  await expect(page.locator('#cost')).toHaveText('$0.01');

  await say(page,'Tell me a story, an endless one');
  await expect(writing).toContainText('nobody had to wait');
  await page.getByRole('button',{name:'Stop',exact:true}).click();
  await expect(page.getByText('You stopped it here.')).toBeVisible();
  await expect(writing).toHaveCount(0);
  await expect(page.locator('.model.cut')).toContainText('nobody had to wait');
  await say(page,'Are you still there?');
  await expect(page.getByText('You said: Are you still there?')).toBeVisible();
  await page.reload();
  await page.locator('#list .chat').click();
  await expect(page.locator('.model.cut')).toContainText('nobody had to wait');  // it is in the record
  clean();
  console.log('Chat window: a reply was on the page before it was finished, and a stop kept what was there');
});

test('chat window: on a phone, in the dark, the list, an ask and a file stay in reach',async({browser})=>{
  test.setTimeout(90000);
  const context=await browser.newContext({viewport:{width:390,height:844},colorScheme:'dark',hasTouch:true,isMobile:true});
  const page=await context.newPage();
  const clean=watch(page);
  await enter(page);
  const fits=async()=>expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await fits();
  await say(page,'Look up two words in the team notes');
  const ask=page.locator('#ask');
  for(const word of ['alpha','beta']){
    await expect(ask).toContainText(word);
    await expect(ask.getByRole('button',{name:'No'})).toBeInViewport();
    await ask.getByRole('button',{name:'Allow once'}).tap();
  }
  await expect(ask).toBeHidden();
  await fits();
  await page.getByRole('button',{name:'Show conversations'}).tap();
  await expect(page.locator('#list .chat')).toBeInViewport();
  await expect(page.locator('#list .icon')).toBeInViewport();
  await page.getByRole('button',{name:'New conversation'}).tap();
  await expect(page.locator('#side')).not.toBeInViewport();
  await say(page,'Write a small program that greets me');
  await expect(page.locator('.model pre')).toBeVisible();
  await page.getByRole('button',{name:'Files',exact:true}).tap();
  await page.getByRole('button',{name:/hello\.py/}).tap();
  await expect(page.locator('#file-view pre')).toBeInViewport();
  await fits();
  await page.getByRole('button',{name:'Close files'}).tap();
  await expect(page.locator('#files')).toBeHidden();
  clean();
  await context.close();
  console.log('Chat window on a phone: the list, an ask and a file it made stayed in reach');
});

test('chat window: a model on this computer is added from the APIs screen, its size shown before it comes down',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await page.goto(window_.url+'/window/#'+window_.code);
  // With no API yet the APIs screen is open by itself. The choice for this computer asks for no key.
  const apis=page.locator('#apis');
  await expect(apis).toBeVisible();
  await apis.getByRole('radio',{name:/On this computer/}).click();
  await expect(apis.getByRole('heading',{name:'A model on this computer'})).toBeVisible();
  await expect(page.locator('#api-key')).toBeHidden();
  await expect(page.locator('#api-hint')).toContainText('what you type goes to no model company. Searches, pages, pictures and connected apps still go out');
  const model=page.getByLabel('Model',{exact:true}), button=page.locator('#api-add'), said=page.locator('#api-said');
  await expect(model).toHaveValue('qwen3:4b');  // what fits this machine's memory, offered and not started
  await expect(button).toHaveText('Check and add');

  // The first press says what would come down, from where and how big, and downloads nothing.
  await model.fill('tiny:1b');
  await button.click();
  await expect(said).toContainText('This would download the program that runs models, ollama-linux-amd64.tar.zst');
  await expect(said).toContainText('from downloads.test and the model tiny:1b (1 MB) from ollama.com/library');
  await expect(said).toContainText('Nothing has been downloaded yet. Press the button again to start.');
  await expect(button).toHaveText('Download 1 MB');
  expect(existsSync(window_.program)).toBe(false);
  // Another name takes the button back: a size is for the model it was shown for.
  await model.fill('thinker:1b');
  await expect(button).toHaveText('Check and add');
  await model.fill('tiny:1b');
  await expect(button).toHaveText('Download 1 MB');

  // The second press downloads it, and the model is in the list like any other, at no cost.
  await button.click();
  await expect(said).toContainText('Ready: tiny:1b is on this computer now.');
  expect(existsSync(window_.program)).toBe(true);
  await expect(page.locator('#apis-list .api')).toContainText('On this computer');
  await expect(page.locator('#apis-list .api')).toContainText('this computer · starts with tiny:1b');
  await expect(page.locator('#apis-list .api').getByRole('button',{name:'Another model'})).toBeVisible();
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await page.locator('#model').click();
  const pick=page.locator('#models-list .pick',{hasText:'tiny:1b'});
  await expect(pick).toContainText('free');
  await expect(pick).toContainText('On this computer');
  await pick.click();

  // It does a job with the tools: the file it asked for is written and it says so.
  await say(page,'Write hello.txt with the word hello in it');
  await expect(page.locator('.model')).toContainText('I wrote hello.txt.');
  await page.getByRole('button',{name:'Files',exact:true}).click();
  await expect(page.locator('#files').getByRole('button',{name:/hello\.txt/})).toBeVisible();
  clean();
  console.log('Chat window: a model on this computer was added with no key, its size was on the page before anything came down, and it did a tool job');
});
