"""Local Ollama plus Google AI Studio Gemini and Groq support for NOVA."""
import json
from pathlib import Path

import requests

try:
    import keyring
except ImportError:
    keyring = None

SETTINGS_PATH = Path.home() / ".nova" / "providers.json"
SERVICE = "NOVA-Agent"
GEMINI_KEY_NAME = "google-ai-studio"
GROQ_KEY_NAME = "groq"


class ProviderError(RuntimeError):
    pass


def load_settings():
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


class MultiProviderClient:
    """Drop-in chat client for Ollama, Gemini and Groq models."""

    def __init__(self):
        from nova.ollama_client import OllamaClient
        self.local = OllamaClient()

    def _get_key(self, key_name, provider_name):
        if keyring is None:
            raise ProviderError("The keyring package is unavailable. Reinstall NOVA.")
        try:
            return keyring.get_password(SERVICE, key_name)
        except Exception as exc:
            raise ProviderError(f"Secure storage could not read the {provider_name} API key.") from exc

    def _gemini_key(self):
        return self._get_key(GEMINI_KEY_NAME, "Google AI Studio")

    def _groq_key(self):
        return self._get_key(GROQ_KEY_NAME, "Groq")

    def list_models(self):
        try:
            models = self.local.list_models()
        except Exception:
            models = []

        gemini_key = self._gemini_key()
        if gemini_key:
            try:
                response = requests.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    headers={"x-goog-api-key": gemini_key}, timeout=25,
                )
                response.raise_for_status()
                for item in response.json().get("models", []):
                    methods = item.get("supportedGenerationMethods", [])
                    name = item.get("name", "")
                    if "generateContent" in methods and name.startswith("models/"):
                        models.append("gemini:" + name.removeprefix("models/"))
            except requests.RequestException as exc:
                detail = f" (HTTP {exc.response.status_code})" if exc.response is not None else ""
                raise ProviderError(
                    "Google AI Studio could not list models" + detail +
                    ". Check the API key and internet connection."
                ) from exc

        groq_key = self._groq_key()
        if groq_key:
            try:
                response = requests.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {groq_key}"}, timeout=25,
                )
                response.raise_for_status()
                for item in response.json().get("data", []):
                    model_id = item.get("id")
                    if model_id:
                        models.append("groq:" + model_id)
            except requests.RequestException as exc:
                detail = f" (HTTP {exc.response.status_code})" if exc.response is not None else ""
                raise ProviderError(
                    "Groq could not list models" + detail +
                    ". Check the API key and internet connection."
                ) from exc

        return models

    def chat(self, messages, model="qwen2.5-coder:1.5b", on_token=None, json_mode=False):
        model = str(model)
        if model.startswith("gemini:"):
            return self._gemini_chat(messages, model, on_token, json_mode)
        if model.startswith("groq:"):
            return self._groq_chat(messages, model, on_token, json_mode)
        return self.local.chat(messages, model=model, on_token=on_token, json_mode=json_mode)

    def _gemini_chat(self, messages, model, on_token=None, json_mode=False):
        api_key = self._gemini_key()
        if not api_key:
            raise ProviderError("Add your Google AI Studio API key using its API Key box.")
        model_id = model.split(":", 1)[1]
        contents = []
        system_instruction = None
        for item in messages:
            role = item.get("role", "user")
            body = item.get("content", "")
            if not isinstance(body, str):
                body = str(body)
            if role == "system":
                system_instruction = body
                continue
            gemini_role = "model" if role == "assistant" else "user"
            if contents and contents[-1]["role"] == gemini_role:
                contents[-1]["parts"].append({"text": body})
            else:
                contents.append({"role": gemini_role, "parts": [{"text": body}]})
        payload = {"contents": contents, "generationConfig": {"temperature": 0.2}}
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + model_id + ":generateContent"
        )
        try:
            response = requests.post(
                url, headers={"x-goog-api-key": api_key}, json=payload, timeout=180,
            )
            response.raise_for_status()
            data = response.json()
            result = "".join(
                part.get("text", "")
                for part in data["candidates"][0]["content"]["parts"]
                if isinstance(part, dict)
            )
            if not result:
                raise ProviderError("Gemini returned an empty response.")
            if on_token:
                on_token(result)
            return result
        except requests.RequestException as exc:
            detail = f" (HTTP {exc.response.status_code})" if exc.response is not None else ""
            raise ProviderError(f"Google AI Studio request failed{detail}: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Google AI Studio returned an unexpected response.") from exc

    def _groq_chat(self, messages, model, on_token=None, json_mode=False):
        api_key = self._groq_key()
        if not api_key:
            raise ProviderError("Add your Groq API key using the Groq API Key box.")
        model_id = model.split(":", 1)[1]
        payload = {"model": model_id, "messages": messages, "temperature": 0.2}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            response = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload, timeout=180,
            )
            response.raise_for_status()
            data = response.json()
            result = data["choices"][0]["message"]["content"]
            if not result:
                raise ProviderError("Groq returned an empty response.")
            if on_token:
                on_token(result)
            return result
        except requests.RequestException as exc:
            detail = f" (HTTP {exc.response.status_code})" if exc.response is not None else ""
            raise ProviderError(f"Groq request failed{detail}: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Groq returned an unexpected response.") from exc


