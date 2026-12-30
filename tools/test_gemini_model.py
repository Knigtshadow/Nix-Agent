"""The model-only Google sign-in and the bridge's Gemini route."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

import gemini_model_auth as auth  # noqa: E402
import local_anthropic_bridge as bridge  # noqa: E402

CLIENT = {"installed": {"client_id": "cid", "client_secret": "sec", "project_id": "proj"}}


class SignInTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(auth, "DATA", Path(self.tmp.name)),
                      mock.patch.object(auth, "api_key", return_value="")):
            patch.start()
            self.addCleanup(patch.stop)

    def sign_in(self, expires_in=3600):
        auth.save_client(CLIENT)
        state = parse_qs(urlparse(auth.start_signin("http://127.0.0.1:1/cb")).query)["state"][0]
        reply = {"access_token": "first", "refresh_token": "keep", "expires_in": expires_in}
        with mock.patch.object(auth, "_token_request", return_value=reply) as ask:
            auth.finish_signin("code", state)
        return ask.call_args[0][0]

    def test_link_uses_pkce_and_the_exchange_proves_it(self):
        auth.save_client(CLIENT)
        query = parse_qs(urlparse(auth.start_signin("http://127.0.0.1:1/cb")).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertIn("code_verifier", self.sign_in())
        self.assertEqual(auth.auth_headers(), {"Authorization": "Bearer first", "x-goog-user-project": "proj"})

    def test_unknown_state_is_refused(self):
        auth.save_client(CLIENT)
        with self.assertRaises(ValueError):
            auth.finish_signin("code", "forged")

    def test_expired_token_is_refreshed_and_keeps_the_refresh_token(self):
        self.sign_in(expires_in=1)
        with mock.patch.object(auth, "_token_request", return_value={"access_token": "second"}) as ask:
            self.assertEqual(auth.access_token(), "second")
        self.assertEqual(ask.call_args[0][0]["grant_type"], "refresh_token")
        self.assertEqual(json.loads((auth.DATA / "auth/gemini_model_token.json").read_text())["refresh_token"], "keep")

    def test_sign_out_and_nothing_connected(self):
        self.sign_in()
        auth.sign_out()
        self.assertEqual(auth.source(), "")
        self.assertEqual(auth.catalog(), [])
        with self.assertRaises(RuntimeError):
            auth.auth_headers()

    def test_web_client_file_is_refused(self):
        with self.assertRaises(ValueError):
            auth.save_client({"web": CLIENT["installed"]})


class BridgeRouteTests(unittest.TestCase):
    def test_gemini_model_goes_to_google_with_effort(self):
        with mock.patch.object(bridge.gemini_model_auth, "auth_headers", return_value={"Authorization": "Bearer k"}):
            url, headers, payload = bridge.route({"model": "gemini-direct/gemini-helium-high", "messages": []})
        self.assertTrue(url.startswith(auth.BASE))
        self.assertEqual((payload["model"], payload["reasoning_effort"]), ("gemini-helium", "high"))
        self.assertEqual(headers["Authorization"], "Bearer k")

    def test_other_models_stay_on_the_local_proxy_without_google_headers(self):
        url, headers, payload = bridge.route({"model": "upstage/x:free", "messages": []})
        self.assertTrue(url.startswith(bridge.UPSTREAM))
        self.assertNotIn("x-goog-user-project", headers)
        self.assertNotIn("reasoning_effort", payload)

    def test_tuple_items_in_a_tool_schema_are_rewritten(self):
        tools = [{"name": "t", "input_schema": {"type": "object", "properties": {
            "color": {"type": "array", "items": [{"type": "number"}] * 3},
            "pair": {"type": "array", "items": [{"type": "number"}, {"type": "string"}]}}}}]
        props = bridge._to_openai_tools(tools)[0]["function"]["parameters"]["properties"]
        self.assertEqual(props["color"]["items"], {"type": "number"})
        self.assertEqual(props["pair"]["items"], {"anyOf": [{"type": "number"}, {"type": "string"}]})

    def test_thought_signature_is_sent_back_with_its_tool_call(self):
        bridge.remember_signature("call_1", {"google": {"thought_signature": "SIG"}})
        messages = [{"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "a", "arguments": "{}"}}]},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "never_seen", "type": "function", "function": {"name": "b", "arguments": "{}"}}]}]
        bridge.attach_signatures(messages)
        self.assertEqual(messages[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"], "SIG")
        self.assertEqual(messages[1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"],
                         "skip_thought_signature_validator")

    def test_parallel_calls_without_an_index_stay_separate(self):
        slots = {}
        first = bridge.slot_for(slots, {"id": "a", "function": {"name": "one"}})
        slots[first] = {"id": "a", "name": "one", "args": "{}"}
        self.assertNotEqual(bridge.slot_for(slots, {"id": "b", "function": {"name": "two"}}), first)
        self.assertEqual(bridge.slot_for(slots, {"function": {"arguments": "}"}}), first)


if __name__ == "__main__":
    unittest.main()
