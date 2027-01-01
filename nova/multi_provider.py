"""Local Ollama, Google AI Studio Gemini and Groq providers for NOVA."""
import json
from pathlib import Path

import requests

try:
    import keyring
    # Prefer the native Windows Credential Manager in packaged Windows builds.
    if __import__("os").name == "nt":
        try:
            from keyring.backends.Windows import WinVaultKeyring
            keyring.set_keyring(WinVaultKeyring())
        except Exception:
            pass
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
            raise ProviderError("Secure key storage is unavailable. Reinstall NOVA with its Windows keyring support.")
        try:
            return keyring.get_password(SERVICE, key_name)
        except Exception as exc:
            raise ProviderError(
                f"Could not access the saved {provider_name} key in Windows Credential Manager."
            ) from exc

    def _set_key(self, key_name, provider_name, value):
        if keyring is None:
            raise ProviderError("Secure key storage is unavailable. Reinstall NOVA with its Windows keyring support.")
        try:
            keyring.set_password(SERVICE, key_name, value)
            # Verify that the credential can immediately be read back.
            saved = keyring.get_password(SERVICE, key_name)
            if saved != value:
                raise ProviderError(f"{provider_name} key could not be verified after saving.")
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Could not save the {provider_name} key in Windows Credential Manager."
            ) from exc

    def _gemini_key(self):
        return self._get_key(GEMINI_KEY_NAME, "Google AI Studio")

    def _groq_key(self):
        return self._get_key(GROQ_KEY_NAME, "Groq")

    def list_models(self):
        models = []
        errors = []

        try:
            models.extend(self.local.list_models())
        except Exception:
            pass

        # Each provider is independent: a bad/missing Groq key must not hide Gemini models.
        providers = (
            ("Google AI Studio", self._gemini_key, self._list_gemini_models),
            ("Groq", self._groq_key, self._list_groq_models),
        )
        for label, get_key, list_fn in providers:
            try:
                api_key = get_key()
                if api_key:
                    models.extend(list_fn(api_key))
            except ProviderError as exc:
                errors.append(str(exc))
            except requests.RequestException as exc:
                errors.append(f"{label}: network request failed ({exc}).")

        if not models and errors:
            raise ProviderError("Could not load cloud models. " + " | ".join(errors))
        # Keep a short diagnostic for the UI without blocking models from healthy providers.
        self.last_provider_errors = errors
        return models

    def _list_gemini_models(self, api_key):
        response = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key}, timeout=25,
        )
        if not response.ok:
            raise ProviderError(
                f"Google AI Studio returned HTTP {response.status_code}. Check its API key."
            )
        result = []
        for item in response.json().get("models", []):
            if "generateContent" in item.get("supportedGenerationMethods", []):
                name = item.get("name", "")
                if name.startswith("models/"):
                    result.append("gemini:" + name.removeprefix("models/"))
        return result

    def _list_groq_models(self, api_key):
        response = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"}, timeout=25,
        )
        if not response.ok:
            raise ProviderError(
                f"Groq returned HTTP {response.status_code}. Check its API key."
            )
        return [
            "groq:" + item["id"]
            for item in response.json().get("data", [])
            if item.get("id")
        ]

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
    """Create compact, clearly separated provider cards in the sidebar."""
    import tkinter as tk

    heading = tk.Label(
        app.sidebar, text="AI PROVIDERS", bg="#111113", fg="#A1A1AA",
        font=("Segoe UI", 8, "bold"),
    )
    heading.pack(anchor="w", padx=17, pady=(12, 7))

    def add_card(label, subtitle, key_name, provider_label):
        card = tk.Frame(
            app.sidebar, bg="#202024", highlightthickness=1,
            highlightbackground="#34343A",
        )
        card.pack(fill="x", padx=14, pady=(0, 8))
        top = tk.Frame(card, bg="#202024")
        top.pack(fill="x", padx=10, pady=(9, 4))
        dot = tk.Label(top, text="●", bg="#202024", fg="#A1A1AA",
                       font=("Segoe UI", 8))
        dot.pack(side="left", padx=(0, 7))
        tk.Label(top, text=label, bg="#202024", fg="#F4F4F5",
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        status = tk.Label(card, text=subtitle, bg="#202024", fg="#A1A1AA",
                          font=("Segoe UI", 7))
        status.pack(anchor="w", padx=25, pady=(0, 7))
        field = tk.Entry(
            card, bg="#222226", fg="#F4F4F5", insertbackground="#FFFFFF",
            selectbackground="#6366F1", relief="flat", bd=0,
            show="•", font=("Segoe UI", 9),
        )
        field.pack(fill="x", padx=10, pady=(0, 7), ipady=7)
        field.insert(0, "")
        actions = tk.Frame(card, bg="#202024")
        actions.pack(fill="x", padx=10, pady=(0, 9))
        save_button = tk.Button(
            actions, text="Save key", bg="#6366F1", fg="#FFFFFF",
            activebackground="#5558E8", activeforeground="#FFFFFF",
            relief="flat", bd=0, padx=12, pady=6, cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        save_button.pack(side="left")
        clear_button = tk.Button(
            actions, text="Clear", bg="#27272A", fg="#A1A1AA",
            activebackground="#34343A", activeforeground="#FFFFFF",
            relief="flat", bd=0, padx=10, pady=6, cursor="hand2",
            font=("Segoe UI", 8),
        )
        clear_button.pack(side="left", padx=(6, 0))

        def set_status(message, color="#A1A1AA"):
            status.configure(text=message, fg=color)

        def save(_event=None):
            value = field.get().strip()
            if not value:
                set_status("Paste your API key above first.", "#EF4444")
                field.focus_set()
                return "break"
            save_button.configure(state="disabled", text="Saving…")
            try:
                app.client._set_key(key_name, provider_label, value)
                field.delete(0, "end")
                field.configure(show="•")
                dot.configure(fg="#22C55E")
                set_status("Key saved securely. Checking provider…", "#22C55E")
                app._refresh_models()
            except ProviderError as exc:
                set_status(str(exc), "#EF4444")
            finally:
                save_button.configure(state="normal", text="Save key")
            return "break"

        def clear():
            try:
                if keyring is None:
                    raise ProviderError("Secure key storage is unavailable.")
                keyring.delete_password(SERVICE, key_name)
                dot.configure(fg="#A1A1AA")
                set_status("Saved key removed.", "#EAB308")
                app._refresh_models()
            except Exception as exc:
                if keyring is not None and isinstance(
                    exc, getattr(keyring.errors, "PasswordDeleteError", ())
                ):
                    set_status("No saved key was found.", "#EAB308")
                else:
                    set_status(f"Could not clear key: {exc}", "#EF4444")

        save_button.configure(command=save)
        clear_button.configure(command=clear)
        field.bind("<Return>", save)
        setattr(app, "_provider_" + key_name.replace("-", "_"), {
            "field": field, "status": status, "dot": dot,
        })
        return card

    app._gemini_key_panel = add_card(
        "Google AI Studio", "Gemini models · API key stored on this PC",
        GEMINI_KEY_NAME, "Google AI Studio",
    )
    app._groq_key_panel = add_card(
        "Groq", "Fast cloud models · API key stored on this PC",
        GROQ_KEY_NAME, "Groq",
    )
