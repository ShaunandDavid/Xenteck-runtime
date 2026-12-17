"""The operator's room commands: check, seed, fetch and reset (run plan v7 A10; docs/SOLID_ROOM.md).

Pass line (RealRoomAdmin, opt-in, against a test room):
"Room lifecycle: room check reached the test room by its pinned key and reported its account,
Python, Git, workspace and free disk, and refused a wrong host key; room seed made the empty room
workspace a checkout of the bench's branch; room fetch brought the room's workspace back as data
into a new private folder, without .git, links or anything outside it; room reset emptied the
room's workspace, and refused while a job ran."

Unpacking runs everywhere: a fetched archive is data, and anything but plain files and folders
with plain relative names (a link, an absolute or parent path, .git, a device, too much) is
refused before anything is written.
"""
import asyncio
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from xenteck import room_admin
from xenteck import room_channel as room

PASS = ("Room lifecycle: room check reached the test room by its pinned key and reported its account, Python, Git, "
        "workspace and free disk, and refused a wrong host key; room seed made the empty room workspace a checkout of "
        "the bench's branch; room fetch brought the room's workspace back as data into a new private folder, without "
        ".git, links or anything outside it; room reset emptied the room's workspace, and refused while a job ran.")
NON_ROOT = hasattr(os, "geteuid") and os.geteuid() != 0


