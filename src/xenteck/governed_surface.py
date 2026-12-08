"""Enroll standalone trusted actuators in the same durable hold as the broker."""
import asyncio
import os
from pathlib import Path

from .governance import GovernanceHeld, load_governance


def add_options(parser, *, epoch=False):
    parser.add_argument("--governance-config", metavar="ABS_PRIVATE_FILE",
                        help="Use the service's enrolled hold coordinator")
    if epoch:
        parser.add_argument("--governance-generation", type=int, metavar="GENERATION",
                            help="Current open generation observed when approving this execution")


def selected_gate(path, *, outside=None):
    """Selection belongs to the trusted launcher, never arguments from a model."""
    inherited = os.environ.get("XENTECK_GOVERNANCE_CONFIG")
    if inherited is not None and (not inherited or path is not None and inherited != path):
        raise GovernanceHeld("cannot replace or drop the launcher's hold configuration")
    selected = inherited if inherited is not None else path
    if selected is None:
        return None
    if outside is not None and Path(selected).resolve().is_relative_to(Path(outside).resolve()):
        raise GovernanceHeld("hold configuration must be outside the execution workspace")
    gate = load_governance(selected)
    if outside is not None and gate.path.is_relative_to(Path(outside).resolve()):
        raise GovernanceHeld("hold state must be outside the execution workspace")
    return gate


class Fence:
    def __init__(self, gate, lease):
        self._gate, self._lease = gate, lease
        self.verified_local_cleanup = False

    def check(self):
        self._gate.admit(self._lease.generation)

    def local_cleanup_confirmed(self):
        """Trusted adapter callback only after verifying absence at its bound endpoint."""
        self.verified_local_cleanup = True


async def run(gate, lane, invoke, *, generation=None):
    """Close the caller on hold, without declaring an in-flight peer stopped."""
    if gate is None:
        if generation is not None:
            raise GovernanceHeld("a generation requires enrolled governance")
        return await invoke(None)
    if lane == "terminal" and (type(generation) is not int or not 0 <= generation < 2**62):
        raise GovernanceHeld("an enrolled terminal action requires its reviewed governance generation")
    lease = gate.begin(lane, generation=generation)
    fence = Fence(gate, lease)
    entered, known = False, False

    async def dispatch():
        nonlocal entered
        fence.check()
        entered = True
        return await invoke(fence)

    task = asyncio.create_task(dispatch())
    try:
        while True:
            settled, _ = await asyncio.wait({task}, timeout=0.05)
            fence.check()
            if settled:
                result = task.result()
                known = True
                return result
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        cleanup = lane == "terminal" and fence.verified_local_cleanup
        gate.finish(lease, effect=entered and not cleanup, outcome_known=known or not entered or cleanup)
