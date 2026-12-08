"""Operator-scoped, non-executing inbound webhook receipts."""
from contextlib import closing
import hashlib
import hmac
import re
from time import time

from .ledger import Conflict

INBOX_SCHEMA = """
CREATE TABLE IF NOT EXISTS intake_receipt(
   delivery TEXT PRIMARY KEY, event TEXT NOT NULL, received DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS intake_by_date ON intake_receipt(received);
"""
EVENTS=frozenset({"task.ready","fixture.completed","operator.signal"})
WINDOW=300
MAX_BODY=4096


def signature(key,delivery,timestamp,body):
    data=b"xenteck:v1\n"+timestamp.encode("ascii")+b"\n"+delivery.encode("ascii")+b"\n"+body
    return "sha256="+hmac.new(key,data,hashlib.sha256).hexdigest()


class Inbox:
    def __init__(self,ledger,secret,clock=time):
        if not isinstance(secret,str) or not secret.isascii() or not 32<=len(secret)<=256 or not secret.isprintable():
            raise ValueError("configure a separate random webhook secret")
        self._key=secret.encode()
        self.ledger,self.clock=ledger,clock
        if getattr(ledger,"dialect",None)!="postgres":
            with closing(ledger.connect()) as db:
                db.executescript(INBOX_SCHEMA)

    def authenticate(self,delivery,timestamp,claimed,body):
        if (not re.fullmatch(r"[A-Za-z0-9_-]{16,64}",delivery)
            or not re.fullmatch(r"[0-9]{1,11}",timestamp)
            or not re.fullmatch(r"sha256=[a-f0-9]{64}",claimed)
            or abs(self.clock()-int(timestamp))>WINDOW or len(body)>MAX_BODY):
            return False
        expected=signature(self._key,delivery,timestamp,body)
        return hmac.compare_digest(expected,claimed)

    def accept(self,delivery,event):
        if event not in EVENTS:
            raise ValueError("unrecognized event type")
        with self.ledger.transaction() as db:
            inserted=db.execute("""INSERT INTO intake_receipt(delivery,event,received) VALUES(?,?,?)
                 ON CONFLICT(delivery) DO NOTHING""",(delivery,event,self.clock()))
            if inserted.rowcount!=1:
                raise Conflict("delivery already received")

    def latest(self):
        with closing(self.ledger.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT delivery,event,received FROM intake_receipt ORDER BY received DESC,delivery LIMIT 100")]
