"""Build the pinned syntax parser and record its exact local image privately."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from xenteck.execution_receipt import socket_identity
from xenteck.js_parser_image import INPUT_SHA256, SOCKET, enrollment_path, local_docker, write_enrollment
from xenteck.typescript_image import TYPECHECK_SHA256, write_enrollment as write_checker_enrollment
from xenteck.typescript_reference_image import REFERENCES_SHA256, write_enrollment as write_references_enrollment


def prepare(output, *, typecheck=False, references=False):
    if typecheck and references:
        raise ValueError("select one distinct TypeScript worker purpose")
    target = enrollment_path(output)
    repository = Path(__file__).resolve().parent.parent
    if target.is_relative_to(repository) or target.exists():
        raise ValueError("choose a new private enrollment file outside the trusted checkout")
    sources = repository / "scripts/js-parse"
    extra = REFERENCES_SHA256 if references else TYPECHECK_SHA256 if typecheck else {}
    inputs = INPUT_SHA256 | extra
    for name, expected in inputs.items():
        if sha256((sources / name).read_bytes()).hexdigest() != expected:
            raise ValueError("parser preparation inputs changed; review and update the pinned hashes")
    endpoint = socket_identity(SOCKET)
    with tempfile.TemporaryDirectory(prefix="xenteck-js-parse-") as temp:
        root = Path(temp)
        config = root / "docker-config"
        config.mkdir(mode=0o700)
        build = root / "build"
        subprocess.run(["/bin/bash", str(sources / "prepare.sh"), str(build)], check=True, timeout=90,
                       env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
        for name in ("Dockerfile", "analyze.cjs"):
            if sha256((build / name).read_bytes()).hexdigest() != INPUT_SHA256[name]:
                raise ValueError("staged parser input does not match pinned preparation")
        if typecheck or references:
            (build / "analyze.cjs").unlink()
            recipe, worker = (("references.Dockerfile", "find-references.cjs") if references
                              else ("typecheck.Dockerfile", "check-types.cjs"))
            for original, staged in ((recipe, "Dockerfile"), (worker, worker)):
                data = (sources / original).read_bytes()
                if sha256(data).hexdigest() != extra[original]:
                    raise ValueError("staged TypeScript worker input does not match pinned preparation")
                (build / staged).write_bytes(data)
                (build / staged).chmod(0o644)
        iid = root / "image-id"
        local_docker("build", "--network=none", "--iidfile", str(iid), str(build), timeout=180, config=config)
        image_id = iid.read_text(encoding="ascii").strip()
        if references:
            write_references_enrollment(target, image_id, endpoint)
        elif typecheck:
            write_checker_enrollment(target, image_id, endpoint)
        else:
            write_enrollment(target, image_id, endpoint)
    return {"status": "enrolled", "image_id": image_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New absolute .json file in a private directory")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--references", action="store_true", help="Build the separate TypeScript references image")
    group.add_argument("--typecheck", action="store_true", help="Build the separate TypeScript checker image")
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.output, typecheck=args.typecheck, references=args.references), sort_keys=True))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
