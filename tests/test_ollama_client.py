import unittest
from unittest.mock import patch

import requests

from nova.ollama_client import OllamaClient, OllamaError


class OllamaClientTests(unittest.TestCase):
    def test_missing_local_model_has_actionable_message(self):
        response = requests.Response()
        response.status_code = 404
        response.url = "http://127.0.0.1:11434/api/chat"
        response._content = b'{"error":"model not found"}'
        response.request = requests.Request("POST", response.url).prepare()

        with patch("nova.ollama_client.requests.post", return_value=response):
            with self.assertRaisesRegex(
                OllamaError, "ollama pull qwen2.5vl:3b"
            ):
                OllamaClient().chat([], model="qwen2.5vl:3b")


if __name__ == "__main__":
    unittest.main()
