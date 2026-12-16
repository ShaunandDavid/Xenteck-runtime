"""Enroll standalone trusted actuators in the same durable hold as the broker."""
import asyncio
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import field
from functools import wraps
import json
import os
from pathlib import Path
import sys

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


def recover_on_start(gate, stream=None):
    """Startup recovery for a governed worker, API or CLI process, before it takes work.

    Reports on stderr, one JSON line, only when recovery found a lease still recorded as
    running or could not run; a store with nothing running stays quiet.
    """
    if gate is None:
        return None
    from .governance_control import recover_at_start
    report = recover_at_start(gate)
    if report.get("recovery") or report.get("leases"):
        print(json.dumps({"governance_recovery": report}, ensure_ascii=True), file=stream or sys.stderr, flush=True)
    return report


_connector = ContextVar("active_connector_fence", default=None)


@contextmanager
def connector_scope(fence):
    """A nested MCP helper may borrow only this still-running dispatch task's lease."""
    token = _connector.set((fence, asyncio.current_task()))
    try:
        yield
    finally:
        fence.closed = True
        _connector.reset(token)


def _connector_fence():
    binding = _connector.get()
    if binding is None:
        return None
    fence, owner = binding
    if owner is not asyncio.current_task():
        raise GovernanceHeld("connector operation left its owning dispatch")
    fence.check()
    return fence


def check_connector():
    fence = _connector_fence()
    if fence is not None:
        fence.dispatched = True


def connector_operation(operation):
    """Carry one lease from transport startup through each nested protocol request."""
    @wraps(operation)
    async def guarded(*args, **kwargs):
        if _connector_fence() is not None:
            return await operation(*args, **kwargs)
        gate = selected_gate(None)
        return await run(gate, "connector", lambda _: operation(*args, **kwargs), explicit_dispatch=True)
    return guarded


def _peer_enrollment():
    gate = selected_gate(None)
    return (gate, gate.admit()) if gate is not None else None


def peer_enrollment_field():
    return field(init=False, compare=False, repr=False, default_factory=_peer_enrollment)


def peer_operation(operation):
    """Keep an enrolled peer bound to the generation in which it was selected."""
    @wraps(operation)
    async def guarded(peer, *args, **kwargs):
        launcher = selected_gate(None)
        binding = peer._enrollment
        if launcher is not None and (binding is None or launcher.enrollment() != binding[0].enrollment()):
            raise GovernanceHeld("select this peer under the current enrolled launcher")
        fence = _connector_fence()
        if binding is None:
            return await operation(peer, *args, **kwargs)
        gate, generation = binding
        if fence is not None:
            if not fence.matches(gate, generation):
                raise GovernanceHeld("peer selection differs from the calling execution lease")
            return await operation(peer, *args, **kwargs)
        return await run(gate, "connector", lambda _: operation(peer, *args, **kwargs),
                         generation=generation, explicit_dispatch=True)
    return guarded


def connector_handler(gate, handler):
    """An enrolled server owns its inbound lease independently of its client."""

    @wraps(handler)
    async def guarded(*args, **kwargs):
        if gate is not None:
            return await run(gate, "connector", lambda _: handler(*args, **kwargs), explicit_dispatch=True)
        token = _connector.set(None)
        try:
            return await handler(*args, **kwargs)
        finally:
            _connector.reset(token)
    return guarded


class Fence:
    def __init__(self, gate, lease):
        self._gate, self._lease = gate, lease
        self.verified_local_cleanup = False
        self.closed = False
        self.dispatched = False

    def matches(self, gate, generation):
        gate.admit(generation)
        return generation == self._lease.generation and self._gate.enrollment() == gate.enrollment()

    def check(self):
        if self.closed:
            raise GovernanceHeld("execution lease has ended")
        self._gate.admit(self._lease.generation)

    def local_action(self):
        """Serialize a short nonblocking local mutation with a hold transaction."""
        if self.closed:
            raise GovernanceHeld("execution lease has ended")
        return self._gate.admission(self._lease.generation)

    def local_cleanup_confirmed(self):
        """Trusted adapter callback only after verifying absence at its bound endpoint."""
        self.verified_local_cleanup = True


async def run(gate, lane, invoke, *, generation=None, explicit_dispatch=False):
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
        try:
            with connector_scope(fence) if lane == "connector" else nullcontext():
                return await invoke(fence)
        finally:
            fence.closed = True

    task = asyncio.create_task(dispatch())
    try:
        while True:
            settled, _ = await asyncio.wait({task}, timeout=0.05)
            gate.admit(lease.generation)
            if settled:
                result = task.result()
                known = True
                return result
    finally:
        # A connector operation that returned or raised by itself was not interrupted, so its
        # local outcome is known even when it failed. A terminal action may leave a process
        # behind, so only its verified cleanup settles it. Either way finish() still returns
        # unverified when a hold committed while the lease was active.
        ended = lane != "terminal" and task.done() and not task.cancelled()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        cleanup = lane == "terminal" and fence.verified_local_cleanup
        effect = (fence.dispatched if explicit_dispatch else entered) and not cleanup
        status = gate.finish(lease, effect=effect, outcome_known=known or ended or not effect)
        if known and status != "finished":
            raise GovernanceHeld("operation crossed the hold boundary")
