import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from pathlib import Path

from nova.ollama_client import OllamaClient, OllamaError
from nova.workspace import Workspace
from nova.prompts import SYSTEM_PROMPT


DEFAULT_MODEL = "qwen2.5-coder:1.5b"


class NovaApp:
    def __init__(self, root):
        self.root = root
        self.root.title("NOVA Agent")
        self.root.geometry("1000x700")
        self.root.minsize(760, 520)
        self.client = OllamaClient()
        self.model = tk.StringVar(value=DEFAULT_MODEL)
        self.workspace = Workspace(Path.home() / "NOVA-Workspace")
        self.history = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._build()
        self._refresh_models()

    def _build(self):
        top = tk.Frame(self.root, padx=12, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="NOVA", font=("Segoe UI", 20, "bold")).pack(side="left")
        tk.Label(top, text="Local AI Agent", fg="#64748b").pack(side="left", padx=12)
        tk.Button(top, text="Choose workspace", command=self._choose_workspace).pack(side="right")
        self.workspace_label = tk.Label(self.root, text=f"Workspace: {self.workspace.root}", anchor="w", padx=14)
        self.workspace_label.pack(fill="x")

        bar = tk.Frame(self.root, padx=12, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text="Model:").pack(side="left")
        self.model_entry = tk.Entry(bar, textvariable=self.model, width=28)
        self.model_entry.pack(side="left", padx=6)
        tk.Button(bar, text="Refresh models", command=self._refresh_models).pack(side="left")
        tk.Button(bar, text="Workspace files", command=self._show_files).pack(side="right")

        self.chat = tk.Text(self.root, wrap="word", font=("Segoe UI", 10), state="disabled",
                            padx=12, pady=12, bg="#111827", fg="#e5e7eb",
                            insertbackground="white")
        self.chat.pack(fill="both", expand=True, padx=12, pady=8)
        self.chat.tag_config("user", foreground="#93c5fd")
        self.chat.tag_config("nova", foreground="#86efac")
        self.chat.tag_config("system", foreground="#fbbf24")

        bottom = tk.Frame(self.root, padx=12, pady=10)
        bottom.pack(fill="x")
        self.input = tk.Text(bottom, height=4, wrap="word", font=("Segoe UI", 10))
        self.input.pack(side="left", fill="both", expand=True)
        self.input.bind("<Control-Return>", self._send_event)
        tk.Button(bottom, text="Send", command=self._send, width=12).pack(side="left", padx=8)
        self._append("NOVA", "Welcome. Connect Ollama locally, choose a model, and select a project folder.", "nova")
        self._append("Safety", "NOVA starts with workspace-only file access. File changes and terminal actions require review.", "system")

    def _append(self, who, text, tag=""):
        self.chat.configure(state="normal")
        self.chat.insert("end", f"{who}\n{text}\n\n", tag)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _choose_workspace(self):
        folder = filedialog.askdirectory(initialdir=str(self.workspace.root))
        if folder:
            self.workspace.set_root(folder)
            self.workspace_label.configure(text=f"Workspace: {self.workspace.root}")
            self._append("NOVA", f"Workspace set to {self.workspace.root}", "nova")

    def _refresh_models(self):
        def task():
            try:
                models = self.client.list_models()
                msg = "Available models: " + (", ".join(models) if models else "none installed")
            except OllamaError as exc:
                msg = str(exc)
            self.root.after(0, lambda: self._append("Status", msg, "system"))
        threading.Thread(target=task, daemon=True).start()

    def _show_files(self):
        files = self.workspace.list_files()
        self._append("Workspace", "\n".join(files[:100]) if files else "No files yet.", "system")

    def _send_event(self, _event):
        self._send()
        return "break"

    def _send(self):
        prompt = self.input.get("1.0", "end").strip()
        if not prompt:
            return
        self.input.delete("1.0", "end")
        self._append("You", prompt, "user")
        self.history.append({"role": "user", "content": prompt})
        self._append("NOVA", "Thinking...", "nova")

        def task():
            try:
                answer = self.client.chat(self.history, self.model.get().strip() or DEFAULT_MODEL)
                self.history.append({"role": "assistant", "content": answer})
                self.root.after(0, lambda: self._replace_thinking(answer))
            except Exception as exc:
                self.root.after(0, lambda: self._replace_thinking(f"Error: {exc}"))
        threading.Thread(target=task, daemon=True).start()

    def _replace_thinking(self, answer):
        self.chat.configure(state="normal")
        content = self.chat.get("1.0", "end")
        marker = "NOVA\nThinking...\n\n"
        pos = content.rfind(marker)
        if pos >= 0:
            self.chat.delete(f"1.0+{pos}c", f"1.0+{pos + len(marker)}c")
        self.chat.configure(state="disabled")
        self._append("NOVA", answer, "nova")


if __name__ == "__main__":
    root = tk.Tk()
    NovaApp(root)
    root.mainloop()
