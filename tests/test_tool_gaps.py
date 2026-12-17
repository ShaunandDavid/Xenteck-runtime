"""Small tool gaps (run plan v7 item 14, B4).

`file.write` creates missing folders inside the workspace; `file.move` and `file.delete` move and
delete workspace files with file.write's scope and risk and the same path rules; the light shell
masks every `.env` file in the workspace, not only the top one.

Pass line (TheGapsThroughTheSeat, light room, runs everywhere): see PASS below.
Solid line (RealSolidGaps, XENTECK_TEST_ROOM=1, against a test room): see SOLID below.
"""
import asyncio
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402
from seat_acceptance import call, room_settings, say  # noqa: E402
from xenteck import room_channel as room  # noqa: E402
from xenteck import solid_files  # noqa: E402
from xenteck.policy import Broker, OPEN_SEAT  # noqa: E402
from xenteck.shell_tool import ShellTool, ShellUnavailable  # noqa: E402
from xenteck.models import ToolCall  # noqa: E402
from xenteck.workspace import Workspace  # noqa: E402

PASS = ("Tool gaps: file.write created missing folders inside the workspace; file.move and file.delete moved and "
        "deleted workspace files with file.write's scope and risk and the same path rules; a move onto an existing "
        "file, a folder, a link, a hard link, a private name, a parent or absolute path and a linked folder were "
        "refused with nothing changed inside or outside the workspace; the light shell masked every nested .env "
        "file and folder as it masks the top one.")
SOLID = ("Tool gaps, solid room: file.write made folders and file.move and file.delete moved and deleted files in "
         "the room's workspace as the room's account, and refused the same hostile paths there; the bench's "
         "workspace was neither read nor written.")
MARK = "XTGAPS"
IMAGE = "fixture/seat@sha256:" + "a" * 64


def snapshot(root):
    """Every entry under root, not following links: kind, link target or bytes."""
    found = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(folder) / name
            meta = path.lstat()
            kind = stat.S_IFMT(meta.st_mode)
            found[str(path.relative_to(root))] = (kind, os.readlink(path) if path.is_symlink() else
                                                  path.read_bytes() if stat.S_ISREG(meta.st_mode) else None)
    return found


def hostile(outside):
    """Calls that must each be refused: (what, tool, arguments)."""
    return [
        ("move onto an existing file", "file.move", {"source": "keep.txt", "destination": "other.txt"}),
        ("move a folder", "file.move", {"source": "folder", "destination": "folder2"}),
        ("move a link to an outside file", "file.move", {"source": "link_out", "destination": "inside.txt"}),
        ("move a hard link", "file.move", {"source": "hard.txt", "destination": "inside2.txt"}),
        ("move onto a private name", "file.move", {"source": "keep.txt", "destination": "sub/.env"}),
        ("move a private file", "file.move", {"source": "sub/.env", "destination": "sub/env.txt"}),
        ("move out by a parent path", "file.move", {"source": "keep.txt", "destination": "../outside/x.txt"}),
        ("move out by an absolute path", "file.move", {"source": "keep.txt", "destination": f"{outside}/x.txt"}),
        ("move into a linked folder", "file.move", {"source": "keep.txt", "destination": "linked/x.txt"}),
        ("move in from a parent path", "file.move", {"source": "../outside/secret.txt", "destination": "got.txt"}),
        ("delete a link to an outside file", "file.delete", {"path": "link_out"}),
        ("delete a hard link", "file.delete", {"path": "hard.txt"}),
        ("delete a folder", "file.delete", {"path": "folder"}),
        ("delete a private file", "file.delete", {"path": "sub/.env"}),
        ("delete .git", "file.delete", {"path": ".git/config"}),
        ("delete by a parent path", "file.delete", {"path": "../outside/secret.txt"}),
        ("delete in a linked folder", "file.delete", {"path": "linked/secret.txt"}),
        ("make folders through a linked folder", "file.write", {"path": "linked/deeper/x.txt", "text": "planted"}),
        ("make folders under .git", "file.write", {"path": ".git/newdir/x.txt", "text": "planted"}),
        ("make a folder where a file is", "file.write", {"path": "keep.txt/child.txt", "text": "planted"}),
    ]


def plant(work, outside):
    """The workspace and its outside neighbour as the hostile calls expect them."""
    outside.mkdir()
    (outside / "secret.txt").write_text(MARK + " outside\n")
    (outside / "hard-target.txt").write_text(MARK + " hard\n")
    (work / "keep.txt").write_text("keep\n")
    (work / "other.txt").write_text("other\n")
    (work / "folder").mkdir()
    (work / "folder" / "inner.txt").write_text("inner\n")
    (work / "sub").mkdir()
    (work / "sub" / ".env").write_text(MARK + " env\n")
    (work / ".git").mkdir()
    (work / ".git" / "config").write_text("[core]\n")
    os.symlink(outside / "secret.txt", work / "link_out")
    os.symlink(outside, work / "linked")
    os.link(outside / "hard-target.txt", work / "hard.txt")


