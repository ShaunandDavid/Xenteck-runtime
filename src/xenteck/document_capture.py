"""Deliberate anonymous capture of one enrolled local plain-text document."""
import argparse
import asyncio
from hashlib import sha256
from io import BytesIO
from itertools import islice
import json
import os
import re
import stat
from uuid import uuid4

from .local_paths import _file_stamp, _path, _root, _stamp
from .openapi_connector import DIGEST, ORIGIN, _read_json

_MAX_TEXT = 32_768
_MAX_SOURCE = 1024
_MAX_SNAPSHOT = 6 * _MAX_TEXT + 1024
_MAX_CITE_LINES = 6
_MAX_CITE_LINE_BYTES = 1024
_MAX_CITE_OUTPUT_BYTES = 5120
_LINE = re.compile(r"[1-9][0-9]{0,4}", re.ASCII)
_ROUTE = re.compile(r"/docs/(?:[A-Za-z0-9_-]{1,30}/){0,5}[A-Za-z0-9_-]{1,40}(?:\.txt)?", re.ASCII)
_BASENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.json", re.ASCII)
_MEDIA = re.compile(r"text/plain(?:\s*;\s*charset\s*=\s*(?:utf-8|\"utf-8\"))?", re.IGNORECASE | re.ASCII)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class StaleCapture(ValueError):
    pass


class CaptureUnavailable(ValueError):
    pass


def _digest(raw):
    return sha256(raw).hexdigest()


def _is_digest(value):
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def _private(info):
    return info.st_uid == os.geteuid() and not info.st_mode & 0o077


def _read_at(fd, name, maximum):
    before = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if (not stat.S_ISREG(before.st_mode) or not _private(before) or before.st_nlink != 1
            or not 0 < before.st_size <= maximum):
        raise ValueError("invalid private document file")
    pin = _file_stamp(before)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        if _file_stamp(os.fstat(stream.fileno())) != pin:
            raise StaleCapture()
        raw = stream.read(maximum + 1)
        if len(raw) != before.st_size or _file_stamp(os.fstat(stream.fileno())) != pin:
            raise StaleCapture()
    if _file_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != pin:
        raise StaleCapture()
    return raw, pin


def _select(source, snapshot, source_pin):
    if (not isinstance(source, str) or not _BASENAME.fullmatch(source)
            or not isinstance(snapshot, str) or not _BASENAME.fullmatch(snapshot)
            or source == snapshot or not _is_digest(source_pin)):
        raise ValueError("invalid document capture selection")


def _source(raw, pin):
    if _digest(raw) != pin:
        raise StaleCapture()
    config = _read_json(raw)
    if (type(config) is not dict or set(config) != {"version", "origin", "route", "body_sha256"}
            or type(config["version"]) is not int or config["version"] != 1):
        raise ValueError("unsupported document enrollment")
    origin, route, body = config["origin"], config["route"], config["body_sha256"]
    match = ORIGIN.fullmatch(origin) if isinstance(origin, str) else None
    if not match or int(match[1]) > 65535 or not isinstance(route, str) or not _ROUTE.fullmatch(route) or not _is_digest(body):
        raise ValueError("unsupported document endpoint")
    return origin, route, body


def _absent(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("document snapshot destination already exists")


def _stable_root(original, reopened):
    a, b = os.fstat(original), os.fstat(reopened)
    if not _private(a) or not _private(b) or _stamp(a) != _stamp(b):
        raise StaleCapture()


def _unchanged(fd, name, before):
    if _file_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) != before:
        raise StaleCapture()


