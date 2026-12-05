"""Tests for the disposable GitHub-style transport; no public network target."""
import os
from unittest import TestCase, skipUnless
from unittest.mock import MagicMock, patch

from scripts.github_http_rehearsal import _fetch, _PULL, rehearse


class GitHubFixtureHTTP(TestCase):
    def test_refuses_different_routes_or_port_types_before_connecting(self):
        with patch("scripts.github_http_rehearsal.HTTPConnection") as http:
            for port, route in ((0, _PULL), (65536, _PULL), ("8000", _PULL), (True, _PULL),
                                (8000, "/another/route"), (8000, "https://localhost" + _PULL)):
                with self.assertRaises(ValueError):
                    _fetch(port, route)
            http.assert_not_called()

    def test_client_uses_literal_loopback_and_rejects_redirect_without_following(self):
        response = MagicMock(status=302)
        response.__enter__.return_value = response
        with patch("scripts.github_http_rehearsal.HTTPConnection") as http:
            connection = http.return_value
            connection.getresponse.return_value = response
            with self.assertRaisesRegex(ValueError, "non-200"):
                _fetch(8800, _PULL)
            http.assert_called_once_with("127.0.0.1", 8800, timeout=2)
            self.assertEqual(connection.request.call_args.args, ("GET", _PULL))
            connection.request.assert_called_once()
            connection.close.assert_called_once()
            response.read.assert_not_called()

    @skipUnless(os.environ.get("XENTECK_GITHUB_LOOPBACK_TEST") == "1", "requires loopback sockets")
    def test_real_localhost_fixture_is_read_only_exact_and_bounded(self):
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                                     "GITHUB_TOKEN": "fixture-token-must-not-be-sent"}):
            report = rehearse()
        self.assertEqual(report["mode"], "synthetic_github_loopback")
        self.assertFalse(report["live_github"])
        self.assertEqual(len(report["controls"]), 7)
        self.assertTrue(all(report["controls"].values()))
