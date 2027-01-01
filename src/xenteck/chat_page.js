'use strict';
// The chat window. It reads a conversation's own record from the runtime and shows it; everything a
// model or a web page wrote is put on the page as text, never as HTML.
const $ = id => document.getElementById(id);
const make = (tag, props = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== 'list') node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...kids.filter(kid => kid != null));
  return node;
};
const state = {token: '', setup: {}, chat: null, last: -1, model: '', models: null, steps: new Map(), ask: '', poll: 0, turn: 0, attached: [], cards: new Map(), note: '', shots: [], connectors: [], skills: {kept: [], waiting: []}};

const remember = (key, value) => { try { sessionStorage.setItem(key, value); } catch { /* this tab only */ } };
const recall = key => { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } };

async function call(path, body, method) {
  const response = await fetch('/' + path, {
    method: method || (body === undefined ? 'GET' : 'POST'),
    headers: {authorization: 'Bearer ' + state.token, ...(body === undefined ? {} : {'content-type': 'application/json'})},
    body: body === undefined ? undefined : JSON.stringify(body)});
  if (response.status === 401) { gate(); throw new Error('This window needs its code again.'); }
  if (!response.ok) {
    let detail = '';
    try { detail = (await response.json()).detail; } catch { /* no reason given */ }
    throw new Error(typeof detail === 'string' && detail ? detail : 'That did not work (' + response.status + ').');
  }
  return response;
}
const get = async path => (await call(path)).json();
const post = async (path, body = {}) => (await call(path, body)).json();

let toastTimer = 0;
function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 6000);
}
const guarded = action => async event => {
  if (event) event.preventDefault();
  try { await action(event); } catch (error) { toast(error.message); }
};

// Markdown, the parts models use. Text only ever goes in through textContent.
function inline(text, into) {
  const rule = /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)|\*\*([^*]+(?:\*[^*]+)*)\*\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?![\w*])/g;
  let at = 0;
  for (const hit of text.matchAll(rule)) {
    into.append(text.slice(at, hit.index));
    at = hit.index + hit[0].length;
    if (hit[2] !== undefined) into.append(BUILT.test(hit[2].trim()) ? opener(hit[2].trim(), hit[2]) : make('code', {textContent: hit[2]}));
    else if (hit[3] !== undefined) { const strong = make('strong'); inline(hit[3], strong); into.append(strong); }
    else if (hit[4] !== undefined) into.append(link(hit[5], hit[4]));
    else if (hit[6] !== undefined) into.append(link(hit[6], hit[6]));
    else { const em = make('em'); inline(hit[7], em); into.append(em); }
  }
  into.append(text.slice(at));
}
// A page the model built opens in its own tab, under an address that is another site to the browser.
const BUILT = /^(?:\/workspace\/|\.\/)?(?!\/)[^\s:?#"'<>|*\\](?:[^\n:?#"'<>|*\\]*[^\s:?#"'<>|*\\])?\.html?$/i;
const showUrl = path => location.protocol + state.setup.show + (location.port ? ':' + location.port : '') + '/show/' + state.setup.show_key + '/'
  + path.replace(/^(?:\/workspace\/|\.\/)/, '').split('/').map(encodeURIComponent).join('/');
const opener = (path, text) => state.setup && state.setup.show_key
  ? make('a', {href: showUrl(path), target: '_blank', rel: 'noopener noreferrer', title: 'Open this page'}, make('code', {textContent: text}))
  : make('code', {textContent: text});
const link = (href, text) => make('a', {href, textContent: text, target: '_blank', rel: 'noopener noreferrer'});

function codeBlock(text) {
  const button = make('button', {type: 'button', class: 'copy', textContent: 'Copy', onclick: async () => {
    try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; } catch { button.textContent = 'Select it to copy'; }
    setTimeout(() => { button.textContent = 'Copy'; }, 1500);
  }});
  return make('div', {class: 'code'}, make('pre', {}, make('code', {textContent: text})), button);
}

// A long answer is his to keep: one quiet link under it saves the answer's own text as a Markdown file.
// Grandpa, 2026-12-31: "we have the option to download it ... I actually kind of prefer the MD file or a .text file."
const LONG_ANSWER = 1500;
function keep(text) {
  const first = (text.split('\n').find(line => line.trim()) || '').replace(/^[#>*\-\s]+/, '').replace(/[^\p{L}\p{N} ]+/gu, ' ').trim().split(/\s+/).slice(0, 6).join(' ');
  const link = make('a', {href: '#', textContent: 'Save this answer as a file', download: (first || 'answer') + '.md', onclick: () => {
    const url = URL.createObjectURL(new Blob([text], {type: 'text/markdown'}));
    link.href = url;  // set before the browser follows the click
    setTimeout(() => { URL.revokeObjectURL(url); link.href = '#'; }, 60000);
  }});
  return make('div', {class: 'keep'}, link);
}

function markdown(source) {
  const root = make('div', {class: 'model'});
  const lines = source.replace(/\r\n?/g, '\n').split('\n');
  let i = 0;
  const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
  const starts = line => /^\s*(```|~~~|#{1,6}\s|[-*+]\s|\d{1,3}[.)]\s|>)/.test(line);
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = line.match(/^\s*(```+|~~~+)/);
    if (fence) {
      const body = []; i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i++; root.append(codeBlock(body.join('\n'))); continue;
    }
    const head = line.match(/^\s*(#{1,6})\s+(.*)$/);
    if (head) { const h = make('h' + Math.min(4, head[1].length + 1)); inline(head[2].replace(/\s+#+$/, ''), h); root.append(h); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { root.append(make('hr')); i++; continue; }
    if (line.includes('|') && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1] || '') && (lines[i + 1] || '').includes('-')) {
      const table = make('table'), row = (values, tag) => {
        const tr = make('tr');
        for (const value of values) { const cell = make(tag); inline(value, cell); tr.append(cell); }
        table.append(tr);
      };
      row(cells(line), 'th'); i += 2;
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) row(cells(lines[i++]), 'td');
      root.append(table); continue;
    }
    const bullet = /^(\s*)(?:([-*+])|(\d{1,3})[.)])\s+(.*)$/;
    if (bullet.test(line)) {
      const stack = [];
      while (i < lines.length) {
        const hit = lines[i].match(bullet);
        if (hit) {
          const depth = hit[1].length;
          while (stack.length > 1 && depth < stack[stack.length - 1].depth) stack.pop();
          if (!stack.length || depth > stack[stack.length - 1].depth + 1) {
            const list = make(hit[2] ? 'ul' : 'ol', hit[3] ? {start: Number(hit[3])} : {});
            (stack.length ? stack[stack.length - 1].item : root).append(list); stack.push({depth, list, item: null});
          }
          const top = stack[stack.length - 1];
          top.item = make('li'); inline(hit[4], top.item); top.list.append(top.item); i++;
        } else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && !starts(lines[i])) {
          const item = stack[stack.length - 1].item; item.append(' '); inline(lines[i].trim(), item); i++;
        } else if (!lines[i].trim() && bullet.test(lines[i + 1] || '')) i++;
        else break;
      }
      continue;
    }
    if (/^\s*>/.test(line)) {
      const quote = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) quote.push(lines[i++].replace(/^\s*>\s?/, ''));
      const block = make('blockquote'); inline(quote.join(' '), block); root.append(block); continue;
    }
    const words = [line]; i++;
    while (i < lines.length && lines[i].trim() && !starts(lines[i])) words.push(lines[i++]);
    const p = make('p');
    words.forEach((part, n) => { if (n) p.append(make('br')); inline(part, p); });
    root.append(p);
  }
  return root;
}

// A step in plain words: [what it did, on what, the longer text to show first]
function plain(tool, args) {
  const a = args || {}, one = text => String(text == null ? '' : text).split('\n')[0];
  switch (tool) {
    case 'shell.run': return ['Ran', one(a.command), a.command];
    case 'shell.start': return ['Started in the background', one(a.command), a.command];
    case 'shell.output': return ['Checked a background job', '', ''];
    case 'shell.input': return ['Typed into a background job', one(a.text), a.text];
    case 'shell.stop': return ['Stopped a background job', '', ''];
    case 'file.write': return ['Wrote', a.path, a.text];
    case 'file.patch': return ['Changed', a.path, a.new === undefined ? '' : '- ' + a.old + '\n+ ' + a.new];
    case 'file.read': case 'file.page': case 'file.line': return ['Read', a.path, ''];
    case 'file.delete': return ['Deleted', a.path, ''];
    case 'file.move': return ['Moved', (a.source || a.path || '') + ' to ' + (a.destination || ''), ''];
    case 'file.list': return ['Looked in', a.directory || 'the workspace', ''];
    case 'file.grep': case 'file.find': case 'file.search': case 'file.rank': return ['Searched the files for', a.term || a.name || a.query || a.pattern || '', ''];
    case 'web.search': return ['Searched the web for', a.query, ''];
    case 'web.fetch': return ['Read a page', a.url, ''];
    case 'browser.open': return ['Opened in the browser', a.url, ''];
    case 'skill.save': return ['Wrote down a skill', a.name || '', ''];
    case 'skill.load': return ['Read the skill', a.skill || '', ''];
    case 'skill.list': return ['Looked at its skills', '', ''];
    case 'picture.look': return ['Looked at', a.path || '', ''];
    case 'picture.make': return [a.change ? 'Changed a picture' : 'Made a picture', a.path || '', a.prompt];
    case 'video.make': return [a.start ? 'Made a clip from a picture' : 'Made a clip', a.path || '', a.prompt];
    case 'tools.more': return [a.need ? 'Asked for another tool to' : 'Looked at its other tools', a.need || '', ''];
    case 'plan.update': return ['Updated its plan', '', a.text];
    case 'memory.save': return ['Saved a note', '', a.text || a.content];
    case 'memory.search': return ['Looked through its notes', a.query || a.term, ''];
    case 'agent.run': case 'agent.start': return ['Gave a helper a job', one(a.prompt), a.prompt];
    case 'agent.wait': return ['Waited for a helper', '', ''];
    case 'git.commit': return ['Committed', a.message, ''];
    case 'github.repositories': return ['Listed its GitHub repositories', '', ''];
    case 'github.clone': return ['Cloned from GitHub', a.repository, ''];
    case 'github.push': return ['Pushed to GitHub', 'seat/' + a.name, ''];
    case 'github.pull_request': return ['Opened a pull request', a.title, a.body];
    case 'github.issues': return ['Read issues on GitHub', a.repository + (a.number ? ' #' + a.number : ''), ''];
    case 'github.tests': return ['Looked at test results', a.repository + (a.branch ? ', ' + a.branch : ''), ''];
    // These three wait for the operator, so their words are true before, after and when refused.
    case 'github.merge': return ['Merge a pull request', a.repository + ' #' + a.number, ''];
    case 'github.publish': return ['Make a repository public', a.repository, ''];
    case 'github.create': return ['Create a private repository', a.name, a.description];
    default: if (tool.startsWith('app.')) { const [, app, name] = tool.split('.'); return ['Used ' + appName(app), name.replaceAll('_', ' '), Object.keys(a).length ? JSON.stringify(a, null, 1) : '']; }
      return ['Used ' + tool, one(a.path || a.query || a.name || ''), Object.keys(a).length ? JSON.stringify(a, null, 1) : ''];
  }
}

