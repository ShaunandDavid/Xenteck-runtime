"""Explicit, scope-bound broker access to parse-only Python use candidates."""
from hashlib import sha256
import json

from .policy import ToolSpec
from .python_navigation import _directory_identity, python_uses
from .source_discovery import _directory

NAME = "python.uses"


def _binding(workspace, directory):
    try:
        before = workspace.identity()
        with _directory(workspace, directory) as (fd, _):
            member = _directory_identity(fd)
        if workspace.identity() != before:
            raise ValueError
        return before, member
    except (OSError, ValueError):
        raise ValueError("select an existing visible unlinked Python directory in the workspace") from None


def selected_use_spec(workspace, directory):
    if workspace is None:
        raise ValueError("Python use lookup requires an explicit workspace")
    binding = _binding(workspace, directory)
    scope_digest = sha256(json.dumps([*binding, directory], ensure_ascii=True,
                                      separators=(",", ":")).encode("ascii")).hexdigest()
    scope = "python:uses:" + scope_digest

    async def lookup(name):
        if _binding(workspace, directory) != binding:
            raise ValueError("selected Python directory changed")
        result = await python_uses(workspace, directory, name, expected_directory=binding[1])
        if _binding(workspace, directory) != binding:
            raise ValueError("selected Python directory changed")
        return result

    return ToolSpec(NAME, "Find unresolved Python name or attribute reads and calls in the operator-selected "
                          "directory; locations and source digests only", {"name": 100}, scope, "allow", lookup)
