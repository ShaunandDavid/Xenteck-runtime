"""Remote reach for the web API: loopback by default, anywhere else only over TLS with names."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

try:
    from xenteck.api import serving
    import uvicorn  # noqa: F401
    from cryptography import x509  # noqa: F401
except ImportError:
    serving = None

from seat_acceptance import local_address, remote_reach, self_signed


@unittest.skipUnless(serving is not None and hasattr(os, "geteuid"), "needs the api and approval extras")
class RemoteServing(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_loopback_needs_nothing_and_anything_else_needs_tls_and_a_name(self):
        self.assertEqual(serving(), ({"host": "127.0.0.1"}, ["localhost", "127.0.0.1"]))
        cert, key = self_signed(self.root / "tls", "192.0.2.7")
        listen, names = serving("0.0.0.0", cert, key, ["192.0.2.7", "lab.example"])
        self.assertEqual(listen, {"host": "0.0.0.0", "ssl_certfile": str(cert), "ssl_keyfile": str(key)})
        self.assertEqual(names, ["localhost", "127.0.0.1", "192.0.2.7", "lab.example"])
        for host, tls, named in (("0.0.0.0", None, ["192.0.2.7"]), ("192.0.2.7", (cert, key), []),
                                 ("lab.example", (cert, key), ["x"]), ("0.0.0.0", (cert, None), ["x"]),
                                 ("0.0.0.0", (cert, key), ["bad name!"])):
            with self.assertRaises(ValueError, msg=(host, named)):
                serving(host, *(tls or (None, None)), named) if not (tls and tls[1] is None) else \
                    serving(host, tls[0], None, named)
        key.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private file"):
            serving("0.0.0.0", cert, key, ["192.0.2.7"])

    @unittest.skipUnless(local_address(), "needs a network address other than loopback")
    def test_the_api_answers_at_the_network_address_over_tls_only_with_the_token(self):
        work = self.root / "work"
        work.mkdir()
        reached, note = asyncio.run(remote_reach(SimpleNamespace(root=self.root, work=work), "r" * 40))
        self.assertTrue(reached, note)
        print("The API answered at this host's network address over TLS with the token, refused without it, "
              "and gave nothing over plain HTTP")


if __name__ == "__main__":
    unittest.main()
