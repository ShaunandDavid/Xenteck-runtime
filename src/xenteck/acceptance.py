"""A task's acceptance check, and what a finished task's record may claim (plan v7 item 7, B2).

The operator may give a task a check when creating it: a command that must exit 0 in the
seat's room, files that must exist there with expected content (exact text or SHA-256 of the
UTF-8 text), or both. The check is recorded once, at creation (CHECK), and never changes. The
model is not shown it and cannot alter it.

When the seat gives its final answer, the engine runs the check through the seat's OWN tools:
the command through shell.run and each file through file.read. So it runs wherever those tools
run: today the light room's networkless container and the file wall; in the solid room the
room machine, and a tool that has no room version there refuses, so the check fails closed and
nothing of it runs on the bench (docs/SOLID_ROOM.md, P4 and P5). The check runs under one tool
lease of the hold coordinator, like any tool call (STARTED names it), so a hold stops it; a
check interrupted with its lease unreviewed waits for the signed review (AWAITING_REVIEW, as
"Wait, don't fail"), and after that review the task checks again from the start.

Every task that reaches the end of verification records one RESULT before it ends:
- {"result": "passed", "by": [...]}: the operator's check passed, or a trusted verifier that
  checks the work itself (the demo's, the coding rehearsal's) said yes; then "verified".
- {"result": "failed", ...}: the check ran and did not pass; the task fails with
  "acceptance check failed".
- {"result": "not_checked"}: no check and no verifier that checks; the task completes on its
  non-empty answer, as before, but is never recorded as "verified".
"""
import re

CHECK = "acceptance_check"
STARTED = "acceptance_started"
RESULT = "acceptance"
NAME = "acceptance check"  # the name a waiting record gives it
NOT_CHECKED = "not_checked"  # what a verifier returns when it accepts without checking anything
FAILED = "acceptance check failed"
NO_SHELL = "this seat has no shell.run to run the check in"
NO_FILES = "this seat has no file.read to read the files with"
MAX_COMMAND = 16_384  # shell.run's own command limit
MAX_FILES = 16
MAX_PATH = 1024
MAX_TEXT = 8192
OUTPUT_TAIL = 2000  # the last characters of the command's output kept in the record
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _text(value, limit, what):
    if type(value) is not str or not value or "\0" in value or len(value) > limit:
        raise ValueError(f"an acceptance check's {what} must be nonempty text of at most {limit} characters")
    return value


def checked(check):
    """The canonical record of an operator's check; ValueError when it is not one."""
    if type(check) is not dict or not check or set(check) - {"command", "files"}:
        raise ValueError("an acceptance check is a command, files or both")
    payload = {}
    if "command" in check:
        payload["command"] = _text(check["command"], MAX_COMMAND, "command")
        if not payload["command"].strip():
            raise ValueError("an acceptance check's command must not be blank")
    if "files" in check:
        files = check["files"]
        if type(files) is not list or not 1 <= len(files) <= MAX_FILES:
            raise ValueError(f"an acceptance check names 1 to {MAX_FILES} files")
        seen, entries = set(), []
        for item in files:
            if (type(item) is not dict or "path" not in item or set(item) - {"path", "text", "sha256"}
                    or {"text", "sha256"} <= set(item)):
                raise ValueError("each checked file is a path with at most one of text or sha256")
            entry = {"path": _text(item["path"], MAX_PATH, "file path")}
            if entry["path"] in seen:
                raise ValueError("an acceptance check names each file once")
            seen.add(entry["path"])
            if "text" in item:
                if type(item["text"]) is not str or len(item["text"].encode("utf-8", "surrogatepass")) > MAX_TEXT:
                    raise ValueError(f"a checked file's text is at most {MAX_TEXT} bytes")
                entry["text"] = item["text"]
            if "sha256" in item:
                if type(item["sha256"]) is not str or not _SHA256.fullmatch(item["sha256"]):
                    raise ValueError("a checked file's sha256 is 64 lowercase hexadecimal digits")
                entry["sha256"] = item["sha256"]
            entries.append(entry)
        payload["files"] = entries
    return payload


def of(events):
    """The task's check, or None."""
    return next((event["payload"] for event in events if event["kind"] == CHECK), None)


async def run(check, specs):
    """Run a check through the seat's own tool handlers; returns the RESULT payload.

    Only the hold (GovernanceHeld), cancellation and timeouts propagate: a tool that refuses or
    fails is a failed part of the check, never a pass.
    """
    import asyncio
    from hashlib import sha256

    from .engine import TaskCancelled
    from .governance import GovernanceHeld

    def interrupted(exc):
        return isinstance(exc, (GovernanceHeld, TaskCancelled, TimeoutError, asyncio.CancelledError))

    result, by = {}, []
    if "command" in check:
        by.append("command")
        shell = specs.get("shell.run")
        if shell is None:
            result["command"] = {"passed": False, "reason": NO_SHELL}
        else:
            try:
                ran = await shell.handler(command=check["command"])
                code, timed_out = ran.get("exit_code"), bool(ran.get("timed_out"))
                output = str(ran.get("output", ""))
                result["command"] = {"passed": code == 0 and not timed_out, "exit_code": code,
                                     "timed_out": timed_out, "output": output[-OUTPUT_TAIL:]}
            except BaseException as exc:
                if interrupted(exc):
                    raise
                result["command"] = {"passed": False, "reason": f"the seat's shell refused: {type(exc).__name__}"}
    if "files" in check:
        by.append("files")
        reader = specs.get("file.read")
        result["files"] = []
        for item in check["files"]:
            entry = {"path": item["path"]}
            if reader is None:
                entry |= {"passed": False, "reason": NO_FILES}
            else:
                try:
                    text = await reader.handler(path=item["path"])
                    if type(text) is not str:
                        raise TypeError("file.read returned no text")
                    if "text" in item:
                        same = text == item["text"]
                    elif "sha256" in item:
                        same = sha256(text.encode("utf-8", "surrogatepass")).hexdigest() == item["sha256"]
                    else:
                        same = True
                    entry |= {"passed": True} if same else {"passed": False, "reason": "content differs"}
                except BaseException as exc:
                    if interrupted(exc):
                        raise
                    entry |= {"passed": False, "reason": f"not readable by the seat's file tools: {type(exc).__name__}"}
            result["files"].append(entry)
    passed = all(part["passed"] for part in [result.get("command", {"passed": True}), *result.get("files", [])])
    return {"result": "passed" if passed else "failed", "by": by} | result
