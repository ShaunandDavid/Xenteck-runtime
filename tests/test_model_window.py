"""--model-context: an operator cap on the local model window that budgets fit and requests never exceed."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import (OPEN_SEAT_LIMITS, ProfileLimits, ProviderLimit, ProviderRegistry, fitted_limits)
from xenteck.ollama import OllamaProvider
from xenteck.policy import Broker
from xenteck.workspace import Workspace

DONE = json.dumps({"message": {"role": "assistant", "content": "ok"}, "done": True})


def settings(limits):
    return ProviderRegistry({"local": object()}, profile_limits={"local": limits}).settings_for("local", prior_turns=0)


class ModelWindow(unittest.IsolatedAsyncioTestCase):
    async def collect(self, provider, messages, limits=OPEN_SEAT_LIMITS, tools=()):
        return [event async for event in provider.generate(messages, list(tools), settings(limits))]

    async def test_the_cap_sets_the_window_the_host_allocates(self):
        sent = []
        provider = OllamaProvider("qwen3:4b", transport=lambda body: sent.append(body) or [DONE], context_tokens=16_384)
        await self.collect(provider, [{"role": "user", "content": "hi"}])
        self.assertEqual(sent[0]["options"]["num_ctx"], 16_384)
        self.assertLessEqual(sent[0]["options"]["num_predict"], 16_384 // 4)
        # Without a cap the open budget asks for a window far past a small host.
        sent.clear()
        await self.collect(OllamaProvider("qwen3:4b", transport=lambda body: sent.append(body) or [DONE]),
                           [{"role": "user", "content": "hi"}])
        self.assertGreater(sent[0]["options"]["num_ctx"], 100_000)
        print("The operator's window cap set the context the local model host allocates")

    async def test_an_oversized_request_is_refused_before_it_is_sent(self):
        sent = []
        provider = OllamaProvider("qwen3:4b", transport=lambda body: sent.append(body) or [DONE], context_tokens=4_096)
        with self.assertRaisesRegex(ProviderLimit, "over the 4096-token model window"):
            await self.collect(provider, [{"role": "user", "content": "x" * 20_000}])
        self.assertEqual(sent, [])
        print("A request too large for the model window was refused instead of silently cut")

    async def test_the_engine_reports_the_window_reason(self):
        provider = OllamaProvider("qwen3:4b", transport=lambda body: [DONE], context_tokens=4_096)
        with TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory) / "state.sqlite")
            engine = Engine(ledger, ProviderRegistry({"local": provider}, profile_limits={"local": OPEN_SEAT_LIMITS}),
                            Broker([]))
            task = ledger.create("y" * 30_000, profile="local")
            self.assertEqual((await engine.run(task))["state"], "FAILED")
            [code] = [e["payload"]["code"] for e in ledger.events(task) if e["kind"] == "failure"]
            self.assertRegex(code, r"^provider failed: ProviderLimit: request needs about \d+ tokens, over the 4096")

    def test_fitted_limits_only_shrink(self):
        fitted = fitted_limits(OPEN_SEAT_LIMITS, 16_384, 10_000)
        self.assertLess(fitted.context_bytes, OPEN_SEAT_LIMITS.context_bytes)
        self.assertLessEqual(fitted.context_bytes + 10_000, int(16_384 * 0.75 * 2.5))
        self.assertLessEqual(fitted.tool_result_bytes, fitted.context_bytes // 4)
        self.assertEqual(fitted.provider_seconds, 300)
        small = ProfileLimits()
        self.assertEqual(fitted_limits(small, 131_072, 10_000), small)
        for bad in (2_048, 200_000, "16384", True):
            with self.subTest(bad), self.assertRaises(ValueError):
                fitted_limits(OPEN_SEAT_LIMITS, bad, 0)
        with self.assertRaisesRegex(ValueError, "no room"):
            fitted_limits(OPEN_SEAT_LIMITS, 4_096, 7_000)
        with self.assertRaises(ValueError):
            OllamaProvider("qwen3:4b", context_tokens=1_000)

    def test_runtime_flag_fits_the_open_budget(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "work").mkdir()
            work = Workspace(root / "work")
            _, engine = build_runtime(root / "a.sqlite", work, "qwen3:4b", seat_budget="open", model_context=16_384)
            limits = engine.providers.limits_for("local")
            self.assertLess(limits.context_bytes, int(16_384 * 0.75 * 2.5))
            self.assertEqual(engine.providers.resolve("local").context_tokens, 16_384)
            with self.assertRaisesRegex(ValueError, "--model-context needs --local-model"):
                build_runtime(root / "b.sqlite", work, model_context=16_384)

    def test_model_seconds_lets_a_slow_host_take_longer_per_call(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "work").mkdir()
            work = Workspace(root / "work")
            _, engine = build_runtime(root / "a.sqlite", work, "qwen3:4b", seat_budget="open", model_seconds=1_200,
                                      model_context=16_384)
            self.assertEqual((engine.providers.resolve("local").timeout,
                              engine.providers.limits_for("local").provider_seconds), (1_200, 1_200))
            _, standard = build_runtime(root / "b.sqlite", work, "qwen3:4b", model_seconds=90)
            self.assertEqual((standard.providers.resolve("local").timeout,
                              standard.providers.limits_for("local").provider_seconds), (90, 90))
            _, default = build_runtime(root / "c.sqlite", work, "qwen3:4b", seat_budget="open")
            self.assertEqual(default.providers.resolve("local").timeout, 300)
            for bad in (0, 3_601, True):
                with self.subTest(bad), self.assertRaises(ValueError):
                    build_runtime(root / "d.sqlite", work, "qwen3:4b", model_seconds=bad)
            with self.assertRaisesRegex(ValueError, "--model-seconds needs --local-model"):
                build_runtime(root / "e.sqlite", work, model_seconds=600)
