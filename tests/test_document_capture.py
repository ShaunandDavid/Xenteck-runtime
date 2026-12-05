import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import document_capture as docs

try:
    import httpx
except ImportError:
    httpx = None

ROOT = Path(__file__).resolve().parents[1]
BODY = "Fixture private guide: café\nhttps://example.invalid/never-follow\n".encode()
ROUTE = "/docs/handbook/guide.txt"


def digest(raw):
    return sha256(raw).hexdigest()


class Files:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = "http://127.0.0.1:12349"
        self.file = self.root / "source.json"
        self.destination = self.root / "saved.json"

    def enroll(self, **changes):
        cfg = {"version": 1, "origin": self.origin, "route": ROUTE, "body_sha256": digest(BODY)}
        raw = json.dumps(cfg | changes).encode()
        self.file.write_bytes(raw)
        self.file.chmod(0o600)
        return digest(raw)

    def args(self, pin):
        return self.root, self.file.name, self.destination.name, pin

    def cli_arguments(self, mode, pin, snapshot=None):
        cmd = ["document-capture", mode, "--evidence-root", str(self.root), "--source", self.file.name,
               "--snapshot", self.destination.name, "--expect-source-sha256", pin]
        return cmd + (["--expect-snapshot-sha256", snapshot] if snapshot else [])


