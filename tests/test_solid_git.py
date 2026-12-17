"""The seat's Git tools in the solid room (run plan v7 A6, part 1; docs/SOLID_ROOM.md).

Pass line (RealSolidGit, opt-in, against a test room): "Solid Git: the room's workspace was seeded
from the bench's checkout as a Git bundle; the seat read history, made its own worktree, committed
on its seat branch and opened a pull request on the bench's local forge, with Git run on the room as
the room's account; the seat branch came back as a bundle that the bench's trusted Git checked
object by object and fetched without forcing; the bench's checkout and the room's seeded checkout
are unchanged."

Layers:
- SolidGitWiring (no room): with --seat-room and trusted Git, the light Git tools are served from
  the room with the same names, descriptions, fields, scopes and risks (P9) and none refuses; the
  code sent is the light room's own, standard library only; an unreachable room changes nothing on
  the bench and leaves nothing unknown (P4, P5); a Git change whose answer never came is
  outcome-unknown; the hold is checked before a call is sent; a room's refusal comes back as the
  light room's class and never as the engine's own.
- ForgeFromBundle (no room): the bench lands in its forge only the seat branch the room named,
  with its base: a wrong commit, an extra or missing ref, a bad base name, bytes that are not a
  bundle, a corrupt object (fsck) and a rewrite of the forge's history are each refused and leave
  the forge's refs and requests as they were.
- GitHelperOnThisAccount: the room helper's "files" operation with Git, started directly as a
  child of this test with a private HOME (as tests/test_room_channel.py does), never through the
  channel: seeding, the light Git tools and the export run there with the light room's rules.
- RealSolidGit (XENTECK_TEST_ROOM=1): the seat as the command line builds it with --seat-room,
  against a second account behind a real sshd, marked a test room (P4, P10).
"""
import asyncio
import ast
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402
from seat_acceptance import call, room_settings, say  # noqa: E402
from test_room_channel import _helper  # noqa: E402
from xenteck import room_channel as room  # noqa: E402
from xenteck import solid_git  # noqa: E402
from xenteck.cli import build_runtime  # noqa: E402
from xenteck.governance import GovernanceHeld  # noqa: E402
from xenteck.repository import Repository, RepositoryError  # noqa: E402
from xenteck.seat_git import SEED, SeatGit  # noqa: E402
from xenteck.shell_tool import NAME as SHELL_RUN  # noqa: E402
from xenteck.solid_git import MODULES, SERVED, TOOLS, WRITES, SolidGit, bundle, raised  # noqa: E402
from xenteck.workspace import Workspace  # noqa: E402

PASS = ("Solid Git: the room's workspace was seeded from the bench's checkout as a Git bundle; the seat read "
        "history, made its own worktree, committed on its seat branch and opened a pull request on the bench's "
        "local forge, with Git run on the room as the room's account; the seat branch came back as a bundle that "
        "the bench's trusted Git checked object by object and fetched without forcing; the bench's checkout and "
        "the room's seeded checkout are unchanged.")
GIT = shutil.which("git")
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
       "GIT_AUTHOR_NAME": "probe", "GIT_AUTHOR_EMAIL": "probe@example.invalid", "GIT_COMMITTER_NAME": "probe",
       "GIT_COMMITTER_EMAIL": "probe@example.invalid", "GIT_AUTHOR_DATE": "1700000000 +0000",
       "GIT_COMMITTER_DATE": "1700000000 +0000"}


def git(*args, cwd=None, data=None):
    return subprocess.run([GIT, *args], cwd=cwd, env=ENV, input=data, capture_output=True, check=True).stdout


def repository(path):
    path.mkdir(parents=True)
    (path / "README.md").write_text("probe repository\n")
    git("init", "-q", "-b", "main", cwd=path)
    git("add", "README.md", cwd=path)
    git("commit", "-q", "-m", "start", cwd=path)
    return path


