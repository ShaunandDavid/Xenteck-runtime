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
  // The Level 7 test starts it with a made-up OpenRouter connected and a video model picked.
  const mode=info.title.includes('on this computer')?['here']:info.title.includes('Level 7')?['media']:[];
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

test('chat window: a step cut at the length limit is shown with what had arrived, and the model goes on',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await enter(page);
  await say(page,'Write a long report');
  const note=page.getByText('A step was cut off at the length limit in the middle of file.write. It was told to go on in smaller pieces.');
  await expect(note).toBeVisible();
  await expect(page.locator('.model.cut')).toHaveText('Writing it in one go.');  // what it said before the cut is kept too
  const arrived=page.locator('details.arrived');
  await expect(arrived.locator('summary')).toHaveText('What had arrived (34 characters)');
  await expect(arrived.locator('pre')).toBeHidden();  // folded until he asks
  await arrived.locator('summary').click();
  await expect(arrived.locator('pre')).toHaveText('# Report\nLine one.\nHalf of line tw');
  await expect(step(page,'Wrote report-1.md')).toHaveClass(/good/);  // it went on by itself, in a smaller piece
  await expect(page.locator('.model').last()).toHaveText('Done, in two parts.');
  await expect(page.getByText('It stopped:')).toHaveCount(0);
  await page.reload();
  await page.locator('#list .chat').click();
  await expect(note).toBeVisible();  // it is in the record
  await expect(page.locator('details.arrived summary')).toHaveText('What had arrived (34 characters)');
  clean();
  console.log('Chat window: a step cut at the length limit was on the page with what had arrived, and the model went on in a smaller piece');
});

test('chat window: a page a model built runs its own files and reaches no other address',async({page,context})=>{
  test.setTimeout(90000);
  const came=()=>readFileSync(window_.outside_log,'utf8').trim().split('\n').filter(Boolean);
  const clean=watch(page);
  await enter(page);
  await say(page,'Build a page');
  const open=page.locator('.model a',{hasText:'site/index.html'});
  await expect(open).toBeVisible();
  const refused=[];
  context.on('console',message=>{if(/Content Security Policy/.test(message.text()))refused.push(message.text());});
  const [built]=await Promise.all([context.waitForEvent('page'),open.click()]);
  await expect(built.locator('#own')).toHaveText('own script ran: 7');        // its own script file and its own inline script
  await expect(built.locator('#file')).toHaveText('own file read: 16');       // its own file, read by its own script
  await expect(built.locator('#own')).toHaveCSS('color','rgb(1, 2, 3)');      // its own style sheet
  await expect(built.locator('#out')).toHaveText('outside: stopped');
  expect(new URL(built.url()).hostname).toBe('localhost');                    // not the window's address
  await built.evaluate(()=>{document.getElementById('post').submit();});      // and a form sent to the other address
  await page.waitForTimeout(1500);                                            // a beacon, a socket or a form would have landed by now
  expect(came()).toEqual([]);                                                 // nothing reached the other address
  for(const way of ['style-src','img-src','script-src','connect-src','frame-src','form-action'])
    expect(refused.some(text=>text.includes(way)),way).toBe(true);            // and the browser said it was the page's policy
  // The stand-in for the internet does answer, and anything may read it: without the policy every one of those arrives.
  expect(await (await fetch(window_.outside+'/control')).text()).toBe('ok');
  expect(came()).toEqual(['GET /control']);
  await built.close();
  clean();
  console.log('Chat window: a page a model built ran its own script, style and file, and a sheet, picture, script, fetch, beacon, socket, frame and form to another address all stayed in');
});