@unittest.skipIf(httpx is None, "requires the optional transport extra")
class DocumentCapture(Files, unittest.IsolatedAsyncioTestCase):
    async def test_exact_capture_and_offline_verification_report_only_metadata(self):
        pin = self.enroll()
        calls = []
        def handle(request):
            calls.append(str(request.url))
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.content, b"")
            self.assertEqual(request.headers["accept"], "text/plain")
            self.assertEqual(request.headers["accept-encoding"], "identity")
            for header in ("authorization", "proxy-authorization", "cookie", "referer"):
                self.assertNotIn(header, request.headers)
            return httpx.Response(200, headers={"content-type": "text/plain; charset=utf-8"},
                                  stream=httpx.ByteStream(BODY))
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1"}):
            report = await docs.capture(*self.args(pin), _transport=httpx.MockTransport(handle))
        self.assertEqual(calls, [self.origin + ROUTE])
        self.assertEqual(report, {"status": "captured_private_document", "source_sha256": pin,
                                  "body_sha256": digest(BODY), "snapshot_sha256": digest(self.destination.read_bytes()),
                                  "body_bytes": len(BODY), "authorizes": False})
        self.assertEqual(json.loads(self.destination.read_bytes())["text"].encode(), BODY)
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o600)
        with patch.object(docs, "_get", new_callable=AsyncMock) as wire:
            result = docs.verify(*self.args(pin), report["snapshot_sha256"])
            wire.assert_not_awaited()
        self.assertEqual(result, report | {"status": "verified_private_document"})
        for private in (ROUTE, self.origin, "Fixture private", "example.invalid", str(self.root)):
            self.assertNotIn(private, repr(result))

    async def test_invalid_or_stale_selection_and_existing_destination_never_reach_wire(self):
        for changes in [{"origin": "http://localhost:12222"}, {"origin": "http://127.0.0.1:65536"},
                        {"origin": "http://user@127.0.0.1:1234"}, {"route": "/docs/%2e%2e/admin"},
                        {"route": ROUTE + "?auth=ignored"}, {"route": "/docs/../secret"},
                        {"route": "//127.0.0.1/docs/guide.txt"}, {"route": "/api/private"},
                        {"headers": {"authorization": "secret"}}]:
            with self.subTest(changes=changes), patch.object(docs, "_get", new_callable=AsyncMock) as wire:
                with self.assertRaises(ValueError):
                    await docs.capture(*self.args(self.enroll(**changes)))
                wire.assert_not_awaited()
        pin = self.enroll()
        with patch.object(docs, "_get", new_callable=AsyncMock) as wire:
            with self.assertRaises(docs.StaleCapture):
                await docs.capture(*self.args("0" * 64))
            with self.assertRaises(ValueError):
                await docs.capture(self.root, "../source.json", self.destination.name, pin)
            self.destination.write_bytes(b"do not replace")
            with self.assertRaises(ValueError):
                await docs.capture(*self.args(pin))
            wire.assert_not_awaited()
        self.assertEqual(self.destination.read_bytes(), b"do not replace")

    async def test_refuses_http_variants_bad_bytes_or_mismatched_hash_without_writing(self):
        pin = self.enroll()
        for code, headers, body, error in [
            (302, {"location": "/docs/alternate"}, b"", docs.CaptureUnavailable),
            (200, {"content-type": "text/html"}, BODY, docs.CaptureUnavailable),
            (200, {"content-type": "text/plain", "content-encoding": "gzip"}, BODY, docs.CaptureUnavailable),
            (200, {"content-type": "text/plain", "set-cookie": "a=b"}, BODY, docs.CaptureUnavailable),
            (200, {"content-type": "text/plain", "content-length": "1"}, BODY, docs.CaptureUnavailable),
            (200, {"content-type": "text/plain"}, b"x" * (docs._MAX_TEXT + 1), docs.CaptureUnavailable),
            (200, {"content-type": "text/plain"}, b"hidden\x1b[2J", docs.CaptureUnavailable),
            (200, {"content-type": "text/plain"}, b"\xff", UnicodeError),
            (200, {"content-type": "text/plain"}, b"different", docs.StaleCapture),
        ]:
            seen = []
            def handle(request):
                seen.append(str(request.url))
                return httpx.Response(code, headers=headers, stream=httpx.ByteStream(body))
            with self.subTest(code=code, headers=headers), self.assertRaises(error):
                await docs.capture(*self.args(pin), _transport=httpx.MockTransport(handle))
            self.assertEqual(seen, [self.origin + ROUTE])
            self.assertEqual(list(self.root.iterdir()), [self.file])

    async def test_late_enrollment_or_destination_replacement_does_not_publish(self):
        pin = self.enroll()
        def replace_source(_):
            replacement = self.root / "replacement.json"
            replacement.write_bytes(self.file.read_bytes())
            replacement.chmod(0o600)
            replacement.replace(self.file)
            return httpx.Response(200, headers={"content-type": "text/plain"}, stream=httpx.ByteStream(BODY))
        with self.assertRaises(docs.StaleCapture):
            await docs.capture(*self.args(pin), _transport=httpx.MockTransport(replace_source))
        self.assertFalse(self.destination.exists())

        def reserve_destination(_):
            self.destination.write_text("keep me")
            return httpx.Response(200, headers={"content-type": "text/plain"}, stream=httpx.ByteStream(BODY))
        with self.assertRaises(FileExistsError):
            await docs.capture(*self.args(pin), _transport=httpx.MockTransport(reserve_destination))
        self.assertEqual(self.destination.read_text(), "keep me")
        self.assertEqual(set(self.root.iterdir()), {self.file, self.destination})


