from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck.local_skills import LocalSkills


def document(name, body="Consult the generated fixture before changing it.\n"):
    return f"---\nname: {name}\ndescription: Reference for {name}\n---\n{body}"


class LocalSkillTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "project"
        self.project = self.work / "skills"
        self.global_root = self.root / "private-global"
        self.project.mkdir(parents=True)
        self.global_root.mkdir(mode=0o700)

    def put(self, root, name, text=None):
        folder = root / name
        folder.mkdir()
        path = folder / "SKILL.md"
        path.write_text(document(name) if text is None else text, encoding="utf-8")
        return path

    def cli(self, *args, include_global=True, ok=True):
        argv = [sys.executable, "-m", "xenteck.cli", "skills", "--workspace", str(self.work)]
        if include_global:
            argv += ["--global-root", str(self.global_root)]
        result = subprocess.run([*argv, *args], capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def test_cli_lists_qualified_collisions_and_reopens_exact_markdown(self):
        code = "Advisory only. A snippet stays text: `touch should-not-exist`.\n"
        selected = self.put(self.project, "review", document("review", code))
        self.put(self.global_root, "review")
        self.put(self.project, "patch")
        result = self.cli("list")
        self.assertEqual(result["collisions"], ["review"])
        self.assertEqual([entry["id"] for entry in result["skills"]], ["project:patch", "project:review", "global:review"])
        self.assertNotIn(code, json.dumps(result))
        self.assertNotIn(str(self.work), json.dumps(result))
        project_skill = result["skills"][1]
        pin = project_skill["review_sha256"]
        self.assertEqual(project_skill["content_sha256"], sha256(selected.read_bytes()).hexdigest())
        checked = self.cli("show", "project:review", "--expect", pin)
        self.assertEqual(checked, project_skill | {"markdown": code})
        self.assertIn("exact project:NAME", self.cli("show", "review", "--expect", pin, ok=False))
        self.assertIn("origin changed", self.cli("show", "global:review", "--expect", pin, ok=False))
        self.assertNotIn("global:review", [entry["id"] for entry in self.cli("list", include_global=False)["skills"]])
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["skills"])

    def test_byte_and_root_drift_withholds_markdown(self):
        selected = self.put(self.project, "review")
        entry = self.cli("list")["skills"][0]
        changed = "new private Markdown snippet"
        selected.write_text(document("review", changed))
        refused = self.cli("show", "project:review", "--expect", entry["review_sha256"], ok=False)
        self.assertIn("changed", refused)
        self.assertNotIn(changed, refused)
        selected.write_text(document("review"))
        pin = self.cli("list")["skills"][0]["review_sha256"]
        self.work.rename(self.root / "previous")
        self.project.mkdir(parents=True)
        self.put(self.project, "review")
        self.assertIn("changed", self.cli("show", "project:review", "--expect", pin, ok=False))

    def test_links_oversize_and_unsupported_metadata_never_supply_a_pin(self):
        target = self.put(self.project, "valid")
        (self.project / "linked-dir").symlink_to(target.parent)
        for alias in ("linked-file", "hardlinked-file"):
            (self.project / alias).mkdir()
        (self.project / "linked-file" / "SKILL.md").symlink_to(target)
        external = self.root / "external.md"
        external.write_text(document("hardlinked-file"))
        os.link(external, self.project / "hardlinked-file" / "SKILL.md")
        self.put(self.project, "too-large", document("too-large", "x" * 16_384))
        self.put(self.project, "declares-tools",
                 "---\nname: declares-tools\ndescription: unsafe claim\npermissions: files:write\n---\ntext")
        self.put(self.project, "mismatch", document("other"))
        rows = {item["name"]: item for item in self.cli("list")["skills"]}
        self.assertEqual({key for key, value in rows.items() if "review_sha256" in value}, {"valid"})
        for key in rows.keys() - {"valid"}:
            self.assertEqual(rows[key]["status"], "unavailable")

    def test_requires_private_separate_global_and_unlinked_project_root(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            LocalSkills(self.work, self.project)
        self.global_root.chmod(0o755)
        self.assertIn("owner-private", self.cli("list", ok=False))
        self.project.rmdir()
        self.assertEqual(self.cli("list", include_global=False), {"skills": [], "collisions": []})
        self.project.symlink_to(self.global_root)
        self.assertIn("linked", self.cli("list", include_global=False, ok=False))

    def test_listing_caps_entries_without_partial_results(self):
        for index in range(129):
            (self.project / f".not-a-skill-{index}").touch()
        self.assertIn("listing limit", self.cli("list", include_global=False, ok=False))
