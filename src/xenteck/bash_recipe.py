"""Private reusable operator Bash input selections and exit receipts."""
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re

from .document_capture import StaleCapture, _private, _publish_at, _read_at, _stable_root, _unchanged
from .local_paths import _path, _root
from .openapi_connector import _read_json

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,71}\.json")
_PIN = re.compile(r"[a-f0-9]{64}")
_RECIPE = {"kind", "version", "workspace_sha256", "script", "inputs", "timeout"}
_RECEIPT = {"kind", "version", "workspace_sha256", "recipe_sha256", "recipe_run_sha256", "run_sha256",
            "exit_code", "container_removed", "image_id", "output_text_sha256", "output_text_bytes"}


class RecipeMismatch(ValueError):
    """The newly observed private selection or receipt differs from its pin."""


def _bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _hash(raw):
    return sha256(raw).hexdigest()


def _pin(value):
    return type(value) is str and _PIN.fullmatch(value) is not None


def _workspace(workspace):
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("choose the original real Bash recipe workspace")
    return _hash(workspace.identity().encode())


@contextmanager
def _store(workspace, name):
    path = _path(name)
    if (not _NAME.fullmatch(path.name) or path.is_relative_to(workspace.root)
            or workspace.root.is_relative_to(path.parent)):
        raise ValueError("choose a private absolute JSON path separate from the workspace")
    with _root(path.parent) as fd:
        if not _private(os.fstat(fd)):
            raise ValueError("Bash recipe and receipt storage must be operator-private")
        yield path, fd


def _check(workspace, expected, path, fd):
    if _workspace(workspace) != expected:
        raise RecipeMismatch("Bash recipe workspace changed")
    with _root(path.parent) as same:
        _stable_root(fd, same)


def _vacant(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("Bash recipe or receipt destination already exists")


def _load(fd, name, fields, kind):
    raw, stamp = _read_at(fd, name, 16_384)
    try:
        record = _read_json(raw)
        if (type(record) is not dict or set(record) != fields or record["kind"] != kind
                or type(record["version"]) is not int or record["version"] != 1 or _bytes(record) != raw):
            raise ValueError()
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid private Bash recipe or receipt") from exc
    return record, _hash(raw), stamp


async def create(workspace, name, script, inputs, timeout, review):
    with _store(workspace, name) as (path, fd):
        identity = _workspace(workspace)
        _vacant(fd, path.name)
        await review(workspace, script, inputs, timeout)
        record = {"kind": "bash-recipe", "version": 1, "workspace_sha256": identity,
                  "script": script, "inputs": sorted(inputs), "timeout": timeout}
        raw = _bytes(record)
        _check(workspace, identity, path, fd)
        _publish_at(fd, path.name, raw)
        os.fsync(fd)
        return {"status": "recipe_created", "recipe_sha256": _hash(raw), "execution_enabled": False}


async def _prepare(workspace, name, review, *, recipe_pin=None):
    if recipe_pin is not None and not _pin(recipe_pin):
        raise ValueError("supply the exact lowercase Bash recipe SHA-256")
    with _store(workspace, name) as (path, fd):
        recipe, digest, stamp = _load(fd, path.name, _RECIPE, "bash-recipe")
        if recipe_pin is not None and not compare_digest(digest, recipe_pin):
            raise RecipeMismatch("Bash recipe bytes differ from the selected pin")
        identity = _workspace(workspace)
        if recipe["workspace_sha256"] != identity:
            raise RecipeMismatch("Bash recipe does not belong to this workspace")
        selected = recipe["inputs"]
        if (type(recipe["script"]) is not str or type(selected) is not list or len(selected) > 15
                or any(type(item) is not str for item in selected) or sorted(selected) != selected):
            raise ValueError("invalid Bash recipe selection")
        report, files = await review(workspace, recipe["script"], selected, recipe["timeout"])
        _check(workspace, identity, path, fd)
        _unchanged(fd, path.name, stamp)
        composite = _hash(_bytes({"format": "bash-recipe-run-v1", "recipe_sha256": digest,
                                  "run_sha256": report["run_sha256"]}))
        return ({"status": "recipe_preview", **report, "recipe_sha256": digest,
                 "recipe_run_sha256": composite}, files, identity)


async def preview(workspace, name, review, *, recipe_pin=None):
    report, _, _ = await _prepare(workspace, name, review, recipe_pin=recipe_pin)
    return report


async def run(workspace, name, approved, review, execute, *, receipt=None, on_output=None):
    if not _pin(approved):
        raise ValueError("supply the exact lowercase Bash recipe-run SHA-256")
    store = _store(workspace, receipt) if receipt is not None else nullcontext((None, None))
    with store as (path, fd):
        if path is not None:
            _vacant(fd, path.name)
        report, files, identity = await _prepare(workspace, name, review)
        if not compare_digest(approved, report["recipe_run_sha256"]):
            raise RecipeMismatch("Bash recipe run review differs; preview again before execution")
        if path is not None:
            _check(workspace, identity, path, fd)
            _vacant(fd, path.name)
        result = await execute(workspace, report, files, on_output=on_output)
        result |= {"recipe_sha256": report["recipe_sha256"], "recipe_run_sha256": approved}
        if path is None:
            return result
        output = result["output"].encode()
        record = {"kind": "bash-recipe-receipt", "version": 1, "workspace_sha256": identity,
                  **{key: result[key] for key in
                     ("recipe_sha256", "recipe_run_sha256", "run_sha256", "image_id", "exit_code",
                      "container_removed")},
                  "output_text_sha256": _hash(output), "output_text_bytes": len(output)}
        raw = _bytes(record)
        try:
            _check(workspace, identity, path, fd)
            _publish_at(fd, path.name, raw)
            os.fsync(fd)
            _check(workspace, identity, path, fd)
        except (OSError, ValueError, StaleCapture):
            # The job ran and cleanup was already confirmed. Don't retry it
            # on a competing filename or imply an unconfirmed receipt is absent.
            return result | {"receipt_status": "unconfirmed_after_exit"}
        return result | {"receipt_status": "saved", "receipt_sha256": _hash(raw)}


def read_receipt(workspace, name, expect, image_ids, output_limit):
    if not _pin(expect):
        raise ValueError("supply the exact lowercase Bash receipt SHA-256")
    with _store(workspace, name) as (path, fd):
        identity = _workspace(workspace)
        record, observed, stamp = _load(fd, path.name, _RECEIPT, "bash-recipe-receipt")
        if not compare_digest(expect, observed) or record["workspace_sha256"] != identity:
            raise RecipeMismatch("Bash receipt digest or workspace differs")
        if (record["container_removed"] is not True or record["image_id"] not in image_ids
                or type(record["exit_code"]) is not int or not 0 <= record["exit_code"] <= 255
                or type(record["output_text_bytes"]) is not int
                or not 0 <= record["output_text_bytes"] <= 3 * output_limit
                or any(not _pin(record[key]) for key in
                       ("recipe_sha256", "recipe_run_sha256", "run_sha256", "output_text_sha256"))):
            raise ValueError("invalid Bash receipt fields")
        composite = _hash(_bytes({"format": "bash-recipe-run-v1", "recipe_sha256": record["recipe_sha256"],
                                  "run_sha256": record["run_sha256"]}))
        if not compare_digest(composite, record["recipe_run_sha256"]):
            raise ValueError("inconsistent Bash receipt run binding")
        _check(workspace, identity, path, fd)
        _unchanged(fd, path.name, stamp)
    return {"status": "receipt_verified_offline", "receipt_sha256": observed,
            "receipt": record, "execution_enabled": False}
