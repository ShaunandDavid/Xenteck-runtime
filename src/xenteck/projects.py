"""Projects: separate rooms for separate work on one machine (the tryout version).

Both seats of 2026-12-31 wrote that every conversation shared one workspace and one kept terminal home, so a
model working on one job could read another job's files and leave a program behind for the next one to run.
A project is the wall between them. Each has its own four folders and nothing else of another's is mounted or
opened while it is the one in use:

    work    the workspace a model's file tools and terminal see
    home    the terminal's kept home (what it installed, its start files)
    tmp     the terminal's /tmp
    state   the record: its conversations, steps and notes

The room everything was in before there were projects is the main one, named "". Its folders are exactly where
they always were, so nothing of the operator's moves. A named project's folders are under projects/NAME.

Shared on purpose, because they are the operator's own and not a job's: his API keys, his preferences, the skills
he kept by hand, the models on this computer.

The wall is between projects, not inside one: conversations of one project still share its four folders.
The project is chosen when the window starts. Choosing another from the window takes effect at the next start.
"""
from pathlib import Path
import re

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}", re.ASCII)
MAIN = ""
MAIN_SHOWN = "Main"
FILE = "project"   # in the operator's private config folder: the project the window opens in next
PARTS = ("work", "home", "tmp", "state")
MOST = 200


def checked(name):
    """A project's name as it is kept: the main one's empty name, or lower-case letters, digits and hyphens."""
    if not isinstance(name, str):
        raise ValueError("give the project a name")
    name = name.strip().lower().replace(" ", "-").replace("_", "-")
    if name in {MAIN, MAIN_SHOWN.lower()}:
        return MAIN
    if not NAME.fullmatch(name):
        raise ValueError("a project's name is 1 to 40 lower-case letters, digits and hyphens, starting with a letter or digit")
    return name


class Projects:
    def __init__(self, config, home, current=MAIN, *, write=None, folder=None):
        self.config, self.home, self.current = Path(config), Path(home), checked(current)
        self._write = write
        self._folder = folder or (lambda path: (path.mkdir(mode=0o700, parents=True, exist_ok=True), path)[1])

    def room(self, name=None):
        """The folder a project's four parts are in. Only the main project's is the home folder itself."""
        name = self.current if name is None else checked(name)
        return self.home if name == MAIN else self.home / "projects" / name

    def names(self):
        """The named projects that exist here, by name. A link is not a project: it could point anywhere."""
        root = self.home / "projects"
        if root.is_symlink() or not root.is_dir():
            return []
        return sorted(entry.name for entry in root.iterdir()
                      if NAME.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink())[:MOST]

    def chosen(self):
        """The project the window opens in next: what the operator last chose, or the main one."""
        try:
            name = checked((self.config / FILE).read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return MAIN
        return name if name == MAIN or name in self.names() else MAIN

    def choose(self, name):
        """Make `name` the project of the next start, creating it if it is new. Nothing running changes."""
        name = checked(name)
        if self._write is None:
            raise ValueError("this window cannot change its project")
        if name != MAIN and name not in self.names():
            if len(self.names()) >= MOST:
                raise ValueError(f"there are already {MOST} projects here")
            root = self.home / "projects"
            if root.is_symlink():
                raise ValueError("the projects folder here is a link, so no project was made")
            self._folder(root)
            self._folder(root / name)
        self._write(self.config / FILE, name + "\n")
        return self.said()

    def said(self):
        return {"current": self.current, "next": self.chosen(), "names": self.names(), "main": MAIN_SHOWN}
