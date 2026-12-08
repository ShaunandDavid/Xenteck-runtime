"""Read-only pages of one exact private canonical Git review."""
from dataclasses import dataclass
import os

from .checkout import _destination, _SHA256, _verified_content
from .document_capture import _private, _stable_root, _unchanged
from .local_paths import _file_stamp, _path, _root
from .repository import RepositoryError

PAGE = 384


@dataclass(frozen=True)
class ReviewSelection:
    artifact: str
    sha256: str

    def __post_init__(self):
        path = _path(self.artifact)
        if path.suffix != ".json" or not _SHA256.fullmatch(self.sha256):
            raise ValueError("Select an absolute private review .json and its exact SHA-256.")


async def inspect(repo, selection, *, path=None, offset=0):
    """Reconcile the original checkout on each explicit metadata or page request."""
    if type(offset) is not int or offset < 0 or (path is None and offset) or offset % PAGE:
        raise ValueError("Select a reported review page boundary.")
    target = _destination(repo, selection.artifact)
    if repo.workspace.identity() != repo.identity:
        raise RepositoryError("original checkout changed")
    gitdir = repo._gitdir_identity()
    with _root(target.parent) as folder:
        if not _private(os.fstat(folder)):
            raise ValueError("Use an operator-private review directory.")
        stamp = _file_stamp(os.stat(target.name, dir_fd=folder, follow_symlinks=False))
        review, _ = await _verified_content(repo, str(target), selection.sha256, require_private=True)
        with _root(target.parent) as current:
            _stable_root(folder, current)
            _unchanged(current, target.name, stamp)
        if repo.workspace.identity() != repo.identity or repo._gitdir_identity() != gitdir:
            raise RepositoryError("original checkout changed")
    rows = review["changes"]
    if path is None:
        return {"commit": review["commit"], "review_sha256": selection.sha256,
                "paths": [{"path": row["path"], "diff_codepoints": len(row["diff"])} for row in rows]}
    for row in rows:
        if row["path"] == path:
            diff = row["diff"]
            if offset >= len(diff):
                break
            end = min(offset + PAGE, len(diff))
            return {"path": path, "review_sha256": selection.sha256, "offset": offset, "end": end,
                    "total": len(diff), "next": end if end < len(diff) else None, "text": diff[offset:end]}
    raise RepositoryError("Selected path or page is absent from the reviewed changes.")