test('chat window: a report it wrote reads in the window, and a long answer is saved as a file',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await enter(page);
  await say(page,'Write a long report');
  await expect(page.locator('.model').last()).toHaveText('Done, in two parts.');
  await expect(page.locator('.keep')).toHaveCount(0);  // a short answer gets no link
  await page.getByRole('button',{name:'Files',exact:true}).click();
  const files=page.getByRole('complementary',{name:'Files'});
  await files.getByRole('button',{name:/report-1\.md/}).click();
  await expect(files.locator('#file-view').getByRole('heading',{name:'Report'})).toBeVisible();  // formatted, not raw marks
  await expect(files.locator('#file-view pre')).toHaveCount(0);
  const [report]=await Promise.all([page.waitForEvent('download'),files.getByRole('link',{name:'Download'}).click()]);
  expect(report.suggestedFilename()).toBe('report-1.md');
  expect(readFileSync(await report.path(),'utf8')).toBe('# Report\nLine one.\n');
  await say(page,'Give me the whole report');
  const link=page.getByRole('link',{name:'Save this answer as a file'});
  await expect(link).toHaveCount(1);
  const [answer]=await Promise.all([page.waitForEvent('download'),link.click()]);
  expect(answer.suggestedFilename()).toBe('Seat report.md');
  const kept=readFileSync(await answer.path(),'utf8');
  expect(kept.startsWith('# Seat report\n\n## Part 1\n\nA finding, said plainly')).toBe(true);  // the answer's own text, marks and all
  expect(kept.length).toBeGreaterThan(1500);
  expect(kept).toContain('## Part 4');
  clean();
  console.log('Chat window: a Markdown report it wrote read formatted in the window and came down whole, and a long answer was saved as a Markdown file');
});

