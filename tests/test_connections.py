"""Adding, using and taking away APIs in the chat window (connections.py), and the Responses API adapter.

Everything runs against a stand-in HTTPS provider on loopback with made-up keys; no real provider is called.
"""
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import threading
import time
import unittest

try:
    import httpx
    import uvicorn
    from xenteck.api import create_app
except ImportError:
    httpx = None

from test_chat_window import HOST, Provider, Window, kinds, said
from test_hosted_seats import PUBLIC, certificate, files_with
from xenteck import hosted, openai_responses, tryout
from xenteck.connections import PRESETS, Connections, endpoint_for
from xenteck.models import ToolCall

KEYS = {name: f"made-up-{name}-" + secrets.token_hex(12) for name in ("openrouter", "openai", "anthropic", "acme")}


def presets():
    paths = {"openrouter": "/api/v1/chat/completions", "openai": "/v1/responses", "anthropic": "/v1/messages"}
    return {label: PRESETS[label] | {"endpoint": f"https://{HOST}{path}", "model": "maker/one"} for label, path in paths.items()}


def answered(*output, status="completed", **more):
    return {"id": "resp_1", "object": "response", "status": status, "output": list(output),
            "usage": {"input_tokens": 50, "output_tokens": 7, "total_tokens": 57}} | more


def message(text):
    return {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def wanted(ident, name, arguments):
    return {"type": "function_call", "id": "fc_" + ident, "call_id": ident, "name": name, "arguments": json.dumps(arguments)}


THOUGHT = {"type": "reasoning", "id": "rs_1", "summary": [], "content": None, "encrypted_content": "sealed"}


class ApisWindow(Window):
    """The starter's own server: no profile and no key beforehand, only what the window adds."""

    def __init__(self, root, replies=()):
        self.root = Path(root)
        key, cert = certificate(self.root / "cert", HOST)
        self.provider = Provider(key, cert, replies=replies)
        self.provider.keys = set(KEYS.values())
        self.stop_provider = self.provider.thread()
        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)
        (self.root / "work").mkdir()
        self.keys = self.config / "hosted-keys.json"

        async def resolver(host):
            return [PUBLIC]
        self.network = hosted.Network(resolver=resolver, dial=lambda a, p: ("127.0.0.1", self.provider.port), cafile=str(cert))
        self.token = secrets.token_urlsafe(48)
        self.start()

    def start(self):
        apis = self.apis()
        app = create_app(str(self.root / "state.sqlite"), str(self.root / "work"), self.token, chat={"can": ["files"]},
                         seat={"seat_budget": "open", "tryout": True, "hosted": True, "hosted_seat": apis} | self.beside(apis))
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", access_log=False))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"
        self.http = httpx.Client(base_url=self.url, headers={"authorization": "Bearer " + self.token}, trust_env=False, timeout=20)

    def beside(self, apis):
        """What else the window has, made with the same APIs."""
        return {}

    def apis(self):
        return Connections(self.config, self.keys, write=tryout.private_write, inside=(self.root / "work",),
                           network=self.network, timeout=20, presets=presets())


