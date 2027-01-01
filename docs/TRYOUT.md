# The tryout version

One icon on your own machine opens a chat window. Pick any model your provider offers, by its API, and
give it work: it has a terminal with internet, web search, page reading, a headless browser, and a
folder to build in. Hard wall on the outside, free on the inside.

**Status.** Integration-tested against a stand-in provider, and rehearsed on Grandpa's laptop with a
stand-in model (16 of 16, 2026-12-24). Hosted CI rehearses the whole path on stand-ins, from the one command
to a pushed branch (`tests/test_tryout_rehearsed.py`). No Opie has called a real provider; the first call is his.

## Start it

1. At OpenRouter, buy some credit and make a key **with a credit limit**. That limit is the real
   spending cap: the runtime's own caps count tokens, not dollars.
2. Double-click **XenTeck** on the desktop (or run `xenteck tryout`). The window opens in your browser.
   Leave the black window open; closing it stops everything.
3. The first time, the **APIs** screen opens by itself: pick the company, paste the key, press **Test and
   save**. Never paste a key into a chat, this window's own message box included.

`xenteck tryout check` says what is ready and what is missing, and starts nothing.

## The window

Made to stay out of the way (Grandpa, 2026-12-27: "it's starting to get clogged ... Very explanatory").

- Left: your conversations, **New conversation**, **Level 7** for media work, and at the bottom **Settings** and
  **Stop everything**.
- **Settings** opens a short menu: **APIs**, **Preferences**, **Connectors**, **Skills**, **GitHub**. Each opens
  its own screen. Longer explanations on those screens are folded; press the line with the small arrow to read one.
- The message box: **+** attaches files, **Talk** takes your voice, the model's name picks another model, **Send**.
- An empty window says what the models can use here, in one line.

## Your APIs

**Settings**, then **APIs**, any time, with no restart. Once one is connected, adding another is folded behind
**Add an API, or a model on this computer**:

- **Add one.** OpenRouter, OpenAI (GPT), Anthropic (Claude), xAI (Grok), a model on this computer (next
  section), or another company by its address if it speaks one of the same three forms. Its key is tested first, by asking for its list of
  models (at OpenRouter also for the key's own limit), which runs no model. A refused key is not saved.
- **New key** replaces a key. **Remove** forgets the API and its key; its conversations stay and go on
  with another model.
- Every connected API's models are in one list, each with its company's name. One conversation can move
  between them.

Only OpenRouter reports what a call cost, so the dollar figure in the window covers OpenRouter alone.
Google's Gemini is used through OpenRouter: directly, it refuses a tool's result without a signature
this runtime does not carry back.

## Projects

**Settings**, then **Projects**: a project is a room of its own. It has its own files, its own terminal and its own
conversations, and a model working in one cannot see or leave anything in another. Use one for each client or each
piece of work that should not meet another.

- Everything you had before is the **Main** project, exactly where it was.
- Pick a project, or type a name for a new one, and press **Open it next time**. The project open now stays open.
  To switch, close XenTeck's black window and open XenTeck again. The name of a project other than Main shows
  beside XenTeck's name.
- Your APIs, preferences, kept skills and models on this computer are the same in every project.
- From a terminal: `xenteck tryout --project client-a`.
- There is no Delete for a project yet. Its folders are in `~/xenteck-tryout/projects/`.

## A model on this computer

**Settings**, **APIs**, then **On this computer**: a small model that runs on this computer itself. No key, no cost, and
what you type goes to no model company.

- What still goes out, as with any model: its web searches, the pages it reads, what it does on the internet from
  its terminal, the words for a picture (to OpenRouter, whenever its key is connected: pictures are on unless you
  switch them off), the words and the starting picture for a clip if you picked a video model, and whatever it puts
  into a connected app. If you move the conversation to a hosted model, that model is sent everything said so far.
- Type the model's name the way ollama.com/library writes it. The box starts with one that fits this computer's
  memory. Press **Check and add**. The window then says what would come down, from where and how big. Nothing is
  downloaded until you press the button a second time; by then the button itself says **Download** and the size.
- The first time, that is two things. The program that runs models: Ollama 0.40.26, one file of 1.76 GB from
  github.com/ollama/ollama, checked against its SHA-256 before it is unpacked. And the model: qwen3:4b is 2.5 GB,
  qwen3:1.7b is 1.4 GB, from ollama.com/library. After that, only models. A computer with no NVIDIA card does not
  unpack the graphics-card files, so the program takes 0.1 GB on the disk instead of 2.8.
- It is then in the model list like any other, marked free. One conversation can move between it and a hosted model.
- It is slow next to a hosted model. Measured on 2026-12-27 on a computer with two processor cores and no graphics
  card: qwen3:1.7b did a small job with the whole tool list in two steps, 170 and 67 seconds. More cores are
  quicker. An NVIDIA card should be much quicker; that is not tested.
- Memory while it works, measured the same day: qwen3:4b about 4.4 GB, qwen3:1.7b about 2.5 GB. A computer
  without the free memory is told so in the chat, in plain words.
- A model here works with a short memory: 16,384 tokens in all, a good part of it taken by the tools. In a long
  conversation it loses the start sooner than a hosted model does. It does not see pictures, and its answer
  appears whole, not word by word.
- A model that cannot use tools can still talk. It is in the list marked "talks only", it is offered no tools, and
  its brief tells it so. It cannot run programs, search or keep files.
- **A model file of your own.** **Browse for a model file** takes one model file from this computer, such as one
  LM Studio downloaded. Model files end in `.gguf`. The window says first what it would do: the name the model
  gets (the file's own name, ending in `:file`), its size, and whether it looks too big for this computer's memory.
  Nothing is copied until you press the button. The file is then copied into the runtime; your own file stays
  where it is and is not changed. So the model is on the disk twice: once where you had it, once in the runtime.
  If the program that runs models is not here yet, the button says **Download** and its size first.
- The program then loads the model once. If it does not load, the window says why in plain words (not enough
  memory, or a kind of model this program does not know yet), and the model stays in the list with **Remove**
  beside it. Not taken: a model split over several files, and the `mmproj` file that sits beside some models (the
  part that reads pictures).
- **Remove**, beside each model under **On this computer now**, takes that model off this computer: the program
  deletes its copy. A file of your own that it came from is not touched. If new conversations started with that
  model, they start with another one that is here; when none is left, **On this computer** is disconnected.
- **Remove** on the **On this computer** line itself only disconnects it. The program and the models stay on the
  disk, in `~/xenteck-tryout/local-model`.
- What it opens: nothing. The program answers on this machine's own loopback address only, on a port picked at each
  start, with its cloud features off. It starts when a model here is first used and stops when the window stops.
  The terminal's containers cannot reach it: the firewall rule that closes this machine to them covers every port.
- Not yet: a model that is in another Ollama on this computer, a choice of window size (every model here gets the
  same 16,384 tokens, whatever the computer), and reading pictures. A newer model can need a newer program than the
  one pinned here; the window says so, and the pin is one line in `src/xenteck/local_models.py`.

`scripts/local_model_rehearsal.py` does all of it for real in a temporary folder (it downloads 3.6 GB) and says
what worked: a model from the library, then Remove, then that model's own file sent back in through the window the
way Browse sends one. Hosted CI runs it on a new Windows computer (Fresh Windows).

## What a model can do without asking

- Run any command in its terminal: a throwaway container, up to 30 minutes a command, plus background
  programs. Its workspace and its home folder last, so what it installs with pip, npm or in a virtual
  environment stays. Its `/tmp` lasts from command to command and is emptied when the window starts.
- Reach any public site over HTTPS from the terminal, search the web, read pages, open them in a
  headless browser.
- Read, write and delete anything in its workspace, `.env` files and Git folders included. (A Git folder can
  hold hooks: do not run your own Git in there on this machine.) There is no undo in this mode; ask it to use Git
  inside a project folder.
- Start helpers and keep notes.
- Work in a GitHub account made for it, once you connected one (below): clone, push its own branches, open
  pull requests, read issues and test results. Merging, making a repository public and creating one ask.

A call filled in slightly wrong is put right and run, and the step says what was changed. A free model is
never stopped on tokens; a paid one pauses at 3 million tokens a conversation with a **Keep going** button.

## Preferences

**Preferences**, under **Settings**, is one text every model reads at the start of every chat: what to call you, how
you like things done, what never to do without asking. **This chat**, at the top right, is the same for one
conversation only, and wins where the two differ; a check mark shows a chat has one.

- Change either at any time. It counts from the next message, in chats already open too.
- Empty means nothing is sent. Your message in the chat wins over both.
- Every model you use reads them, so leave out keys and anything private. A text that looks like it holds a key
  is refused. A model cannot change them.
- The file is `~/xenteck-tryout/preferences.txt`.

## Making pictures

Ask any model for a picture and it makes one (Grandpa, 2026-12-27: "I just say make a picture ... And they
automatically do"). Nothing to set up first, once OpenRouter is connected.

- The window picks the picture model for you: the most used one OpenRouter lists. **Settings**, **APIs**,
  **Pictures are made by** shows which, and lets you pick another or **Off**. Off stays off until you pick one again.
- It goes through your OpenRouter key and each picture costs money on it. The price beside a name is what OpenRouter
  showed on December 25, 2026; what each picture really cost is on its step in the chat and in the chat's total.
- It is saved in the workspace, shown in the chat, and the model looks at it too if it can see. It never saves over
  a file you have.
- With no OpenRouter key there is no picture tool, whatever other keys are connected: pictures are made through
  OpenRouter only.
- Ask for a picture to be changed and that one picture goes out with the words, if the model you picked can do that.
- At most ten for each message you send. If no answer comes back, the chat says it may have been charged, and nothing
  is sent a second time by itself.

## Level 7: pictures and video

One base for both businesses, with a **Level 7** button for the media work (Grandpa, 2026-12-27).

- **Level 7**, under **New conversation**, opens a conversation that starts with a short brief for media work. The
  brief is under **This chat**, where you can read it and change it. Four buttons put a start in the message box: a
  picture, change a picture, picture to video, words to video. Attach a picture with **+** when the work starts
  from one.
- Pictures work as in the section above.
- **Video is off until you pick a video model**: **Settings**, **APIs**, **Video is made by**. One clip can cost
  dollars, so the pick is your yes. The price beside each name is OpenRouter's own, for one second of video.
- Then ask for a clip, in any conversation. It goes through your OpenRouter key, and your key goes to OpenRouter
  only. OpenRouter passes the words, and the picture to start from if you gave one, to the maker of the video model
  you picked, which keeps them for a time: OpenRouter says video cannot be had with nothing kept.
- A clip takes a few minutes. It is asked for once, looked for every ten seconds for up to 14 minutes, then fetched
  from OpenRouter and saved in the workspace as an `.mp4`, never over a file you have. It plays in the chat and in
  **Files**, and its real cost is in the chat's total. A clip that was made and then could not be fetched or
  saved is said so, and its cost is still in the total.
- It is the shortest length the model offers unless you say another, 720p when the model has it, and silent
  unless you ask for sound: each of these left out is the maker's own choice, which can be the dearer one. The
  price beside a model's name is a range for that reason, such as "$0.20 to $0.40 a second".
- At most three clips for each message you send. If no finished clip comes back, the chat says it may have been
  charged, and nothing is asked for a second time. **Stop** does not take back a clip already asked for.
- Not here yet: a plan of several clips made in one go (the way Enoch Lite worked), a clip made longer or changed,
  a last frame, a logo laid over it, and a choice about sound.

## Connect an app

**Connectors**, under **Settings**: a name, the app's MCP address, and its token if it has one. Pressing Connect asks
the app what it can do, and calls none of it. You then see every tool in the app's own words.

- **On**: a model uses it by itself. **Asks me**: it stops each time and shows you exactly what it would send.
  **Off**: a model does not know of it. Tools that only read start On, everything else starts Off.
- A tool that deletes or imports is never given to a model.
- What goes out: whatever a model writes into a tool, to that address, with that token. The address and the token
  sit in your private key file and nowhere else. Only public https addresses are reached, never this machine or
  your network.
- What an app sends back is information to a model, not orders. A model can still be fooled by it, so think twice
  before switching something that changes things to On.
- **Look again** asks the app for its tools once more. One whose words changed is switched off until you have seen it.
- An app that remembers (a brain: it has a `get_brain` tool) gets a tick box, **Read it at the start of every new
  conversation**. Its index then goes to whichever model you picked, as notes and not as orders, and the chat says
  "Read ... first." What goes out to the app is that one question, with nothing of your message in it. If it does
  not answer in 10 seconds, the chat says so and goes on. With its storing tool on, a model is told to write down
  what a later conversation will need.
- With more than eight tools on, they wait behind the short list and a model asks for them by the app's name.
- A conversation started before this version does not see apps; start a new one.
- Not yet: apps that want you to sign in through the browser (Gmail, Notion and the like), and MCP programs that run
  on this machine.

## Talk to it

Press **Talk**, say it, press **Done** (or Enter). What you said is in the message box to read before you send
it; Esc throws it away. Up to ten minutes at a time. "Uh" and "um" are left out.

- The first time, it asks to get a voice model: 1.4 GB from Hugging Face, once, checked before it is used and
  kept in `~/xenteck-tryout/voice`.
- Your voice is made into text on this machine. It costs nothing, the sound goes to no company, it is not saved
  and it is in no record. The text you send is a message like any other.
- It can mishear a part number or a name, so read those. It does not learn words.
- It listens only between the two presses. Chrome asks once whether this page may use the microphone.

## Skills the models write

After a job that took eight or more steps, or where something failed and then worked, the runtime asks the
model one question: did you learn something a later model would want? Its answer is already on your screen by
then. If it did, it writes a short skill: a name, when to use it, the steps, what did not work.

- **Keep** puts it to use: every model, in every later conversation, is told its name and its one line, and
  reads the rest when it fits. **Toss** throws it away. **Change it** first if you want it said differently.
  Until you say so, nobody uses it.
- **Skills**, under **Settings**, lists what waits for you and what you kept, to read, change or delete.
- You can also just ask: "write that down as a skill". A model improves a kept one by using its name.
- Read one before you keep it. It is advice to every later model, so a wrong one misleads them all, and a web
  page the model read can have put words in it. The card names the sites that job read from.
- A skill is text. It runs nothing and grants nothing. One that looks like it holds a key is refused.
- The question costs one more answer from the model after such a job.
- They are files on this machine, in `~/xenteck-tryout/skills/kept`, outside what a model's commands can write.

## What holds on the outside

- The window answers on this machine only, and needs the code the starter made for that run.
- The terminal has no way out but the gateway: public addresses, port 443, a key per run, every
  request in the record. This machine's own services and private networks are closed to it.
- Your key goes to the provider's address and nowhere else. The model, its terminal and the record
  never hold it.
- The container has no Docker socket, no capabilities, a read-only root and an ordinary user.

## What it does not promise

- A model with open internet can send out anything it can read: your messages and its workspace. Put
  nothing private there that you would not send to that model's maker.
- The signed stop cord (docs/GOVERNANCE_HOLD.md) is not enrolled unless you set
  `XENTECK_GOVERNANCE_CONFIG`. Without it, **Stop** ends one turn, **Stop everything** ends all of them,
  and closing the black window ends the program.
- All conversations share one workspace, one home folder and one `/tmp`.
- Every 15 steps on one message the runtime reminds the model of what you asked and tells it to move on
  if one part will not give way. The conversation shows a line when it does.
- One step of a model has a length limit (about 16,000 tokens for most). A step that runs into it is not thrown
  away: the conversation shows **What had arrived**, the model is told to do it again in smaller pieces, and it
  goes on by itself. After the third time on one message it stops and asks you.
- **⋯** beside a conversation renames it or deletes it. Deleting asks once more and is for good; the files it made
  stay in **Files**. Skills you kept are changed or deleted under **Skills**.
- **Attach**, a drop or a paste puts files in the workspace's `attached` folder, up to 25 MB each, never over
  another file. A model that takes pictures sees the attached ones ("sees pictures" in the list of models); a
  big one goes out as a smaller copy. Any model can open the files themselves with its terminal.
- A model that takes pictures can also look at a picture it made, or at a web page it built, as a person would
  see it, script errors included. The last six pictures of a conversation go out with each step, and cost tokens.
- Under each picture: **Save the picture**, and **Open the page** when it is a page a model built.
- When a model's provider will not take a picture, the job goes on without it, the model is told, and pictures are
  tried again after ten minutes. A line in the conversation says so.
- A long answer has **Save this answer as a file** under it: the answer's own text as a Markdown file. A report
  it wrote as a `.md` file reads formatted under **Files**, with **Download** beside it.
- A web page a model builds opens in its own tab: click its name in the answer, or **Open** in the files
  list. It is served under `localhost`, not the window's `127.0.0.1`. To a browser those are two sites, so
  the page cannot read the window's code or act in it. It can read the workspace's other files.
  The page runs its own scripts and uses the workspace's own files, and reaches no other address: no library,
  font or picture from the internet, and nothing sent out. A page that needs one keeps a copy beside it in the
  workspace. A link in the page that you click still takes you where it says.
- No claim of absolute security.

## Give it a GitHub account

Make a new GitHub account just for it and a token there (the window's GitHub screen says which boxes to
tick; docs/SEAT_GITHUB.md has the whole story). Press **Settings**, **GitHub**, type the account's name, paste the token,
**Test and save**. It never works in your other accounts: a token that is not the named account's is refused.

## Put it on another computer

One file does it, on Windows 11, or Windows 10 with its updates: `infra/tryout/windows/Install-XenTeck.cmd`. Copy that one
file over, double-click it, and leave it. It fetches the rest from this public repository.

- The computer needs an Intel or AMD processor, 8 GB of memory and 15 GB free. It looks first, and says what is
  missing before it changes anything.
- A file from the internet that no company signed: Windows may warn before it runs.
- A computer without Windows' Linux side (WSL) asks for permission once and restarts once; after the next sign-in
  it goes on by itself.
- It makes a Linux of its own, named XenTeck. Another Linux on that computer is not touched.
- At the end it tries everything with a pretend model, the way out included, and says whether all of it passed.
- **To update**, close the window and run the same file again. What you made stays.
- **It starts empty.** Keys, chats, preferences, skills and connected apps do not come along. Paste a key on the
  **APIs** screen there; a second key with its own limit is better than one key on two computers.
- **To take it off**, with everything that was made in it: `wsl --unregister XenTeck` in a Windows terminal, then
  delete the icon.
- On a computer where XenTeck was put in another way (the steps below), it stops and says so.

## Set up a machine by hand (once)

Ubuntu 24.04, also inside WSL 2 (not Docker Desktop's engine: the gateway cannot listen there):

```
git clone https://github.com/ShaunandDavid/Xenteck-runtime.git xenteck-runtime
cd xenteck-runtime
sudo infra/tryout/setup.sh      # Docker's engine, Chrome, the seat image, the network and its firewall rule, search
                                # (it lets you start containers from your next sign-in on)
infra/tryout/app.sh             # the app itself, every package pinned by hash; run it again to update
.venv/bin/python scripts/tryout_rehearsal.py   # a stand-in model tries everything, and tries to get out
```

On Windows a shortcut runs `wsl.exe -d Ubuntu-24.04 --cd ~ -- bash -lc "~/xenteck-runtime/infra/tryout/start.sh"`.
WSL shuts itself down seconds after its last window closes, services included; the black window keeps
it up.

Files: settings and the key in `~/.config/xenteck`, the workspace, home folder, `/tmp` and record in
`~/xenteck-tryout`.

Each API is a profile there (`openrouter.json`, `apis/*.json`; docs/HOSTED_SEATS.md, "The profile")
and a named key in the one private key file. Edit them only with the window closed.