test('chat window: a new project is named in Settings and opens at the next start',async({page})=>{
  test.setTimeout(60000);
  const clean=watch(page);
  await enter(page);
  await expect(page.locator('#project-now')).toBeHidden();  // the main project needs no label
  await page.getByRole('button',{name:'Settings'}).click();
  await page.getByRole('menuitem',{name:'Projects'}).click();
  const box=page.getByRole('dialog',{name:'Projects'});
  await expect(box.locator('#projects-now')).toHaveText('Open now: Main.');
  await expect(box.getByRole('radio',{name:'Main'})).toBeChecked();
  await box.getByLabel('Or a new project').fill('../escape');
  await box.getByRole('button',{name:'Open it next time'}).click();
  await expect(box.locator('#projects-said')).toContainText('lower-case letters, digits and hyphens');  // a wrong name is said, nothing made
  expect(existsSync(window_.project_file)).toBe(false);
  await box.getByLabel('Or a new project').fill('Client A');
  await box.getByRole('button',{name:'Open it next time'}).click();
  await expect(box.locator('#projects-said')).toHaveText('XenTeck opens in client-a the next time it starts. To switch now, close its black window and open XenTeck again.');
  await expect(box.locator('#projects-now')).toHaveText('Open now: Main. Opens next time: client-a.');
  await expect(box.getByRole('radio',{name:'client-a'})).toBeChecked();
  expect(readFileSync(window_.project_file,'utf8')).toBe('client-a\n');
  expect(existsSync(window_.rooms+'/projects/client-a')).toBe(true);
  await box.getByRole('radio',{name:'Main'}).check();  // and back, by picking it
  await box.getByRole('button',{name:'Open it next time'}).click();
  await expect(box.locator('#projects-said')).toHaveText('That is the project open now.');
  expect(readFileSync(window_.project_file,'utf8')).toBe('\n');
  expect(existsSync(window_.rooms+'/projects/client-a')).toBe(true);  // going back deletes nothing
  clean();
  console.log('Chat window: a new project was named in Settings, a wrong name was said and made nothing, and the choice was kept for the next start');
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
  await expect(page.locator('#api-hint')).toHaveText('No key and no cost. Slower than the big ones. Names are the ones at ollama.com/library.');
  // The longer words are one press away, and say what still goes out.
  await expect(page.locator('#api-more-text')).toBeHidden();
  await page.locator('#api-more summary').click();
  await expect(page.locator('#api-more-text')).toContainText('what you type goes to no model company. Searches, pages, pictures, clips and connected apps still go out');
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
  // Settings is one button, and the APIs screen is behind it. Esc closes the menu, and so does a choice.
  const menu=page.getByRole('menu',{name:'Settings'});
  await expect(menu).toBeHidden();
  await page.getByRole('button',{name:'Settings'}).click();
  await expect(menu.getByRole('menuitem')).toHaveText(['APIs']);
  await page.keyboard.press('Escape');
  await expect(menu).toBeHidden();
  await page.getByRole('button',{name:'Settings'}).click();
  await menu.getByRole('menuitem',{name:'APIs'}).click();
  await expect(apis).toBeVisible();
  await expect(menu).toBeHidden();
  // With an API connected, adding another is folded away until it is asked for.
  await expect(page.locator('#api-form')).toBeHidden();
  await apis.getByRole('button',{name:'Another model'}).click();
  await expect(page.locator('#api-form')).toBeVisible();
  await expect(model).toBeFocused();
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await page.locator('#model').click();
  await expect(page.getByRole('button',{name:'Add or change APIs'})).toBeVisible();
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

// A made-up model file: the four letters every real one starts with, a version, and the kind the made-up program reads.
const modelFile=(name,kind)=>({name,mimeType:'application/octet-stream',buffer:Buffer.concat([Buffer.from('GGUF\x03\0\0\0'+kind,'latin1'),Buffer.alloc(40000,7)])});

test('chat window: a model file of his own on this computer is browsed for, copied in and removed',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await page.goto(window_.url+'/window/#'+window_.code);
  const apis=page.locator('#apis');
  await expect(apis).toBeVisible();
  await apis.getByRole('radio',{name:/On this computer/}).click();
  const button=page.locator('#api-add'), said=page.locator('#api-said'), pick=page.locator('#here-file'), list=page.locator('#here-list');
  await expect(apis.getByRole('button',{name:'Browse for a model file'})).toBeVisible();
  await expect(page.locator('#api-here')).toContainText('Model files end in .gguf');
  await expect(list.locator('.api')).toHaveCount(0);

  // A file that is not a model is said so at once, by its name or by its first letters, and nothing is sent.
  await pick.setInputFiles({name:'notes.txt',mimeType:'text/plain',buffer:Buffer.from('GGUF but only by its letters')});
  await expect(said).toHaveText('That is not a model file. Model files end in .gguf. Nothing was copied.');
  await pick.setInputFiles({name:'renamed.gguf',mimeType:'application/octet-stream',buffer:Buffer.from('PK\x03\x04 a zip with a new name')});
  await expect(said).toHaveText('That is not a model file. Model files end in .gguf. Nothing was copied.');
  await expect(button).toHaveText('Check and add');

  // His file: what it would do is on the page first, with the program it needs, and nothing has been copied.
  await pick.setInputFiles(modelFile('Qwen3-0.6B-Q4_K_M.gguf','tools'));
  await expect(said).toContainText('This would copy Qwen3-0.6B-Q4_K_M.gguf (1 MB) into the runtime as qwen3-0.6b-q4_k_m:file. Your own file stays where it is.');
  await expect(said).toContainText('First it downloads the program that runs models, ollama-linux-amd64.tar.zst (1 MB), from downloads.test.');
  await expect(said).toContainText('Nothing has been copied yet. Press the button to start.');
  await expect(button).toHaveText('Download 1 MB and copy it in');
  expect(existsSync(window_.program)).toBe(false);
  // Typing a name from the library instead takes the button back.
  await page.getByLabel('Model',{exact:true}).fill('tiny:1b');
  await expect(button).toHaveText('Check and add');
  await pick.setInputFiles(modelFile('Qwen3-0.6B-Q4_K_M.gguf','tools'));
  await expect(button).toHaveText('Download 1 MB and copy it in');

  await button.click();
  await expect(said).toContainText('Ready: qwen3-0.6b-q4_k_m:file is on this computer now.');
  expect(existsSync(window_.program)).toBe(true);
  await expect(page.locator('#apis-list .api')).toContainText('this computer · starts with qwen3-0.6b-q4_k_m:file');
  await expect(list.locator('.api')).toHaveCount(1);
  await expect(list.locator('.api')).toContainText('Can use tools');

  // A second one, with the program already here: one press copies it in. It can only talk, and the page says so.
  await pick.setInputFiles(modelFile('Talker.gguf','plain'));
  await expect(said).not.toContainText('First it downloads');
  await expect(button).toHaveText('Copy it in');
  await button.click();
  await expect(said).toContainText('Ready: talker:file is on this computer now. Pick it in the model list like any other. It can talk, but it cannot use tools');
  await expect(list.locator('.api')).toHaveCount(2);
  const talker=list.locator('.api',{hasText:'talker:file'});
  await expect(talker).toContainText('Talks only');

  // Remove asks once more on the button itself, then the model is off this computer and out of the list.
  await talker.getByRole('button',{name:'Remove talker:file'}).click();
  await expect(talker.getByRole('button')).toHaveText('Remove for good?');
  await talker.getByRole('button').click();
  await expect(said).toHaveText('Removed: talker:file is off this computer. Your own file is where it was.');
  await expect(list.locator('.api')).toHaveCount(1);
  await expect(list).not.toContainText('talker:file');

  // The one that is left does a job with the tools.
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await expect(page.locator('#model')).toContainText('qwen3-0.6b-q4_k_m:file');
  await say(page,'Write hello.txt with the word hello in it');
  await expect(page.locator('.model')).toContainText('I wrote hello.txt.');
  clean();
  console.log('Chat window: a model file of his own was browsed for, said first, copied in and did a tool job; one that only talks said so, and Remove took it off');
});

test('chat window: Level 7 starts a media conversation, and a clip a model made plays in it',async({page})=>{
  test.setTimeout(90000);
  const clean=watch(page);
  await page.goto(window_.url+'/window/#'+window_.code);
  await expect(page.getByRole('heading',{name:'Ready when you are.'})).toBeVisible();
  // One button under New conversation. It opens a conversation that starts with the Level 7 brief, which he can read.
  await page.getByRole('button',{name:'Level 7'}).click();
  await expect(page.getByRole('heading',{name:'Level 7 Media'})).toBeVisible();
  await expect(page.locator('#level7-status')).toContainText('Pictures: Muse Image 2 · Video: Veo 3.1');
  await expect(page.locator('#note-open')).toHaveText('This chat ✓');
  await page.locator('#note-open').click();
  await expect(page.locator('#prefs-text')).toHaveValue(/^This is Level 7 Media work/);
  await page.getByRole('button',{name:'Close',exact:true}).click();

  // A way in fills the message box, and he finishes the sentence.
  await page.getByRole('button',{name:'Words to video'}).click();
  await expect(page.getByLabel('Your message')).toHaveValue('Make a short clip of ');
  await page.getByLabel('Your message').pressSequentially('a brass gear turning');
  await page.getByRole('button',{name:'Send'}).click();

  // The model asks for the clip. It is made, fetched, saved in the workspace and played here; its cost is in the total.
  await expect(page.locator('details.step',{hasText:'Made a clip'})).toContainText('media/clip.mp4');
  const clip=page.locator('.shot video');
  await expect(clip).toBeVisible();
  await expect(clip).toHaveAttribute('src',/^blob:/);
  await expect(page.locator('.shot')).toContainText('Made media/clip.mp4');
  await expect(page.getByRole('link',{name:'Save the clip'})).toBeVisible();
  await expect(page.locator('.model')).toContainText('Your clip is in media/clip.mp4.');
  await expect(page.locator('#cost')).toContainText('$0.8');

  // The video model and its price are on the APIs screen, under the picture model that was picked for him.
  await page.getByRole('button',{name:'Settings'}).click();
  await page.getByRole('menuitem',{name:'APIs'}).click();
  await expect(page.locator('#maker-model option:checked')).toHaveText('Muse Image 2 · $0.01 each');
  await expect(page.locator('#film-model option:checked')).toHaveText('Veo 3.1 · $0.20 to $0.40 a second');
  await page.getByRole('button',{name:'Close',exact:true}).click();
  // Files plays the clip too.
  await page.getByRole('button',{name:'Files',exact:true}).click();
  await page.locator('#files').getByRole('button',{name:/clip\.mp4/}).click();
  await expect(page.locator('#file-view video')).toBeVisible();
  clean();
  console.log('Chat window: Level 7 started a conversation with its own brief, and a clip a model made was fetched, played in the chat and counted in its cost');
});