// What an ask says it is about to do, in full, where a step's own words are too short.
const ASKS = {
  'github.merge': a => 'merge pull request ' + a.number + ' of ' + a.repository,
  'github.publish': a => 'make ' + a.repository + ' public. Anyone on the internet could read it',
  'github.create': a => 'create a private repository named ' + a.name,
};

const pin = () => { const t = $('thread'); return t.scrollHeight - t.scrollTop - t.clientHeight < 90; };
const column = () => { let c = $('thread').firstElementChild; if (!c || !c.classList.contains('in')) { c = make('div', {class: 'in'}); $('thread').replaceChildren(c); } return c; };

function step(item) {
  const [verb, what, body] = plain(item.tool, item.arguments);
  const mark = make('span', {class: 'state'});
  const inside = make('div');
  if (body) inside.append(make('pre', {textContent: body}));
  const node = make('details', {class: 'step'}, make('summary', {}, make('b', {textContent: verb}), make('span', {class: 'what mono', textContent: what || ''}), mark), inside);
  state.steps.set(item.operation, {node, mark, inside, tool: item.tool});
  return node;
}

function settle(operation, tone, words, text) {
  const known = state.steps.get(operation);
  if (!known) return;
  known.node.classList.remove('busy', 'good', 'bad');
  if (tone) known.node.classList.add(tone);
  known.mark.textContent = words;
  if (text) known.inside.append(make('pre', {textContent: text}));
}

// Skills the models write themselves. A draft is used by nobody until the operator keeps it.
function skillCard(one) {
  const card = make('div', {class: 'skill'});
  const settle = kept => { card.classList.add('done'); card.replaceChildren(make('b', {textContent: kept ? 'Kept: ' + one.name : 'Tossed: ' + one.name}), make('p', {class: 'hint', textContent: kept ? 'Every model sees it from now on. You can change or delete it under Skills.' : 'Nobody will use it.'})); };
  const decide = (keep, more = {}) => guarded(async () => {
    card.querySelectorAll('button').forEach(button => { button.disabled = true; });
    try { await post('chat/skills/decide', {draft: one.id, keep, ...more()}); settle(keep); const other = state.cards.get(one.id); if (other && other !== card) other.settle(keep); }
    catch (error) { card.querySelectorAll('button').forEach(button => { button.disabled = false; }); throw error; }
    finally { await readSkills(); if ($('skills').open) drawSkills(); }
  });
  const show = () => card.replaceChildren(make('b', {textContent: (one.replaces ? 'It wants to improve a skill: ' : 'It wants to remember this: ') + one.name}),
    make('p', {textContent: one.when}), make('pre', {textContent: one.steps}),
    ...(one.sites && one.sites.length ? [make('small', {textContent: 'On that job it read from ' + one.sites.join(', ')})] : []),
    make('div', {class: 'row'}, make('button', {type: 'button', class: 'quiet', textContent: 'Change it', onclick: change}), make('span', {class: 'grow'}),
      make('button', {type: 'button', class: 'quiet', textContent: 'Toss', onclick: decide(false, () => ({}))}), make('button', {type: 'button', textContent: 'Keep', onclick: decide(true, () => ({}))})));
  const change = () => {
    const when = make('input', {value: one.when, maxLength: 160, 'aria-label': 'When to use it'}), steps = make('textarea', {value: one.steps, 'aria-label': 'The steps'});
    card.replaceChildren(make('b', {textContent: one.name}), when, steps, make('div', {class: 'row'}, make('button', {type: 'button', class: 'quiet', textContent: 'Back', onclick: show}), make('span', {class: 'grow'}),
      make('button', {type: 'button', textContent: 'Keep it like this', onclick: decide(true, () => ({when: when.value.trim(), steps: steps.value.trim()}))})));
  };
  card.settle = settle; card.about = more => { one = {...one, ...more}; if (!card.classList.contains('done') && !card.querySelector('textarea')) show(); };
  show();
  return card;
}
async function readSkills() {
  const found = await get('chat/skills');
  state.skills = found; $('skills-open').hidden = !found.offered;
  $('skills-open').textContent = 'Skills' + (found.waiting.length ? ' · ' + found.waiting.length + ' to look at' : '');
  $('settings').textContent = 'Settings' + (found.waiting.length ? ' · ' + found.waiting.length : ''); $('settings').classList.toggle('lit', found.waiting.length > 0);
  for (const one of found.waiting) { const card = state.cards.get(one.id); if (card) card.about(one); }
}
function drawSkills() {
  const {kept, waiting} = state.skills;
  $('skills-waiting').replaceChildren(...(waiting.length ? [make('h2', {textContent: 'Waiting for you'}), ...waiting.map(one => skillCard(one))] : []));
  $('skills-kept').replaceChildren(make('h2', {textContent: 'Kept'}), ...(kept.length ? kept.map(keptCard) : [make('p', {class: 'hint', textContent: 'None yet.'})]));
}
function keptCard(one) {
  const card = make('details', {class: 'skill done'}), when = make('input', {value: one.when, maxLength: 160, 'aria-label': 'When to use it'}), steps = make('textarea', {value: one.steps, 'aria-label': 'The steps'});
  let sure = false;
  const gone = make('button', {type: 'button', class: 'quiet', textContent: 'Delete', onclick: guarded(async () => {
    if (!sure) { sure = true; gone.textContent = 'Delete for good?'; setTimeout(() => { sure = false; gone.textContent = 'Delete'; }, 4000); return; }
    await post('chat/skills/' + encodeURIComponent(one.name) + '/remove'); await readSkills(); drawSkills();
  })});
  card.append(make('summary', {}, make('b', {textContent: one.name}), make('p', {textContent: one.when})), when, steps, make('div', {class: 'row'}, gone, make('span', {class: 'grow'}),
    make('button', {type: 'button', textContent: 'Save', onclick: guarded(async () => { await post('chat/skills/save', {name: one.name, when: when.value.trim(), steps: steps.value.trim()}); await readSkills(); drawSkills(); toast('Saved.'); })})));
  return card;
}