def _publish_at(fd, destination, data):
    name = ".xenteck-document-" + uuid4().hex
    with os.fdopen(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                           0o600, dir_fd=fd), "wb") as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(name, destination, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(name, dir_fd=fd)


def _inert(raw):
    if not 0 < len(raw) <= _MAX_TEXT:
        raise CaptureUnavailable("invalid document byte count")
    text = raw.decode("utf-8", errors="strict")
    if _CONTROL.search(text):
        raise CaptureUnavailable("document contained unsupported control bytes")
    return text


async def _get(origin, route, *, _transport=None):
    # HTTPX is the same optional dependency used by reviewed local OpenAPI GET.
    import httpx
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4.0,
                                                         transport=_transport) as client:
            async with client.stream("GET", origin + route, headers={
                "Accept": "text/plain", "Accept-Encoding": "identity",
            }) as response:
                if (response.status_code != 200
                        or not _MEDIA.fullmatch(response.headers.get("content-type", ""))
                        or response.headers.get("content-encoding", "identity").lower() != "identity"
                        or "set-cookie" in response.headers):
                    raise CaptureUnavailable("local document did not return a supported anonymous text response")
                length = response.headers.get("content-length")
                if length is not None and (not re.fullmatch(r"[0-9]{1,5}", length, re.ASCII)
                                           or not 0 < int(length) <= _MAX_TEXT):
                    raise CaptureUnavailable("local document exceeded its byte limit")
                raw = bytearray()
                async for chunk in response.aiter_raw(chunk_size=4096):
                    raw.extend(chunk)
                    if len(raw) > _MAX_TEXT:
                        raise CaptureUnavailable("local document exceeded its byte limit")
                if length is not None and int(length) != len(raw):
                    raise CaptureUnavailable("local document length did not match")
                return bytes(raw)
    except (httpx.HTTPError, TimeoutError):
        raise CaptureUnavailable("configured local document request failed") from None


def _report(status, source, body, raw, count):
    return {"status": status, "source_sha256": source, "body_sha256": body,
            "snapshot_sha256": _digest(raw), "body_bytes": count, "authorizes": False}