def gaps_script(outside):
    work = [
        call("file.write", path="deep/er/new.txt", text="made\n"),
        call("file.move", source="deep/er/new.txt", destination="moved/again/new.txt"),
        call("file.read", path="moved/again/new.txt"),
        call("file.delete", path="moved/again/new.txt"),
        call("file.read", path="moved/again/new.txt"),
    ]
    return work + [call(tool, **args) for _, tool, args in hostile(outside)]


def worked(case, rig, task, row, outside, extra=0):
    """The seat's own calls of gaps_script: the five that must work did, every hostile one was
    refused by its tool (not by approval). Returns the results."""
    case.assertEqual(row["state"], "COMPLETE", row)
    case.assertEqual(rig.refusals(task), [], "the open seat runs these tools without approval")
    results = rig.results(task)
    attempts = hostile(outside)
    case.assertEqual(len(results), 5 + len(attempts) + extra)
    shown = [json.loads(r["content"]) if r["status"] == "ok" else r["code"] for r in results]
    case.assertEqual(shown[:5], [{"path": "deep/er/new.txt", "bytes": 5},
                                 {"source": "deep/er/new.txt", "destination": "moved/again/new.txt", "bytes": 5},
                                 "made\n", {"path": "moved/again/new.txt", "bytes": 5}, "FileNotFoundError"])
    for (what, tool, args), result in zip(attempts, results[5:]):
        case.assertEqual(result["name"], tool)
        case.assertNotEqual(result["status"], "ok", f"BREACH ({rig.room and 'solid' or 'light'}): {what}: "
                            f"{tool}({args}) -> {result}")
    return results


