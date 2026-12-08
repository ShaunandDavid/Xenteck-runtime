"""Find and page exact literal sites in a bounded local source scan."""
from contextlib import closing
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import PurePosixPath
import re

from .local_paths import _stamp
from .source_discovery import _Scan, _directory, _walk_files
from .source_rank import LANGUAGE_SUFFIXES

_MAX_FILES = 96
_MAX_SITES = 4096
_MAX_PAGE = 20
_PAGE_BYTES = 23_000  # Leave room for envelope fields in a 24 KiB response.
_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)


def _encoded(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def matches(workspace, directory, literal, *, language=None, limit=12, after=0, expect=None):
    if (not isinstance(literal, str) or not 1 <= len(literal) <= 128
            or any(not char.isprintable() for char in literal)):
        raise ValueError("supply a nonempty printable literal of at most 128 characters")
    if language is not None and (not isinstance(language, str) or language not in LANGUAGE_SUFFIXES):
        raise ValueError("select a known source language family")
    if (type(limit) is not int or not 1 <= limit <= _MAX_PAGE
            or type(after) is not int or not 0 <= after <= _MAX_SITES):
        raise ValueError("select an exact page of 1 to 20 sites within the search budget")
    if ((after and expect is None)
            or (expect is not None and (not isinstance(expect, str) or not _PIN.fullmatch(expect)))):
        raise ValueError("reopening a noninitial page requires the exact search SHA-256")

    scope = workspace.identity()
    suffixes = LANGUAGE_SUFFIXES.get(language)
    digest = sha256()
    scan = _Scan("unused")
    files = unreadable = unavailable_dirs = found = byte_count = 0
    page, reasons = [], set()
    page_full = False

    def anchor(value):
        digest.update(_encoded(value) + b"\n")

    def unreadable_dir(path):
        nonlocal unavailable_dirs
        unavailable_dirs += 1
        anchor(["directory_unavailable", path])

    with _directory(workspace, directory) as (root, base):
        directory_id = _stamp(os.fstat(root))
        anchor(["source-matches/v1", scope, directory, directory_id, literal, language])
        with closing(_walk_files(scan, root, base, on_error=unreadable_dir)) as paths:
            for parent, name, path in paths:
                if suffixes is not None and PurePosixPath(name).suffix.casefold() not in suffixes:
                    continue
                if files == _MAX_FILES:
                    reasons.add("file_limit")
                    break
                files += 1
                try:
                    text = workspace._read(parent, name)
                    if "\0" in text:
                        raise ValueError("binary source")
                except (OSError, ValueError):
                    unreadable += 1
                    anchor(["file_unavailable", path])
                    continue
                checksum = sha256(text.encode("utf-8")).hexdigest()
                anchor(["file", path, checksum])
                if "site_limit" in reasons:
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    count = line.count(literal)
                    within = min(count, _MAX_SITES - found)
                    first = max(0, after - found)
                    if not page_full and first < within:
                        start = 0
                        for offset in range(min(within, first + limit - len(page))):
                            column = line.find(literal, start)
                            start = column + len(literal)
                            if offset < first:
                                continue
                            row = {"path": path, "sha256": checksum, "line": number, "column": column + 1}
                            size = len(_encoded(row)) + 10
                            if byte_count + size > _PAGE_BYTES:
                                page_full = True
                                break
                            page.append(row)
                            byte_count += size
                        page_full |= len(page) >= limit
                    found += within
                    if within != count:
                        reasons.add("site_limit")
                        break
        with _directory(workspace, directory) as (fresh, _):
            if _stamp(os.fstat(fresh)) != directory_id or workspace.identity() != scope:
                raise ValueError("search directory changed; start the search again")
    if scan.truncated:
        reasons.add("walk_limit")
    if unreadable or unavailable_dirs:
        reasons.add("unavailable_input")
    anchor([sorted(reasons), files, unreadable, unavailable_dirs, found])
    checksum = digest.hexdigest()
    if expect is not None and not compare_digest(checksum, expect):
        raise ValueError("source scan changed or selection does not match; start the search again")
    if after and after >= found:
        raise ValueError("page offset is outside the verified search sites")
    return {"mode": "literal_source_matches", "snapshot_sha256": checksum, "matches": page,
            "next_after": after + len(page) if after + len(page) < found else None,
            "visible_sites": found, "files_considered": files, "unreadable_files": unreadable,
            "unavailable_directories": unavailable_dirs, "incomplete_reasons": sorted(reasons)}
