"""Separate clients revisit bounded Bash output only with exact completion evidence."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock

from xenteck import bash_job as job, bash_recipe, bash_transcript
from xenteck.workspace import Workspace

_OUTPUT = "before α🙂\n\x1b[32mPRIVATE_LINE\x1b[0m\nafter\ufffd\n"
_MARKER = "Real Docker Bash transcript reopened across clients against the exact completed receipt"


class BashTranscript(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work, self.private = self.root / "project", self.root / "private"
        for path in (self.work, self.private):
            path.mkdir(mode=0o700)
        self.ws = Workspace(self.work)
        self.recipe, self.receipt = self.private / "task.json", self.private / "receipt.json"
        self.log = self.private / "captured.jsonl"
        (self.work / "job.sh").write_text("printf hello\n")
        self.create = ("recipe-create", self.recipe, "--script", "job.sh", "--timeout", "5")

    def cli(self, *args, workspace=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "bash-job", "--workspace",
                               str(workspace or self.work), *map(str, args)],
                              capture_output=True, text=True, timeout=35)

    def result(self, process, exit_code=0):
        self.assertEqual((process.returncode, process.stderr), (exit_code, ""))
        self.assertNotIn(str(self.root), process.stdout)
        return json.loads(process.stdout)

    def start(self):
        self.result(self.cli(*self.create))
        return self.result(self.cli("recipe-preview", self.recipe))["recipe_run_sha256"]

    @staticmethod
    def encode(rows):
        return "".join(json.dumps(row, ensure_ascii=True) + "\n" for row in rows).encode("ascii")

    def save_log(self, raw):
        self.log.write_bytes(raw)
        self.log.chmod(0o600)
        return sha256(raw).hexdigest()

    def stage(self, text=_OUTPUT):
        approval = self.start()
        driver = AsyncMock(return_value={"status": "bash_process_completed", "run_sha256":
                                         self.result(self.cli("recipe-preview", self.recipe))["run_sha256"],
                                         "image_id": job._AMD64, "container_removed": True,
                                         "exit_code": 7, "output": text})
        end = asyncio.run(bash_recipe.run(self.ws, self.recipe, approval, job._review, driver, receipt=self.receipt))
        driver.assert_awaited_once()
        payload = end.pop("output")
        a, b = payload[:10], payload[10:]
        rows = [{"type": "output", "text": data} for data in (a, b) if data] + [{"type": "result", **end}]
        return end["receipt_sha256"], rows, self.save_log(self.encode(rows))

    def check(self, pin, *, workspace=None):
        return self.cli("transcript-check", self.receipt, self.log, "--expect-receipt", pin, workspace=workspace)

    def page(self, receipt, stream, *args, workspace=None):
        return self.cli("transcript-page", self.receipt, self.log, "--expect-receipt", receipt,
                        "--expect-transcript", stream, *args, workspace=workspace)

    def test_metadata_and_explicit_codepoint_pages_reopen_without_backend(self):
        receipt, _, stream = self.stage()
        checked = self.check(receipt)
        self.assertNotIn("PRIVATE_LINE", checked.stdout + checked.stderr)
        view = self.result(checked)
        self.assertEqual(view["transcript_sha256"], stream)
        self.assertEqual(view["output_text_bytes"], len(_OUTPUT.encode("utf-8")))
        self.assertFalse(view["execution_enabled"])
        self.assertFalse(view["independent_run_identity_verified"])
        collected, cursor = [], 0
        while cursor is not None:
            step = self.page(receipt, stream, "--offset", str(cursor), "--limit", "9")
            self.assertNotIn("\x1b", step.stdout)
            body = self.result(step)
            self.assertEqual(body["offset"], cursor)
            self.assertLessEqual(len(body["text"]), 9)
            collected.append(body["text"])
            cursor = body["next_offset"]
        self.assertEqual("".join(collected), _OUTPUT)
        self.assertEqual(self.result(self.page(receipt, stream, "--offset", len(_OUTPUT)))["text"], "")
        for params in (("--offset", len(_OUTPUT)+1), ("--limit", 1025), ("--offset", -1)):
            bad = self.page(receipt, stream, *params)
            self.assertEqual((bad.returncode, bad.stdout), (2, ""))

    def test_crossed_or_rewritten_stream_never_emits_pages(self):
        receipt, rows, stream = self.stage()
        foreign = self.root / "other"
        foreign.mkdir()
        self.assertEqual(self.check(receipt, workspace=foreign).returncode, 3)
        self.assertEqual(self.page("0"*64, stream).returncode, 3)
        self.save_log(self.encode([{"type": "output", "text": _OUTPUT}, rows[-1]]))
        self.assertEqual(self.check(receipt).returncode, 0)  # Same text, different exact capture.
        self.assertEqual((p := self.page(receipt, stream)).returncode, 3)
        self.assertEqual(p.stdout, "")
        for mutated in (
            self.encode(rows[:-1]), self.encode(rows)[:-1], self.encode(rows + [rows[0]]),
            self.encode(rows[:1] + [{"type": "output", "text": "PRIVATE_LINE"}] + rows[-1:]),
            self.encode(rows[:-1] + [rows[-1] | {"receipt_sha256": "0"*64}]),
            self.encode(rows[:-1] + [rows[-1] | {"exit_code": True}]),
            self.encode(rows[:-1] + [rows[-1] | {"container_removed": 1}]),
            self.encode(rows[:-1] + [rows[-1] | {"output": "PRIVATE_LINE"}]),
            b'{"type":"output","text":"one","text":"two"}\n' + self.encode(rows[-1:]),
            b"x" * 4096 + b"\n" + self.encode(rows[-1:]),
        ):
            with self.subTest(mutation_len=len(mutated)):
                pin = self.save_log(mutated)
                bad = self.page(receipt, pin)
                self.assertEqual((bad.returncode, bad.stdout), (2, ""))
                self.assertNotIn("PRIVATE_LINE", bad.stderr)

    def test_late_change_or_nonprivate_paths_are_refused(self):
        from unittest.mock import patch
        receipt, rows, stream = self.stage()
        alias = self.private / "alias.jsonl"
        alias.hardlink_to(self.log)
        self.assertEqual(self.page(receipt, stream).returncode, 2)
        alias.unlink()
        self.log.rename(alias)
        self.log.symlink_to(alias)
        self.assertEqual(self.check(receipt).returncode, 2)
        self.log.unlink()
        alias.rename(self.log)
        self.log.chmod(0o644)
        self.assertEqual(self.check(receipt).returncode, 2)
        self.log.chmod(0o600)
        previous = bash_transcript._verified

        def mutate(*args):
            result = previous(*args)
            self.save_log(self.encode([*rows, rows[0]]))
            return result

        with patch.object(bash_transcript, "_verified", side_effect=mutate), self.assertRaises(job.StaleCapture):
            bash_transcript.inspect(self.ws, self.receipt, self.log, receipt, job._DOCKER_IMAGE_IDS, job._OUTPUT,
                                    transcript_pin=stream)

    def test_empty_completed_stream_is_not_an_incomplete_stream(self):
        receipt, _, stream = self.stage("")
        report = self.result(self.check(receipt))
        self.assertEqual((report["exit_code"], report["output_codepoints"]), (7, 0))
        view = self.result(self.page(receipt, stream))
        self.assertEqual((view["text"], view["next_offset"]), ("", None))
        self.receipt.unlink()
        self.assertNotEqual(self.check(receipt).returncode, 0)

    @unittest.skipUnless(os.environ.get("XENTECK_BASH_JOB_TEST") == "1", "requires native local Docker")
    def test_real_completed_docker_stream_reopens_in_private_later_processes(self):
        (self.work / "job.sh").write_text("printf 'before α🙂\\n\\033[32mPRIVATE_LINE\\033[0m\\nafter\\377\\n'\nexit 7\n")
        approval = self.start()
        p = self.cli("recipe-run", self.recipe, "--approve", approval, "--receipt", self.receipt, "--stream")
        self.assertEqual((p.returncode, p.stderr), (1, ""))
        terminal = json.loads(p.stdout.splitlines()[-1])
        receipt = terminal["receipt_sha256"]
        stream = self.save_log(p.stdout.encode("ascii"))
        metadata = self.check(receipt)
        self.assertNotIn("PRIVATE_LINE", metadata.stdout)
        self.assertEqual(self.result(metadata)["transcript_sha256"], stream)
        first = self.result(self.page(receipt, stream, "--limit", "10"))
        rest = self.result(self.page(receipt, stream, "--offset", first["next_offset"]))
        self.assertEqual(first["text"] + rest["text"], _OUTPUT)
        self.assertEqual(rest["exit_code"], 7)
        self.save_log(p.stdout.encode("ascii")[:-1])
        self.assertEqual(self.page(receipt, stream).returncode, 3)
        self.assertEqual(self.check(receipt).returncode, 2)
        q = subprocess.run(["/usr/bin/docker", "ps", "-aq", "--filter", "label=" + job._LABEL + "=v1"],
                           capture_output=True, text=True, timeout=8, check=True)
        self.assertEqual(q.stdout, "")
        print(_MARKER, flush=True)