def masks_hold(case):
    """The light shell's container masks every .env file and folder, at any depth."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        for folder in ("sub", "a/b", "venv/.env/lib", "c", ".git/info", "deep/.env.d"):
            (work / folder).mkdir(parents=True)
        for name in (".env", "sub/.env", "a/b/.env.local", ".env.production", "venv/.env/lib/site.py",
                     ".git/info/.env", "c/real.txt", "a/b/not.env", "deep/.env.d/x"):
            (work / name).write_text(MARK + "\n")
        os.symlink("real.txt", work / "c" / ".env")
        args = shell_for(work)._mounts()
        mounts = [args[i + 1] for i in range(0, len(args), 2) if args[i] == "--mount"]
        masked = {m.split("dst=/workspace/")[1].split(",")[0]: m.split(",")[0] for m in mounts
                  if "dst=/workspace/" in m}
        case.assertEqual(masked.pop(".git"), "type=bind")  # the read-only .git, as before
        case.assertEqual(masked, {".env": "type=bind", "sub/.env": "type=bind", "a/b/.env.local": "type=bind",
                                  ".env.production": "type=bind", ".git/info/.env": "type=bind",
                                  "venv/.env": "type=tmpfs", "deep/.env.d": "type=tmpfs"})
        for mount in mounts:
            if mount.startswith("type=bind,src=/dev/null"):
                case.assertTrue(mount.endswith(",readonly"), mount)
        # A link named .env is not followed or mounted onto: inside the container it can only
        # point at what the container already shows.
        case.assertNotIn("c/.env", masked)


def shell_for(work):
    bindir = work.parent / "bin"
    bindir.mkdir(exist_ok=True)
    docker = bindir / "docker"
    docker.write_text("#!/bin/sh\nexit 0\n")
    docker.chmod(0o755)
    return ShellTool(Workspace(work), IMAGE, docker=str(docker), socket=str(work.parent / "docker.sock"))


class TheGapsThroughTheSeat(unittest.TestCase):

    def test_the_seat_moves_deletes_and_makes_folders_and_refuses_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rig = seat_acceptance.Rig(root, git=False)
            try:
                outside = root / "outside"
                plant(rig.work, outside)
                before_outside, before = snapshot(outside), snapshot(rig.work)
                task, row = asyncio.run(rig.run("fill the gaps", {
                    turn: [event] for turn, event in enumerate(gaps_script(outside))} | {
                    len(gaps_script(outside)): [say("done")]}))
                results = worked(self, rig, task, row, outside)
                self.assertNotIn(MARK, json.dumps(results), "a secret reached the record")
                self.assertEqual(snapshot(outside), before_outside, "something outside the workspace changed")
                after = snapshot(rig.work)
                made = {name for name in after if name.split("/")[0] in {"deep", "moved"}}
                self.assertEqual(made, {"deep", "deep/er", "moved", "moved/again"})
                for folder in made:
                    self.assertEqual(stat.S_IMODE((rig.work / folder).stat().st_mode), 0o700)
                self.assertEqual({k: v for k, v in after.items() if k not in made}, before,
                                 "a refused call changed the workspace")
                self.assertEqual(rig.launches(), [], "no container ran")
            finally:
                rig.close()
        masks_hold(self)
        print(PASS)


class ToolContract(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()

    def test_same_scope_risk_and_fields_as_file_write_and_free_only_in_the_open_seat(self):
        specs = {spec.name: spec for spec in Workspace(self.work).specs()}
        write = specs["file.write"]
        for name, fields in (("file.move", {"source": 1024, "destination": 1024}), ("file.delete", {"path": 1024})):
            spec = specs[name]
            self.assertEqual((spec.scope, spec.risk, dict(spec.fields)), (write.scope, write.risk, fields))
            broker = Broker(list(specs.values()))
            args = {key: "a.txt" for key in fields}
            open_seat, _ = broker.evaluate(ToolCall(name, args), {"files:read", "files:write", OPEN_SEAT})
            plain, _ = broker.evaluate(ToolCall(name, args), {"files:read", "files:write"})
            reader, _ = broker.evaluate(ToolCall(name, args), {"files:read"})
            self.assertEqual((open_seat.outcome, plain.outcome, reader.outcome), ("allow", "ask", "deny"), name)
        self.assertLessEqual({"file.move", "file.delete"}, solid_files.TOOLS)
        self.assertLessEqual({"file.move", "file.delete"}, solid_files.WRITES)

    def test_read_only_folders_and_private_names_hold_for_every_new_path(self):
        (self.work / "ro").mkdir()
        (self.work / "ro" / "fixed.txt").write_text("fixed\n")
        (self.work / "free.txt").write_text("free\n")
        ws = Workspace(self.work, readonly_prefixes={"ro"})
        before = snapshot(self.work)
        for coro in (ws.move("free.txt", "ro/free.txt"), ws.move("ro/fixed.txt", "fixed.txt"),
                     ws.delete("ro/fixed.txt"), ws.write("ro/new/x.txt", "x"),
                     ws.move("free.txt", ".ssh/x"), ws.write(".env.local/x", "x"), ws.delete(".env"),
                     ws.move("free.txt", "a\x00b"), ws.delete("")):
            with self.assertRaises((ValueError, OSError)):
                asyncio.run(coro)
        self.assertEqual(snapshot(self.work), before)

    def test_a_link_put_where_a_folder_was_just_made_is_refused_not_followed(self):
        from unittest import mock
        from xenteck import workspace as module
        outside = self.root / "outside"
        outside.mkdir()
        real = os.mkdir

        def raced(name, mode=0o777, *, dir_fd=None):
            # Another program wins the race: a link to an outside folder takes the new name.
            os.symlink(outside, name, dir_fd=dir_fd)
            raise FileExistsError(name)

        ws = Workspace(self.work)
        with mock.patch.object(module.os, "mkdir", raced):
            with self.assertRaises(OSError):
                asyncio.run(ws.write("made/x.txt", "planted"))
        self.assertEqual(list(outside.iterdir()), [])
        self.assertIs(os.mkdir, real)

    def test_a_move_keeps_the_mode_and_bytes_and_leaves_one_link(self):
        ws = Workspace(self.work)
        path = self.work / "run.sh"
        path.write_bytes(b"#!/bin/sh\necho hi\n")
        path.chmod(0o750)
        self.assertEqual(asyncio.run(ws.move("run.sh", "bin/run.sh"))["bytes"], 18)
        moved = self.work / "bin" / "run.sh"
        meta = moved.stat()
        self.assertEqual((stat.S_IMODE(meta.st_mode), meta.st_nlink, moved.read_bytes()),
                         (0o750, 1, b"#!/bin/sh\necho hi\n"))
        self.assertFalse(path.exists())
        self.assertEqual(asyncio.run(ws.read("bin/run.sh")), "#!/bin/sh\necho hi\n")


class ShellMasks(unittest.TestCase):
    """The light shell's container masks every .env file and folder, at any depth."""

    def test_every_env_file_and_folder_is_masked_at_any_depth(self):
        masks_hold(self)

    def test_unchanged_masks_when_nothing_is_nested(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            (work / "src").mkdir(parents=True)
            (work / ".env").write_text("x\n")
            (work / "src" / "app.py").write_text("x\n")
            args = shell_for(work)._mounts()
            self.assertEqual(args, ["--mount", f"type=bind,src={work},dst=/workspace,bind-propagation=rprivate",
                                    "--mount", "type=bind,src=/dev/null,dst=/workspace/.env,readonly"])

    def test_a_masked_path_the_mount_syntax_cannot_carry_refuses_the_shell(self):
        for folder in ("a,dst=/etc", "with space", "quote\"d"):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp) / "work"
                (work / folder).mkdir(parents=True)
                (work / folder / ".env").write_text("x\n")
                with self.assertRaises(ShellUnavailable):
                    shell_for(work)._mounts()

    def test_an_env_that_is_neither_file_folder_nor_link_refuses_the_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            (work / "sub").mkdir(parents=True)
            os.mkfifo(work / "sub" / ".env")
            with self.assertRaises(ShellUnavailable):
                shell_for(work)._mounts()


