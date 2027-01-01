"""Projects (src/xenteck/projects.py): separate rooms on one machine."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xenteck import projects  # noqa: E402
from xenteck.projects import MAIN, Projects, checked  # noqa: E402
from xenteck.tryout import folder, private_write  # noqa: E402


class ProjectRooms(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.config, self.home = folder(self.root / "config"), folder(self.root / "home")
        self.rooms = Projects(self.config, self.home, write=private_write, folder=folder)

    def test_names(self):
        self.assertEqual([checked(name) for name in ("", "Main", " main ", "Client A", "client_a", "x", "a" * 40)],
                         [MAIN, MAIN, MAIN, "client-a", "client-a", "x", "a" * 40])
        for bad in ("-a", "a" * 41, "a/b", "../x", "a.b", "é", ".", "a b!", None, 7):
            with self.subTest(bad), self.assertRaises(ValueError):
                checked(bad)

    def test_the_main_project_is_where_everything_already_was_and_a_named_one_is_apart(self):
        self.assertEqual(self.rooms.room(), self.home)          # nothing of the operator's moves
        self.assertEqual(self.rooms.room("client-a"), self.home / "projects" / "client-a")
        for part in projects.PARTS:                             # no part of one room is inside a part of another
            for other in projects.PARTS:
                self.assertFalse((self.rooms.room("client-a") / part).is_relative_to(self.home / other))
                self.assertFalse((self.home / other).is_relative_to(self.rooms.room("client-a") / part))
                self.assertFalse((self.rooms.room("client-a") / part).is_relative_to(self.rooms.room("client-b") / other))

    def test_choosing_makes_a_new_project_and_takes_effect_at_the_next_start(self):
        self.assertEqual(self.rooms.said(), {"current": MAIN, "next": MAIN, "names": [], "main": "Main"})
        said = self.rooms.choose("Client A")
        self.assertEqual(said, {"current": MAIN, "next": "client-a", "names": ["client-a"], "main": "Main"})  # open now: unchanged
        made = self.home / "projects" / "client-a"
        self.assertTrue(made.is_dir())
        self.assertEqual((made.stat().st_mode & 0o777, (self.config / "project").stat().st_mode & 0o777), (0o700, 0o600))
        self.assertEqual((self.config / "project").read_text(), "client-a\n")
        # The next start reads the same choice, and opens that room.
        later = Projects(self.config, self.home, write=private_write, folder=folder)
        later.current = later.chosen()
        self.assertEqual((later.current, later.room()), ("client-a", made))
        self.assertEqual(later.choose("main")["next"], MAIN)
        self.assertEqual((self.config / "project").read_text(), "\n")
        self.assertTrue(made.is_dir())  # going back to the main one deletes nothing

    def test_what_is_not_a_project_is_never_opened_as_one(self):
        root = folder(self.home / "projects")
        folder(root / "real")
        (root / "a-file").write_text("x")
        folder(root / "Not_A_Name")
        os.symlink("/etc", root / "linked")
        self.assertEqual(self.rooms.names(), ["real"])
        for written in ("linked", "gone", "../work", "Not_A_Name", "\x00", "real/../real"):
            (self.config / "project").write_text(written + "\n")
            self.assertEqual(self.rooms.chosen(), MAIN, written)  # a choice that is no project here opens the main one
        (self.config / "project").write_text("real\n")
        self.assertEqual(self.rooms.chosen(), "real")
        with self.assertRaises(ValueError):
            self.rooms.choose("../escape")
        self.assertFalse((self.home / "escape").exists())
        # A window started with no way to keep the choice says so and changes nothing.
        with self.assertRaisesRegex(ValueError, "cannot change its project"):
            Projects(self.config, self.home).choose("real")
        # A projects folder that is a link makes no project.
        os.rename(root, self.home / "moved")
        os.symlink(self.home / "moved", root)
        self.assertEqual(self.rooms.names(), [])
        with self.assertRaisesRegex(ValueError, "is a link"):
            self.rooms.choose("new-one")
        print("Projects: the main one is where everything already was, a named one has folders of its own, and a link or a "
              "wrong name is never opened as a project")


class ProjectStart(unittest.TestCase):
    def test_the_terminal_of_a_project_is_given_that_projects_own_home_and_tmp(self):
        """What the start hands the terminal: the project's own kept home and /tmp. What is the operator's own
        (the skills he kept, his preferences) is the same folder for every project."""
        from unittest import mock
        from xenteck import tryout

        async def no_search(origin):
            return False
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        config, home = folder(root / "config"), folder(root / "home")
        image = {"shell_image": "sha256:" + "a" * 64, "shell_seconds": 1_800}
        with mock.patch.object(tryout, "terminal", lambda config: (dict(image), None)), \
                mock.patch.object(tryout, "_searches", no_search), mock.patch.object(tryout, "runs_models", lambda: False):
            main, _, _ = tryout.prepare(config, home)
            room = folder(Projects(config, home, "client-a").room())
            apart, can, _ = tryout.prepare(config, home, room=room)
        self.assertEqual((main["shell_home"], main["shell_tmp"]), (str(home / "home"), str(home / "tmp")))  # as it always was
        self.assertEqual((apart["shell_home"], apart["shell_tmp"]), (str(room / "home"), str(room / "tmp")))
        self.assertEqual(room, home / "projects" / "client-a")
        self.assertEqual(apart["own_skills"], main["own_skills"])
        self.assertEqual(apart["preferences"].path, main["preferences"].path)
        self.assertIn("terminal", can)
        for option in ("shell_home", "shell_tmp"):
            self.assertTrue(Path(apart[option]).is_dir())
            self.assertFalse(Path(apart[option]).is_relative_to(home / "home"))
            self.assertFalse(Path(apart[option]).is_relative_to(home / "work"))


if __name__ == "__main__":
    unittest.main()
