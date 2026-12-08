import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class SourceVectors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.text = "def schedule_quote():\n    return 'PRIVATE phrase'\n"
        for name in ("a.py", "b.py", "c.py"):
            (self.root / name).write_text(self.text)

    def cli(self, *args, payload=None, root=None, okay=True):
        run = subprocess.run(
            [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(root or self.root), *args],
            input=payload, capture_output=True, timeout=12,
        )
        self.assertNotIn(b"PRIVATE phrase", run.stderr)
        if okay:
            self.assertEqual(run.returncode, 0, run.stderr.decode())
            return json.loads(run.stdout)
        self.assertEqual(run.returncode, 2, run.stderr.decode())
        self.assertEqual(run.stdout, b"")
        return run.stderr

    def site(self, path="a.py", line=1, vector=None, root=None):
        return dict(self.cli("vector-bind", path, str(line), root=root), vector=[2, 1] if vector is None else vector)

    def request(self, sites, query=None, **options):
        return self.cli("vector-rank", payload=self.encode(sites, query), **options)

    def encode(self, sites, query=None):
        return json.dumps(dict(schema="xenteck.fixture-code-vectors.v1",
                               query=[1, 0] if query is None else query, sites=sites)).encode()

    def test_ranks_exact_local_sites_with_stable_ties_and_no_source_or_vector_output(self):
        sites = [self.site("c.py", 1, [-1, 0]), self.site("b.py", 2, [8, 0]),
                 self.site("a.py", 2, [1, 0]), self.site("a.py", 1, [1, 0])]
        self.assertNotIn("text", sites[0])
        got = self.request(sites)
        self.assertEqual(self.request(sites[::-1]), got)
        self.assertEqual("fixture_cosine", got["method"])
        self.assertEqual([("a.py", 1, 1), ("a.py", 2, 1), ("b.py", 2, 1), ("c.py", 1, -1)],
                         [(m["path"], m["line"], m["score"]) for m in got["matches"]])
        self.assertEqual(set(got["matches"][0]), {"path", "line", "sha256", "score"})
        self.assertNotIn(self.text.strip(), str(got))

    def test_caps_output_but_rejects_a_stale_site_outside_the_output(self):
        (self.root / "a.py").write_text("x\n" * 10)
        sites = [self.site(line=line, vector=[1, 0]) for line in range(1, 11)]
        actual = self.request(sites)
        self.assertEqual(list(range(1, 9)), [m["line"] for m in actual["matches"]])
        self.assertEqual(10, actual["site_count"])
        self.assertTrue(actual["truncated"])
        sites[-1]["sha256"] = "a" * 64
        self.assertIn(b"stale", self.request(sites, okay=False))

    def test_content_drift_missing_line_and_cross_workspace_reject_entire_request(self):
        saved = self.site()
        twin = self.base / "twin"
        twin.mkdir()
        (twin / "a.py").write_text(self.text)
        self.assertIn(b"different workspace", self.request([saved], root=twin, okay=False))
        retired = self.base / "retired"
        self.root.rename(retired)
        self.root.mkdir()
        (self.root / "a.py").write_text(self.text)
        self.assertIn(b"different workspace", self.request([saved], okay=False))
        saved = self.site()
        self.assertIn(b"stale", self.request([dict(saved, line=50)], okay=False))
        (self.root / "a.py").write_text(self.text + "\n# changed")
        (self.root / "b.py").write_text(self.text)
        self.assertIn(b"stale", self.request([saved, self.site("b.py")], okay=False))

    def test_rejects_escaping_hidden_linked_and_binary_sources(self):
        outside = self.base / "outside.py"
        outside.write_text(self.text)
        (self.root / "link.py").symlink_to(outside)
        os.link(outside, self.root / "hard.py")
        (self.root / "outside-dir").symlink_to(self.base, target_is_directory=True)
        (self.root / ".secret.py").write_text(self.text)
        (self.root / "blob.py").write_bytes(b"\x00data")
        saved = self.site()
        for target in ("../outside.py", str(outside), "link.py", "hard.py", "outside-dir/outside.py",
                       ".secret.py", ".git/config.py", "blob.py", "a.py\n"):
            with self.subTest(target=target):
                self.cli("vector-bind", target, "1", okay=False)
                self.request([dict(saved, path=target)], okay=False)
        alias = self.base / "alias"
        alias.symlink_to(self.base)
        self.cli("vector-bind", "a.py", "1", root=alias / "project", okay=False)

    def test_rejects_malformed_duplicates_and_numbers_outside_bounds(self):
        saved = self.site()
        for vector in ([0, 0], [True, 0], [float("nan"), 0], [float("inf"), 0], [1, 1, 1], [10**30, 0], ["1", 0]):
            with self.subTest(vector=vector):
                self.request([dict(saved, vector=vector)], okay=False)
        for payload in (b"", b"\xff", b"[]", b"{" * 1000, b" " * (96 * 1024 + 1),
                        self.encode([saved]).replace(b'"query": [1, 0]', b'"query": [1e999, 0]'),
                        self.encode([saved]).replace(b'"query":', b'"query":[1,0],"query":')):
            self.cli("vector-rank", payload=payload, okay=False)
        self.request([saved, saved], okay=False)
        self.request([saved], query=[0, 0], okay=False)
        self.request([saved], query=[1] * 65, okay=False)
        self.assertEqual(1, self.request([dict(saved, vector=[1e-320, 0])],
                                         query=[1e-320, 0])["matches"][0]["score"])

    def test_lexical_ranking_is_independent_and_reads_remain_untouched(self):
        before = self.cli("rank", "schedule quote")
        data = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.assertTrue(before["matches"])
        self.request([self.site("b.py")])
        self.assertEqual(before, self.cli("rank", "schedule quote"))
        self.assertEqual(data, {p.name: p.read_bytes() for p in self.root.iterdir()})
