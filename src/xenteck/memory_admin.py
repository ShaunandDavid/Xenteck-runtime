"""Local operator-only reference exports. Not a policy or import format."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from .private_artifact import publish

MAX_EXPORT_BYTES = 4 * 1024 * 1024


def export_notes(state, scope, destination, *, workspace_root, workspace_id):
    target = Path(destination).absolute()
    if target.resolve() != target or not target.parent.is_dir():
        raise ValueError("export requires a new non-alias path in an existing operator-owned directory")
    if workspace_root is not None and target.is_relative_to(workspace_root.resolve()):
        raise ValueError("memory export must sit outside the tool workspace")
    parent = target.parent.stat()
    if parent.st_uid != os.geteuid() or stat.S_IMODE(parent.st_mode) & 0o022:
        raise ValueError("memory export directory must be operator-owned and not writable by others")
    notes = state.export_notes(scope, workspace=workspace_id)
    data = (json.dumps({"version": 1, "scope": scope,
                        "namespace": "workspace" if workspace_id else "unbound", "notes": notes},
                       ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_EXPORT_BYTES:
        raise ValueError("memory export exceeds the byte limit; no file was created")
    try:
        publish(target, data)
    except FileExistsError:
        raise ValueError("memory export destination already exists") from None
    return {"count": len(notes), "sha256": sha256(data).hexdigest()}