async def capture(evidence_root, source, snapshot, source_pin, *, _transport=None):
    _select(source, snapshot, source_pin)
    path = _path(evidence_root)
    with _root(path) as fd:
        if not _private(os.fstat(fd)):
            raise ValueError("select an existing private operator directory")
        raw, before = _read_at(fd, source, _MAX_SOURCE)
        origin, route, body_pin = _source(raw, source_pin)
        _absent(fd, snapshot)
        with _root(path) as current:
            _stable_root(fd, current)
            _unchanged(current, source, before)
        body = await _get(origin, route, _transport=_transport)
        text = _inert(body)
        if _digest(body) != body_pin:
            raise StaleCapture()
        envelope = {"version": 1, "source_sha256": source_pin, "body_sha256": body_pin, "text": text}
        saved = json.dumps(envelope, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        with _root(path) as current:
            _stable_root(fd, current)
            _unchanged(current, source, before)
            _publish_at(current, snapshot, saved)
    return _report("captured_private_document", source_pin, body_pin, saved, len(body))


def _verified(evidence_root, source, snapshot, source_pin, snapshot_pin):
    _select(source, snapshot, source_pin)
    if not _is_digest(snapshot_pin):
        raise ValueError("select an exact snapshot digest")
    path = _path(evidence_root)
    with _root(path) as fd:
        if not _private(os.fstat(fd)):
            raise ValueError("select an existing private operator directory")
        config, config_stamp = _read_at(fd, source, _MAX_SOURCE)
        _, _, body_pin = _source(config, source_pin)
        saved, snapshot_stamp = _read_at(fd, snapshot, _MAX_SNAPSHOT)
        if _digest(saved) != snapshot_pin:
            raise StaleCapture()
        envelope = _read_json(saved)
        if (type(envelope) is not dict or set(envelope) != {"version", "source_sha256", "body_sha256", "text"}
                or type(envelope["version"]) is not int or envelope["version"] != 1
                or envelope["source_sha256"] != source_pin or envelope["body_sha256"] != body_pin
                or not isinstance(envelope["text"], str)):
            raise StaleCapture()
        body = envelope["text"].encode("utf-8", errors="strict")
        _inert(body)
        if _digest(body) != body_pin:
            raise StaleCapture()
        with _root(path) as current:
            _stable_root(fd, current)
            _unchanged(current, source, config_stamp)
            _unchanged(current, snapshot, snapshot_stamp)
    return _report("verified_private_document", source_pin, body_pin, saved, len(body)), body


def verify(evidence_root, source, snapshot, source_pin, snapshot_pin):
    report, _ = _verified(evidence_root, source, snapshot, source_pin, snapshot_pin)
    return report


def _line_range(first, last):
    if not isinstance(first, str) or not _LINE.fullmatch(first):
        raise ValueError("select an exact positive line number")
    if last is None:
        last = first
    if not isinstance(last, str) or not _LINE.fullmatch(last):
        raise ValueError("select an exact positive last line number")
    begin, finish = int(first), int(last)
    if not 1 <= finish - begin + 1 <= _MAX_CITE_LINES:
        raise ValueError("select an ordered span of at most six lines")
    return begin, finish


def cite(evidence_root, source, snapshot, source_pin, snapshot_pin, first, last=None):
    begin, finish = _line_range(first, last)
    report, body = _verified(evidence_root, source, snapshot, source_pin, snapshot_pin)
    selected = []
    for number, raw in enumerate(islice(BytesIO(body), begin - 1, finish), start=begin):
        if len(raw) > _MAX_CITE_LINE_BYTES:
            raise CaptureUnavailable("complete selected document line is too large")
        if raw.endswith(b"\r\n"):
            content, ending = raw[:-2], "crlf"
        elif raw.endswith(b"\n"):
            content, ending = raw[:-1], "lf"
        else:
            content, ending = raw, "eof"
        if b"\r" in content:
            raise CaptureUnavailable("selected line has an unsupported standalone carriage return")
        selected.append({"line": number, "text": content.decode("utf-8", errors="strict"), "ending": ending,
                         "line_sha256": _digest(raw)})
    if len(selected) != finish - begin + 1:
        raise CaptureUnavailable("requested complete line range is not present")
    result = report | {"status": "cited_private_document", "lines": selected}
    if len(json.dumps(result, ensure_ascii=True, sort_keys=True).encode("ascii")) > _MAX_CITE_OUTPUT_BYTES:
        raise CaptureUnavailable("complete selected document range exceeds output limit")
    return result


class _QuietParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"status":"document_refused"}\n')


def main(argv=None):
    parser = _QuietParser(prog="xenteck document-capture", description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("capture", "verify", "cite"))
    parser.add_argument("--evidence-root", required=True, help="Existing private absolute operator directory")
    parser.add_argument("--source", required=True, help="Enrolled source JSON basename")
    parser.add_argument("--snapshot", required=True, help="Private snapshot JSON basename")
    parser.add_argument("--expect-source-sha256", required=True)
    parser.add_argument("--expect-snapshot-sha256", help="Required for offline verify or cite")
    parser.add_argument("--line", help="First exact one-based document line, for cite only")
    parser.add_argument("--end-line", help="Optional inclusive last line, for cite only")
    args = parser.parse_args(argv)
    if (args.mode != "capture") != (args.expect_snapshot_sha256 is not None):
        parser.error("snapshot pin required for offline modes only")
    if (args.mode == "cite") != (args.line is not None) or (args.mode != "cite" and args.end_line is not None):
        parser.error("explicit line selection is required for cite only")
    inputs = (args.evidence_root, args.source, args.snapshot, args.expect_source_sha256)
    try:
        if args.mode == "capture":
            result = asyncio.run(capture(*inputs))
        elif args.mode == "verify":
            result = verify(*inputs, args.expect_snapshot_sha256)
        else:
            result = cite(*inputs, args.expect_snapshot_sha256, args.line, args.end_line)
    except StaleCapture:
        print('{"status":"stale_document_evidence"}')
        return 3
    except (OSError, ValueError, ImportError, RecursionError):
        print('{"status":"document_refused"}')
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0
