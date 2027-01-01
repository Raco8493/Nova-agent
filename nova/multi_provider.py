"""Local Ollama and Groq providers for NOVA."""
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
    """Drop-in chat client for Ollama and Groq models."""

    def __init__(self):
        from nova.ollama_client import OllamaClient
        self.local = OllamaClient()
        self._remove_legacy_cloud_key()

    def _remove_legacy_cloud_key(self):
        """Remove the retired cloud credential from this PC."""
        if keyring is None:
            return
        try:
            keyring.delete_password(SERVICE, "google-ai-studio")
        except Exception:
            pass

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

    def _groq_key(self):
        return self._get_key(GROQ_KEY_NAME, "Groq")

    def list_models(self):
        models = []
        errors = []

        try:
            models.extend(self.local.list_models())
        except Exception:
            pass

        try:
            api_key = self._groq_key()
            if api_key:
                models.extend(self._list_groq_models(api_key))
        except ProviderError as exc:
            errors.append(str(exc))
        except requests.RequestException as exc:
            errors.append(f"Groq: network request failed ({exc}).")

        if not models and errors:
            raise ProviderError("Could not load cloud models. " + " | ".join(errors))
        # Keep a short diagnostic for the UI without blocking models from healthy providers.
        self.last_provider_errors = errors
        return models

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
        if model.startswith("groq:"):
            return self._groq_chat(messages, model, on_token, json_mode)
        # Ollama expects image bytes in a separate base64 array.
        local_messages = []
        for message in messages:
            item = dict(message)
            content = item.get("content")
            if isinstance(content, list):
                text_parts, image_data = [], []
                for part in content:
                    if part.get("type") == "text":
                        text_parts.append(part.get("text", ""))
                    elif part.get("type") == "image_url":
                        url = part.get("image_url", {}).get("url", "")
                        if ";base64," in url:
                            image_data.append(url.split(";base64,", 1)[1])
                item["content"] = "\\n".join(text_parts)
                if image_data:
                    item["images"] = image_data
            local_messages.append(item)
        return self.local.chat(local_messages, model=model, on_token=on_token, json_mode=json_mode)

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

        def paste_clip(_event=None):
            try:
                clip = app.root.clipboard_get().strip()
                field.delete(0, "end")
                field.insert(0, clip)
            except Exception:
                pass
            return "break"

        import tkinter as _tk
        _tk.Button(
            save_button.master,
            text="Paste",
            bg="#262626",
            fg="#E5E7EB",
            activebackground="#303030",
            relief=_tk.FLAT,
            bd=0,
            padx=10,
            pady=5,
            font=("Segoe UI", 9),
            cursor="hand2",
            command=paste_clip,
        ).pack(side=_tk.LEFT, padx=(6, 0))

        save_button.configure(command=save)
        clear_button.configure(command=clear)
        field.bind("<Return>", save)
        field.bind("<Control-v>", paste_clip)
        field.bind("<Control-V>", paste_clip)
        setattr(app, "_provider_" + key_name.replace("-", "_"), {
            "field": field, "status": status, "dot": dot,
        })
        return card

    app._groq_key_panel = add_card(
        "Groq", "Fast cloud models · API key stored on this PC",
        GROQ_KEY_NAME, "Groq",
    )