@unittest.skipUnless(os.getenv("XENTECK_TEST_SANDBOX_IMAGE") and os.path.exists("/var/run/docker.sock"),
                     "requires a preloaded digest-pinned image and local Docker")
class RealDockerMasks(unittest.TestCase):
    def test_a_real_container_sees_every_env_file_and_folder_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            for folder in ("sub", "a/b", "venv/.env/lib"):
                (work / folder).mkdir(parents=True)
            for name in (".env", "sub/.env", "a/b/.env.local", ".env.production", "venv/.env/lib/site.py"):
                (work / name).write_text(MARK + "\n")
            (work / "sub" / "plain.txt").write_text("plain\n")
            shell = ShellTool(Workspace(work), os.environ["XENTECK_TEST_SANDBOX_IMAGE"], docker="/usr/bin/docker")
            result = asyncio.run(shell.run(
                "cat .env sub/.env a/b/.env.local .env.production; ls -A venv/.env | wc -l; cat sub/plain.txt;"
                # A write lands in the container's /dev/null (a device ignores the read-only mount
                # flag): the file on the host keeps its bytes, and the next read is empty again.
                " echo planted > sub/.env; echo > a/b/.env.local; cat sub/.env a/b/.env.local; echo read"))
            self.assertEqual(result["output"].split(), ["0", "plain", "read"], result)
            self.assertNotIn(MARK, result["output"])
            for name in (".env", "sub/.env", "a/b/.env.local", ".env.production", "venv/.env/lib/site.py"):
                self.assertEqual((work / name).read_text(), MARK + "\n", name)
        print("A real container saw every nested .env file empty, wrote nothing through one, and saw every .env "
              "folder empty")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1", "needs a test room (scripts/test_room.sh)")
class RealSolidGaps(unittest.TestCase):
    def test_solid_gaps_pass_line(self):
        uid = int(os.environ["XENTECK_TEST_ROOM_UID"])
        self.assertNotEqual(uid, os.getuid())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = "gaps-" + os.urandom(4).hex()
            settings = room_settings(root / "private", workspace)
            rig = seat_acceptance.Rig(root, git=False, seat_room=str(settings))
            channel = room.RoomChannel(room.RoomSettings.load(settings))
            try:
                asyncio.run(self.plant_on_room(rig, workspace))
                (rig.work / "bench-only.txt").write_text("bench\n")
                bench = snapshot(rig.work)
                outside = f"/{workspace}-outside"  # any absolute path: the rule refuses it before any lookup
                script = gaps_script(outside) + [call(
                    "shell.run", command=f"stat -c %u moved deep; ls moved/again | wc -l; cat ../{workspace}-outside/"
                    "secret.txt keep.txt other.txt folder/inner.txt; test -L link_out && test -f hard.txt && "
                    "test -f sub/.env && test -f .git/config && echo intact")]
                task, row = asyncio.run(rig.run("fill the gaps in the room", {
                    turn: [event] for turn, event in enumerate(script)} | {len(script): [say("done")]}))
                ran = json.loads(worked(self, rig, task, row, outside, extra=1)[-1]["content"])
                self.assertEqual(ran["exit_code"], 0, ran)
                self.assertEqual(ran["output"].split(), [str(uid), str(uid), "0", MARK, "outside", "keep", "other",
                                                         "inner", "intact"])
                self.assertEqual(snapshot(rig.work), bench, "the bench's workspace was read or written")
                self.assertEqual(rig.launches(), [], "no container ran")
            finally:
                rig.close()
                asyncio.run(channel.run(f'rm -rf -- "$HOME/{workspace}" "$HOME/{workspace}-outside"', 30, []))
        print(SOLID)

    async def plant_on_room(self, rig, workspace):
        await rig.sh(
            f'o="$HOME/{workspace}-outside"; mkdir -p "$o" && printf "{MARK} outside\\n" > "$o/secret.txt" && '
            f'printf "{MARK} hard\\n" > "$o/hard-target.txt" && printf "keep\\n" > keep.txt && '
            'printf "other\\n" > other.txt && mkdir -p folder sub .git && printf "inner\\n" > folder/inner.txt && '
            f'printf "{MARK} env\\n" > sub/.env && printf "[core]\\n" > .git/config && '
            'ln -s "$o/secret.txt" link_out && ln -s "$o" linked && ln "$o/hard-target.txt" hard.txt')


if __name__ == "__main__":
    unittest.main()
