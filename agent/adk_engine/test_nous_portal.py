"""Offline tests for Nous Portal OAuth helpers, free-model discovery and the swarm runner."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent.adk_engine.nous_free_models import NousModelCatalog, is_free_model
from agent.adk_engine.nous_portal_oauth import NousHTTPError, NousPortalAuth, parse_expiry
from agent.adk_engine.nous_swarm import NousSwarm


class FakeAuth:
    def __init__(self, root: Path) -> None:
        self.store_dir = root / "data" / "adk" / "nous_portal"
        self.inference_url = "http://fake/v1"

    def get_api_key(self, min_ttl: int = 120) -> str:
        return "k"

    def invalidate_agent_key(self) -> None:
        pass


class FakeCatalog:
    def __init__(self, ids):
        self.ids = ids

    def get_free_models(self, force: bool = False):
        return [{"id": i} for i in self.ids]


class FakeClient:
    def __init__(self, bad=()):
        self.bad = set(bad)
        self.calls = []

    def chat(self, model, messages, max_tokens=None, temperature=None):
        self.calls.append(model)
        if model in self.bad:
            raise NousHTTPError(429, "rate limited")
        return {"text": f"answer-from-{model}", "usage": {}}


class FreeModelTests(unittest.TestCase):
    def test_is_free_model(self):
        self.assertTrue(is_free_model({"id": "x/y:free"}))
        self.assertTrue(is_free_model({"id": "a", "pricing": {"prompt": "0", "completion": "0"}}))
        self.assertTrue(is_free_model({"id": "a", "pricing": {"prompt": 0.0, "completion": "$0"}}))
        self.assertFalse(is_free_model({"id": "a", "pricing": {"prompt": "0.001", "completion": "0"}}))
        self.assertFalse(is_free_model({"id": "a"}))
        self.assertFalse(is_free_model({"id": "text-embedding-free:free"}))

    def test_catalog_reads_and_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth = FakeAuth(Path(tmp))
            body = {"data": [
                {"id": "hermes-free", "pricing": {"prompt": "0", "completion": "0"}},
                {"id": "paid", "pricing": {"prompt": "1", "completion": "2"}},
            ]}
            with mock.patch("agent.adk_engine.nous_free_models.http_json", return_value=(200, body)) as m:
                cat = NousModelCatalog(auth, ttl=60)
                self.assertEqual(cat.free_model_ids(), ["hermes-free"])
                cat.free_model_ids()
                self.assertEqual(m.call_count, 1)  # second call served from cache
                cat.free_model_ids(force=True)
                self.assertEqual(m.call_count, 2)
            # disk cache survives a failed refresh
            with mock.patch("agent.adk_engine.nous_free_models.http_json", side_effect=NousHTTPError(0, "down")):
                cat2 = NousModelCatalog(auth, ttl=0)
                self.assertEqual(cat2.free_model_ids(), ["hermes-free"])
                self.assertIn("down", cat2.last_error)


class OAuthHelperTests(unittest.TestCase):
    def test_parse_expiry(self):
        self.assertEqual(parse_expiry(100, now=1000.0), 1100.0)
        self.assertEqual(parse_expiry(2_000_000_000), 2_000_000_000.0)
        self.assertEqual(parse_expiry("2030-01-01T00:00:00Z"), 1893456000.0)
        self.assertEqual(parse_expiry(None), 0.0)

    def test_stored_agent_key_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth = NousPortalAuth(tmp)
            auth._save({"access_token": "a", "agent_key": "AK", "agent_key_expires_at": time.time() + 3600})
            with mock.patch.dict("os.environ", {"NOUS_API_KEY": ""}):
                self.assertEqual(auth.get_api_key(), "AK")
                self.assertTrue(auth.status()["logged_in"])
                self.assertTrue(auth.logout())


class SwarmTests(unittest.TestCase):
    def _swarm(self, ids, bad=()):
        tmp = tempfile.mkdtemp()
        return NousSwarm(tmp, auth=FakeAuth(Path(tmp)), catalog=FakeCatalog(ids),
                         client=FakeClient(bad), persist=False)

    def test_distribute_with_failover(self):
        sw = self._swarm(["m1", "m2", "m3"], bad={"m1"})
        rep = sw.run(["a", "b", "c"], strategy="distribute")
        self.assertTrue(rep.ok)
        self.assertTrue(all(r.model != "m1" for r in rep.results))

    def test_race(self):
        sw = self._swarm(["m1", "m2"], bad={"m1"})
        rep = sw.run("hi", strategy="race", n=2)
        self.assertTrue(rep.ok)
        self.assertEqual(rep.final_text, "answer-from-m2")

    def test_ensemble(self):
        sw = self._swarm(["m1", "m2"])
        rep = sw.run("hi", strategy="ensemble", n=2)
        self.assertTrue(rep.ok)
        self.assertTrue(rep.final_text.startswith("answer-from-"))

    def test_no_models(self):
        rep = self._swarm([]).run("hi", strategy="race")
        self.assertFalse(rep.ok)

    def test_bad_strategy(self):
        with self.assertRaises(ValueError):
            self._swarm(["m1"]).run("hi", strategy="nope")


if __name__ == "__main__":
    unittest.main()