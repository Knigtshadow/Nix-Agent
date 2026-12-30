import unittest

import local_anthropic_bridge as bridge


class SystemPromptTest(unittest.TestCase):
    def test_top_level_system_reaches_the_model(self):
        for system in ("You are Orion.", [{"type": "text", "text": "You are Orion."}]):
            out = bridge._request_messages({"system": system, "messages": [{"role": "user", "content": "hi"}]})
            self.assertEqual(out[0], {"role": "system", "content": "You are Orion."})
            self.assertEqual(out[1], {"role": "user", "content": "hi"})

    def test_no_system_adds_nothing(self):
        out = bridge._request_messages({"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(out, [{"role": "user", "content": "hi"}])

    def test_a_local_model_stays_on_this_computer(self):
        url, headers, body = bridge.route({"model": "local:Qwen", "messages": [
            {"role": "system", "content": "a"}, {"role": "user", "content": "b"}, {"role": "system", "content": "c"}]})
        self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/v1/chat/completions$")
        self.assertNotIn("Authorization", headers)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user", "user"])

    def test_other_models_keep_their_route(self):
        body = {"model": "some/model:free", "messages": []}
        self.assertEqual(bridge.route(body)[0], f"{bridge.UPSTREAM}/v1/chat/completions")


if __name__ == "__main__":
    unittest.main()