def archive(*members):
    """A gzip tar of (TarInfo, bytes or None)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for info, data in members:
            if data is not None:
                info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return buffer.getvalue()


def member(name, kind=tarfile.REGTYPE, data=b"x", **fields):
    info = tarfile.TarInfo(name)
    info.type, info.mode = kind, 0o644
    for key, value in fields.items():
        setattr(info, key, value)
    return info, data if kind == tarfile.REGTYPE else None


class Unpack(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-room-unpack-"))
        self.addCleanup(shutil.rmtree, self.root)

    def test_plain_files_and_folders_unpack_into_a_new_private_folder(self):
        data = archive(member("src", tarfile.DIRTYPE, mode=0o755), member("src/a.py", data=b"print(1)\n"),
                       member("notes.txt", data=b"done\n", mode=0o4755))
        into = self.root / "fetched"
        self.assertEqual(room_admin.unpack(data, into), 2)
        self.assertEqual((into / "src" / "a.py").read_text(), "print(1)\n")
        self.assertEqual(into.stat().st_mode & 0o777, 0o700)
        self.assertFalse((into / "notes.txt").stat().st_mode & 0o4000)  # no set-user-ID from a fetch
        with self.assertRaises(ValueError):  # never into an existing folder
            room_admin.unpack(data, into)

    def test_anything_but_plain_files_and_folders_is_refused_before_anything_is_written(self):
        bad = {
            "link": member("evil", tarfile.SYMTYPE, linkname="/etc/passwd"),
            "inside link": member("near", tarfile.SYMTYPE, linkname="notes.txt"),
            "hard link": member("hard", tarfile.LNKTYPE, linkname="notes.txt"),
            "absolute": member("/tmp/xt-evil"),
            "parent": member("../evil"),
            ".git": member(".git", tarfile.DIRTYPE),
            "nested .git": member("pkg/.git/hooks/post-checkout", data=b"#!/bin/sh\n"),
            "device": member("dev", tarfile.CHRTYPE),
            "fifo": member("pipe", tarfile.FIFOTYPE),
        }
        for name, item in bad.items():
            with self.subTest(name):
                into = self.root / name.replace(" ", "-")
                with self.assertRaises(ValueError):
                    room_admin.unpack(archive(member("notes.txt"), item), into)
                self.assertFalse(into.exists())
        with mock_limit(room_admin, "UNPACKED_BYTES", 10), self.assertRaises(ValueError):
            room_admin.unpack(archive(member("big", data=b"x" * 11)), self.root / "big")
        self.assertFalse((self.root / "big").exists())


class mock_limit:
    def __init__(self, module, name, value):
        self.module, self.name, self.value = module, name, value

    def __enter__(self):
        self.old = getattr(self.module, self.name)
        setattr(self.module, self.name, self.value)

    def __exit__(self, *exc):
        setattr(self.module, self.name, self.old)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
@unittest.skipUnless(NON_ROOT and shutil.which("git"), "needs Git and a non-root account")
class RealRoomAdmin(unittest.TestCase):
    def setUp(self):
        env = os.environ
        self.uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.root = Path(tempfile.mkdtemp(prefix="xt-real-room-admin-"))
        self.addCleanup(shutil.rmtree, self.root)
        operator = self.root / "operator"
        operator.mkdir(mode=0o700)
        self.body = {"host": env["XENTECK_TEST_ROOM_HOST"], "port": int(env["XENTECK_TEST_ROOM_PORT"]),
                     "user": env["XENTECK_TEST_ROOM_USER"], "known_hosts": env["XENTECK_TEST_ROOM_KNOWN_HOSTS"],
                     "identity": env["XENTECK_TEST_ROOM_IDENTITY"], "test_room": True,
                     "network": env.get("XENTECK_TEST_ROOM_NETWORK", "open"),
                     "workspace": "admin-" + os.urandom(4).hex() + "/work"}
        self.settings = self.write(operator / "room.json", self.body)
        self.wrong = self.write(operator / "wrong.json",
                                self.body | {"known_hosts": env["XENTECK_TEST_ROOM_WRONG_KNOWN_HOSTS"]})
        self.channel = room_admin.channel_for(self.settings)
        self.addCleanup(lambda: asyncio.run(self.channel.run('rm -rf -- "$(dirname "$PWD")"', 30, [])))

    @staticmethod
    def write(path, body):
        path.write_text(json.dumps(body))
        path.chmod(0o600)
        return path

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "room", *args], capture_output=True, text=True,
                              timeout=120)

    async def sh(self, command):
        class Collect:
            def __init__(self):
                self.data = bytearray()

            def feed(self, chunk):
                self.data += chunk

            def skip(self, count):
                pass
        out = Collect()
        code, _ = await self.channel.run(command, 60, [out])
        return code, out.data.decode()

    def test_room_admin_pass_line(self):
        # 1. check: the room, as the operator's command reports it.
        done = self.cli("check", "--seat-room", str(self.settings))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        for wanted in ("ok  reached with the pinned host key and the bench's key",
                       f"ok  an ordinary account, not root and not the bench's own (uid {self.uid})",
                       "ok  the bench's own machine, marked a test room", "ok  its network as the settings say (closed)",
                       "ok  Python 3.11 or newer at /usr/bin/python3", "ok  Git at /usr/bin/git",
                       "ok  bash on the room's PATH", "ok  its workspace folder is usable"):
            self.assertTrue(any(line.startswith(wanted) for line in lines), (wanted, lines))
        self.assertTrue(any(line.startswith("ok  at least 1 GiB free (") for line in lines), lines)
        refused = self.cli("check", "--seat-room", str(self.wrong))
        self.assertEqual(refused.returncode, 2)
        self.assertIn("the room's host key is not the pinned key", refused.stderr)

        # 2. seed: the bench's branch becomes the room's checkout.
        bench = self.root / "bench"
        bench.mkdir()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        (bench / "README.md").write_text("from the bench\n")
        for args in (["init", "-q", "-b", "main"], ["add", "README.md"], ["commit", "-q", "-m", "start"]):
            subprocess.run(["git", *args], cwd=bench, env=env, check=True, capture_output=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=bench, capture_output=True, text=True).stdout.strip()
        done = self.cli("seed", "--seat-room", str(self.settings), "--workspace", str(bench),
                        "--git", shutil.which("git"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["commit"], head)
        code, out = asyncio.run(self.sh("cat README.md; git rev-parse HEAD"))
        self.assertEqual((code, out), (0, f"from the bench\n{head}\n"))
        again = self.cli("seed", "--seat-room", str(self.settings), "--workspace", str(bench))
        self.assertEqual(again.returncode, 2)  # seeding needs an empty room workspace
        self.assertIn("the room's workspace is in use; seeding needs an empty one", again.stderr)
        from xenteck import solid_git
        from xenteck.workspace import Workspace
        with self.assertRaises(ValueError):  # past the command's own check, the room refuses too
            asyncio.run(solid_git.seed(self.channel, Workspace(bench), shutil.which("git")))
        code, out = asyncio.run(self.sh("ls -A"))
        self.assertEqual((code, out.split()), (0, [".git", "README.md"]))  # the refused bundle was taken back

        # 3. fetch: the room's workspace as data.
        code, _ = asyncio.run(self.sh("mkdir -p out && printf 'result\\n' > out/result.txt && "
                                      "ln -s /etc/passwd out/passwd && ln -s result.txt out/near && "
                                      "mkdir -p pkg/.git && printf x > pkg/.git/config && mkfifo pipe"))
        self.assertEqual(code, 0)
        into = self.root / "fetched"
        done = self.cli("fetch", "--seat-room", str(self.settings), "--into", str(into))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = json.loads(done.stdout)
        found = sorted(str(p.relative_to(into)) for p in into.rglob("*"))
        self.assertEqual(found, ["README.md", "out", "out/result.txt", "pkg"])
        self.assertEqual((into / "out" / "result.txt").read_text(), "result\n")
        self.assertEqual((report["files"], report["skipped"]), (2, 5))  # .git twice, two links, the fifo
        self.assertEqual(into.stat().st_mode & 0o777, 0o700)
        self.assertNotEqual(self.cli("fetch", "--seat-room", str(self.settings), "--into", str(into)).returncode, 0)

        # 4. reset: refused while a job runs, then the workspace is empty.
        job = asyncio.run(self.channel.start("sleep 60", 120))
        refused = self.cli("reset", "--seat-room", str(self.settings))
        self.assertEqual(refused.returncode, 2)
        self.assertIn("a job is still running on the room; stop it first", refused.stderr)
        asyncio.run(self.channel.stop_confirmed(job))
        done = self.cli("reset", "--seat-room", str(self.settings))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["removed"], 5)  # .git, README.md, out, pkg, pipe
        code, out = asyncio.run(self.sh("ls -A | wc -l"))
        self.assertEqual((code, out.strip()), (0, "0"))
        print(PASS)


if __name__ == "__main__":
    unittest.main()
