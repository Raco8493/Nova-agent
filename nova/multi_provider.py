"""Local Ollama plus OpenAI-compatible cloud providers for NOVA."""
import json
from pathlib import Path
import requests

try:
    import keyring
except ImportError:
    keyring = None

SETTINGS_PATH = Path.home() / ".nova" / "providers.json"
SERVICE = "NOVA-Agent"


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
    """Drop-in chat client. Cloud model IDs use cloud:<provider>:<model>."""
    def __init__(self):
        from nova.ollama_client import OllamaClient
        self.local = OllamaClient()

    def list_models(self):
        try:
            models = self.local.list_models()
        except Exception:
            models = []
        cfg = load_settings()
        for name, item in cfg.items():
            model = str(item.get("model", "")).strip()
            if item.get("base_url") and model:
                models.append(f"cloud:{name}:{model}")
        return models

    def chat(self, messages, model="qwen2.5-coder:1.5b", on_token=None, json_mode=False):
        if not str(model).startswith("cloud:"):
            return self.local.chat(messages, model=model, on_token=on_token, json_mode=json_mode)
        try:
            _, provider, cloud_model = str(model).split(":", 2)
        except ValueError as exc:
            raise ProviderError("Invalid cloud model selection.") from exc
        cfg = load_settings().get(provider)
        if not cfg:
            raise ProviderError("Provider settings were not found. Open AI Provider Settings.")
        if keyring is None:
            raise ProviderError("Install the keyring package to securely store API keys.")
        api_key = keyring.get_password(SERVICE, provider)
        if not api_key:
            raise ProviderError("No API key saved for this provider.")
        base = str(cfg.get("base_url", "")).strip().rstrip("/")
        if not base:
            raise ProviderError("Provider base URL is empty.")
        payload = {"model": cloud_model, "messages": messages, "stream": False,
                   "temperature": 0.2}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            response = requests.post(
                base + "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload, timeout=180,
            )
            response.raise_for_status()
            data = response.json()
            result = data["choices"][0]["message"]["content"]
            if on_token:
                on_token(result)
            return result
        except requests.RequestException as exc:
            detail = ""
            if getattr(exc, "response", None) is not None:
                detail = f" (HTTP {exc.response.status_code})"
            raise ProviderError(f"Cloud API request failed{detail}: {exc}") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError("The provider returned an unexpected response.") from exc


def install_provider_controls(app):
    """Add a settings entry without changing NOVA's existing chat layout."""
    from tkinter import messagebox, simpledialog
    import tkinter as tk

    button = app._button(app.sidebar, "⚙  AI Provider / API Keys", lambda: open_settings(app))
    button.pack(fill="x", padx=14, pady=(0, 12))


def open_settings(app):
    import tkinter as tk
    from tkinter import messagebox, simpledialog
    cfg = load_settings()
    win = tk.Toplevel(app.root)
    win.title("NOVA · AI Provider Settings")
    win.configure(bg="#202024")
    win.geometry("520x390")
    win.resizable(False, False)
    def label(text):
        tk.Label(win, text=text, bg="#202024", fg="#F4F4F5",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=20, pady=(10, 3))
    def entry(value=""):
        field = tk.Entry(win, bg="#222226", fg="#F4F4F5", insertbackground="white",
                         relief="flat", font=("Segoe UI", 10))
        field.pack(fill="x", padx=20, ipady=7)
        field.insert(0, value)
        return field

    label("Provider name (e.g. openai, groq, together)")
    name = entry("openai")
    label("OpenAI-compatible API base URL (ending in /v1)")
    base = entry("https://api.openai.com/v1")
    label("Model ID (as specified by your provider)")
    model = entry("gpt-4o-mini")
    label("API key (stored in your operating system credential store)")
    secret = tk.Entry(win, bg="#222226", fg="#F4F4F5", insertbackground="white",
                      relief="flat", show="•", font=("Segoe UI", 10))
    secret.pack(fill="x", padx=20, ipady=7)

    def save():
        provider = name.get().strip().lower()
        url, model_id, key = base.get().strip().rstrip("/"), model.get().strip(), secret.get().strip()
        if not provider or not url.startswith("https://") or not model_id:
            messagebox.showerror("Invalid settings", "Enter a provider name, HTTPS base URL and model ID.", parent=win)
            return
        if not key:
            messagebox.showerror("Missing API key", "Enter an API key to save this provider.", parent=win)
            return
        try:
            import keyring
            keyring.set_password(SERVICE, provider, key)
        except Exception as exc:
            messagebox.showerror("Secure storage unavailable", f"Could not store the key securely: {exc}", parent=win)
            return
        cfg[provider] = {"base_url": url, "model": model_id}
        save_settings(cfg)
        app._refresh_models()
        messagebox.showinfo("Saved", "Provider settings saved. Select the cloud model in the model list.", parent=win)
        win.destroy()

    tk.Button(win, text="Save provider", command=save, bg="#6366F1", fg="white",
              relief="flat", padx=16, pady=9).pack(anchor="e", padx=20, pady=18)
    tk.Label(win, text="Keys are not written to the project or settings JSON.",
             bg="#202024", fg="#A1A1AA", font=("Segoe UI", 8)).pack(anchor="w", padx=20)
