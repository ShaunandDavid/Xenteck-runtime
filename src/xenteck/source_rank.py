"""Rank lexical source matches without an index, network or embedding model."""

from contextlib import closing
from hashlib import sha256
from pathlib import PurePosixPath
import re

from .source_discovery import _MAX_FILES, _Scan, _directory, _walk_files

_WORD = re.compile(r"[^\W_]+")
_BOUNDARY = re.compile(
    r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])")
_SUFFIXES = frozenset(
    ".py .pyi .js .jsx .ts .tsx .mjs .cjs .rs .go .java .kt .cs .c .h .cc .cpp .hpp "
    ".rb .php .swift .sql .sh .ps1 .md .rst .txt .toml .yaml .yml .vue .svelte .html .css".split())
LANGUAGE_SUFFIXES = {
    "javascript": frozenset({".js", ".jsx", ".mjs", ".cjs"}),
    "typescript": frozenset({".ts", ".tsx", ".mts", ".cts"}),
    "python": frozenset({".py", ".pyi"}),
    "go": frozenset({".go"}),
    "rust": frozenset({".rs"}),
    "shell": frozenset({".sh"}),
    "powershell": frozenset({".ps1", ".psm1", ".psd1"}),
}
_SUFFIXES |= frozenset().union(*LANGUAGE_SUFFIXES.values())
_MAX_RESULTS = 8
_STOP = frozenset("a an and for how in of on or the to where which with".split())


def _tokens(text):
    for match in _WORD.finditer(text):
        offset = match.start()
        for piece in _BOUNDARY.split(match.group()):
            yield piece.casefold(), offset
            offset += len(piece)


def _terms(query):
    if not query or len(query) > 180 or any(not char.isprintable() for char in query):
        raise ValueError("supply a printable lexical query of at most 180 characters")
    words = {word for word, _ in _tokens(query) if word not in _STOP}
    if not 1 <= len(words) <= 8 or any(len(word) > 48 for word in words):
        raise ValueError("supply 1–8 distinct search terms of at most 48 characters")
    return words


def _match(text, terms):
    matches = set()
    first = None
    for word, offset in _tokens(text):
        if word in terms:
            if first is None:
                first = offset
            matches.add(word)
    return matches, first


def _best_line(path, content, terms):
    path_terms, _ = _match(str(PurePosixPath(path).with_suffix("")), terms)
    best = ((-len(path_terms), 0, path, 0),
            {"path": path, "line": None, "column": None, "text": "", "matched": sorted(path_terms)}) if path_terms else None
    for number, line in enumerate(content.splitlines(), 1):
        hits, first = _match(line, terms)
        if not hits:
            continue
        matched = hits | path_terms
        rank = (-len(matched), -len(hits), path, number)
        if best is None or rank < best[0]:
            start = max(0, first - 27)
            excerpt = "".join(c if c.isprintable() else " " for c in line[start:start + 114])
            best = (rank, {"path": path, "line": number, "column": first + 1,
                           "text": excerpt, "matched": sorted(matched)})
    return best


async def rank_source(workspace, directory, query, language=None):
    terms = _terms(query)
    scan = _Scan("matches", terms=sorted(terms), unreadable_files=0)
    suffixes = _SUFFIXES
    if language is not None:
        if language not in LANGUAGE_SUFFIXES:
            raise ValueError("select a source language: " + ", ".join(sorted(LANGUAGE_SUFFIXES)))
        suffixes = LANGUAGE_SUFFIXES[language]
        scan.extra["language"] = language
    candidates = []
    left = _MAX_FILES
    with _directory(workspace, directory) as (fd, base), closing(_walk_files(scan, fd, base)) as paths:
        for parent, name, path in paths:
            if PurePosixPath(name).suffix.casefold() not in suffixes:
                continue
            if not left:
                scan.truncated = True
                break
            left -= 1
            try:
                text = workspace._read(parent, name)
            except (OSError, ValueError):
                scan.extra["unreadable_files"] += 1
                continue
            if "\x00" in text:
                scan.extra["unreadable_files"] += 1
                continue
            if match := _best_line(path, text, terms):
                rank, item = match
                item["sha256"] = sha256(text.encode("utf-8")).hexdigest()
                candidates.append((rank, item))
    if len(candidates) > _MAX_RESULTS:
        scan.truncated = True
    for _, item in sorted(candidates, key=lambda candidate: candidate[0])[:_MAX_RESULTS]:
        if not scan.push(item):
            break
    return scan.report()
