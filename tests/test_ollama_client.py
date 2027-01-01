import unittest
from unittest.mock import MagicMock, patch

import requests

from nova.ollama_client import OllamaClient, OllamaError


class OllamaClientTests(unittest.TestCase):
    def test_missing_local_model_has_actionable_message(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        response.status_code = 404
        response.json.return_value = {"error": "model not found"}
        response.raise_for_status.side_effect = requests.HTTPError(
            "404 model not found", response=response
        )

        with patch("nova.ollama_client.requests.post", return_value=response):
            with self.assertRaisesRegex(
                OllamaError, "ollama pull qwen2.5vl:3b"
            ):
                OllamaClient().chat([], model="qwen2.5vl:3b")


if __name__ == "__main__":
    unittest.main()
