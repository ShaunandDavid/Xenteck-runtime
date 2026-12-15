# Repeat the seat checks on a clean machine

Three checks, in order of what they need. Run them as an ordinary user (not root) with
`umask 022`, in a trusted checkout of the review branch, on Linux or Windows WSL2, with
Python 3.12, [uv](https://docs.astral.sh/uv/) and Git. The repository's `.python-version`
names 3.12, so uv uses it even where `python3` is newer (on 3.13 the sync fails: `pgserver`
ships only 3.12 wheels).

```bash
uv sync --locked --all-extras
umask 022
unset PYTHONUNBUFFERED
```

## 1. The seat scoreboard (a browser, no model, no Docker)

```bash
PYTHONPATH=src uv run --locked --no-sync python tests/seat_acceptance.py
```

It works each of the sixteen agent-facing capabilities through the real engine with a
scripted model and prints the table in [SEAT_SCOREBOARD.md](SEAT_SCOREBOARD.md). Docker is
replaced by a stand-in that runs the container's command on this machine, so this needs
`/usr/bin/python3` with pip for row 8. Row 10 drives a real headless browser: it needs
Chrome or Chromium on PATH, or the browser's path in `XENTECK_SEAT_BROWSER`; without one,
row 10 reads PARTIAL and its note says no browser was found. It takes under a minute.

The script exits 0 only when all sixteen rows pass. Otherwise it exits 1 and names the rows
short of PASS on stderr, for example `Not every row passes: 10 (PARTIAL)`. `--write`
regenerates the committed file; `tests/test_seat_acceptance.py` fails when the two differ.

## 2. The seat image (Docker, network for the build only)

```bash
docker build --tag xenteck-seat:local infra/seat
image="$(docker image inspect --format '{{.Id}}' xenteck-seat:local)"
XENTECK_TEST_SEAT_IMAGE="$image" PYTHONPATH=src uv run --locked --no-sync \
  python -m unittest discover -s tests -p test_seat_image.py -v
```

Look for `The seat image ran Python, Node, Bash and PowerShell in a networkless container`
and the offline allow-listed install line. Then start a seat with
`--seat-budget open --shell-image "$image"`.

## 3. The hold drill with a real local model

Needs a model you already installed on a local server: Ollama (`ollama list`) or an
OpenAI-compatible server such as llama.cpp's (`--model-protocol openai --model-port 8080`).

```bash
PYTHONPATH=src uv run --locked --no-sync python scripts/hold_drill.py \
  --root "$HOME/hold-drill-$(date +%s)" --model qwen3:4b --hold-after 60
```

The drill makes a fresh workspace, ledger and private control folder with two throwaway
signing keys under `--root`, starts one open-seat task, and while the model is working puts a
signed governance hold in effect. It prints one JSON line per step and a final report.

| Exit | Meaning |
| --- | --- |
| 0 | The hold stopped the run, nothing started while held, a new run was refused, and after signed review and clearance the same task resumed and finished. |
| 2 | The model finished before the hold could land: run again with a smaller `--hold-after`. |
| 1 | Anything else; the report says what. |

`model_did_the_task` and `files` in the report measure the model, not the hold: a small model
may answer in text without calling a tool. On a CPU-only machine one model turn can take
several minutes; raise `--model-seconds` if a turn times out.

Hosted CI runs this same script on every push against a scripted model on loopback whose
first call never answers (`tests/test_hold_drill.py`): the hold must land mid-call and the
task must resume to COMPLETE. That checks the drill and the hold; only a real model run
like the one below shows what a model does.

### What it showed on 2026-12-15

On Shaun's laptop in WSL2 (16 cores, no GPU, 6 GB for WSL) with qwen3:4b through Ollama at an
8192-token window, commit 083b214, `--hold-after 60`:

- The hold was triggered 60 seconds into the first model call. The run stopped 0.04 seconds
  after the signed trigger, with the model still mid-call.
- A run started during the hold was refused; no tool started while held; no lease was left
  unverified, so the review step had nothing to sign.
- After signed clearance (generation 2) the same task resumed and finished COMPLETE in two
  turns, about 8 minutes later on CPU. The model wrote both files exactly (three
  `file.write` calls in all).

An earlier run the same morning, which waited for a first tool result before holding, never
held: the model spent its whole first turn writing its reasoning as text and called no tool.
That is why the drill now holds on a timer and reports the model's work separately.
