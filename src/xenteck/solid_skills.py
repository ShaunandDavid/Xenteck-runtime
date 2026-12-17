"""The seat's skills in the solid room: the project's skills are read on the room machine.

skill.list and skill.load keep the light room's names, fields, scope ("seat:skills"), risk and
results (P9 in docs/SOLID_ROOM.md). Skills live in two places, and in the solid room they are in
two machines:

- The project's skills/ folder is in the workspace, which is the room's. They are read there, as
  the room's ordinary account, by the light room's own skill code (local_skills.py and
  seat_skills.py, standard library only), sent with each call to the room helper's files
  operation the way solid_files.py sends the file tools (P3, P4). So a skill the seat wrote in its
  workspace is listed, and the same folders, links and oversized files are refused.
- The operator's private skills (--seat-skills) stay on the bench, outside any workspace, and are
  read there by the same code, as the seat's memory is: operator data the seat cannot change.

skill.list answers with the project's skills first, then the operator's, and names the same
collisions as the light room. A skill is reference text in both rooms: it runs nothing.

What the room answers is the room's word (SOLID_ROOM.md, "Not promised"): the bench parses it as
data. A refusal comes back as the light room's exception class (solid_files.raised); there is no
fallback to the bench's checkout. The hold is checked just before each call is sent. Each time
limit is the light one plus solid_files.ROOM_SECONDS.
"""
from dataclasses import replace

from .governed_surface import check_connector
from .room_channel import RoomChannel
from .seat_skills import LIST, LOAD, SeatSkills
from .solid_files import MODULES as FILE_MODULES, ROOM_SECONDS, bundle, raised

TOOLS = frozenset({LIST, LOAD})
MODULES = ("local_paths", "local_skills", "seat_skills")


class SolidSkills:
    def __init__(self, channel, light, readonly=()):
        """light: the seat's SeatSkills on the bench, whose operator skills stay here."""
        if not isinstance(channel, RoomChannel) or not isinstance(light, SeatSkills):
            raise ValueError("the solid room's skills need a room channel and the seat's skills")
        self.channel, self.light, self.readonly = channel, light, tuple(sorted(readonly))
        self.modules = bundle(FILE_MODULES + MODULES)
        self.seconds = {}

    def serve(self, specs):
        """The same list with skill.list and skill.load served across the two machines."""
        handlers = {LIST: self.list, LOAD: self.load}
        for spec in specs:
            if spec.name in TOOLS:
                self.seconds[spec.name] = spec.timeout + ROOM_SECONDS
        return [replace(spec, handler=handlers[spec.name], timeout=spec.timeout + ROOM_SECONDS)
                if spec.name in TOOLS else spec for spec in specs]

    async def _room(self, tool, args):
        await self.channel.check()
        check_connector()
        reply = await self.channel.files(tool, args, self.modules, self.readonly,
                                         seconds=int(self.seconds.get(tool, 60)))
        if "result" in reply:
            return reply["result"]
        raise raised(reply["raised"], reply["message"])

    async def list(self):
        project = await self._room(LIST, {})
        operator = self.light.render(self.light.index.list(["global"]))
        skills = list(project["skills"]) + operator["skills"]
        names = [item["id"].partition(":")[2] for item in skills]
        return {"skills": skills, "collisions": sorted({name for name in names if names.count(name) > 1}),
                "note": operator["note"]}

    async def load(self, skill):
        if isinstance(skill, str) and skill.startswith("project:"):
            return await self._room(LOAD, {"skill": skill})
        return await self.light.load(skill)
