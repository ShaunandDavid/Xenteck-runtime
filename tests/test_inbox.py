import json
from pathlib import Path
import tempfile
from time import time
import unittest

from xenteck.inbox import Inbox, signature
from xenteck.ledger import Conflict, Ledger

try:
    from fastapi.testclient import TestClient
    from xenteck.api import create_app
except ImportError:
    TestClient=None

SECRET="synthetic-webhook-key-for-testing-only"
TOKEN="synthetic-operator-token-for-testing-only"
DELIVERY="fixture_delivery_123"


class InboxTests(unittest.TestCase):
    def test_timestamp_tamper_replay_and_persistence(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"state.sqlite"
            ledger=Ledger(path)
            inbox=Inbox(ledger,SECRET,lambda:500)
            raw=b'{"event":"operator.signal"}'
            good=signature(SECRET.encode(),DELIVERY,"500",raw)
            self.assertTrue(inbox.authenticate(DELIVERY,"500",good,raw))
            self.assertFalse(inbox.authenticate(DELIVERY,"500",good,raw+b" "))
            stale=signature(SECRET.encode(),DELIVERY,"199",raw)
            self.assertFalse(inbox.authenticate(DELIVERY,"199",stale,raw))
            inbox.accept(DELIVERY,"operator.signal")
            reopen=Inbox(Ledger(path),SECRET)
            with self.assertRaises(Conflict):
                reopen.accept(DELIVERY,"operator.signal")
            self.assertEqual(reopen.latest()[0]["event"],"operator.signal")


@unittest.skipIf(TestClient is None,"optional FastAPI not installed")
class InboundHttpTests(unittest.TestCase):
    def test_webhook_is_opt_in_and_never_starts_tasks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            folder=root/"work"
            folder.mkdir()
            disabled=TestClient(create_app(root/"off.sqlite",folder,TOKEN,allowed_hosts=("testserver",)))
            self.assertEqual(disabled.post("/webhooks/inbox/").status_code,404)
            client=TestClient(create_app(root/"state.sqlite",folder,TOKEN,allowed_hosts=("testserver",),
                                         webhook_secret=SECRET))
            self.assertEqual(client.get("/hook-events").status_code,401)
            target="/webhooks/inbox/"
            self.assertEqual(client.post(target,json={"event":"operator.signal"}).status_code,401)
            timestamp=str(int(time()))

            def post(delivery,body):
                data=json.dumps(body).encode()
                return client.post(target,content=data,headers={
                    "x-xenteck-delivery":delivery,"x-xenteck-timestamp":timestamp,
                    "x-xenteck-signature":signature(SECRET.encode(),delivery,timestamp,data)
                })
            self.assertEqual(post(DELIVERY,{"event":"operator.signal","command":"run"}).status_code,422)
            self.assertEqual(post(DELIVERY,{"event":"operator.signal"}).status_code,202)
            self.assertEqual(post(DELIVERY,{"event":"operator.signal"}).status_code,409)
            headers={"Authorization":"Bearer "+TOKEN}
            self.assertEqual(client.get("/tasks",headers=headers).json(),[])
            receipts=client.get("/hook-events",headers=headers).json()
            self.assertEqual(len(receipts["items"]),1)
            self.assertEqual(receipts["items"][0]["delivery"],DELIVERY)