function shot(item) {
  const image = make('img', {alt: item.path}), page = BUILT.test(item.path) && item.by !== 'operator' && state.setup && state.setup.show_key;
  const line = make('small', {textContent: ({operator: '', made: 'Made '}[item.by] ?? 'It looked at ') + item.path + ' '});
  const box = make('div', {class: 'shot' + (item.by === 'operator' ? ' mine' : '')}, image, line);
  if (page) line.append(make('a', {href: showUrl(item.path), target: '_blank', rel: 'noopener noreferrer', textContent: 'Open the page'}), ' ');
  call('chat/picture/' + item.picture).then(answer => answer.blob()).then(blob => {
    const stay = pin(), name = item.path.split('/').pop().replace(/\.[^.]*$/, '') + '.' + (blob.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
    image.onload = () => { if (stay) $('thread').scrollTop = $('thread').scrollHeight; };
    image.src = URL.createObjectURL(blob);  // kept while the conversation is open: a right click, Save image as, needs it
    state.shots.push(image.src);
    line.append(make('a', {href: image.src, download: name, textContent: 'Save the picture'}));
  }).catch(() => { image.replaceWith('(this picture could not be shown)'); });
  return box;
}

// A clip a model made (video.make): played here from the workspace file its result names. A big one waits for a press.
function clip(text, under) {
  let made;
  try { made = JSON.parse(text); } catch { return; }
  if (!made || typeof made.path !== 'string') return;
  const box = make('div', {class: 'shot'}), line = make('small', {textContent: 'Made ' + made.path + ' '});
  const show = () => call('chat/file?path=' + encodeURIComponent(made.path)).then(answer => answer.blob()).then(blob => {
    const url = URL.createObjectURL(blob), stay = pin();
    state.shots.push(url);
    box.replaceChildren(make('video', {src: url, controls: true, preload: 'metadata', 'aria-label': 'The clip ' + made.path}), line);
    line.append(make('a', {href: url, download: made.path.split('/').pop(), textContent: 'Save the clip'}));
    if (stay) $('thread').scrollTop = $('thread').scrollHeight;
  }).catch(() => { box.replaceChildren('(this clip could not be shown here; it is in Files)'); });
  if ((made.bytes || 0) <= 60e6) show(); else box.append(make('button', {type: 'button', class: 'quiet', textContent: 'Show the clip', onclick: show}), line);
  under.after(box);
}

function draw(item) {
  const c = column();
  switch (item.type) {
    case 'you': c.append(make('div', {class: 'you', textContent: item.text})); break;
    case 'model': c.append(markdown(item.text));
      if (item.text.length >= LONG_ANSWER) c.append(keep(item.text));  // a long answer can be kept as a file
      break;
    case 'step': c.append(step(item)); break;
    case 'started': settle(item.operation, 'busy', 'working'); break;
    case 'result': {
      const failed = item.status !== 'ok' || item.timed_out || (item.exit !== undefined && item.exit !== 0);
      const words = item.status === 'unknown' ? 'cut off' : item.status !== 'ok' ? 'did not work' : item.timed_out ? 'ran out of time'
        : item.exit ? 'exit ' + item.exit : 'done';
      settle(item.operation, failed ? 'bad' : 'good', words, [item.reason, item.note && 'Put right: ' + item.note, item.text].filter(Boolean).join('\n'));
      const made = state.steps.get(item.operation);
      if (made && made.tool === 'video.make' && !failed) clip(item.text, made.node);
      break;
    }
    case 'refused':
      if (item.operation) settle(item.operation, 'bad', 'not done', item.reason);
      else c.append(make('div', {class: 'note', textContent: 'It asked for a step the runtime could not read, so nothing ran.'}));
      break;
    case 'switched': c.append(make('div', {class: 'note', textContent: 'Now using ' + plainModel(item.model)})); break;
    case 'picture': c.append(shot(item)); break;
    case 'note': c.append(make('div', {class: 'note', textContent: item.text})); break;
    case 'skill': { const card = skillCard({id: item.draft, name: item.name, when: item.when, steps: item.steps}); state.cards.set(item.draft, card); c.append(card); readSkills().catch(() => {}); break; }
    case 'skill_decided': { const card = state.cards.get(item.draft); if (card) card.settle(item.kept); readSkills().catch(() => {}); break; }
    case 'reminded': c.append(make('div', {class: 'note', textContent: item.steps + ' steps in: reminded of what you asked, and to move on if stuck'})); break;
    case 'cut': {
      // A step that ran into the length limit: nothing of it is thrown away unseen.
      if (item.said) { const said = markdown(item.said); said.classList.add('cut'); c.append(said); }
      c.append(make('div', {class: 'note', textContent: 'A step was cut off at the length limit' + (item.tool ? ' in the middle of ' + item.tool : '') + '. It was told to go on in smaller pieces.'}));
      if (item.arrived) c.append(make('details', {class: 'arrived'}, make('summary', {textContent: 'What had arrived (' + Number(item.chars).toLocaleString() + ' characters' + (item.chars > item.arrived.length ? ', the first ' + item.arrived.length.toLocaleString() + ' shown' : '') + ')'}), make('pre', {textContent: item.arrived})));
      break; }
    case 'ended': if (item.partial) { const cut = markdown(item.partial); cut.classList.add('cut'); c.append(cut); }
      c.append(make('div', {class: 'note' + (item.reason === 'stopped by you' ? '' : ' bad'),
      textContent: item.reason === 'stopped by you' ? 'You stopped it here.' : 'It stopped: ' + item.reason})); break;
    case 'capped': c.append(make('div', {class: 'note bad'}, item.cap === 'task'
      ? 'This conversation reached its limit of ' + Number(item.limit).toLocaleString() + ' tokens.' : 'A spending limit in the profile was reached.',
      item.cap === 'task' ? make('button', {type: 'button', textContent: 'Keep going', onclick: guarded(async event => { event.target.disabled = true; await post('chats/' + state.chat + '/more'); refresh(true); })}) : null)); break;
    default: break;
  }
}

// The reply as it is being written. It is drawn again on each look and gives way to the finished one.
function showWriting(text) {
  const c = column(), old = c.querySelector('.writing');
  if (!text) { if (old) old.remove(); return; }
  if (old && old.source === text) return;
  const node = markdown(text);
  node.classList.add('writing'); node.source = text; node.setAttribute('aria-live', 'off');
  if (old) old.replaceWith(node); else c.append(node);
}

const money = cost => cost == null ? '' : '$' + (cost < 0.01 && cost > 0 ? cost.toFixed(4) : cost.toFixed(2));

function showWorking(view) {
  const c = column(), old = c.querySelector('.working');
  if (old) old.remove();
  if (view.working && !view.ask) {
    const began = state.turn || Date.now();
    const filming = [...state.steps.values()].some(one => one.tool === 'video.make' && one.node.classList.contains('busy'));
    c.append(make('div', {class: 'working'}, make('span', {class: 'pulse'}),
      make('span', {textContent: (view.busy || (filming ? 'Making the clip. It takes a few minutes' : view.waiting ? 'Working. It will read your message at its next step' : 'Working')) + ' · ' + Math.max(0, Math.round((Date.now() - began) / 1000)) + 's'})));
  }
  $('stop').hidden = !(view.working || view.ask);
}

function showAsk(ask) {
  const key = ask ? ask.operation : '';
  if (key === state.ask) return;
  state.ask = key; $('ask').hidden = !ask;
  if (!ask) { $('ask').replaceChildren(); return; }
  const [verb, what, body] = plain(ask.tool, ask.arguments);
  const about = ask.tool.startsWith('app.') ? 'use ' + verb.slice(5) + ' to ' + what : ASKS[ask.tool] ? ASKS[ask.tool](ask.arguments || {}) : verb.toLowerCase() + ' ' + (what || '');
  const decide = decision => guarded(async () => { await post('chats/' + state.chat + '/approval', {operation: ask.operation, decision}); showAsk(null); refresh(true); });
  $('ask').replaceChildren(make('b', {textContent: 'It needs your OK: ' + about}),
    make('pre', {textContent: body || JSON.stringify(ask.arguments, null, 1)}),
    make('div', {class: 'row'}, make('span', {class: 'grow'}), make('button', {type: 'button', class: 'quiet', textContent: 'No', onclick: decide('deny')}),
      make('button', {type: 'button', textContent: 'Allow once', onclick: decide('allow')})));
}

let reading = false, again = false;
async function refresh(now) {
  if (reading) { again = again || now; return; }
  clearTimeout(state.poll);
  const key = state.chat;
  if (!key) return;
  reading = true;
  let next = 2500;
  try {
    const view = await get('chats/' + key + '?after=' + state.last);
    if (key === state.chat) {
      const stay = pin();
      if (view.items.length) { column().querySelectorAll('.working, .writing').forEach(node => node.remove()); view.items.forEach(draw); state.last = view.last; }
      showWriting(view.writing);
      if (!view.working) state.turn = 0; else if (!state.turn) state.turn = Date.now();
      if (state.last < 0) state.last = 0;
      showWorking(view); showAsk(view.ask || null);
      if (view.note !== state.note) { state.note = view.note; lightNote(); }
      $('cost').textContent = money(view.usage && view.usage.cost);
      if (view.model !== state.model && !state.picked) pickModel(view.model, false);
      const trouble = view.problem || '';
      if (trouble && trouble !== state.trouble) toast('It stopped: ' + trouble);
      state.trouble = trouble;
      if (stay) $('thread').scrollTop = $('thread').scrollHeight;
      next = view.writing ? 200 : view.working ? 500 : 2500;
      if (state.was && !view.working) { listChats(); if (!$('files').hidden) showFiles(); }
      state.was = view.working;
    }
  } catch (error) { if (!$('app').hidden) toast(error.message); next = 4000; }
  reading = false;
  if (again) { again = false; refresh(true); } else state.poll = setTimeout(refresh, next);
}

async function listChats() {
  const chats = await get('chats');
  document.body.classList.toggle('busy', chats.some(chat => chat.working || chat.state === 'WAITING_APPROVAL'));
  $('list').replaceChildren(...chats.map(chat => {
    const words = chat.state === 'WAITING_APPROVAL' ? 'needs your OK' : chat.working ? 'working' : '';
    return make('div', {class: 'line'}, make('button', {type: 'button', class: 'chat', title: plainModel(chat.model), 'aria-current': String(chat.id === state.chat), onclick: () => open(chat)},
      make('span', {textContent: chat.title}), words ? make('small', {}, make('span', {class: 'dot', textContent: '●'}), words) : null),
      make('button', {type: 'button', class: 'icon', title: deletes() ? 'Rename or delete' : 'Rename', 'aria-label': (deletes() ? 'Rename or delete: ' : 'Rename: ') + chat.title, textContent: '⋯', onclick: () => editChat(chat)}));
  }));
  const mine = chats.find(chat => chat.id === state.chat);
  if (mine) $('title').textContent = mine.title;
}

// Rename a conversation, or delete it for good; deleting asks once more on the button itself.
const editing = {chat: null, sure: false, timer: 0}, deletes = () => Boolean(state.setup && state.setup.deletes);
function unsure() { clearTimeout(editing.timer); editing.sure = false; $('edit-delete').textContent = 'Delete'; $('edit-delete').className = 'quiet'; }
function editChat(chat) {
  editing.chat = chat; unsure(); $('edit-delete').hidden = $('edit-hint').hidden = !deletes(); $('edit-said').hidden = true; $('edit-name').value = chat.title;
  $('edit').showModal(); $('edit-name').select();
}
async function changeChat(action) {
  try { await action(); $('edit').close(); await listChats(); }
  catch (error) { $('edit-said').hidden = false; $('edit-said').textContent = error.message; }
}
function saveName() {
  const title = $('edit-name').value.trim();
  if (title) changeChat(() => post('chats/' + editing.chat.id + '/title', {title}));
}
function deleteChat() {
  if (!editing.sure) { editing.sure = true; $('edit-delete').textContent = 'Delete for good?'; $('edit-delete').className = 'stop'; editing.timer = setTimeout(unsure, 5000); return; }
  unsure();
  changeChat(async () => {
    const gone = editing.chat.id;
    if (gone === state.chat) { clearTimeout(state.poll); state.chat = null; }
    try { await post('chats/' + gone + '/delete'); } catch (error) { if (state.chat === null) open(editing.chat); throw error; }
    if (state.chat === null) fresh();
  });
}

function clear() {
  clearTimeout(state.poll);
  Object.assign(state, {last: -1, turn: 0, trouble: '', was: false, picked: false}); state.steps.clear(); state.cards.clear(); state.shots.splice(0).forEach(url => URL.revokeObjectURL(url)); showAsk(null); state.note = ''; lightNote();
  $('thread').replaceChildren(); $('cost').textContent = ''; $('stop').hidden = true; document.body.classList.remove('open');
}
function open(chat) { clear(); state.chat = chat.id; $('title').textContent = chat.title; pickModel(chat.model, false); refresh(true).then(() => { $('thread').scrollTop = $('thread').scrollHeight; }); listChats(); }
function fresh() {
  clear(); state.chat = null; $('title').textContent = 'New conversation';
  $('thread').replaceChildren(make('div', {class: 'empty'}, make('h2', {textContent: 'Ready when you are.'}),
    make('p', {id: 'tools', title: state.setup.note || '', textContent: (state.setup.can || []).join(' · ')})));
  listChats().catch(error => toast(error.message)); $('text').focus();
}

// Level 7 (Grandpa, 2026-12-27: one base, "a Level 7 Media button"): a new conversation that starts with the brief
// below as its "This chat" note, where he can read and change it, and four ways in. The tools are the same window's.
const LEVEL7 = 'This is Level 7 Media work: pictures and video for the operator\'s media company. When he asks for a picture, make it with picture_make. '
  + 'To change a picture he attached or one you made, give its path in change. When he asks for a clip, make it with video_make; to start the clip from a picture, give that picture\'s path in start. '
  + 'Save what you make under media/. Make one, say in a line where it is, and make another only when he asks: each one costs him money. '
  + 'If the tool for it is missing, say which one, and that pictures and video are switched on under Settings, APIs. Keep your answers short.';
function level7() {
  fresh(); state.note = LEVEL7; lightNote(); $('title').textContent = 'Level 7';
  const way = (label, text) => make('button', {type: 'button', class: 'quiet', textContent: label, onclick: () => { $('text').value = text; grow(); $('text').focus(); $('text').setSelectionRange(text.length, text.length); }});
  const status = make('p', {id: 'level7-status'});
  $('thread').replaceChildren(make('div', {class: 'empty'}, make('h2', {textContent: 'Level 7 Media'}), make('p', {textContent: 'Make a picture, change one, or turn one into a clip.'}),
    make('div', {class: 'starters'}, way('A picture', 'Make a picture of '), way('Change a picture', 'Change the picture I attached: '),
      way('Picture to video', 'Turn the picture I attached into a short clip: '), way('Words to video', 'Make a short clip of ')), status));
  guarded(async () => {
    const [pictures, video] = await Promise.all([get('chat/picture-model'), get('chat/video-model')]);
    status.append(pictures.ready ? 'Pictures: ' + (pictures.model ? pictures.model.name : 'off') + ' · Video: ' + (video.model ? video.model.name : 'off') + ' '
      : 'Pictures and video are made through OpenRouter. Add its key first. ');
    if (!$('apis-open').hidden) status.append(make('button', {type: 'button', class: 'ghost', textContent: pictures.ready ? 'Change' : 'APIs', onclick: guarded(openApis)}));
  })();
}

// "@openai/gpt-x" is OpenAI's own gpt-x; a name without a label is OpenRouter's.
const plainModel = id => { const own = /^@([^/]+)\/(.+)$/.exec(id || ''); if (!own) return id || 'Add an API'; const api = (state.apis || []).find(entry => entry.label === own[1]); return own[2] + ' · ' + (api ? api.name : own[1]); };
function pickModel(id, chosen) { state.model = id || ''; if (chosen) state.picked = true; $('model').textContent = plainModel(id); $('model').title = 'Change the model'; if (chosen) remember('model', id); }

async function openModels() {
  if (!state.model && !(state.apis || []).length) return openApis();
  $('models').showModal(); $('models-find').value = ''; $('models-find').focus();
  if (!state.models) { $('models-list').textContent = 'Getting the list…'; state.models = await get('chat/models'); }
  drawModels();
}
function drawModels() {
  const words = $('models-find').value.toLowerCase().split(/\s+/).filter(Boolean);
  const per = price => price == null ? '?' : '$' + (price * 1e6).toFixed(price * 1e6 < 1 ? 2 : price * 1e6 % 1 ? 2 : 0);
  const hits = state.models.filter(model => words.every(word => (model.id + ' ' + model.name + ' ' + (model.api || '')).toLowerCase().includes(word))).slice(0, 150);
  $('models-list').replaceChildren(...hits.map(model => make('button', {type: 'button', class: 'pick', 'aria-current': String(model.id === state.model),
    onclick: () => { pickModel(model.id, true); $('models').close(); $('text').focus(); }},
    make('span', {textContent: model.name + (model.sees ? ' · sees pictures' : '') + (model.tools === false ? ' · talks only' : '')}), make('span', {class: 'price', textContent: model.prompt === 0 && model.completion === 0 ? 'free' : model.prompt == null ? '' : per(model.prompt) + ' in · ' + per(model.completion) + ' out'}),
    make('small', {class: 'mono', textContent: (model.api ? model.api + ' · ' : '') + model.id.replace(/^@[^/]+\//, '')}), make('small', {class: 'price', textContent: model.prompt ? 'per million tokens' : ''}))));
  if (!hits.length) {
    const typed = $('models-find').value.trim();
    $('models-list').replaceChildren(make('p', {textContent: 'Nothing by that name in the list. '}), typed ? make('button', {type: 'button', textContent: 'Use "' + typed + '" anyway', onclick: () => { pickModel(typed, true); $('models').close(); }}) : '');
  }
}

// Your APIs. The key goes from this box to the program on this machine and is then cleared; nothing here keeps it.
let offered = [];
const OTHER = {label: 'other', name: 'Another company', about: 'Any OpenAI-style API'};
function chooseApi(offer) {
  state.offer = offer;
  for (const button of $('api-offers').children) button.setAttribute('aria-checked', String(button.dataset.label === offer.label));
  const had = (state.apis || []).some(entry => entry.label === offer.label);
  $('api-title').textContent = offer.here ? 'A model on this computer' : had ? 'Change the ' + offer.name + ' key' : 'Add an API';
  $('api-other').hidden = offer.label !== 'other';
  $('api-here').hidden = $('here-list').hidden = !offer.here; $('api-key-row').hidden = Boolean(offer.here);
  $('api-hint').textContent = offer.here ? 'No key and no cost. Slower than the big ones. Names are the ones at ollama.com/library.'
    : offer.keys ? 'Keys are made at ' + offer.keys + '. Set a spending limit there if it lets you.' : offer.label === 'other' ? 'Put in the address from its documentation.' : '';
  $('api-more').hidden = !offer.here;
  $('api-more-text').textContent = offer.here ? 'It runs on this computer\'s own processor, or its graphics card if it has one, and what you type goes to no model company. Searches, pages, pictures, clips and connected apps still go out as with any model, and moving a conversation to a hosted model sends it what was said. Nothing is downloaded until you have seen its size.' : '';
  if (offer.here) guarded(readHere)(); else drawHere();
}
async function readApis() {
  const found = await get('chat/apis');
  state.apis = found.connected; offered = found.fixed ? [] : [...found.offers, OTHER];
  $('apis-open').hidden = $('models-foot').hidden = found.fixed;
  return found;
}
function drawApis() {
  $('apis-list').replaceChildren(...(state.apis.length ? state.apis.map(api => {
    let sure = false;
    const gone = make('button', {type: 'button', class: 'quiet', textContent: 'Remove', onclick: guarded(async () => {
      if (!sure) { sure = true; gone.textContent = 'Remove for good?'; setTimeout(() => { sure = false; gone.textContent = 'Remove'; }, 4000); return; }
      await post('chat/apis/' + encodeURIComponent(api.label) + '/remove'); await apisChanged(); drawApis();
    })});
    if (api.here) gone.title = 'New conversations stop starting here. The models stay on this computer.';
    return make('div', {class: 'api'}, make('span', {}, make('b', {textContent: api.name}), make('small', {textContent: api.host + ' · starts with ' + api.model})),
      make('button', {type: 'button', class: 'quiet', textContent: api.here ? 'Another model' : 'New key', onclick: () => { $('api-adder').open = true; chooseApi(offered.find(offer => offer.label === api.label) || {label: api.label, name: api.name}); $('api-said').hidden = true; $(api.here ? 'here-model' : 'api-key').focus(); }}), gone);
  }) : []));
  if (!state.apis.length) $('api-adder').open = true;
  $('api-offers').replaceChildren(...offered.map(offer => make('button', {type: 'button', class: 'offer', role: 'radio', 'data-label': offer.label, onclick: () => { chooseApi(offer); $('api-said').hidden = true; }},
    offer.name, make('small', {textContent: offer.about}))));
  chooseApi(state.offer && offered.some(offer => offer.label === state.offer.label) ? state.offer : offered.find(offer => !state.apis.some(api => api.label === offer.label)) || offered[0]);
}
async function apisChanged() {
  state.models = null; await readApis();
  state.setup = await get('chat/setup');
  const own = /^@([^/]+)\//.exec(state.model || ''), label = own ? own[1] : 'openrouter';
  if (!state.model || !state.apis.some(api => api.label === label)) { if (!state.chat) pickModel(state.setup.model, false); } else pickModel(state.model, false);
}
// The model that makes pictures. Its list is asked for when this screen opens; that makes nothing and costs nothing.
async function readMaker() {
  let now = await get('chat/picture-model');
  $('maker').hidden = !now.offered || !now.ready;
  if ($('maker').hidden) return;
  const pick = $('maker-model'), fill = rows => {
    pick.replaceChildren(make('option', {value: '', textContent: 'Off'}), ...rows.map(row => make('option', {value: row.id, textContent: row.name + (row.price ? ' · ' + row.price : '')})));
    pick.value = now.model ? now.model.id : '';
  };
  fill(now.model ? [now.model] : []);
  $('maker-said').hidden = !(now.model && now.model.last != null);
  if (now.model && now.model.last != null) saidIn('maker-said', 'The last picture cost ' + money(now.model.last) + '.', true);
  // Reading the list also settles which model makes them when none was picked yet, so the pick is read again after it.
  try { const rows = await get('chat/picture-models'); now = await get('chat/picture-model'); fill(rows); } catch (error) { saidIn('maker-said', error.message, false); }
  await readFilm();
}
// The model that makes video. Off until he picks one: a clip can cost dollars, and the list says each one's price.
async function readFilm() {
  const now = await get('chat/video-model'), pick = $('film-model'), fill = rows => {
    pick.replaceChildren(make('option', {value: '', textContent: 'Off'}), ...rows.map(row => make('option', {value: row.id, textContent: row.name + (row.price ? ' · ' + row.price : '')})));
    pick.value = now.model ? now.model.id : '';
  };
  fill(now.model ? [now.model] : []);
  try { fill(await get('chat/video-models')); } catch (error) { saidIn('maker-said', error.message, false); }
}
async function pickFilm() {
  const pick = $('film-model'); pick.disabled = true;
  try {
    const now = await post('chat/video-model', {model: pick.value});
    saidIn('maker-said', now.model ? now.model.name + ' makes the video now' + (now.model.price ? ', ' + now.model.price : '') + '. Start a new conversation and ask for a clip.' : 'Video is off until you pick a model here.', true);
  } catch (error) { saidIn('maker-said', error.message, false); }
  finally { pick.disabled = false; }
}
async function pickMaker() {
  const pick = $('maker-model'); pick.disabled = true;
  try {
    const now = await post('chat/picture-model', {model: pick.value});
    saidIn('maker-said', now.model ? now.model.name + ' makes the pictures now. Start a new conversation and ask for one.' : 'Pictures are off until you pick a model here.', true);
  } catch (error) { saidIn('maker-said', error.message, false); }
  finally { pick.disabled = false; }
}
async function openApis() {
  await readApis(); $('api-adder').open = !state.apis.length || onHere.busy; drawApis(); guarded(readMaker)(); $('api-said').hidden = true;
  if (!$('apis').open) $('apis').showModal();
  if ($('api-adder').open) $(state.offer && state.offer.here ? 'here-model' : 'api-key').focus();
}
function saidIn(box, text, good) { $(box).textContent = text.charAt(0).toUpperCase() + text.slice(1); $(box).className = 'note ' + (good ? 'good' : 'bad'); $(box).hidden = false; }
const saidApi = (text, good) => saidIn('api-said', text, good);
// A model on this computer (local_models.py). The first press asks how big it is and shows that; only a second
// press, on a button that says the size, downloads anything. A model already here is added at once.
// A model file of his own goes the same way: picked with Browse, its size and what it would do said first, then
// sent in pieces and handed to the program. Each model here has a Remove of its own.
const onHere = {asked: null, busy: false, file: null};
const gigs = bytes => bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + ' GB' : Math.max(1, Math.round(bytes / 1e6)) + ' MB';
const hereModel = () => $('here-model').value.trim();
function drawHere() {
  if (!state.offer || !state.offer.here) { if (!onHere.busy) $('api-add').textContent = 'Test and save'; return; }
  if (onHere.busy) return;
  if (onHere.file) { const first = onHere.file.said.program_bytes; $('api-add').textContent = first ? 'Download ' + gigs(first) + ' and copy it in' : 'Copy it in'; return; }
  const ready = onHere.asked && onHere.asked.model === hereModel() && onHere.asked.enough;
  $('api-add').textContent = ready ? 'Download ' + gigs(onHere.asked.bytes) : 'Check and add';
}
async function readHere() {
  const now = await get('chat/local');
  if (!hereModel()) $('here-model').value = now.suggested;
  drawHere();
  if (now.job && !now.job.finished) $('api-adder').open = true;  // what is on its way stays in sight
  if (now.job && !now.job.finished && !onHere.busy) guarded(watchHere)(now.job.model);
  drawHereList(now.installed ? await get('chat/local/models') : []);
}
// The models on this computer now, each with a Remove that asks once more on the button itself.
function drawHereList(rows) {
  $('here-list').replaceChildren(...(rows.length ? [make('h2', {textContent: 'On this computer now'})] : []), ...rows.map(row => {
    let sure = false;
    const gone = make('button', {type: 'button', class: 'quiet', textContent: 'Remove', 'aria-label': 'Remove ' + row.id, onclick: guarded(async () => {
      if (!sure) { sure = true; gone.textContent = 'Remove for good?'; setTimeout(() => { sure = false; gone.textContent = 'Remove'; }, 4000); return; }
      gone.disabled = true;
      try {
        const done = await post('chat/local/remove', {model: row.id});
        await apisChanged(); drawApis();
        // The message box was on the model that is gone: it moves to the one new conversations start with now.
        if (state.model === '@this-computer/' + done.removed) { const next = done.model || state.setup.model; pickModel(next, Boolean(next)); }
        saidApi('Removed: ' + done.removed + ' is off this computer.' + (row.id.endsWith(':file') ? ' Your own file is where it was.' : ''), true);
      } catch (error) { gone.disabled = false; throw error; }
    })});
    return make('div', {class: 'api'}, make('span', {}, make('b', {textContent: row.name}), make('small', {textContent: row.tools ? 'Can use tools' : 'Talks only: it cannot use tools'})), gone);
  }));
}
async function hereConnect(model) {
  const done = await post('chat/apis', {api: 'this-computer', model});
  await apisChanged(); drawApis();
  if (!state.chat || !state.picked) pickModel(done.model, true);
  saidApi('Ready: ' + model + ' is on this computer now. Pick it in the model list like any other.'
    + (done.tools === false ? ' It can talk, but it cannot use tools: no terminal, files or search.' : ''), true);
}
async function watchHere(model) {
  onHere.busy = true; $('api-add').disabled = true; $('here-browse').disabled = true;
  const words = {program: 'Downloading the model program', unpacking: 'Unpacking the model program', starting: 'Starting it', model: 'Downloading ' + model,
    adding: 'Adding it', trying: 'Trying it', done: 'Finishing'};
  try {
    let job;
    for (;;) {
      job = (await get('chat/local')).job;
      if (!job) throw new Error('it is not running any more');
      if (job.finished) { if (job.error) throw new Error(job.error); break; }
      $('api-add').textContent = (words[job.step] || 'Working') + (job.total ? ' · ' + Math.floor(100 * job.done / job.total) + '%' : '…');
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    if (job.loads) { await readHere(); throw new Error('the model ' + model + ' is on this computer now, but it did not load: ' + job.loads + '. Remove takes it off again.'); }
    await hereConnect(model);
  } finally { onHere.busy = false; onHere.asked = null; onHere.file = null; $('api-add').disabled = false; $('here-browse').disabled = false; drawHere(); }
}
// Browse: the file he picked is looked at here first, so a wrong one is said at once and nothing is sent.
async function hereFile(file) {
  onHere.file = null; onHere.asked = null; $('api-said').hidden = true; drawHere();
  const start = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  if (!/\.gguf$/i.test(file.name) || String.fromCharCode(...start) !== 'GGUF') throw new Error('that is not a model file. Model files end in .gguf. Nothing was copied.');
  const said = await post('chat/local/file', {name: file.name, bytes: file.size});
  if (said.present) return hereConnect(said.model);
  onHere.file = said.enough ? {file, said} : null;
  saidApi('This would copy ' + file.name + ' (' + gigs(file.size) + ') into the runtime as ' + said.model + '. Your own file stays where it is.'
    + (said.program_bytes ? ' First it downloads the program that runs models, ' + said.program.file + ' (' + gigs(said.program_bytes) + '), from ' + said.program.from + '.' : '')
    + (said.fits ? '' : ' It may be too big to run here: this side of the computer has ' + gigs(said.memory) + ' of memory.')
    + (said.enough ? ' Nothing has been copied yet. Press the button to start.' : ' This computer does not have the free disk space for it, so nothing was copied.'), said.enough);
  drawHere();
}
async function hereCopy() {
  const {file, said} = onHere.file;
  onHere.busy = true; $('api-add').disabled = true; $('here-browse').disabled = true; $('api-said').hidden = true;
  try {
    for (let at = 0; at < file.size; at += said.piece) {
      $('api-add').textContent = 'Copying it in · ' + Math.floor(100 * at / file.size) + '%';
      await upload('chat/local/file/piece?at=' + at, file.slice(at, at + said.piece), 'The file could not be copied in.');
    }
    await post('chat/local/file/done');
  } catch (error) { onHere.busy = false; onHere.file = null; $('api-add').disabled = false; $('here-browse').disabled = false; throw error; }
  return watchHere(said.model);
}
async function hereStep() {
  const model = hereModel();
  if (!model) { $('here-model').focus(); return; }
  if (onHere.asked && onHere.asked.model === model && onHere.asked.enough) {
    $('api-said').hidden = true;
    await post('chat/local/setup', {model});
    return watchHere(onHere.asked.name);
  }
  $('api-add').disabled = true; $('api-add').textContent = 'Checking…'; $('api-said').hidden = true;
  try {
    const said = await post('chat/local/size', {model});
    if (said.present) return await hereConnect(said.model);
    const parts = ['the model ' + said.model + ' (' + gigs(said.model_bytes) + ') from ' + said.library];
    if (said.program_bytes) parts.unshift('the program that runs models, ' + said.program.file + ' (' + gigs(said.program_bytes) + '), from ' + said.program.from);
    onHere.asked = {model, name: said.model, bytes: said.model_bytes + said.program_bytes, enough: said.enough};
    saidApi('This would download ' + parts.join(' and ') + (parts.length > 1 ? ': ' + gigs(onHere.asked.bytes) + ' in all' : '') + '. It stays on this computer. '
      + (said.enough ? 'Nothing has been downloaded yet. Press the button again to start.' : 'This computer does not have the free disk space for it, so nothing was downloaded.'), said.enough);
  } finally { $('api-add').disabled = false; drawHere(); }
}
const addApi = async event => {
  event.preventDefault();
  if (state.offer && state.offer.here) { try { await (onHere.file ? hereCopy() : hereStep()); } catch (error) { saidApi(error.message, false); onHere.asked = null; onHere.file = null; drawHere(); } return; }
  const key = $('api-key').value;
  if (!key.trim()) { $('api-key').focus(); return; }
  $('api-add').disabled = true; $('api-add').textContent = 'Testing…'; $('api-said').hidden = true;
  try {
    const other = state.offer.label === 'other';
    const done = await post('chat/apis', {api: state.offer.label, key, ...(other ? {name: $('api-name').value.trim(), address: $('api-address').value.trim(), model: $('api-model').value.trim() || null} : {})});
    const left = done.limit === undefined ? '' : done.limit === null ? ' This key has no spending limit; you can set one at OpenRouter.' : ' $' + Number(done.left).toFixed(2) + ' left of its $' + Number(done.limit).toFixed(2) + ' limit.';
    await apisChanged(); drawApis(); guarded(readMaker)();
    if (!state.chat || !state.picked) pickModel(done.model, true);
    saidApi(done.name + ' works.' + (done.models ? ' ' + done.models + ' models are ready to pick.' : '') + left + (done.note ? ' ' + done.note : ''), true);
  } catch (error) { saidApi(error.message, false); }
  finally { $('api-key').value = ''; $('api-add').disabled = false; $('api-add').textContent = 'Test and save'; }
};

// Its GitHub account. The token goes from this box to the program on this machine and is then cleared.
// What the operator wants every model to know, and what he wants known in one conversation only.
const prefs = {here: false, most: 6000};
function lightNote() { $('note-open').classList.toggle('lit', Boolean(state.note)); $('note-open').textContent = state.note ? 'This chat ✓' : 'This chat'; }
async function openPrefs(here) {
  prefs.here = here; let text = state.note;
  if (!here) { const found = await get('chat/preferences'); text = found.text; prefs.most = found.most; } else prefs.most = 3000;
  $('prefs-title').textContent = here ? 'For this chat only' : 'Preferences';
  $('prefs-hint').textContent = here ? 'Only this conversation sees this. Where it differs from your Preferences, this wins.'
    : 'Every model reads this at the start of every chat.';
  $('prefs-text').value = text; $('prefs-said').hidden = true; countPrefs();
  if (!$('prefs').open) $('prefs').showModal(); $('prefs-text').focus();
}
function countPrefs() { const size = $('prefs-text').value.trim().length; $('prefs-count').textContent = size + ' of ' + prefs.most; $('prefs-save').disabled = size > prefs.most; }
async function savePrefs() {
  const text = $('prefs-text').value;
  try {
    if (!prefs.here) await post('chat/preferences', {text});
    else { state.note = state.chat ? (await post('chats/' + state.chat + '/note', {text})).text : text.trim(); lightNote(); }
    $('prefs').close(); toast('Saved. It counts from the next message.');
  } catch (error) { $('prefs-said').hidden = false; $('prefs-said').textContent = error.message; }
}
// Connected apps: what each can do, in its own words, and which of it a model may use.
const appName = label => (state.connectors.find(app => app.label === label) || {name: label.replaceAll('_', ' ')}).name;
async function readConnectors() {
  const found = await get('chat/connectors');
  state.connectors = found.apps; state.connectorTrouble = found.trouble; $('connectors-open').hidden = !found.offered;
}
function drawConnectors(open = '') {
  const shown = new Set([open, ...[...document.querySelectorAll('.app[open]')].map(card => card.dataset.label)]);
  $('connectors-list').replaceChildren(...Object.entries(state.connectorTrouble || {}).map(([label, why]) => make('p', {class: 'note bad', textContent: label + ': ' + why})),
    ...state.connectors.map(app => {
      const card = make('details', {class: 'app', 'data-label': app.label}), on = app.tools.filter(tool => tool.mode !== 'off').length;
      card.open = shown.has(app.label);
      const changed = fresh => { state.connectors = state.connectors.map(other => other.label === app.label ? fresh : other); drawConnectors(app.label); };
      let sure = false;
      const gone = make('button', {type: 'button', class: 'quiet', textContent: 'Remove', onclick: guarded(async () => {
        if (!sure) { sure = true; gone.textContent = 'Remove for good?'; setTimeout(() => { sure = false; gone.textContent = 'Remove'; }, 4000); return; }
        await post('chat/connectors/' + app.label + '/remove'); await readConnectors(); drawConnectors();
      })});
      const memory = make('input', {type: 'checkbox', checked: app.start});
      memory.addEventListener('change', async () => { try { changed(await post('chat/connectors/' + app.label + '/start', {on: memory.checked})); } catch (error) { memory.checked = app.start; toast(error.message); } });
      card.append(make('summary', {}, make('b', {textContent: app.name}), make('small', {textContent: app.host + ' · ' + on + ' of ' + app.tools.length + ' tools on'})),
        ...(app.remembers ? [make('label', {class: 'memory'}, memory, make('span', {}, make('b', {textContent: 'Read it at the start of every new conversation'}),
          make('small', {textContent: 'Its index then goes to whichever model you picked, as notes.'})))] : []),
        ...app.tools.map(tool => {
          const row = make('div', {class: 'tool' + (tool.mode === 'off' ? '' : ' lit')}, make('code', {textContent: tool.name}));
          if (tool.kind === 'never') row.append(make('span', {class: 'hint', textContent: 'never'}));
          else {
            const pick = make('select', {'aria-label': tool.name}, ...[['off', 'Off'], ['ask', 'Asks me'], ['on', 'On']].map(([value, textContent]) => make('option', {value, textContent})));
            pick.value = tool.mode;
            pick.addEventListener('change', async () => { try { changed(await post('chat/connectors/' + app.label + '/tool', {tool: tool.name, mode: pick.value})); } catch (error) { pick.value = tool.mode; toast(error.message); } });
            row.append(pick);
          }
          row.append(make('small', {textContent: (tool.kind === 'reads' ? '' : tool.kind === 'changes' ? 'Changes things. ' : 'Deletes or imports. ') + tool.about, title: tool.about}));
          return row;
        }),
        make('div', {class: 'row'}, make('button', {type: 'button', class: 'quiet', textContent: 'Look again', onclick: guarded(async () => {
          const fresh = await post('chat/connectors/' + app.label + '/again'); changed(fresh);
          toast(fresh.changed.length ? 'New or changed, so switched off: ' + fresh.changed.join(', ') : 'Nothing changed.');
        })}), make('span', {class: 'grow'}), gone));
      return card;
    }));
}
async function addConnector(event) {
  event.preventDefault();
  const said = $('connector-said'), button = $('connector-add'), name = $('connector-name').value.trim(), address = $('connector-address').value.trim();
  if (!name || !address) { said.hidden = false; said.className = 'note bad'; said.textContent = 'Give it a name and its address.'; return; }
  button.disabled = true; said.hidden = false; said.className = 'note'; said.textContent = 'Asking it what it can do';
  try {
    const app = await post('chat/connectors', {name, address, token: $('connector-token').value.trim()});
    await readConnectors(); drawConnectors(app.label); $('connector-form').reset(); $('connectors-list').parentNode.scrollTop = 0;
    const on = app.tools.filter(tool => tool.mode === 'on').length;
    said.className = 'note good'; said.textContent = app.name + ' is connected: ' + on + ' of its ' + app.tools.length + ' tools are on, the ones that only read. New conversations can use them.';
  } catch (error) { said.className = 'note bad'; said.textContent = error.message; }
  finally { button.disabled = false; $('connector-token').value = ''; }
}
async function readGithub() {
  const found = await get('chat/github');
  $('github-open').hidden = !found.offered;
  $('github-title').textContent = found.account ? 'Change it' : 'Connect an account';
  let sure = false;
  const gone = make('button', {type: 'button', class: 'quiet', textContent: 'Remove', onclick: guarded(async () => {
    if (!sure) { sure = true; gone.textContent = 'Remove for good?'; setTimeout(() => { sure = false; gone.textContent = 'Remove'; }, 4000); return; }
    await post('chat/github/remove'); $('github-said').hidden = true; await readGithub();
  })});
  $('github-now').replaceChildren(found.account ? make('div', {class: 'api'}, make('span', {}, make('b', {textContent: found.account}), make('small', {textContent: 'Only this account can be changed'})), gone)
    : found.trouble ? make('p', {class: 'note bad', textContent: 'The saved account cannot be used: ' + found.trouble}) : '');
}
async function openGithub() { await readGithub(); $('github-said').hidden = true; if (!$('github').open) $('github').showModal(); $('github-account').focus(); }
const connectGithub = async event => {
  event.preventDefault();
  const account = $('github-account').value.trim(), token = $('github-token').value;
  if (!account || !token.trim()) { $(account ? 'github-token' : 'github-account').focus(); return; }
  $('github-add').disabled = true; $('github-add').textContent = 'Testing…'; $('github-said').hidden = true;
  try {
    const done = await post('chat/github', {account, token});
    await readGithub(); $('github-account').value = '';
    saidIn('github-said', 'GitHub says the token is ' + done.account + '\'s. ' + (done.repositories ? done.repositories + (done.repositories === 1 ? ' repository is' : ' repositories are') + ' there.' : 'It has no repository yet; ask it to create one.'), true);
  } catch (error) { saidIn('github-said', error.message, false); }
  finally { $('github-token').value = ''; $('github-add').disabled = false; $('github-add').textContent = 'Test and save'; }
};

const size = bytes => bytes < 1024 ? bytes + ' B' : bytes < 1048576 ? (bytes / 1024).toFixed(0) + ' KB' : (bytes / 1048576).toFixed(1) + ' MB';
async function showFiles() {
  $('files').hidden = false;
  const files = await get('chat/files');
  $('file-list').replaceChildren(...(files.length ? files.map(file => make('button', {type: 'button', class: 'file', onclick: guarded(() => showFile(file))},
    make('span', {class: 'mono', textContent: file.path, title: file.path}), make('small', {textContent: size(file.size)}))) : [make('p', {class: 'note', textContent: 'Nothing here yet. Files it makes show up here.'})]));
}
let shownUrl = '';
async function showFile(file) {
  const blob = await (await call('chat/file?path=' + encodeURIComponent(file.path))).blob();
  if (shownUrl) URL.revokeObjectURL(shownUrl);
  shownUrl = URL.createObjectURL(blob);
  const save = make('a', {href: shownUrl, download: file.path.split('/').pop(), textContent: 'Download'});
  const view = [make('div', {class: 'row'}, make('b', {class: 'mono', textContent: file.path}), make('span', {class: 'grow'}),
    ...(BUILT.test(file.path) ? [make('a', {href: showUrl(file.path), target: '_blank', rel: 'noopener noreferrer', textContent: 'Open'})] : []), save)];
  if (blob.type.startsWith('image/')) view.push(make('img', {src: shownUrl, alt: file.path}));
  else if (blob.type.startsWith('video/')) view.push(make('video', {src: shownUrl, controls: true, preload: 'metadata', 'aria-label': file.path}));
  else {
    const text = blob.size <= 400000 ? await blob.text() : null;
    // A report it wrote in Markdown reads here as it would in an answer; any other text shows as it is.
    view.push(text === null || text.includes('\u0000') ? make('p', {class: 'note', textContent: 'This one does not show as text. Download it to open it.'})
      : /\.(md|markdown)$/i.test(file.path) ? markdown(text) : make('pre', {textContent: text}));
  }
  $('file-view').hidden = false; $('file-view').replaceChildren(...view);
}

const grow = () => { const t = $('text'); t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; };
// Talking: the sound is made into text on this computer and put in the message box, to read before it is sent.
const talk = {state: {}, recorder: null, began: 0, tick: 0, drop: false, busy: false}, LONGEST = 590;
async function readVoice() { talk.state = await get('chat/voice'); $('talk').hidden = !talk.state.offered || !navigator.mediaDevices || !window.MediaRecorder; }
function drawTalk() {
  const seconds = Math.floor((Date.now() - talk.began) / 1000);
  $('talk').textContent = talk.busy ? 'Writing it down' : talk.recorder ? 'Done · ' + Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0') : 'Talk';
  $('talk').classList.toggle('on', Boolean(talk.recorder)); $('talk').disabled = talk.busy;
  if (talk.recorder && seconds >= LONGEST) talk.recorder.stop();
}
async function samples(blob) {
  const reader = new AudioContext(); let sound;
  try { sound = await reader.decodeAudioData(await blob.arrayBuffer()); } finally { reader.close(); }
  const slow = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * 16000)), 16000), source = slow.createBufferSource();
  source.buffer = sound; source.connect(slow.destination); source.start();
  const line = (await slow.startRendering()).getChannelData(0), out = new Int16Array(line.length);
  for (let i = 0; i < line.length; i++) out[i] = Math.max(-1, Math.min(1, line[i])) * 32767;
  return new Blob([out]);
}
function put(text) {
  const box = $('text'), before = box.value.slice(0, box.selectionStart), after = box.value.slice(box.selectionEnd);
  const start = before + (before && !/\s$/.test(before) ? ' ' : '') + text;
  box.value = start + (after && !/^\s/.test(after) ? ' ' : '') + after;
  box.focus(); box.setSelectionRange(start.length, start.length); grow();
}
async function startTalking() {
  talk.busy = true; let mic;
  try { mic = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: true}}); }
  catch (error) { throw new Error(error.name === 'NotFoundError' ? 'No microphone was found on this computer.' : 'The browser does not let this page use the microphone. Press the icon left of the address and allow it.'); }
  finally { talk.busy = false; }
  const pieces = [], recorder = new MediaRecorder(mic);
  recorder.ondataavailable = event => pieces.push(event.data);
  recorder.onstop = guarded(async () => {
    mic.getTracks().forEach(track => track.stop()); clearInterval(talk.tick); talk.recorder = null; talk.busy = !talk.drop; drawTalk();
    if (talk.drop) return;
    try {
      const {text} = await upload('chat/voice/words', await samples(new Blob(pieces, {type: recorder.mimeType})), 'It could not make that out. Try it once more.');
      if (text) put(text); else toast('Nothing was heard. Is the microphone muted?');
    } finally { talk.busy = false; drawTalk(); }
  });
  talk.drop = false; talk.recorder = recorder; talk.began = Date.now(); recorder.start(); talk.tick = setInterval(drawTalk, 250); drawTalk();
}
async function pressTalk() {
  if (talk.recorder) return talk.recorder.stop();
  if (talk.busy) return;
  if (!talk.state.ready) await readVoice();
  if (talk.state.ready) return startTalking();
  drawVoice(); if (!$('voice').open) $('voice').showModal();
  if (talk.state.fetching) watchVoice();
}
const megabytes = size => Math.round(size / 1000000) + ' MB';
function drawVoice() {
  const {size, got, fetching, ready, trouble} = talk.state;
  $('voice-size').textContent = megabytes(size); $('voice-bar').hidden = !fetching; $('voice-bar').value = got / size;
  $('voice-get').disabled = fetching; $('voice-get').textContent = ready ? 'Start talking' : fetching ? 'Getting it' : 'Get it';
  $('voice-said').textContent = ready ? 'It is here and checked.' : fetching ? megabytes(got) + ' of ' + megabytes(size) : trouble;
}
async function watchVoice() {
  if (talk.watching) return;
  talk.watching = true;
  try { do { await readVoice(); drawVoice(); if (talk.state.fetching) await new Promise(done => setTimeout(done, 700)); } while (talk.state.fetching); }
  finally { talk.watching = false; }
}
// Files the operator attaches: saved in the workspace at once, named in the message when it is sent. A big
// picture is also sent as a smaller copy, which is what a model gets to see; the file itself stays as it is.
const LONG_SIDE = 1568;
async function upload(path, blob, otherwise = 'That file could not be attached.') {
  const response = await fetch('/' + path, {method: 'POST', headers: {authorization: 'Bearer ' + state.token, 'content-type': 'application/octet-stream'}, body: blob});
  if (!response.ok) { let why = ''; try { why = (await response.json()).detail; } catch { /* no reason given */ } throw new Error(typeof why === 'string' && why ? why : otherwise); }
  return response.json();
}
async function smaller(file) {
  const picture = await createImageBitmap(file), scale = Math.min(1, LONG_SIDE / Math.max(picture.width, picture.height));
  if (scale === 1 && file.size <= 1500000) { picture.close(); return null; }
  const sheet = make('canvas'); sheet.width = Math.max(1, Math.round(picture.width * scale)); sheet.height = Math.max(1, Math.round(picture.height * scale));
  const pen = sheet.getContext('2d'); pen.fillStyle = '#fff'; pen.fillRect(0, 0, sheet.width, sheet.height);
  pen.drawImage(picture, 0, 0, sheet.width, sheet.height); picture.close();
  return new Promise(done => sheet.toBlob(done, 'image/jpeg', 0.88));
}
function drawAttached() {
  $('attached').hidden = !state.attached.length;
  $('attached').replaceChildren(...state.attached.map(one => make('div', {class: 'chip' + (one.path ? '' : ' busy')},
    one.look ? make('img', {src: one.look, alt: ''}) : null, make('span', {textContent: one.path ? one.name : one.name + ' (saving)', title: one.path || one.name}),
    make('button', {type: 'button', 'aria-label': 'Leave out ' + one.name, textContent: '✕', onclick: () => { state.attached = state.attached.filter(other => other !== one); drawAttached(); }}))));
}
async function attach(files) {
  for (const file of files) {
    if (state.attached.length >= 10) { toast('Ten files at a time.'); break; }
    const one = {name: file.name || 'pasted.png', path: '', look: ''};
    state.attached.push(one); drawAttached();
    try {
      const saved = await upload('chat/attach?name=' + encodeURIComponent(one.name), file);
      if (saved.picture) {
        try { const copy = await smaller(file); if (copy) await upload('chat/attach/view?path=' + encodeURIComponent(saved.path), copy); } catch (error) { if (!saved.shown) toast(one.name + ' is saved, but it is too big for a model to look at.'); }
        one.look = URL.createObjectURL(file);
      }
      one.path = saved.path;
    } catch (error) { state.attached = state.attached.filter(other => other !== one); toast(one.name + ': ' + error.message); }
    drawAttached();
  }
  $('text').focus();
}

const send = guarded(async () => {
  if (!state.model && !$('apis-open').hidden) return openApis();
  if (state.attached.some(one => !one.path)) return toast('One moment, a file is still being saved.');
  if (talk.recorder || talk.busy) return toast('Finish talking first: press Done, and it is written down here.');
  const files = state.attached.map(one => one.path);
  const text = $('text').value.trim() || (files.length ? 'Have a look at what I attached.' : '');
  if (!text || $('send').disabled) return;
  $('send').disabled = true;
  try {
    if (!state.chat) {
      const view = await post('chats', {text, files, model: state.model || null, note: state.note || null});
      clear(); state.chat = view.id; state.turn = Date.now(); $('thread').replaceChildren();
    } else {
      await post('chats/' + state.chat + '/messages', {text, files, ...(state.picked ? {model: state.model} : {})});
      state.picked = false; if (!state.turn) state.turn = Date.now();
    }
    $('text').value = ''; grow(); state.attached = []; drawAttached();
    $('thread').scrollTop = $('thread').scrollHeight;
    await refresh(true); listChats();
  } finally { $('send').disabled = false; }
});

function gate() { clearTimeout(state.poll); $('app').hidden = true; $('gate').hidden = false; }
// Projects (projects.py): separate rooms on this computer. The one open now stays open, with its own files and
// conversations; choosing another, or naming a new one, takes effect the next time the window starts.
const rooms = {said: null, pick: ''};
const roomName = name => name || (rooms.said && rooms.said.main) || 'Main';
async function readProjects() {
  rooms.said = await get('chat/projects');
  $('projects-open').hidden = !rooms.said.offered;
  $('project-now').hidden = !rooms.said.offered || !rooms.said.current;  // the main project needs no label
  $('project-now').textContent = rooms.said.current;
}
function drawProjects() {
  const said = rooms.said;
  $('projects-now').textContent = 'Open now: ' + roomName(said.current) + '.' + (said.next !== said.current ? ' Opens next time: ' + roomName(said.next) + '.' : '');
  $('projects-list').replaceChildren(...['', ...said.names].map(name => make('label', {},
    make('input', {type: 'radio', name: 'project', value: name, checked: name === rooms.pick, onchange: () => { rooms.pick = name; $('projects-name').value = ''; }}), roomName(name))));
}
async function saveProject() {
  const typed = $('projects-name').value.trim(), said = $('projects-said');
  // The same rule the server keeps (projects.py), said here first so a slip of the keys costs no round trip.
  if (typed && !/^[a-z0-9][a-z0-9-]{0,39}$/.test(typed.toLowerCase().replace(/[ _]/g, '-'))) {
    said.className = 'note bad'; said.hidden = false;
    said.textContent = 'A project\'s name is 1 to 40 lower-case letters, digits and hyphens, starting with a letter or digit.';
    return;
  }
  try {
    rooms.said = await post('chat/project', {text: typed || rooms.pick});
    rooms.pick = rooms.said.next; $('projects-name').value = ''; drawProjects();
    said.className = 'note'; said.textContent = rooms.said.next === rooms.said.current ? 'That is the project open now.'
      : 'XenTeck opens in ' + roomName(rooms.said.next) + ' the next time it starts. To switch now, close its black window and open XenTeck again.';
  } catch (error) { said.className = 'note bad'; said.textContent = error.message; }
  said.hidden = false;
}

async function begin() {
  state.setup = await get('chat/setup');
  $('gate').hidden = true; $('app').hidden = false;
  await readApis(); await readGithub(); await readSkills(); await readConnectors(); await readVoice(); await readProjects(); $('prefs-open').hidden = !(await get('chat/preferences')).offered;
  $('settings').hidden = !firstSetting();  // a window with nothing to set has no Settings button
  $('level7').hidden = !(await get('chat/picture-model')).offered;
  const last = recall('model'), own = /^@([^/]+)\//.exec(last), known = !last || $('apis-open').hidden || state.apis.some(api => api.label === (own ? own[1] : 'openrouter'));
  pickModel(known && last ? last : state.setup.model, false);
  fresh();
  if (!$('apis-open').hidden && !state.apis.length) openApis();
}

$('composer').addEventListener('submit', send);
$('attach').addEventListener('click', () => $('attach-pick').click());
$('talk').addEventListener('click', guarded(pressTalk));
document.addEventListener('keydown', event => { if (event.key === 'Escape' && talk.recorder) { event.preventDefault(); talk.drop = true; talk.recorder.stop(); } });
$('voice-get').addEventListener('click', guarded(async () => {
  if (talk.state.ready) { $('voice').close(); return startTalking(); }
  talk.state = await post('chat/voice/get'); drawVoice(); await watchVoice();
}));
$('voice-close').addEventListener('click', () => $('voice').close());
$('attach-pick').addEventListener('change', guarded(async () => { const files = [...$('attach-pick').files]; $('attach-pick').value = ''; await attach(files); }));
$('text').addEventListener('paste', event => { const files = [...(event.clipboardData ? event.clipboardData.files : [])]; if (files.length) { event.preventDefault(); guarded(() => attach(files))(); } });
for (const name of ['dragenter', 'dragover']) document.addEventListener(name, event => { if (event.dataTransfer && [...event.dataTransfer.types].includes('Files')) { event.preventDefault(); document.body.classList.add('dropping'); } });
document.addEventListener('dragleave', event => { if (!event.relatedTarget) document.body.classList.remove('dropping'); });
document.addEventListener('drop', event => { document.body.classList.remove('dropping'); if (event.dataTransfer && event.dataTransfer.files.length) { event.preventDefault(); guarded(() => attach([...event.dataTransfer.files]))(); } });
$('text').addEventListener('input', grow);
$('text').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); send(); } });
$('stop').addEventListener('click', guarded(async () => { await post('chats/' + state.chat + '/stop'); refresh(true); }));
$('stop-all').addEventListener('click', guarded(async () => { const done = await post('chats/stop-all'); toast(done.stopping ? 'Stopping ' + done.stopping : 'Nothing is running'); refresh(true); listChats(); }));
$('new').addEventListener('click', fresh);
$('model').addEventListener('click', guarded(openModels));
$('models-find').addEventListener('input', drawModels);
$('models-close').addEventListener('click', () => $('models').close());
$('apis-open').addEventListener('click', guarded(openApis));
$('maker-model').addEventListener('change', guarded(pickMaker));
$('film-model').addEventListener('change', guarded(pickFilm));
$('level7').addEventListener('click', level7);
$('edit-close').addEventListener('click', () => $('edit').close());
$('edit-save').addEventListener('click', saveName);
$('edit-delete').addEventListener('click', deleteChat);
$('edit-name').addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); saveName(); } });
$('apis-close').addEventListener('click', () => { $('api-key').value = ''; $('apis').close(); });
$('api-form').addEventListener('submit', addApi);
$('here-model').addEventListener('input', () => { onHere.file = null; drawHere(); });
$('here-browse').addEventListener('click', () => $('here-file').click());
$('here-file').addEventListener('change', async () => { const file = $('here-file').files[0]; $('here-file').value = ''; if (file) { try { await hereFile(file); } catch (error) { saidApi(error.message, false); onHere.file = null; drawHere(); } } });
$('github-open').addEventListener('click', guarded(openGithub));
$('skills-open').addEventListener('click', guarded(async () => { await readSkills(); drawSkills(); if (!$('skills').open) $('skills').showModal(); }));
$('connectors-open').addEventListener('click', guarded(async () => { await readConnectors(); drawConnectors(); $('connector-said').hidden = true; if (!$('connectors').open) $('connectors').showModal(); }));
$('connectors-close').addEventListener('click', () => { $('connector-token').value = ''; $('connectors').close(); });
$('connector-form').addEventListener('submit', addConnector);
$('prefs-open').addEventListener('click', guarded(() => openPrefs(false)));
$('note-open').addEventListener('click', guarded(() => openPrefs(true)));
$('prefs-close').addEventListener('click', () => $('prefs').close());
$('prefs-text').addEventListener('input', countPrefs);
$('prefs-save').addEventListener('click', guarded(savePrefs));
$('skills-close').addEventListener('click', () => $('skills').close());
$('projects-open').addEventListener('click', guarded(async () => { await readProjects(); rooms.pick = rooms.said.next; $('projects-said').hidden = true; drawProjects(); if (!$('projects').open) $('projects').showModal(); }));
$('projects-close').addEventListener('click', () => $('projects').close());
$('projects-save').addEventListener('click', guarded(saveProject));
$('github-close').addEventListener('click', () => { $('github-token').value = ''; $('github').close(); });
$('github-form').addEventListener('submit', connectGithub);
$('files-open').addEventListener('click', guarded(() => $('files').hidden ? showFiles() : ($('files').hidden = true)));
$('files-close').addEventListener('click', () => { $('files').hidden = true; });
// Settings: one button, and behind it what used to be a column of them. It closes on a choice, on Esc and on a click elsewhere.
const settings = show => { $('settings-menu').hidden = !show; $('settings').setAttribute('aria-expanded', String(show)); };
const firstSetting = () => $('settings-menu').querySelector('.item:not([hidden])');
$('settings').addEventListener('click', event => { event.stopPropagation(); settings($('settings-menu').hidden && Boolean(firstSetting())); if (!$('settings-menu').hidden) firstSetting().focus(); });
$('settings-menu').addEventListener('click', () => { settings(false); document.body.classList.remove('open'); });
document.addEventListener('click', event => { if (!$('settings-menu').hidden && !$('foot').contains(event.target)) settings(false); });
document.addEventListener('keydown', event => { if (event.key === 'Escape' && !$('settings-menu').hidden) { settings(false); $('settings').focus(); } });
$('models-apis').addEventListener('click', guarded(async () => { $('models').close(); await openApis(); }));
$('menu').addEventListener('click', () => document.body.classList.toggle('open'));
$('shade').addEventListener('click', () => document.body.classList.remove('open'));
$('gate-form').addEventListener('submit', guarded(async () => { state.token = $('gate-code').value.trim(); remember('code', state.token); $('gate-code').value = ''; await begin(); }));

state.token = location.hash.slice(1) || recall('code');
if (location.hash) { remember('code', state.token); history.replaceState(null, '', location.pathname); }
if (state.token) begin().catch(error => { gate(); toast(error.message); }); else gate();
