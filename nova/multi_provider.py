"""Local Ollama plus Google AI Studio Gemini support for NOVA."""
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
    """Drop-in chat client for Ollama and Google AI Studio Gemini models."""

    def __init__(self):
        from nova.ollama_client import OllamaClient
        self.local = OllamaClient()

    def _gemini_key(self):
        if keyring is None:
            raise ProviderError("The keyring package is unavailable. Reinstall NOVA.")
        return keyring.get_password(SERVICE, GEMINI_KEY_NAME)

    def list_models(self):
        try:
            models = self.local.list_models()
        except Exception:
            models = []
        api_key = self._gemini_key()
        if api_key:
            try:
                response = requests.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    params={"key": api_key}, timeout=25,
                )
                response.raise_for_status()
                for item in response.json().get("models", []):
                    methods = item.get("supportedGenerationMethods", [])
                    name = item.get("name", "")
                    if "generateContent" in methods and name.startswith("models/"):
                        models.append("gemini:" + name.removeprefix("models/"))
            except requests.RequestException as exc:
                detail = ""
                if getattr(exc, "response", None) is not None:
                    detail = f" (HTTP {exc.response.status_code})"
                raise ProviderError(
                    "Google AI Studio could not list models" + detail +
                    ". Check the API key and internet connection."
                ) from exc
        return models

    def chat(self, messages, model="qwen2.5-coder:1.5b", on_token=None, json_mode=False):
        if not str(model).startswith("gemini:"):
            return self.local.chat(messages, model=model, on_token=on_token, json_mode=json_mode)
        api_key = self._gemini_key()
        if not api_key:
            raise ProviderError("Add your Google AI Studio API key using the API Key box.")
        model_id = str(model).split(":", 1)[1]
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
                url, params={"key": api_key}, json=payload, timeout=180,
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
            detail = ""
            if getattr(exc, "response", None) is not None:
                detail = f" (HTTP {exc.response.status_code})"
            raise ProviderError(f"Google AI Studio request failed{detail}: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("Google AI Studio returned an unexpected response.") from exc


def install_provider_controls(app):
    """Add a compact inline Google AI Studio API-key field."""
    import tkinter as tk

    panel = tk.Frame(app.sidebar, bg="#202024", highlightthickness=1,
                     highlightbackground="#34343A")
    panel.pack(fill="x", padx=14, pady=(0, 12))
    button = tk.Button(
        panel, text="⚿  Google AI Studio · API Key",
        command=lambda: _toggle_key_field(app, panel, button),
        bg="#27272A", fg="#F4F4F5", activebackground="#34343A",
        activeforeground="#FFFFFF", relief="flat", bd=0,
        padx=10, pady=9, cursor="hand2", font=("Segoe UI", 9),
    )
    button.pack(fill="x")
    app._gemini_key_panel = panel
    app._gemini_key_button = button


def _toggle_key_field(app, panel, button):
    import tkinter as tk

    if getattr(app, "_gemini_key_entry", None) is not None:
        app._gemini_key_entry.destroy()
        app._gemini_key_entry = None
        return
    field = tk.Entry(
        panel, bg="#222226", fg="#F4F4F5", insertbackground="#FFFFFF",
        relief="flat", show="•", font=("Segoe UI", 9),
    )
    field.pack(fill="x", padx=9, pady=(8, 3), ipady=7)
    field.insert(0, "")
    field.focus_set()
    app._gemini_key_entry = field

    hint = tk.Label(
        panel, text="Paste API key, then press Enter",
        bg="#202024", fg="#A1A1AA", font=("Segoe UI", 7),
    )
    hint.pack(anchor="w", padx=9, pady=(0, 7))
    app._gemini_key_hint = hint

    def submit(_event=None):
        key = field.get().strip()
        if not key:
            hint.configure(text="Paste your API key first.", fg="#EF4444")
            return "break"
        if keyring is None:
            hint.configure(text="Secure key storage is unavailable.", fg="#EF4444")
            return "break"
        try:
            keyring.set_password(SERVICE, GEMINI_KEY_NAME, key)
        except Exception as exc:
            hint.configure(text=f"Could not save key: {exc}", fg="#EF4444")
            return "break"
        hint.configure(text="Key saved. Loading Gemini models…", fg="#22C55E")
        field.configure(state="disabled")
        button.configure(state="disabled")
        app._refresh_models()
        return "break"

    field.bind("<Return>", submit)
