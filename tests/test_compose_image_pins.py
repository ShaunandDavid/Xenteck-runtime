"""Validate immutable Compose declarations without pulling or building anything."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.compose_image_pins import _ROOT, locked_images, platform_pins, verify_gateway, verify_observation


class ComposeImagePins(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("image-lock.json", "Dockerfile", "compose.yaml"):
            shutil.copyfile(_ROOT / name, self.root / name)

    def test_actual_both_platforms_have_same_indexes_but_distinct_configs(self):
        x86 = platform_pins("linux/amd64", self.root)
        arm = platform_pins("linux/arm64", self.root)
        self.assertEqual([r[0] for r in x86], ["node", "python", "nginx"])
        self.assertEqual(x86, arm)
        _, sources = locked_images(self.root)
        self.assertEqual(len({p["config"] for s in sources.values() for p in s["platforms"].values()}), 6)
        with self.assertRaisesRegex(ValueError, "supports"):
            platform_pins("windows/amd64", self.root)

    def test_refuses_a_changed_base_or_added_unlocked_stage(self):
        original = (self.root / "Dockerfile").read_text()
        for changed in (original.replace("docker.io/library/node", "example.test/library/node"),
                        original + "\nFROM docker.io/library/alpine AS extra\n"):
            with self.subTest(changed=changed[-68:]):
                (self.root / "Dockerfile").write_text(changed)
                with self.assertRaisesRegex(ValueError, "base stages"):
                    locked_images(self.root)

    def test_refuses_a_changed_gateway_or_additional_image_even_with_inline_comment(self):
        original = (self.root / "compose.yaml").read_text()
        for changed in (original.replace("docker.io/library/nginx", "example.test/library/nginx"),
                        original + "    image: foreign:latest # not enrolled\n"):
            (self.root / "compose.yaml").write_text(changed)
            with self.assertRaisesRegex(ValueError, "service images"):
                locked_images(self.root)

    def test_rejects_duplicate_keys_unknown_versions_and_wrong_config_digest(self):
        pin = self.root / "image-lock.json"
        original = json.loads(pin.read_text())
        pin.write_text('{"version":1,' + json.dumps(original)[1:])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            locked_images(self.root)
        original["version"] = True
        pin.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValueError, "version"):
            locked_images(self.root)
        original["version"] = 1
        original["sources"]["python"]["platforms"]["linux/arm64"]["config"] = "sha256:" + "0" * 64
        pin.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValueError, "digest"):
            locked_images(self.root)

    def test_observation_requires_expected_id_os_arch_and_exact_ordered_layers(self):
        _, sources = locked_images(self.root)
        source = sources["nginx"]
        x86 = source["platforms"]["linux/amd64"]
        arm = source["platforms"]["linux/arm64"]
        observed = {"id": x86["config"], "os": "linux", "arch": "amd64", "layers": x86["layers"]}
        for compatible_id in (x86["config"], x86["manifest"], source["index"]):
            verify_observation("linux/amd64", "nginx", observed | {"id": compatible_id}, self.root)
            verify_gateway("linux/amd64", compatible_id, self.root)
        for bad in ({"id": arm["config"]}, {"layers": x86["layers"][::-1]}, {"arch": "arm64"},
                    {"os": "windows"}, {"layers": arm["layers"]}, {"layers": []}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "platform and layers"):
                verify_observation("linux/amd64", "nginx", observed | bad, self.root)
        with self.assertRaisesRegex(ValueError, "not using"):
            verify_gateway("linux/amd64", arm["manifest"], self.root)

    def test_actual_cli_checks_lock_without_network_process_or_writes(self):
        source = _ROOT.parents[1] / "scripts/compose_image_pins.py"
        guard = """
import os, runpy, sys
def read_only(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec')):
        raise RuntimeError(event)
    if event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise RuntimeError(event)
sys.addaudithook(read_only)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        p = subprocess.run([sys.executable, "-B", "-c", guard, str(source), "--platform", "linux/amd64"],
                           capture_output=True, check=True, text=True, timeout=8)
        self.assertEqual(p.stdout.splitlines(), [" ".join(row) for row in platform_pins("linux/amd64")])
        self.assertEqual(p.stderr, "")
        print("Offline Compose image lock check verified the actual pinned declarations without pulling images")
