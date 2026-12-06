"""A durable bounded DAG with operator-declared plan and isolated node workspaces."""
import asyncio
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import shutil
from time import time
from uuid import uuid4

from .engine import Engine
from .ledger import Conflict, TERMINAL
from .models import ScriptedProvider
from .policy import Broker
from .workflow_inputs import LABEL, MAX_ARTIFACT, expected_inputs, reconcile
from .workflow_schema import WORKFLOW_EXTENSION_SCHEMA, WORKFLOW_SCHEMA
from .workspace import Workspace

ARTIFACT = r"[a-zA-Z0-9_-]{1,48}\.[a-zA-Z0-9]{1,8}"
ALLOWED_SCOPES = {"files:read", "files:write"}
NODE_FINAL = {"COMPLETE", "FAILED", "CANCELLED", "BLOCKED"}
LEASE_SECONDS = 120


@dataclass(frozen=True)
class Node:
    label: str
    prompt: str
    depends_on: tuple[str, ...] = ()
    profile: str = "fixture"
    scopes: tuple[str, ...] = ("files:read",)
    output: str | None = None
    turns: int = 8


def validate(nodes, max_parallel, due):
    if (not 1 <= len(nodes) <= 20 or type(max_parallel) is not int or not 1 <= max_parallel <= 4
        or type(due) not in (int, float) or not math.isfinite(due) or not 0 <= due < 253402300800):
        raise ValueError("workflow exceeds its bounds")
    if any(not isinstance(node.label, str) or not isinstance(node.profile, str)
           or not isinstance(node.prompt, str) or not 0 < len(node.prompt) <= 32768
           or not isinstance(node.scopes, (tuple, list)) or any(not isinstance(scope, str) for scope in node.scopes)
           or not isinstance(node.depends_on, (tuple, list))
           or any(not isinstance(parent, str) for parent in node.depends_on)
           or (node.output is not None and not isinstance(node.output, str))
           for node in nodes):
        raise ValueError("workflow node fields or prompt are invalid")
    plan = {node.label: node for node in nodes}
    if len(plan) != len(nodes):
        raise ValueError("node labels must be unique")
    for node in nodes:
        if (not re.fullmatch(LABEL, node.label) or not re.fullmatch(LABEL, node.profile)
            or not set(node.scopes) <= ALLOWED_SCOPES
            or type(node.turns) is not int or not 1 <= node.turns <= 16
            or (node.output is not None and not re.fullmatch(ARTIFACT, node.output))):
            raise ValueError("node has an invalid label, profile, scope or output path")
        if len(node.depends_on) != len(set(node.depends_on)) or not set(node.depends_on) <= plan.keys():
            raise ValueError("invalid node prerequisites")
    visiting, visited = set(), set()

    def visit(label):
        if label in visiting:
            raise ValueError("workflow has a dependency cycle")
        if label not in visited:
            visiting.add(label)
            for parent in plan[label].depends_on:
                visit(parent)
            visiting.remove(label)
            visited.add(label)

    for label in plan:
        visit(label)