@unittest.skipIf(httpx is None, "the api and test-api extras are not installed")
class AddingApis(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def window(self, *replies):
        window = ApisWindow(self.root, replies)
        self.addCleanup(window.close)
        return window

    def test_from_no_api_to_three_and_a_conversation_that_moves_between_them(self):
        window = self.window()
        self.assertIsNone(window.http.get("/chat/setup").json()["model"])
        self.assertEqual(window.http.get("/chat/models").json(), [])
        refused = window.http.post("/chats", json={"text": "hi"})
        self.assertEqual((refused.status_code, "no API is connected yet" in refused.text), (422, True))

        added = window.post("/chat/apis", api="openrouter", key=f"  {KEYS['openrouter']}\n")
        self.assertEqual(added, {"label": "openrouter", "name": "OpenRouter", "limit": 10, "left": 9.5, "models": 2,
                                 "model": "maker/one"})
        window.post("/chat/apis", api="openai", key=KEYS["openai"])
        window.post("/chat/apis", api="anthropic", key=KEYS["anthropic"])
        found = {row["id"]: row["api"] for row in window.http.get("/chat/models").json()}
        self.assertEqual({found["maker/two"], found["@openai/maker/two"], found["@anthropic/maker/two"]},
                         {"OpenRouter", "OpenAI", "Anthropic"})

        # One conversation: OpenRouter, then OpenAI (with a tool call), each with its own key and wire form.
        window.provider.replies = [said("One here.")]
        key = window.post("/chats", text="Who is there?", model="maker/one")["id"]
        window.rest(key)
        window.provider.replies = [answered(THOUGHT, wanted("c9", "file_write", {"path": "two.txt", "text": "2"})),
                                   answered(message("Two here."))]
        window.post(f"/chats/{key}/messages", text="Now you", model="@openai/maker/two")
        view = window.rest(key)
        self.assertEqual([i["text"] for i in kinds(view, "model")], ["One here.", "Two here."])
        self.assertEqual(((self.root / "work" / "two.txt").read_text(), view["model"]), ("2", "@openai/maker/two"))
        posts = [(line.split()[1], headers["authorization"], body) for line, headers, body in window.provider.requests
                 if line.startswith("POST")]
        self.assertEqual([(path, auth) for path, auth, _ in posts], [
            ("/api/v1/chat/completions", "Bearer " + KEYS["openrouter"]), *[("/v1/responses", "Bearer " + KEYS["openai"])] * 2])
        body = posts[-1][2]
        self.assertEqual((body["model"], body["store"]), ("maker/two", False))
        self.assertEqual([item.get("type", item.get("role")) for item in body["input"]],
                         ["user", "assistant", "user", "reasoning", "function_call", "function_call_output"])
        self.assertEqual((body["input"][3]["encrypted_content"], body["input"][-1]["call_id"]), ("sealed", "c9"))

        # The keys are in the private file and nowhere else on this machine, and no route gives one back.
        for name in ("openrouter", "openai", "anthropic"):
            self.assertEqual(files_with(self.root, KEYS[name]), [str(window.keys)])
        shown = window.http.get("/chat/apis").text + window.http.get("/chat/setup").text + json.dumps(view)
        self.assertFalse(any(value in shown for value in KEYS.values()))
        self.assertEqual({p.stat().st_mode & 0o777 for p in [window.keys, *window.config.rglob("*.json")]}, {0o600})

        # A restart finds them again; taking one away leaves its conversations to go on with another.
        window.http.close()
        window.server.should_exit = True
        window.thread.join(15)
        window.start()
        self.assertEqual([a["label"] for a in window.http.get("/chat/apis").json()["connected"]],
                         ["openrouter", "anthropic", "openai"])
        window.post("/chat/apis/openai/remove")
        self.assertNotIn(KEYS["openai"], window.keys.read_text())
        window.post(f"/chats/{key}/messages", text="Still there?")
        view = window.rest(key)
        self.assertIn("the API called openai is not connected", kinds(view, "ended")[-1]["reason"])
        window.provider.replies = [said("Back on one.")]
        window.post(f"/chats/{key}/messages", text="Then you", model="maker/one")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Back on one.")

    def test_a_wrong_key_is_named_and_not_saved_and_never_repeated(self):
        window = self.window()
        wrong = "made-up-wrong-" + secrets.token_hex(12)
        for api in ("openrouter", "openai", "anthropic"):
            answer = window.http.post("/chat/apis", json={"api": api, "key": wrong})
            self.assertEqual(answer.status_code, 422)
            self.assertIn("refused the key (HTTP 401). Nothing was saved.", answer.text)
            self.assertNotIn(wrong, answer.text)
        for body in ({"api": "openai", "key": wrong, "surprise": wrong}, {"api": "openai", "key": [wrong]},
                     {"api": "other", "key": wrong}, {"api": "other", "key": wrong, "name": "x", "address": "http://a.b/v1"},
                     {"api": "other", "key": wrong, "name": "x", "address": "https://127.0.0.1/v1"}):
            answer = window.http.post("/chat/apis", json=body)
            self.assertEqual((answer.status_code, wrong in answer.text), (422, False), answer.text)
        self.assertFalse(window.keys.exists())
        self.assertEqual(files_with(self.root, wrong), [])
        self.assertEqual(window.http.get("/chat/apis").json()["connected"], [])
        bare = httpx.Client(base_url=window.url, trust_env=False)
        self.assertEqual([bare.get("/chat/apis").status_code, bare.post("/chat/apis", json={}).status_code,
                          bare.post("/chat/apis/openai/remove").status_code], [401] * 3)
        bare.close()

    def test_another_company_by_its_address_and_a_new_key_for_it(self):
        window = self.window()
        added = window.post("/chat/apis", api="other", key=KEYS["acme"], name="Acme AI", address=f"{HOST}/v1/")
        self.assertEqual((added["label"], added["model"]), ("acme-ai", "@acme-ai/maker/one"))
        window.provider.replies = [said("Acme speaking.")]
        key = window.post("/chats", text="hi", model="@acme-ai/maker/one")["id"]
        self.assertEqual(kinds(window.rest(key), "model")[0]["text"], "Acme speaking.")
        self.assertEqual(window.provider.requests[-1][0].split()[1], "/v1/chat/completions")
        window.post("/chat/apis", api="acme-ai", key=KEYS["openai"])
        self.assertEqual(json.loads(window.keys.read_text()), {"acme-ai": KEYS["openai"]})
        window.provider.catalog = {"error": "no such thing"}
        silent = window.http.post("/chat/apis", json={"api": "other", "key": KEYS["acme"], "name": "Quiet", "address": f"{HOST}/v1"})
        self.assertEqual((silent.status_code, "name of one of its models" in silent.text), (422, True))
        added = window.post("/chat/apis", api="other", key=KEYS["acme"], name="Quiet", address=f"{HOST}/v1", model="q-1")
        self.assertEqual((added["model"], added["models"]), ("@quiet/q-1", 0))


class ResponsesWire(unittest.TestCase):
    NAMES = {"shell_run": "shell.run"}

    def test_addresses(self):
        for given, expected in ((" api.acme.com/v1/ ", ("https://api.acme.com/v1/chat/completions", "openai")),
                                ("https://api.acme.com/v1/responses", ("https://api.acme.com/v1/responses", "responses")),
                                ("https://api.acme.com/v1/messages", ("https://api.acme.com/v1/messages", "anthropic"))):
            self.assertEqual(endpoint_for(given), expected)
        for given in ("http://api.acme.com/v1", "https://localhost/v1", "https://10.0.0.1/v1", "https://a:b@acme.com/v1", ""):
            with self.assertRaises(ValueError):
                endpoint_for(given)

    def test_the_presets_are_plain_https_addresses_this_runtime_can_use(self):
        for label, entry in PRESETS.items():
            hosted.endpoint_parts(entry["endpoint"])
            self.assertIn(entry["protocol"], hosted.PROTOCOLS)
            self.assertTrue(entry["endpoint"].endswith("/" + hosted._LISTS[entry["protocol"]][0]))
            self.assertTrue(hosted._MODEL.fullmatch(entry["model"]))

    def test_calls_from_before_a_restart_or_another_model_go_back_plain(self):
        history = [{"role": "system", "content": "brief"}, {"role": "user", "content": "go"},
                   {"role": "assistant", "content": "", "tool_calls": [{"name": "shell.run", "arguments": {"command": "ls"}}]},
                   {"role": "tool", "content": "a.txt"}, {"role": "assistant", "content": ""}, {"role": "user", "content": "more"}]
        tools = [{"name": "shell.run", "description": "Run", "parameters": {"type": "object"}}]
        body = openai_responses.request("m", history, tools, 99, hosted.plain_name, openai_responses.Memory())
        self.assertEqual((body["instructions"], body["max_output_tokens"]), ("brief", 99))
        self.assertEqual(body["input"], [
            {"role": "user", "content": "go"},
            {"type": "function_call", "call_id": "call_xt2_0", "name": "shell_run", "arguments": '{"command": "ls"}'},
            {"type": "function_call_output", "call_id": "call_xt2_0", "output": "a.txt"},
            {"role": "assistant", "content": "(empty answer)"}, {"role": "user", "content": "more"}])
        self.assertEqual(body["tools"], [{"type": "function", "name": "shell_run", "description": "Run",
                                          "parameters": {"type": "object"}, "strict": False}])

    def test_replies_cut_short_broken_or_garbled(self):
        memory = openai_responses.Memory()

        def parse(reply):
            return openai_responses.parse(json.dumps(reply).encode(), self.NAMES, memory)
        text, calls, short, usage, _ = parse(answered(message("half"), status="incomplete",
                                                      incomplete_details={"reason": "max_output_tokens"}))
        self.assertEqual((text, short, usage.output_tokens), ("half", "max_output_tokens", 7))
        self.assertIsNone(memory.find("half", []))
        garbled = wanted("c", "shell_run", {}) | {"arguments": '{"comm'}
        self.assertEqual(parse(answered(garbled))[1], [ToolCall("shell.run", {})])
        self.assertEqual(parse(answered(status="failed", error={"code": "x", "message": "broke"}))[2:5:2],
                         ("failed", {"code": "x", "message": "broke"}))
        for bad in (b"[]", b"<html>", b'{"output": []}'):
            with self.assertRaises(ValueError):
                openai_responses.parse(bad, self.NAMES, memory)


if __name__ == "__main__":
    unittest.main()
