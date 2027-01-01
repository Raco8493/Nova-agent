"""Small synchronous client for the local Ollama HTTP API."""
import json
import requests


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, base_url="http://127.0.0.1:11434", timeout=180):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def list_models(self):
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=10)
            response.raise_for_status()
            return [item.get("name", "") for item in response.json().get("models", [])]
        except requests.RequestException as exc:
            raise OllamaError("Cannot connect to Ollama. Is Ollama running?") from exc

    def chat(self, messages, model="qwen2.5-coder:1.5b", on_token=None, json_mode=False):
        payload = {"model": model, "messages": messages, "stream": True,
                   "options": {"temperature": 0.2, "top_p": 0.8,
                               "num_ctx": 4096, "num_predict": 512}}
        if json_mode:
            payload["format"] = "json"
        try:
            with requests.post(f"{self.base_url}/api/chat", json=payload,
                               stream=True, timeout=self.timeout) as response:
                response.raise_for_status()
                full = []
                for line in response.iter_lines(decode_unicode=True):
                    if not line:
                        continue
                    item = json.loads(line)
                    token = item.get("message", {}).get("content", "")
                    if token:
                        full.append(token)
                        if on_token:
                            on_token(token)
                    if item.get("done"):
                        break
                return "".join(full)
        except requests.HTTPError as exc:
            response = exc.response
            status = response.status_code if response is not None else "unknown"
            details = ""
            if response is not None:
                try:
                    details = str(response.json().get("error", "")).strip()
                except (ValueError, AttributeError):
                    details = ""
            if status == 404:
                raise OllamaError(
                    f"Local Ollama model '{model}' was not found. "
                    f"Install it with: ollama pull {model} "
                    "or choose the Groq vision model in Computer Use."
                ) from exc
            suffix = f" {details}" if details else ""
            raise OllamaError(f"Ollama returned HTTP {status}.{suffix}") from exc
        except requests.RequestException as exc:
            raise OllamaError(f"Ollama request failed: {exc}") from exc
