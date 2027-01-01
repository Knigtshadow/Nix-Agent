"""The agent loop's limits in the server. Compaction itself is tested in test_token_saver."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402


class LimitsTest(unittest.TestCase):
    def test_turn_and_output_limits_are_raised(self):
        self.assertGreaterEqual(server.MAX_TURNS, 60)
        self.assertGreaterEqual(server.SUBAGENT_MAX_TURNS, 20)
        self.assertGreaterEqual(server.WRITING_SUBAGENT_MAX_TURNS, 50)
        self.assertGreaterEqual(server.TOOL_OUTPUT_CAP, 20_000)

    def test_budget_uses_the_window_the_provider_reports(self):
        old = server._model_cache.get("models")
        self.addCleanup(server._model_cache.__setitem__, "models", old)
        server._model_cache["models"] = [{"id": "vendor/small", "context_length": 32_000}]
        self.assertEqual(server._context_budget("vendor/small"), 19_200)

    def test_local_models_are_budgeted_to_a_local_window(self):
        for model in ("local:some-gguf", "custom-openai/llama3"):
            self.assertLess(server._context_budget(model), 40_000, model)


if __name__ == "__main__":
    unittest.main()