def snapshot(root, skip=None):
    """Every entry under root (mode, size, mtime, bytes); skip names a top-level folder left out,
    such as .git, whose index plain `git status` may refresh."""
    found = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        if skip and Path(folder) == Path(root):
            dirs[:] = [name for name in dirs if name != skip]
        for name in dirs + files:
            path = Path(folder) / name
            meta = path.lstat()
            found[str(path.relative_to(root))] = (meta.st_mode, meta.st_size, meta.st_mtime_ns,
                                                  path.read_bytes() if path.is_file() else None)
    return found


def seat_clone(root, change="seat change\n"):
    """A room-side worktree as SeatGit.worktree makes it: a clone with origin/main and seat/probe."""
    source = repository(root / "source")
    clone = root / "clone"
    git("clone", "-q", "--single-branch", "--", str(source), str(clone))
    git("switch", "-q", "--create", "seat/probe", cwd=clone)
    (clone / "feature.txt").write_text(change)
    git("add", "feature.txt", cwd=clone)
    git("commit", "-q", "-m", "Add the probe feature", cwd=clone)
    return clone


def export(clone, *refs):
    refs = refs or ("refs/remotes/origin/main", "refs/heads/seat/probe")
    oid = git("rev-parse", "refs/heads/seat/probe", cwd=clone).decode().strip()
    data = git("bundle", "create", "--quiet", "-", *refs, cwd=clone)
    return {"base": "main", "commit": oid, "bundle": base64.b64encode(data).decode()}