class OfflineDocument(Files, unittest.IsolatedAsyncioTestCase):
    def saved_fixture(self):
        pin = self.enroll()
        data = json.dumps({"version": 1, "source_sha256": pin, "body_sha256": digest(BODY),
                           "text": BODY.decode()}).encode()
        self.destination.write_bytes(data)
        self.destination.chmod(0o600)
        return pin, digest(data)

    async def test_offline_verify_cli_does_not_use_sockets_write_or_echo_bytes(self):
        pin, snapshot = self.saved_fixture()
        guard = """
import os, sys
def verify(event,args):
    if (event.startswith(('socket.', 'subprocess.', 'os.exec'))
            or event in {'os.rename','os.link','os.unlink','os.remove','os.mkdir'}
            or event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
        print('AUDIT REFUSED', file=sys.stderr)
        raise RuntimeError(event)
sys.addaudithook(verify)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        async def invoke(check):
            proc = await asyncio.create_subprocess_exec(sys.executable, "-B", "-c", guard,
                        *self.cli_arguments("verify", pin, snapshot=check), env=env,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            async with asyncio.timeout(8):
                out, err = await proc.communicate()
            return proc.returncode, out, err
        code, out, err = await invoke(snapshot)
        self.assertEqual((code, err), (0, b""))
        self.assertEqual(json.loads(out)["status"], "verified_private_document")
        self.assertNotIn(b"fixture", out.lower())
        self.assertNotIn(b"example.invalid", out)
        self.assertNotIn(os.fsencode(self.root), out)
        code, out, err = await invoke("0" * 64)
        self.assertEqual((code, err, json.loads(out)["status"]), (3, b"", "stale_document_evidence"))

    async def test_offline_refuses_links_private_mode_and_tamper_even_with_new_wrapper_pin(self):
        source, saved = self.saved_fixture()
        hard = self.root / "hard.json"
        os.link(self.destination, hard)
        with self.assertRaises(ValueError):
            docs.verify(*self.args(source), saved)
        hard.unlink()
        before = self.destination.read_bytes()
        self.destination.unlink()
        self.destination.symlink_to(self.file)
        with self.assertRaises(ValueError):
            docs.verify(*self.args(source), saved)
        self.destination.unlink()
        self.destination.write_bytes(before)
        self.destination.chmod(0o644)
        with self.assertRaises(ValueError):
            docs.verify(*self.args(source), saved)
        self.destination.chmod(0o600)
        altered = json.loads(before)
        altered["text"] += "replaced"
        wrapper = json.dumps(altered).encode()
        self.destination.write_bytes(wrapper)
        with self.assertRaises(docs.StaleCapture):
            docs.verify(*self.args(source), digest(wrapper))


@unittest.skipUnless(httpx and os.getenv("XENTECK_OPENAPI_SOCKET_TEST") == "1", "requires real loopback fixture")
class RealDocument(Files, unittest.IsolatedAsyncioTestCase):
    async def test_real_cli_makes_only_exact_anonymous_get_and_refuses_redirect(self):
        inbound = []
        mode = "plain"

        async def serve(reader, writer):
            try:
                payload = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)
                inbound.append(payload)
                if mode == "plain":
                    response = (b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=UTF-8\r\n"
                                b"Connection: close\r\nContent-Length: " + str(len(BODY)).encode() + b"\r\n\r\n" + BODY)
                else:
                    response = (b"HTTP/1.1 302 Found\r\nLocation: /docs/alternate\r\n"
                                b"Content-Length: 0\r\nConnection: close\r\n\r\n")
                writer.write(response)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        self.origin = f"http://127.0.0.1:{port}"
        pin = self.enroll()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
                   HTTP_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1")

        async def invoke(expected):
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "xenteck.cli", *self.cli_arguments("capture", expected), env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            async with asyncio.timeout(10):
                out, err = await proc.communicate()
            return proc.returncode, json.loads(out), err

        async with server:
            code, report, stderr = await invoke(pin)
            self.assertEqual((code, stderr, report["status"]), (0, b"", "captured_private_document"))
            self.assertIs(False, report["authorizes"])
            saved = self.destination.read_bytes()
            self.destination.unlink()
            mode = "redirect"
            code, report, stderr = await invoke(pin)
            self.assertEqual((code, stderr, report["status"]), (2, b"", "document_refused"))
            code, report, stderr = await invoke("f" * 64)
            self.assertEqual((code, stderr, report["status"]), (3, b"", "stale_document_evidence"))
            self.assertFalse(self.destination.exists())
        self.assertEqual(len(inbound), 2)
        for raw in inbound:
            self.assertTrue(raw.startswith(b"GET " + ROUTE.encode() + b" HTTP/1.1\r\n"))
            for secret in (b"cookie:", b"authorization:", b"proxy-authorization:"):
                self.assertNotIn(secret, raw.lower())
        self.assertEqual(json.loads(saved)["text"].encode(), BODY)
        print("Real document CLI sent only the enrolled anonymous GET and verified exact private bytes")
