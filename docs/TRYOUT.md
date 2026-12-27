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

## Your APIs

The **APIs** button, bottom left, any time, with no restart:

- **Add one.** OpenRouter, OpenAI (GPT), Anthropic (Claude), xAI (Grok), or another company by its
  address if it speaks one of the same three forms. Its key is tested first, by asking for its list of
  models (at OpenRouter also for the key's own limit), which runs no model. A refused key is not saved.
- **New key** replaces a key. **Remove** forgets the API and its key; its conversations stay and go on
  with another model.
- Every connected API's models are in one list, each with its company's name. One conversation can move
  between them.

Only OpenRouter reports what a call cost, so the dollar figure in the window covers OpenRouter alone.
Google's Gemini is used through OpenRouter: directly, it refuses a tool's result without a signature
this runtime does not carry back.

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

**Preferences** in the side bar is one text every model reads at the start of every chat: what to call you, how
you like things done, what never to do without asking. **This chat**, at the top right, is the same for one
conversation only, and wins where the two differ; a check mark shows a chat has one.

- Change either at any time. It counts from the next message, in chats already open too.
- Empty means nothing is sent. Your message in the chat wins over both.
- Every model you use reads them, so leave out keys and anything private. A text that looks like it holds a key
  is refused. A model cannot change them.
- The file is `~/xenteck-tryout/preferences.txt`.

## Making pictures

**APIs** in the side bar, under your companies: **Making pictures**. It is off until you pick a model there, and
picking one is your yes to what its pictures cost.

- It goes through your OpenRouter key. The price beside a name is what OpenRouter showed on December 25, 2026; what
  each picture really cost is on its step in the chat and in the chat's total.
- In a new conversation, just ask for a picture. It is saved in the workspace, shown in the chat, and the model looks
  at it too if it can see. It never saves over a file you have.
- Ask for a picture to be changed and that one picture goes out with the words, if the model you picked can do that.
- At most ten for each message you send. If no answer comes back, the chat says it may have been charged, and nothing
  is sent a second time by itself.

## Connect an app

**Connectors** in the side bar: a name, the app's MCP address, and its token if it has one. Pressing Connect asks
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
- **Skills** in the side bar lists what waits for you and what you kept, to read, change or delete.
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
- A web page a model builds opens in its own tab: click its name in the answer, or **Open** in the files
  list. It is served under `localhost`, not the window's `127.0.0.1`. To a browser those are two sites, so
  the page cannot read the window's code or act in it. It can read the workspace's other files.
- No claim of absolute security.

## Give it a GitHub account

Make a new GitHub account just for it and a token there (the window's GitHub screen says which boxes to
tick; docs/SEAT_GITHUB.md has the whole story). Press **GitHub**, type the account's name, paste the token,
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
