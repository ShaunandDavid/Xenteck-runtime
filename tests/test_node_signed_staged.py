"""Synthetic controls for signing and timing; real Docker stays in sandbox CI."""
import json
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from scripts import node_signed_staged as fixture

_IMAGE = "sha256:" + "a" * 64


def _event(when, image=_IMAGE):
    return json.dumps({"Type": "container", "Action": "start", "timeNano": when,
                       "Actor": {"Attributes": {"image": image,
                                                "name": "xenteck-node-test-" + "1" * 32}}}).encode()


class SignedStagedNode(TestCase):
    def test_clock_bounds_require_exact_one_start_after_approval(self):
        verify = fixture._verify_start_events
        good = _event(30)
        self.assertEqual(verify(good, _IMAGE, 10, 20, 40, 50), 1)
        for raw in (b"", _event(15), _event(45), good + b"\n" + _event(15),
                    good + b"\n" + _event(45), good + b"\n" + good):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "exactly one observed start"):
                verify(raw, _IMAGE, 10, 20, 40, 50)
        with self.assertRaisesRegex(ValueError, "unexpected start event"):
            verify(_event(30, "sha256:" + "b" * 64), _IMAGE, 10, 20, 40, 50)

    def test_exact_image_flows_to_reopened_worker_once(self):
        worker = fixture.staged.worker
        baseline = fixture.backend._SCENARIOS["baseline"]
        with (patch.object(worker, "socket_identity", return_value="c" * 64),
              patch.object(fixture.staged, "_build_image", return_value=_IMAGE),
              patch.object(fixture.backend, "_inspect_image") as inspect,
              patch.object(worker, "_run", new_callable=AsyncMock, return_value=baseline) as launch,
              patch.object(fixture, "time_ns", side_effect=[10, 20, 40, 50]),
              patch.object(worker, "local_docker", return_value=_event(30)) as docker):
            result = fixture.rehearse()
        launch.assert_awaited_once_with(_IMAGE, "c" * 64, "baseline")
        self.assertEqual(inspect.call_count, 3)
        self.assertIn("image=" + _IMAGE, docker.call_args.args)
        self.assertEqual(result["result"], baseline)
        self.assertTrue(result["worker_reopened"])
        self.assertEqual(result["observed_container_starts"], 1)
        self.assertEqual(result["unauthorized_or_replayed_starts"], 0)
        self.assertNotEqual(result["archive_sha256"], result["context_sha256"])
        self.assertFalse(result["live_authentication_tested"])

    def test_changed_context_at_use_fails_before_launch(self):
        worker = fixture.staged.worker
        original = fixture.staged._verify_context
        checks = []

        def verify(path, pins):
            checks.append(path)
            if len(checks) == 2:
                (path / "staged" / fixture.fixed._SOURCE).write_text("changed baseline")
            original(path, pins)

        with (patch.object(worker, "socket_identity", return_value="c" * 64),
              patch.object(fixture.staged, "_build_image", return_value=_IMAGE),
              patch.object(fixture.backend, "_inspect_image"),
              patch.object(fixture.staged, "_verify_context", side_effect=verify),
              patch.object(worker, "_run", new_callable=AsyncMock) as launch,
              patch.object(worker, "local_docker") as docker,
              self.assertRaisesRegex(ValueError, "did not finish exactly one run")):
            fixture.rehearse()
        self.assertEqual(len(checks), 2)
        launch.assert_not_awaited()
        docker.assert_not_called()
