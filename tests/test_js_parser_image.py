"""The parser build uses trusted inputs and pins an exact operator-local image."""
from copy import deepcopy
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from scripts.prepare_js_parser import prepare
from xenteck.js_parser_image import ENTRYPOINT, verify_enrollment, verify_metadata, write_enrollment

IMAGE = "sha256:" + "a" * 64
ENDPOINT = "c" * 64
METADATA = {
    "Id": IMAGE, "Os": "linux", "Config": {
        "Entrypoint": ENTRYPOINT, "Cmd": None, "User": "65534:65534", "WorkingDir": "/opt/parser",
        "Volumes": None, "Env": ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "NODE_VERSION=24.22.3",
                                 "YARN_VERSION=1.22.22", "XENTECK_PARSE_ISOLATION=1"],
    },
}


class ParserEnrollment(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "parser.json"

    def test_rejects_config_mutations_and_mutable_tags(self):
        verify_metadata(IMAGE, METADATA)
        for key, value in (("Entrypoint", ["/bin/sh"]), ("Cmd", ["extra"]), ("User", "0"),
                           ("WorkingDir", "/wrong"), ("Volumes", {"/mnt": {}}),
                           ("Healthcheck", {"Test": ["CMD", "test"]}),
                           ("Env", METADATA["Config"]["Env"] + ["NODE_OPTIONS=synthetic"])):
            with self.subTest(key=key):
                altered = deepcopy(METADATA)
                altered["Config"][key] = value
                with self.assertRaises(ValueError):
                    verify_metadata(IMAGE, altered)
        with self.assertRaises(ValueError):
            verify_metadata("a-mutable-tag", METADATA)

    def test_private_enrollment_binds_exact_image_and_endpoint(self):
        with patch("xenteck.js_parser_image.local_docker", return_value=json.dumps([METADATA]).encode()) as docker:
            with patch("xenteck.js_parser_image.socket_identity", return_value=ENDPOINT):
                write_enrollment(self.path, IMAGE, ENDPOINT)
                before = self.path.read_bytes()
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
                self.assertEqual(verify_enrollment(self.path), {"image_id": IMAGE, "socket_sha256": ENDPOINT})
                self.assertEqual(docker.call_args.args, ("image", "inspect", IMAGE))
                with self.assertRaises(FileExistsError):
                    write_enrollment(self.path, IMAGE, ENDPOINT)
                self.assertEqual(self.path.read_bytes(), before)
            docker.reset_mock()
            with patch("xenteck.js_parser_image.socket_identity", return_value="d" * 64):
                with self.assertRaisesRegex(ValueError, "stale"):
                    verify_enrollment(self.path)
                docker.assert_not_called()
            alias = self.root / "linked.json"
            alias.symlink_to(self.path)
            with self.assertRaises(ValueError):
                verify_enrollment(alias)
            other = json.loads(before)
            other["compiler"] = "changed"
            self.path.write_text(json.dumps(other))
            with patch("xenteck.js_parser_image.socket_identity", return_value=ENDPOINT):
                with self.assertRaisesRegex(ValueError, "stale"):
                    verify_enrollment(self.path)

    def test_preparer_refuses_to_rebuild_without_local_endpoint_and_leaves_no_file(self):
        with patch("scripts.prepare_js_parser.socket_identity", side_effect=FileNotFoundError), \
                patch("scripts.prepare_js_parser.subprocess.run") as spawn:
            with self.assertRaises(FileNotFoundError):
                prepare(self.path)
            self.assertFalse(self.path.exists())
            spawn.assert_not_called()
        self.path.write_text("already here")
        with self.assertRaises(ValueError):
            prepare(self.path)
        self.assertEqual(self.path.read_text(), "already here")
