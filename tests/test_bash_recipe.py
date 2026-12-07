"""Private recipe pins, completed receipts and native Bash batch evidence."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import bash_job as job, bash_recipe as recipe
from xenteck.workspace import Workspace

_SCRIPT = """[[ $EUID == 65534 && $PWD == /scratch ]]
[[ ! -e /reviewed/unselected.txt ]]
read -r line < /reviewed/input.txt
printf 'fixture-result: %s\n' "$line"
"""
_OUTPUT = "fixture-result: private fixture payload\n"


class BashRecipe(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.private = self.root / "private"
        self.work.mkdir()
        self.private.mkdir(mode=0o700)
        self.workspace = Workspace(self.work)
        self.descriptor = self.private / "job.json"
        self.receipt = self.private / "receipt.json"
        self.script = self.work / "job.sh"
        self.script.write_text(_SCRIPT)
        self.input = self.work / "input.txt"
        self.input.write_text("private fixture payload\n")
        (self.work / "unselected.txt").write_text("unselected\n")
        self.create = ["recipe-create", self.descriptor, "--script", "job.sh", "--input", "input.txt"]

    def cli(self, *args, workspace=None, standalone=False):
        module = "xenteck.bash_job" if standalone else "xenteck.cli"
        prefix = [] if standalone else ["bash-job"]
        return subprocess.run([sys.executable, "-m", module, *prefix, "--workspace",
                               str(workspace or self.work), *map(str, args)],
                              capture_output=True, text=True, timeout=45)

    def result(self, process, expected_exit=0):
        self.assertEqual((process.returncode, process.stderr), (expected_exit, ""))
        self.assertNotIn(str(self.root), process.stdout)
        return json.loads(process.stdout)

    def preview(self, *create_args):
        saved = self.result(self.cli(*self.create, *create_args))
        plan = self.result(self.cli("recipe-preview", self.descriptor))
        self.assertEqual(saved["recipe_sha256"], plan["recipe_sha256"])
        return plan

    def test_private_selection_reopens_without_byte_disclosure_or_execution(self):
        plan = self.preview()
        self.assertFalse(plan["execution_enabled"])
        self.assertNotEqual(plan["run_sha256"], plan["recipe_run_sha256"])
        self.assertEqual(plan["run_contract"]["script"], "job.sh")
        self.assertEqual(self.descriptor.stat().st_mode & 0o777, 0o600)
        stored = self.descriptor.read_bytes()
        self.assertNotIn(str(self.root).encode(),stored)
        self.assertNotIn(b"private fixture payload", stored)
        self.assertNotIn(b"command", stored)
        self.assertNotIn(plan["run_sha256"].encode(), stored)
        self.assertEqual(self.cli(*self.create).returncode, 2)
        self.assertEqual(stored, self.descriptor.read_bytes())
        self.input.write_text("new reviewed bytes\n")
        fresh = self.result(self.cli("recipe-preview", self.descriptor))
        self.assertEqual(plan["recipe_sha256"], fresh["recipe_sha256"])
        self.assertNotEqual(plan["recipe_run_sha256"], fresh["recipe_run_sha256"])
        for standalone in (False, True):
            refused = self.cli("recipe-run", self.descriptor, "--approve", plan["recipe_run_sha256"],
                               "--receipt", self.receipt, "--stream",
                               standalone=standalone)
            self.assertEqual((refused.returncode, refused.stdout), (3, ""))
        self.assertFalse(self.receipt.exists())

    def test_workspace_alias_public_or_linked_recipe_disallowed(self):
        self.preview()
        other = self.root / "other"
        other.mkdir()
        copied = self.cli("recipe-preview", self.descriptor, workspace=other)
        self.assertEqual((copied.returncode, copied.stdout), (3, ""))
        original = self.work
        original.rename(self.root / "moved")
        original.mkdir()
        self.assertEqual(self.cli("recipe-preview", self.descriptor).returncode, 3)
        linked = self.private / "alias.json"
        linked.symlink_to(self.descriptor)
        self.assertEqual(self.cli("recipe-preview", linked).returncode, 2)
        linked.unlink()
        linked.hardlink_to(self.descriptor)
        self.assertEqual(self.cli("recipe-preview", self.descriptor).returncode, 2)
        linked.unlink()
        self.private.chmod(0o755)
        self.assertEqual(self.cli("recipe-preview", self.descriptor).returncode, 2)

    def test_changed_recipe_during_file_review_and_crossed_pin_never_execute(self):
        plan = self.preview()
        fail = AsyncMock()
        with self.assertRaises(recipe.RecipeMismatch):
            asyncio.run(recipe.run(self.workspace, self.descriptor, plan["run_sha256"], job._review, fail,
                                   receipt=self.receipt))
        async def mutate(*args):
            result = await job._review(*args)
            self.descriptor.write_bytes(self.descriptor.read_bytes() + b" ")
            return result
        with self.assertRaises(job.StaleCapture):
            asyncio.run(recipe.run(self.workspace, self.descriptor, plan["recipe_run_sha256"], mutate, fail,
                                   receipt=self.receipt))
        fail.assert_not_awaited()
        self.assertFalse(self.receipt.exists())

    def test_receipt_reopens_exact_digest_without_backend_and_rejects_stale_or_occupied(self):
        plan = self.preview()
        body = {"exit_code": 7, "output": _OUTPUT, "image_id": job._AMD64}
        with patch.object(job, "execute", new_callable=AsyncMock, return_value=body.copy()) as backend:
            done = asyncio.run(recipe.run(self.workspace, self.descriptor, plan["recipe_run_sha256"],
                                          job._review, job._execute_reviewed, receipt=self.receipt))
            self.assertEqual(done["receipt_status"], "saved")
            self.assertTrue(done["container_removed"])
            self.assertEqual(set(backend.await_args.args[0]), {"job.sh", "input.txt"})
            self.assertEqual(backend.await_count, 1)
            with self.assertRaisesRegex(ValueError, "already exists"):
                asyncio.run(recipe.run(self.workspace, self.descriptor, plan["recipe_run_sha256"],
                                       job._review, job._execute_reviewed, receipt=self.receipt))
            self.assertEqual(backend.await_count, 1)
        read = self.result(self.cli("receipt-show", self.receipt, "--expect", done["receipt_sha256"]))
        self.assertFalse(read["execution_enabled"])
        self.assertEqual(read["receipt"]["exit_code"], 7)
        self.assertEqual(read["receipt"]["output_text_sha256"], sha256(_OUTPUT.encode()).hexdigest())
        self.assertNotIn(_OUTPUT.encode(), self.receipt.read_bytes())
        self.assertEqual(self.receipt.stat().st_mode & 0o777, 0o600)
        changed = json.loads(self.receipt.read_bytes()) | {"exit_code": 0}
        self.receipt.write_bytes(recipe._bytes(changed))
        refuse = self.cli("receipt-show", self.receipt, "--expect", done["receipt_sha256"])
        self.assertEqual((refuse.returncode, refuse.stdout), (3, ""))

    def test_backend_failure_creates_no_receipt_and_late_collision_keeps_prior_file(self):
        plan = self.preview()
        args = self.workspace, self.descriptor, plan["recipe_run_sha256"], job._review
        with self.assertRaises(TimeoutError):
            asyncio.run(recipe.run(*args, AsyncMock(side_effect=TimeoutError()), receipt=self.receipt))
        self.assertFalse(self.receipt.exists())
        async def finish(*args, **kwargs):
            self.receipt.write_text("another writer won\n")
            return {"container_removed": True, "run_sha256": plan["run_sha256"], "output": _OUTPUT,
                    "image_id": job._AMD64, "exit_code": 0, "status": "bash_process_completed"}
        result = asyncio.run(recipe.run(*args, finish, receipt=self.receipt))
        self.assertEqual((result["exit_code"],result["receipt_status"]), (0,"unconfirmed_after_exit"))
        self.assertEqual(job._status(result), 2)
        self.assertEqual(self.receipt.read_text(),"another writer won\n")

    @unittest.skipUnless(os.environ.get("XENTECK_BASH_JOB_TEST") == "1", "requires native local Docker")
    def test_real_docker_recipe_reopens_readonly_receipts_and_never_certifies_timeout(self):
        plan = self.preview("--timeout", "5")
        completed = self.cli("recipe-run", self.descriptor, "--approve", plan["recipe_run_sha256"],
                             "--receipt", self.receipt, "--stream")
        self.assertEqual((completed.returncode, completed.stderr), (0, ""))
        events = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertEqual(events[-1]["type"], "result")
        self.assertEqual(events[-1]["receipt_status"], "saved")
        self.assertEqual("".join(event["text"] for event in events[:-1]), _OUTPUT)
        read = self.result(self.cli("receipt-show", self.receipt, "--expect", events[-1]["receipt_sha256"]))
        self.assertEqual(read["receipt"]["output_text_sha256"], sha256(_OUTPUT.encode()).hexdigest())
        self.assertTrue(read["receipt"]["container_removed"])
        self.script.write_text("printf 'intentional failure\n'\nexit 7\n")
        nonzero = self.private / "nonzero.json"
        self.assertEqual(self.cli("recipe-run", self.descriptor, "--approve", plan["recipe_run_sha256"],
                                  "--receipt", nonzero).returncode, 3)
        updated = self.result(self.cli("recipe-preview", self.descriptor))
        result = self.result(self.cli("recipe-run", self.descriptor, "--approve", updated["recipe_run_sha256"],
                                      "--receipt", nonzero), 1)
        self.assertEqual(result["exit_code"], 7)
        self.assertEqual(self.result(self.cli("receipt-show", nonzero, "--expect",
                                              result["receipt_sha256"]))["receipt"]["exit_code"], 7)
        self.script.write_text("printf 'still working\n'\nsleep 20\n")
        waiting = self.result(self.cli("recipe-preview", self.descriptor))
        timeout_file = self.private / "deadline.json"
        timeout = self.cli("recipe-run", self.descriptor, "--approve", waiting["recipe_run_sha256"],
                           "--receipt", timeout_file, "--stream")
        self.assertEqual(timeout.returncode, 2, timeout.stderr)
        self.assertIn("still working",timeout.stdout)
        self.assertNotIn('"type": "result"', timeout.stdout)
        self.assertFalse(timeout_file.exists())
        check = subprocess.run(["/usr/bin/docker", "ps", "-aq", "--filter", "label=" + job._LABEL + "=v1"],
                               capture_output=True, text=True, timeout=8, check=True)
        self.assertEqual(check.stdout, "")
        self.assertEqual(self.input.read_text(),"private fixture payload\n")
        self.assertEqual({f.name for f in self.private.iterdir()}, {"job.json", "receipt.json", "nonzero.json"})
        print("Real Docker ran a reviewed Bash recipe, reopened redacted receipts, and left no deadline receipt")