class Workflow:
    def __init__(self, ledger, workspace_root, profiles, *, clock=time, extensions=None):
        self.ledger, self.profiles, self.clock, self.extensions = ledger, profiles, clock, extensions
        if extensions and (extensions.skills or extensions.notices) and extensions.pin is None:
            raise ValueError("workflow extensions must have an exact catalog fingerprint")
        self.root = Path(workspace_root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("workflow workspaces require an operator-owned directory")
        if getattr(ledger, "path", None) and Path(ledger.path).resolve().is_relative_to(self.root):
            raise ValueError("keep the operator database outside graph workspaces")
        if getattr(ledger, "dialect", "") != "postgres":
            with closing(ledger.connect()) as db:
                db.executescript(WORKFLOW_SCHEMA + WORKFLOW_EXTENSION_SCHEMA)

    def _extension_pin(self):
        return self.extensions.pin.metadata() if self.extensions and self.extensions.pin else None

    @staticmethod
    def _persisted_extension(db, key):
        row = db.execute("SELECT profile,revision,sha256 FROM workflow_extension WHERE workflow_id=?", (key,)).fetchone()
        return dict(row) if row else None

    def create(self, nodes, *, parallel=2, due=None):
        nodes = tuple(nodes)
        due = self.clock() if due is None else due
        validate(nodes, parallel, due)
        for node in nodes:
            self.profiles.resolve(node.profile)
        key = uuid4().hex
        directory = self.root / key
        directory.mkdir(mode=0o700)
        try:
            with self.ledger.transaction() as db:
                db.execute("INSERT INTO workflow(id,root,max_parallel,due) VALUES(?,?,?,?)",
                           (key, Workspace(directory).identity(), parallel, due))
                pin = self._extension_pin()
                if pin:
                    db.execute("INSERT INTO workflow_extension VALUES(?,?,?,?)",
                               (key, pin["profile"], pin["revision"], pin["sha256"]))
                for node in nodes:
                    child = directory / node.label
                    child.mkdir(mode=0o700)
                    (child / "inputs").mkdir(mode=0o700)
                    task = self.ledger.create_in(db, node.prompt, max_turns=node.turns, profile=node.profile,
                                                 scopes=node.scopes, workspace=Workspace(child, readonly_prefixes={"inputs"}).identity())
                    db.execute("INSERT INTO workflow_node(workflow_id,label,task_id,output) VALUES(?,?,?,?)",
                               (key, node.label, task, node.output))
                for node in nodes:
                    for source in node.depends_on:
                        db.execute("INSERT INTO workflow_edge VALUES(?,?,?)", (key,node.label,source))
        except BaseException:
            shutil.rmtree(directory)
            raise
        return key

    def _graph(self, db, key):
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            raise KeyError(key)
        graph = db.execute("SELECT * FROM workflow WHERE id=?", (key,)).fetchone()
        if graph is None:
            raise KeyError(key)
        workspace = Workspace(self.root / key)
        if workspace.identity() != graph["root"]:
            raise Conflict("workflow is bound to another workspace directory")
        return graph

    def list(self):
        """List only graphs bound to this exact operator-owned workspace root."""
        with closing(self.ledger.connect()) as db:
            records=db.execute("""SELECT w.id,w.root,w.due,w.cancelled,
                (SELECT COUNT(*) FROM workflow_node n WHERE n.workflow_id=w.id) AS nodes
                FROM workflow w ORDER BY w.due DESC,w.id LIMIT 200""").fetchall()
        results=[]
        for record in records:
            if not re.fullmatch(r"[a-f0-9]{32}",record["id"]):
                continue
            try:
                if Workspace(self.root / record["id"]).identity() != record["root"]:
                    continue
            except (OSError,ValueError):
                continue
            results.append({"id":record["id"],"due":record["due"],"cancelled":bool(record["cancelled"]),
                            "nodes":record["nodes"]})
        return results

    def inspect(self, key):
        with closing(self.ledger.connect()) as db:
            graph = self._graph(db,key)
            nodes = db.execute("""SELECT label,task_id,status,attempts,artifact_digest,failure
                                  FROM workflow_node WHERE workflow_id=? ORDER BY label""", (key,))
            result = {"id":key, "due":graph["due"], "cancelled":bool(graph["cancelled"]),
                      "nodes":[dict(row) for row in nodes]}
            extension = self._persisted_extension(db, key)
            if extension:
                result["extension"] = extension
            return result

    def _block_failed_dependencies(self, db, key):
        for _ in range(20):
            changed = db.execute("""UPDATE workflow_node SET status='BLOCKED',failure='prerequisite failed'
              WHERE workflow_id=? AND status='PENDING' AND EXISTS(
                SELECT 1 FROM workflow_edge e JOIN workflow_node s
                ON s.workflow_id=e.workflow_id AND s.label=e.prerequisite
                WHERE e.workflow_id=workflow_node.workflow_id AND e.node=workflow_node.label
                AND s.status IN ('FAILED','BLOCKED','CANCELLED'))""",(key,))
            if not changed.rowcount:
                break
        blocked=db.execute("""UPDATE task SET state='CANCELLED',revision=revision+1 WHERE state='NEW'
          AND id IN (SELECT task_id FROM workflow_node WHERE workflow_id=? AND status='BLOCKED')
          RETURNING id""",(key,)).fetchall()
        for row in blocked:
            self.ledger._append(db,row["id"],"state",{"from":"NEW","to":"CANCELLED","reason":"blocked"})

    def _claim_batch(self, key, limit, *, fixture_only):
        # SQLite and PostgreSQL already serialize this short ledger mutation.
        # Select all members before work starts; never top up this batch later.
        now = self.clock()
        with self.ledger.transaction() as db:
            graph = self._graph(db, key)
            if graph["cancelled"] or graph["due"] > now:
                return []
            if self._persisted_extension(db, key) != self._extension_pin():
                raise Conflict("workflow requires its original extension profile and fingerprint")
            if not fixture_only:
                db.execute("""UPDATE workflow_node SET status='FAILED',failure='lease attempts exhausted',lease=NULL
                    WHERE workflow_id=? AND status='RUNNING' AND lease_until<=? AND attempts>=3""",(key,now))
            self._block_failed_dependencies(db, key)
            active = db.execute("""SELECT COUNT(*) AS count FROM workflow_node WHERE workflow_id=?
                    AND status='RUNNING' AND lease_until>?""",(key,now)).fetchone()["count"]
            remaining = min(limit, graph["max_parallel"] - active)
            if remaining <= 0:
                return []
            rows = db.execute("""SELECT n.label,t.profile,t.scopes FROM workflow_node n
                JOIN task t ON t.id=n.task_id
                WHERE n.workflow_id=? AND (n.status='PENDING' OR
                    (?=1 AND n.status='RUNNING' AND n.lease_until<=?))
                AND NOT EXISTS(SELECT 1 FROM workflow_edge e JOIN workflow_node s
                    ON s.workflow_id=e.workflow_id AND s.label=e.prerequisite
                    WHERE e.workflow_id=n.workflow_id AND e.node=n.label AND s.status<>'COMPLETE')
                ORDER BY n.label LIMIT ?""",(key,int(not fixture_only),now,remaining)).fetchall()
            if fixture_only:
                for row in rows:
                    if (type(self.profiles.resolve(row["profile"])) is not ScriptedProvider
                            or not set(json.loads(row["scopes"])) <= ALLOWED_SCOPES):
                        raise ValueError("foreground batch requires built-in fixture profiles and existing file scopes")
            claims = []
            for row in rows:
                claimed = db.execute("""UPDATE workflow_node SET status='RUNNING',lease=?,lease_until=?,attempts=attempts+1
                    WHERE workflow_id=? AND label=? RETURNING *""",
                    (uuid4().hex,now+LEASE_SECONDS,key,row["label"])).fetchone()
                if claimed is None:
                    raise Conflict("workflow changed before batch reservation")
                claims.append(dict(claimed))
            return claims

    def claim(self, key):
        claims = self._claim_batch(key, 1, fixture_only=False)
        return claims[0] if claims else None

    def _own(self,db,claim):
        row = db.execute("""SELECT * FROM workflow_node WHERE workflow_id=? AND label=?
                AND status='RUNNING' AND lease=? AND lease_until>?""",
                (claim["workflow_id"],claim["label"],claim["lease"],self.clock())).fetchone()
        if row is None:
            raise Conflict("workflow lease expired or was cancelled")
        return row

    def _seed(self, claim, workspace, workspace_id):
        with closing(self.ledger.connect()) as db:
            owner = self._own(db, claim)
            rows = db.execute("""SELECT s.label,s.artifact,s.artifact_digest,s.output FROM workflow_edge e
                      JOIN workflow_node s ON s.workflow_id=e.workflow_id AND s.label=e.prerequisite
                     WHERE e.workflow_id=? AND e.node=? AND s.status='COMPLETE'
                     AND (s.output IS NOT NULL OR s.artifact_digest IS NOT NULL OR s.artifact IS NOT NULL)
                     ORDER BY s.label""", (claim["workflow_id"], claim["label"])).fetchall()
        reconcile(workspace, workspace_id, expected_inputs(rows), seeded=bool(owner["seeded"]))
        with self.ledger.transaction() as db:
            self._own(db, claim)
            if not owner["seeded"]:
                db.execute("UPDATE workflow_node SET seeded=1 WHERE workflow_id=? AND label=?",
                           (claim["workflow_id"], claim["label"]))

    def finish(self,claim,status,*,artifact=None,failure=None):
        if status not in {"COMPLETE","FAILED","CANCELLED","WAITING"}:
            raise ValueError("invalid workflow result")
        if artifact is not None and (status!="COMPLETE" or len(artifact.encode())>MAX_ARTIFACT):
            raise ValueError("invalid workflow artifact")
        digest=sha256(artifact.encode()).hexdigest() if artifact is not None else None
        with self.ledger.transaction() as db:
            self._own(db,claim)
            db.execute("""UPDATE workflow_node SET status=?,lease=NULL,lease_until=NULL,attempts=0,
                        artifact=?,artifact_digest=?,failure=? WHERE workflow_id=? AND label=?""",
                       (status,artifact,digest,failure,claim["workflow_id"],claim["label"]))
            self._block_failed_dependencies(db,claim["workflow_id"])

    def resume(self,key,label):
        with self.ledger.transaction() as db:
            graph = self._graph(db,key)
            if graph["cancelled"] or db.execute("""UPDATE workflow_node SET status='PENDING'
                   WHERE workflow_id=? AND label=? AND status='WAITING'""",(key,label)).rowcount!=1:
                raise Conflict("no paused node with this label")

    def cancel(self,key):
        with self.ledger.transaction() as db:
            self._graph(db,key)
            db.execute("UPDATE workflow SET cancelled=1 WHERE id=?",(key,))
            nodes=db.execute("""SELECT t.id,t.state FROM task t JOIN workflow_node n ON n.task_id=t.id
                    WHERE n.workflow_id=?""",(key,)).fetchall()
            for node in nodes:
                if node["state"] not in TERMINAL:
                    db.execute("UPDATE task SET state='CANCELLED',revision=revision+1 WHERE id=?",(node["id"],))
                    self.ledger._append(db,node["id"],"state",{"from":node["state"],"to":"CANCELLED"})
            db.execute("""UPDATE workflow_node SET status='CANCELLED',lease=NULL,lease_until=NULL
                      WHERE workflow_id=? AND status NOT IN ('COMPLETE','FAILED','CANCELLED','BLOCKED')""",(key,))

    async def run_once(self, key):
        claim = self.claim(key)
        if claim is None:
            return None
        return await self._run_claim(claim)

    async def run_batch(self, key, *, limit):
        """Explicitly run one finite fixture batch; never refill or claim foreign work."""
        if type(limit) is not int or not 1 <= limit <= 4:
            raise ValueError("foreground batch limit must be from 1 to 4")
        claims = self._claim_batch(key, limit, fixture_only=True)
        results = await asyncio.gather(*(self._run_claim(claim) for claim in claims), return_exceptions=True)
        # Do not cancel a sibling that can still finish. Unexpected failures leave
        # the original lease and durable task state for the existing recovery path.
        return [result if not isinstance(result, BaseException) else {"label":claim["label"], "status":"INTERRUPTED"}
                for claim, result in zip(claims, results, strict=True)]

    async def _run_claim(self, claim):
        key = claim["workflow_id"]
        path = self.root / key / claim["label"]
        task = self.ledger.get(claim["task_id"])
        try:
            workspace = Workspace(path, readonly_prefixes={"inputs"})
            if task["workspace"] != workspace.identity():
                raise Conflict("node is bound to a different workspace")
            self._seed(claim, workspace, task["workspace"])
            if task["workspace"] != workspace.identity():
                raise Conflict("node is bound to a different workspace")
            engine = Engine(self.ledger,self.profiles,Broker(workspace.specs()),workspace=workspace.identity(),
                            extensions=self.extensions)
            task = await engine.run(task["id"])
            state = task["state"]
            outcome = state if state in TERMINAL else "WAITING"
            artifact = await workspace.read(claim["output"]) if outcome == "COMPLETE" and claim["output"] else None
            self.finish(claim,outcome,artifact=artifact)
        except (OSError, ValueError) as exc:
            outcome = "FAILED"
            try:
                self.finish(claim,outcome,failure=type(exc).__name__)
            except Conflict:
                return {"label":claim["label"], "status":"CONFLICT"}
        except Conflict:
            # A stale/lost lease cannot publish output. Do not cancel another worker's task.
            return {"label":claim["label"], "status":"CONFLICT"}
        return {"label":claim["label"], "status":outcome}