def install_provider_controls(app):
    """Add separate inline API-key fields for Google AI Studio and Groq."""
    import tkinter as tk

    def add_provider_button(label, key_name, provider_label, refresh_hint):
        panel = tk.Frame(
            app.sidebar, bg="#202024", highlightthickness=1,
            highlightbackground="#34343A",
        )
        panel.pack(fill="x", padx=14, pady=(0, 8))
        button = tk.Button(
            panel, text=label,
            command=lambda: _toggle_key_field(
                app, panel, button, key_name, provider_label, refresh_hint
            ),
            bg="#27272A", fg="#F4F4F5", activebackground="#34343A",
            activeforeground="#FFFFFF", relief="flat", bd=0,
            padx=10, pady=9, cursor="hand2", font=("Segoe UI", 9),
        )
        button.pack(fill="x")
        return panel, button

    app._gemini_key_panel, app._gemini_key_button = add_provider_button(
        "⚿  Google AI Studio · API Key",
        GEMINI_KEY_NAME, "Google AI Studio", "Gemini",
    )
    app._groq_key_panel, app._groq_key_button = add_provider_button(
        "⚿  Groq · API Key",
        GROQ_KEY_NAME, "Groq", "Groq",
    )


def _toggle_key_field(app, panel, button, key_name, provider_label, model_label):
    import tkinter as tk

    entry_attr = "_key_entry_" + key_name.replace("-", "_")
    hint_attr = "_key_hint_" + key_name.replace("-", "_")
    existing = getattr(app, entry_attr, None)
    if existing is not None:
        existing.destroy()
        setattr(app, entry_attr, None)
        hint = getattr(app, hint_attr, None)
        if hint is not None:
            hint.destroy()
            setattr(app, hint_attr, None)
        return

    field = tk.Entry(
        panel, bg="#222226", fg="#F4F4F5", insertbackground="#FFFFFF",
        relief="flat", show="•", font=("Segoe UI", 9),
    )
    field.pack(fill="x", padx=9, pady=(8, 3), ipady=7)
    field.focus_set()
    setattr(app, entry_attr, field)

    hint = tk.Label(
        panel, text="Paste API key, then press Enter",
        bg="#202024", fg="#A1A1AA", font=("Segoe UI", 7),
    )
    hint.pack(anchor="w", padx=9, pady=(0, 7))
    setattr(app, hint_attr, hint)

    def submit(_event=None):
        key = field.get().strip()
        if not key:
            hint.configure(text="Paste your API key first.", fg="#EF4444")
            return "break"
        if keyring is None:
            hint.configure(text="Secure key storage is unavailable.", fg="#EF4444")
            return "break"
        try:
            keyring.set_password(SERVICE, key_name, key)
        except Exception as exc:
            hint.configure(text=f"Could not save key: {exc}", fg="#EF4444")
            return "break"
        hint.configure(text=f"{provider_label} key saved. Loading models…", fg="#22C55E")
        field.configure(state="disabled")
        app._refresh_models()
        return "break"

    field.bind("<Return>", submit)
