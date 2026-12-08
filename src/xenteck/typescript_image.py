"""Distinct private enrollment for the TypeScript no-emit image."""
import json
import os

from .execution_receipt import _read, socket_identity
from .js_parser_image import BASE, ENTRYPOINT, INPUT_SHA256, SOCKET, _ID, enrollment_path, local_docker, verify_metadata
from .private_artifact import publish

TYPECHECK_SHA256 = {
    "typecheck.Dockerfile": "7991cd433508dbcae1527313af5872aad7831b846e72ae491bee8bf6decd75fd",
    "check-types.cjs": "82b3959aba262e042eb1ce65a172803965b540a8bffe473c32e5e0d8b7869b8b",
}
TYPECHECK_ENTRYPOINT = [*ENTRYPOINT[:-1], "/opt/parser/check-types.cjs"]

def _record(image_id, endpoint):
    return {"version": 1, "purpose": "typescript_no_emit", "image_id": image_id,
            "socket_sha256": endpoint, "base_digest": BASE, "input_sha256": INPUT_SHA256 | TYPECHECK_SHA256,
            "compiler": "typescript@5.9.3"}


def inspect_local(image_id):
    if not isinstance(image_id, str) or not _ID.fullmatch(image_id):
        raise ValueError("expected an immutable TypeScript checker image ID")
    result = json.loads(local_docker("image", "inspect", image_id))
    if type(result) is not list or len(result) != 1 or type(result[0]) is not dict:
        raise ValueError("expected one local TypeScript checker image")
    image = result[0]
    config = image.get("Config")
    if type(config) is not dict or config.get("Entrypoint") != TYPECHECK_ENTRYPOINT:
        raise ValueError("unexpected TypeScript checker entrypoint")
    # The entrypoint is verified above. All remaining configuration stays
    # identical to the already validated isolated parser image contract.
    verify_metadata(image_id, image | {"Config": config | {"Entrypoint": ENTRYPOINT}})


def write_enrollment(path, image_id, expected_socket):
    target = enrollment_path(path)
    inspect_local(image_id)
    if socket_identity(SOCKET) != expected_socket:
        raise ValueError("Docker endpoint changed during checker preparation")
    data = (json.dumps(_record(image_id, expected_socket), sort_keys=True) + "\n").encode()
    publish(target, data)
    fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_enrollment(path):
    target = enrollment_path(path)
    data = _read(target.parent, target.name)
    image_id = data.get("image_id")
    endpoint = socket_identity(SOCKET)
    if type(data.get("version")) is not int or data != _record(image_id, endpoint):
        raise ValueError("TypeScript checker enrollment is stale or does not match its purpose or endpoint")
    inspect_local(image_id)
    if socket_identity(SOCKET) != endpoint:
        raise ValueError("Docker endpoint changed during checker verification")
    return {"image_id": image_id, "socket_sha256": endpoint}
