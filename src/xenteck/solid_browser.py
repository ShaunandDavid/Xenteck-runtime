"""The seat's browser in the solid room: Chromium runs on the room machine, never on the bench.

browser.open keeps the light room's name, fields, scope ("web:browse"), risk ("ask": the
operator approves every page and sees its exact URL) and result (P9 in docs/SOLID_ROOM.md). It is
the light room's SeatBrowser with one thing changed: where the browser process runs. In the
solid room, Chromium starts on the room as the room's ordinary account, in a new private profile
inside its job folder there, through room_channel.RoomChannel.browser (key-pinned SSH), and its
DevTools pipe is relayed over that SSH connection (P3, P4). The operator's --seat-browser names
the browser's absolute path ON THE ROOM; the bench never starts it.

Every rule about the page's traffic stays where it was, on the bench: the browser has no network
of its own (the same switches as the light room: every host name resolves to nothing, all
traffic goes to a proxy that does not exist, no WebRTC UDP around it), so every request the page
makes is paused and handed to the runtime, which fetches a GET on the approved page's own origin
itself from the address checked before the browser started, and refuses and lists everything
else, exactly as in the light room. The room's own network can stay closed: the browser needs
none, and it is not given the task's gateway (gateway.py), which is for the seat's shell.

The browser is a job on the room. When a page ends (read, refused, failed, timed out, cancelled
or held), the bench closes its side, the room kills the browser and every process it started and
removes its profile, and the bench then has the room confirm that no process of the job is left
(RoomChannel.stop_confirmed). When the room does not confirm that, the call raises
RoomUnconfirmed (outcome_unknown), so the engine leaves the lease unverified for signed review,
as it does for the solid shell. The hold is checked just before each start is sent
(governed_surface.check_connector) and before every request the runtime fetches for the page, as
in the light room. The room ends the browser by itself after the tool's time limit, so a bench
that goes away leaves nothing running there.

The time limit is the light one plus ROOM_SECONDS for the SSH round trips. Chromium's sandbox is
the room's business: the room account is never root (RoomChannel.check), so the bench's own
account does not matter here.
"""
import asyncio
from dataclasses import replace
import re

from .governed_surface import check_connector
from .room_channel import RoomChannel, RoomRefused, new_job_id
from .seat_browser import (
    ERRORS, FLAGS, SECONDS, STARTUP_MARKERS, BrowserError, SeatBrowser, _Pipe, _Silent, failure_sentence,
)
from .seat_web import resolve

ROOM_SECONDS = 30
LIFETIME = SECONDS + ROOM_SECONDS  # the room ends a browser this long after it started, whatever the bench does
_PATH = re.compile(r"/[A-Za-z0-9_./@+-]{1,4095}")


def room_browser_path(path):
    """The operator's --seat-browser in the solid room: an absolute path of plain characters on the room."""
    if not isinstance(path, str) or not _PATH.fullmatch(path) or ".." in path.split("/"):
        raise ValueError("--seat-browser in the solid room needs the absolute path of Chromium or Chrome on the room")
    return path


class SolidBrowser(SeatBrowser):
    def __init__(self, channel, binary, engine=None, *, resolver=resolve, transport=None):
        if not isinstance(channel, RoomChannel):
            raise ValueError("the solid room's browser needs a room channel")
        super().__init__(room_browser_path(binary), engine, resolver=resolver, transport=transport)
        self.channel = channel
        self.started = []  # each start, as the room reported it: {"job", "uid", "pid"} (evidence for tests)

    def spec(self):
        light = super().spec()
        return replace(light, timeout=light.timeout + ROOM_SECONDS)

    def _preflight(self):
        """Nothing to refuse on the bench: the browser never runs here, and the room is never root."""

    def _new_profile(self):
        return None  # each start gets a new private profile in its own job folder on the room

    def _drop_profile(self, profile):
        pass

    async def _launch(self, profile, seconds):
        """Start the browser on the room and wait up to `seconds` for its first answer, as the light
        room's _launch does. A failed start is ended on the room and confirmed there before it is
        raised as BrowserError, or _Silent for one that stayed silent and running."""
        await self.channel.check()
        check_connector()
        job = new_job_id()
        stream = pipe = None
        try:
            async with asyncio.timeout(seconds):
                stream = await self.channel.browser(job, self.binary, FLAGS, STARTUP_MARKERS, ERRORS, LIFETIME)
                facts = await stream.ready()
                if "error" in facts:
                    raise _Refused(facts["error"])
                pipe = _Pipe(stream.reader, stream.writer, stream)
                await pipe.call("Browser.getVersion")
        except BaseException as exc:
            if pipe is not None:
                pipe.close()
            if isinstance(exc, RoomRefused):  # the room refused the bench: nothing ran there
                if stream is not None:
                    stream.kill()
                raise
            end = await self._end(stream, job)
            if isinstance(exc, _Refused):
                raise BrowserError(str(exc)) from None
            if isinstance(exc, (BrowserError, TimeoutError)):
                end = end or {}
                marker = end.get("marker")
                text = STARTUP_MARKERS[marker] if type(marker) is int and 0 <= marker < len(STARTUP_MARKERS) else ""
                status = end.get("ended") if isinstance(exc, BrowserError) and type(end.get("ended")) is int else None
                sentence = failure_sentence(text, status=status, seconds=seconds,
                                            timed_out=isinstance(exc, TimeoutError))
                silent = failure_sentence("", timed_out=True, seconds=seconds)  # no known cause, no exit
                raise (_Silent if sentence == silent else BrowserError)(sentence) from None
            raise
        self.started.append({"job": job, "uid": facts["uid"], "pid": facts["pid"]})
        return stream, pipe

    async def _finish(self, stream, pipe, profile):
        """Close the page's browser on the room and have the room confirm no process of it is left."""
        async def close():
            if pipe is not None:
                try:
                    await asyncio.wait_for(pipe.call("Browser.close"), 1)
                except (BrowserError, TimeoutError, OSError):
                    pass
                pipe.close()
            if stream is not None:
                await self._confirm(stream, stream.job)

        await _to_the_end(close())

    async def _end(self, stream, job):
        """_confirm, run to the end even when the caller is cancelled (a hold), which is then re-raised."""
        return await _to_the_end(self._confirm(stream, job))

    async def _confirm(self, stream, job):
        """Close the bench's side, wait for the room's last word, then have the room stop the job and
        remove its folder. Raises RoomUnconfirmed when the room does not confirm that no process of
        it is left. Returns the room's end frame, or None."""
        end = await stream.finish() if stream is not None else None
        await self.channel.stop_confirmed(job)
        return end


async def _to_the_end(coroutine):
    """Run coroutine to its end even if the caller is cancelled meanwhile; then re-raise the cancel."""
    task = asyncio.ensure_future(coroutine)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


class _Refused(Exception):
    """The room refused to start the browser (its own sentence, e.g. no browser at that path)."""

