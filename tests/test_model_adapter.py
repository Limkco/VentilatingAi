import unittest
from unittest.mock import patch

from ventilating_ai.model_adapter import run_local_model


class ModelAdapterTests(unittest.TestCase):
    def test_unconfigured_model_returns_explicit_placeholder_marker(self):
        result = run_local_model({"prompt": "hello"})
        self.assertEqual(result["backend"], "placeholder")
        self.assertTrue(result["fallback"])
        self.assertEqual(result["fallback_reason"], "ollama_model_not_configured")

    def test_non_loopback_ollama_endpoint_is_refused_without_network_call(self):
        result = run_local_model({"prompt": "private"}, "model", "http://example.com:11434")
        self.assertEqual(result["backend"], "placeholder")
        self.assertTrue(result["fallback"])

    @patch("ventilating_ai.model_adapter.urlopen")
    def test_ollama_adapter_uses_local_generate_api(self, mocked_urlopen):
        response = mocked_urlopen.return_value.__enter__.return_value
        response.read.return_value = b'{"response":"local answer"}'
        result = run_local_model({"prompt": "hello"}, "test-model")
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/generate")
        self.assertEqual(result["backend"], "ollama")
        self.assertFalse(result["fallback"])
        self.assertEqual(result["answer"], "local answer")


if __name__ == "__main__":
    unittest.main()