@unittest.skipUnless(GIT, "needs Git")
class SolidGitWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-git-"))
        self.addCleanup(shutil.rmtree, self.root)
        keys = self.root / "keys"
        keys.mkdir(mode=0o700)
        known, identity = keys / "known-host", keys / "client"
        known.write_text("[127.0.0.1]:1 ssh-ed25519 AAAA\n")
        identity.write_text("not a key\n")
        identity.chmod(0o600)
        self.settings = keys / "room.json"
        self.settings.write_text(json.dumps({"host": "127.0.0.1", "port": 1, "user": "room", "known_hosts": str(known),
                                             "identity": str(identity), "test_room": True}))
        self.settings.chmod(0o600)
        self.work = repository(self.root / "work")
        self.forge = self.root / "forge"
        self.forge.mkdir(mode=0o700)

    def solid(self):
        _, engine = build_runtime(self.root / "solid.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings), git_executable=GIT, seat_forge=self.forge)
        return engine.broker.specs

    def test_the_room_serves_the_light_git_tools_with_the_same_names_fields_scopes_and_risks(self):
        ws = Workspace(self.work)
        light = {spec.name: spec for spec in [*Repository(ws, GIT).specs(), *SeatGit(ws, GIT, forge=self.forge).specs()]}
        self.assertEqual(set(light), set(SERVED), "every light Git tool has a room version, and no other")
        solid = self.solid()
        for name, one in light.items():
            other = solid[name]
            with self.subTest(name):
                self.assertEqual((one.description, one.fields, one.types, one.optional, one.scope, one.risk),
                                 (other.description, other.fields, other.types, other.optional, other.scope,
                                  other.risk))
                self.assertEqual(other.timeout, one.timeout + solid_git.ROOM_SECONDS)
                self.assertIsNot(other.handler, one.handler)
        self.assertEqual(SERVED - TOOLS, {"forge.pull_request"})
        self.assertTrue(WRITES < TOOLS)

    def test_the_code_sent_to_the_room_is_the_light_rooms_own_and_standard_library_only(self):
        sent = bundle()
        self.assertEqual(tuple(sent), MODULES)
        package = Path(solid_git.__file__).parent
        for name, source in sent.items():
            with self.subTest(name):
                self.assertEqual(source, (package / f"{name}.py").read_text(encoding="utf-8"))
                tree = ast.parse(source)
                # repository.main() (the operator's own command line, never run on the room) imports
                # more of the package; every other relative import must be sent.
                operator = {id(node) for main in tree.body if isinstance(main, ast.FunctionDef) and main.name == "main"
                            for node in ast.walk(main)}
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.level:
                        if id(node) not in operator:
                            self.assertIn(node.module, MODULES, f"{name} imports .{node.module}, which is not sent")
                    elif isinstance(node, (ast.Import, ast.ImportFrom)):
                        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module]
                        for imported in names:
                            self.assertIn(imported.split(".")[0], sys.stdlib_module_names, f"{name}: {imported}")
        request = zlib.compress(json.dumps({"modules": sent, "tool": "git.history", "args": {}, "readonly": [],
                                            "git": solid_git.ROOM_GIT}).encode(), 6)
        self.assertLess(len(request), room.FILES_BYTES // 8, "the Git modules fit the request with room to spare")

    def test_an_unreachable_room_changes_nothing_on_the_bench_and_leaves_nothing_unknown(self):
        solid = self.solid()
        before, forge = snapshot(self.work), snapshot(self.forge)
        for name in sorted(SERVED):
            spec = solid[name]
            args = {field: "probe" if field == "name" else "README.md" if field == "path" else "text"
                    for field in spec.fields}
            with self.subTest(name), self.assertRaises(room.RoomUnavailable) as caught:
                asyncio.run(spec.handler(**args))
            self.assertNotIsInstance(caught.exception, room.RoomUnconfirmed, "nothing was sent, so nothing is unknown")
        self.assertEqual(snapshot(self.work), before)
        self.assertEqual(snapshot(self.forge), forge)

    def channel(self, answer):
        channel = room.RoomChannel(room.RoomSettings.load(self.settings))
        sent = []

        async def check():
            return {}

        async def files(tool, args, modules, readonly=(), *, seconds=60, git=None, reply_bytes=0):
            sent.append((tool, git))
            if isinstance(answer, BaseException):
                raise answer
            return answer
        channel.check, channel.files = check, files
        return channel, sent

    def served(self, channel):
        ws = Workspace(self.work)
        bench = SeatGit(ws, GIT, forge=self.forge)
        return {spec.name: spec for spec in SolidGit(channel, bench).serve([*Repository(ws, GIT).specs(),
                                                                             *bench.specs()])}

    def test_a_git_change_whose_answer_never_came_is_outcome_unknown_and_a_read_is_not(self):
        channel, sent = self.channel(room.RoomUnavailable("the room did not answer in time"))
        served = self.served(channel)
        for name in WRITES:
            with self.subTest(name), self.assertRaises(room.RoomUnconfirmed) as caught:
                asyncio.run(served[name].handler(name="probe", message="m"))
            self.assertTrue(caught.exception.outcome_unknown)
        for name, args in (("git.history", {}), ("forge.pull_request", {"name": "probe", "title": "t"})):
            with self.subTest(name), self.assertRaises(room.RoomUnavailable) as caught:
                asyncio.run(served[name].handler(**args))
            self.assertFalse(getattr(caught.exception, "outcome_unknown", False))
        self.assertEqual({git for _, git in sent}, {solid_git.ROOM_GIT}, "every call names the room's own Git")
        self.assertIn(("git.export", solid_git.ROOM_GIT), sent, "a pull request asks the room for the branch")
        channel, _ = self.channel(room.RoomRefused("the room's host key is not the pinned key"))
        with self.assertRaises(room.RoomRefused):  # refused before anything ran: a known outcome
            asyncio.run(self.served(channel)["git.commit"].handler(name="probe", message="m"))

    def test_the_hold_is_checked_before_a_call_is_sent_and_refusals_come_back_by_class(self):
        channel, sent = self.channel({"result": {"commits": []}})
        served = self.served(channel)
        with mock.patch.object(solid_git, "check_connector", side_effect=GovernanceHeld("hold in effect")):
            for name, args in (("git.commit", {"name": "probe", "message": "m"}), ("git.history", {}),
                               ("forge.pull_request", {"name": "probe", "title": "t"})):
                with self.subTest(name), self.assertRaises(GovernanceHeld):
                    asyncio.run(served[name].handler(**args))
        self.assertEqual(sent, [], "nothing was sent while held")
        self.assertEqual(asyncio.run(served["git.history"].handler()), {"commits": []})
        for name, kind in (("RepositoryError", RepositoryError), ("ValueError", ValueError),
                           ("GovernanceHeld", room.RoomError), ("TaskCancelled", room.RoomError)):
            with self.subTest(name):
                self.assertIs(type(raised(name, "because")), kind)
                channel, _ = self.channel({"raised": name, "message": "because"})
                with self.assertRaises(kind):
                    asyncio.run(self.served(channel)["git.history"].handler())
        self.assertNotIsInstance(raised("GovernanceHeld", "x"), GovernanceHeld)
        channel, sent = self.channel({"result": {}})
        with self.assertRaises(ValueError):  # the title is checked on the bench before the room is asked
            asyncio.run(self.served(channel)["forge.pull_request"].handler(name="probe", title=""))
        self.assertEqual(sent, [])


@unittest.skipUnless(GIT, "needs Git")
class ForgeFromBundle(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-forge-bundle-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.work = repository(self.root / "work")
        self.forge = self.root / "forge"
        self.forge.mkdir(mode=0o700)
        self.bench = SeatGit(Workspace(self.work), GIT, forge=self.forge)
        self.clone = seat_clone(self.root / "room")

    def land(self, sent, name="probe"):
        return asyncio.run(self.bench.pull_request_bundle(name, "probe", "", sent))

    def forge_state(self):
        bare = self.forge / "repo.git"
        refs = git("--git-dir", str(bare), "for-each-ref", "--format=%(objectname) %(refname)") if bare.exists() else b""
        pulls = sorted(p.name for p in (self.forge / "pulls").iterdir()) if (self.forge / "pulls").exists() else []
        return refs, pulls

    def test_the_seat_branch_the_room_named_lands_with_its_base_and_one_request(self):
        sent = export(self.clone)
        result = self.land(sent)
        self.assertEqual(result, {"number": 1, "head": "seat/probe", "base": "main", "commit": sent["commit"],
                                  "where": "the operator's local forge (not GitHub)"})
        bare = self.forge / "repo.git"
        self.assertEqual(git("--git-dir", str(bare), "show", "seat/probe:feature.txt"), b"seat change\n")
        self.assertEqual(git("--git-dir", str(bare), "rev-parse", "main").strip(),
                         git("rev-parse", "refs/remotes/origin/main", cwd=self.clone).strip())
        record = json.loads((self.forge / "pulls" / "1.json").read_text())
        self.assertEqual((record["head"], record["base"], record["commit"]), ("seat/probe", "main", sent["commit"]))
        self.assertEqual([p.name for p in self.forge.iterdir() if p.name.startswith(".incoming-")], [],
                         "the received bundle does not stay")

    def test_trusted_git_starts_no_housekeeping_that_outlives_the_call(self):
        """Git 2.56 on the CI runner detached `git maintenance` after the forge's fetch, which
        changed objects/pack while the test's folder was being removed (PR run 49959248893)."""
        started = []
        real = asyncio.create_subprocess_exec

        async def spy(*argv, **kwargs):
            started.append(argv)
            return await real(*argv, **kwargs)
        with mock.patch("asyncio.create_subprocess_exec", spy):
            self.land(export(self.clone))
        self.assertTrue(started)
        for argv in started:
            with self.subTest(argv[-3:]):
                for option in ("maintenance.auto=false", "gc.auto=0", "receive.autogc=false"):
                    self.assertIn(option, argv)

    def test_anything_but_exactly_the_named_branch_and_its_base_is_refused_and_the_forge_is_unchanged(self):
        self.land(export(self.clone))  # the forge now holds main and seat/probe
        before = self.forge_state()
        good = export(self.clone)
        other = git("rev-parse", "HEAD~1", cwd=self.clone).decode().strip()
        git("branch", "extra", cwd=self.clone)
        # A commit whose committer has no email: fsck refuses it, Git's own walk does not.
        tree = git("rev-parse", "HEAD^{tree}", cwd=self.clone).decode().strip()
        broken = git("hash-object", "--literally", "-t", "commit", "-w", "--stdin", cwd=self.clone,
                     data=f"tree {tree}\nparent {good['commit']}\nauthor seat <seat@x.invalid> 1700000000 +0000\n"
                          f"committer seat 1700000000 +0000\n\nbroken\n".encode()).decode().strip()
        git("update-ref", "refs/heads/seat/broken", broken, cwd=self.clone)
        broken_bundle = git("bundle", "create", "--quiet", "-", "refs/remotes/origin/main", "refs/heads/seat/broken",
                            cwd=self.clone)
        # A seat branch that rewrites the base the forge already holds: never forced.
        rewrite = self.root / "rewrite"
        git("clone", "-q", "--single-branch", "--", str(self.clone), str(rewrite))
        git("checkout", "-q", "--orphan", "fresh", cwd=rewrite)
        (rewrite / "README.md").write_text("another history\n")
        git("add", "README.md", cwd=rewrite)
        git("commit", "-q", "-m", "another root", cwd=rewrite)
        git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=rewrite)
        git("update-ref", "refs/heads/seat/probe", "HEAD", cwd=rewrite)
        rewritten = export(rewrite)
        cases = {
            "another commit than the room named": good | {"commit": other},
            "an extra ref": good | {"bundle": base64.b64encode(git(
                "bundle", "create", "--quiet", "-", "refs/remotes/origin/main", "refs/heads/seat/probe",
                "refs/heads/extra", cwd=self.clone)).decode()},
            "no base": good | {"bundle": base64.b64encode(git(
                "bundle", "create", "--quiet", "-", "refs/heads/seat/probe", cwd=self.clone)).decode()},
            "a base name with ..": good | {"base": "main/../x"},
            "a base the bundle does not hold": good | {"base": "trunk"},
            "bytes that are not a bundle": good | {"bundle": base64.b64encode(b"# v2 git bundle\nnonsense\n").decode()},
            "not base64": good | {"bundle": "!!"},
            "too large": good | {"bundle": "A" * ((solid_git.MAX_BUNDLE + 2) // 3 * 4 + 4)},
            "another field": good | {"hooks": "x"},
            "a corrupt object (fsck)": {"base": "main", "commit": broken,
                                        "bundle": base64.b64encode(broken_bundle).decode()},
            "a rewrite of the forge's history": rewritten,
        }
        for case, sent in cases.items():
            name = "broken" if case.startswith("a corrupt") else "probe"
            with self.subTest(case), self.assertRaises((RepositoryError, ValueError)):
                self.land(sent, name)
            self.assertEqual(self.forge_state(), before, case)


@unittest.skipUnless(Path("/usr/bin/python3").is_file() and Path(solid_git.ROOM_GIT).is_file(),
                     "the room helper runs under /usr/bin/python3 with Git at /usr/bin/git")
class GitHelperOnThisAccount(unittest.TestCase):
    """The helper's files operation with Git, started as a child of this test with a private HOME."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="xt-room-git-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.space = self.home / "workspace"

    def files(self, tool, args, modules=None, git=solid_git.ROOM_GIT, workspace="workspace"):
        body = {"modules": bundle() if modules is None else modules, "tool": tool, "args": args, "readonly": []}
        if git is not None:
            body["git"] = git
        payload = zlib.compress(json.dumps(body).encode())
        code, reply, err = _helper(self.home, "files", workspace, str(len(payload)), payload=payload)
        return code, reply, err

    def seed(self):
        bench = repository(self.home.parent / (self.home.name + "-bench"))
        self.addCleanup(shutil.rmtree, bench, True)
        self.space.mkdir(exist_ok=True)
        (self.space / SEED).write_bytes(git("bundle", "create", "--quiet", "-", "refs/heads/main", cwd=bench))
        code, reply, err = self.files("git.seed", {"bundle": SEED})
        self.assertEqual(code, 0, err)
        return bench, reply

    def test_seeding_then_the_light_rooms_git_tools_run_in_the_rooms_workspace(self):
        bench, reply = self.seed()
        head = git("rev-parse", "HEAD", cwd=bench).decode().strip()
        self.assertEqual(reply, {"result": {"branch": "main", "commit": head}})
        self.assertEqual(sorted(os.listdir(self.space)), [".git", "README.md"], "the bundle is gone after seeding")
        code, reply, _ = self.files("git.history", {})
        self.assertEqual((code, [c["commit"] for c in reply["result"]["commits"]]), (0, [head]))
        code, reply, _ = self.files("git.tracked", {})
        self.assertEqual(reply["result"]["paths"], ["README.md"])
        code, reply, _ = self.files("git.worktree", {"name": "probe"})
        self.assertEqual((code, reply["result"]["branch"], reply["result"]["base"]), (0, "seat/probe", "main"))
        (self.space / ".worktrees/probe/feature.txt").write_text("seat change\n")
        code, reply, _ = self.files("git.commit", {"name": "probe", "message": "Add the probe feature"})
        self.assertEqual((code, reply["result"]["files"]), (0, 1))
        commit = reply["result"]["commit"]
        code, reply, _ = self.files("git.export", {"name": "probe"})
        self.assertEqual((code, reply["result"]["base"], reply["result"]["commit"]), (0, "main", commit))
        heads = self.home / "export.bundle"
        heads.write_bytes(base64.b64decode(reply["result"]["bundle"]))
        listed = sorted(line.split()[1] for line in git("bundle", "list-heads", str(heads)).decode().splitlines())
        self.assertEqual(listed, ["refs/heads/seat/probe", "refs/remotes/origin/main"])
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.space).decode().strip(), head,
                         "the seeded checkout stays where it was")

    def test_the_light_rooms_git_rules_hold_on_the_room(self):
        code, reply, err = self.files("git.history", {})  # nothing seeded yet
        self.assertEqual(code, 0, err)
        self.assertIn(reply["raised"], ("RepositoryError", "FileNotFoundError"))
        self.seed()
        code, reply, _ = self.files("git.seed", {"bundle": SEED})
        self.assertEqual((code, reply["raised"]), (0, "ValueError"), "a workspace that is not empty is never seeded")
        with open(self.space / ".git" / "config", "a") as config:  # what a tampering shell could add
            config.write("[core]\n\thooksPath = /tmp\n")
        code, reply, _ = self.files("git.history", {})
        self.assertEqual((code, reply["raised"]), (0, "RepositoryError"))
        self.assertIn("allowlist", reply["message"])
        code, reply, _ = self.files("git.worktree", {"name": "../escape"})
        self.assertEqual((code, reply["raised"]), (0, "ValueError"))

    def test_a_git_request_the_helper_cannot_use_is_refused_before_any_tool_runs(self):
        files_only = {name: source for name, source in bundle().items() if name not in ("repository", "seat_git")}
        code, reply, _ = self.files("git.history", {}, modules=files_only)
        self.assertEqual((code, reply), (3, {"error": "invalid room request"}))
        code, reply, _ = self.files("git.history", {}, git=None)
        self.assertEqual((code, reply), (3, {"error": "no such file tool"}), "without Git, no Git tool")
        code, reply, _ = self.files("git.history", {}, git="/nowhere/git")
        self.assertEqual((code, reply), (3, {"error": "the room has no Git at /nowhere/git"}))
        code, reply, _ = self.files("git.history", {}, git="git")
        self.assertEqual((code, reply), (3, {"error": "invalid room request"}))
        code, reply, _ = self.files("shell.run", {"command": "true"})
        self.assertEqual((code, reply), (3, {"error": "no such file tool"}))


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RealSolidGit(unittest.TestCase):
    def test_solid_git_pass_line(self):
        uid = int(os.environ["XENTECK_TEST_ROOM_UID"])
        self.assertNotEqual(uid, os.getuid())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.chmod(root, 0o700)
            folder = "git-" + os.urandom(4).hex()
            settings = room_settings(root / "private", folder + "/work")
            rig = seat_acceptance.Rig(root, governance=seat_acceptance.Ed25519PrivateKey is not None,
                                      seat_room=str(settings))
            try:
                asyncio.run(self.run_git(rig, uid))
            finally:
                rig.close()
                asyncio.run(rig.leave_room())

    async def run_git(self, rig, uid):
        bench_before, forge_before = snapshot(rig.work, skip=".git"), snapshot(rig.root / "forge")
        head = subprocess.run(["git", "-C", str(rig.work), "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        await rig.enter()
        before = await rig.checkout()
        self.assertEqual(before[1].split()[0], head, "the room's checkout is the bench's branch")
        script = [
            call("git.history"),
            call("git.worktree", name="probe"),
            call("file.write", path=".worktrees/probe/feature.txt", text="seat change\n"),
            call("git.commit", name="probe", message="Add the probe feature"),
            call("forge.pull_request", name="probe", title="probe", body="from the solid room"),
            call(SHELL_RUN, command="stat -c %u .git .worktrees/probe/.git; git -C .worktrees/probe log -1 "
                                    "--format=%an%n%H seat/probe"),
        ]
        task, row = await rig.run("work with Git in the room",
                                  {turn: [event] for turn, event in enumerate(script)} | {len(script): [say("done")]})
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual(rig.refusals(task), [])
        results = rig.results(task)
        self.assertEqual([r["name"] for r in results], [event.call.name for event in script])
        self.assertEqual([r["status"] for r in results], ["ok"] * len(script), results)
        shown = [json.loads(r["content"]) for r in results]
        self.assertEqual(shown[0]["commits"][0]["commit"], head)
        self.assertEqual((shown[1]["branch"], shown[1]["base"]), ("seat/probe", "main"))
        commit = shown[3]["commit"]
        self.assertEqual(shown[4], {"number": 1, "head": "seat/probe", "base": "main", "commit": commit,
                                    "where": "the operator's local forge (not GitHub)"})
        ran = shown[5]
        self.assertEqual(ran["exit_code"], 0, ran)
        self.assertEqual(ran["output"].split(), [str(uid), str(uid), "XenTeck", "seat", commit],
                         "Git ran on the room as the room's account, with the seat's fixed identity")
        forge = rig.root / "forge"
        self.assertEqual(subprocess.run(["git", "--git-dir", str(forge / "repo.git"), "show",
                                         "seat/probe:feature.txt"], capture_output=True, text=True).stdout,
                         "seat change\n")
        self.assertEqual(json.loads((forge / "pulls" / "1.json").read_text())["commit"], commit)
        self.assertEqual(await rig.show(".worktrees/probe", "seat/probe:feature.txt"), "seat change\n")
        self.assertEqual(await rig.checkout(), before, "the bench's and the room's checkouts are unchanged")
        self.assertEqual(snapshot(rig.work, skip=".git"), bench_before, "nothing was written in the bench's workspace")
        self.assertNotEqual(snapshot(forge), forge_before)
        self.assertEqual(rig.launches(), [], "no container ran")
        self.assertTrue(rig.gate is None or seat_acceptance.hold_record(rig.gate)[0], "every call held a lease")
        print(PASS)


if __name__ == "__main__":
    unittest.main()
