import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

from nova.ollama_client import OllamaClient, OllamaError
from nova.workspace import Workspace
from nova.agent import run_task, AgentError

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
        self.busy = False
        self._build()
        self._refresh_models()

    def _build(self):
        top = tk.Frame(self.root, padx=12, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="NOVA", font=("Segoe UI", 20, "bold")).pack(side="left")
        tk.Label(top, text="Local Coding Agent", fg="#64748b").pack(side="left", padx=12)
        tk.Button(top, text="Choose workspace", command=self._choose_workspace).pack(side="right")
        self.workspace_label = tk.Label(self.root, text=f"Workspace: {self.workspace.root}", anchor="w", padx=14)
        self.workspace_label.pack(fill="x")

        bar = tk.Frame(self.root, padx=12, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text="Model:").pack(side="left")
        self.model_entry = tk.Entry(bar, textvariable=self.model, width=28)
        self.model_entry.pack(side="left", padx=6)
        self.refresh_button = tk.Button(bar, text="Refresh models", command=self._refresh_models)
        self.refresh_button.pack(side="left")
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
        self.send_button = tk.Button(bottom, text="Run task", command=self._send, width=12)
        self.send_button.pack(side="left", padx=8)
        self.status = tk.Label(self.root, text="Ready", anchor="w", padx=14, fg="#64748b")
        self.status.pack(fill="x", side="bottom")
        self._append("NOVA", "Ready. Describe a coding task and I can inspect your workspace and propose file changes.", "nova")
        self._append("Safety", "NOVA can list/read workspace files. Every file write requires your approval. Terminal and administrator access are not enabled.", "system")

    def _append(self, who, text, tag=""):
        self.chat.configure(state="normal")
        self.chat.insert("end", f"{who}\n{text}\n\n", tag)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _set_status(self, text):
        self.root.after(0, lambda: self.status.configure(text=text))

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
        try:
            files = self.workspace.list_files()
            self._append("Workspace", "\n".join(files[:100]) if files else "No files yet.", "system")
        except Exception as exc:
            messagebox.showerror("Workspace error", str(exc))

    def _send_event(self, _event):
        self._send()
        return "break"

    def _approve_write(self, path, content):
        event = threading.Event()
        answer = {"approved": False}

        def ask():
            try:
                preview = content[:5000]
                suffix = "\n… (preview truncated)" if len(content) > 5000 else ""
                answer["approved"] = messagebox.askyesno(
                    "Approve file change",
                    f"NOVA wants to write this file inside the selected workspace:\n\n{path}\n\n"
                    f"Preview (up to 5,000 characters):\n\n{preview}{suffix}\n\nApply this change?"
                )
            finally:
                event.set()

        self.root.after(0, ask)
        event.wait()
        return answer["approved"]

    def _send(self):
        if self.busy:
            return
        prompt = self.input.get("1.0", "end").strip()
        if not prompt:
            return
        model = self.model.get().strip() or DEFAULT_MODEL
        self.input.delete("1.0", "end")
        self._append("You", prompt, "user")
        self._append("NOVA", "Starting task…", "nova")
        self.busy = True
        self.send_button.configure(state="disabled")
        self.refresh_button.configure(state="disabled")

        def task():
            try:
                answer = run_task(
                    self.client, self.workspace, model, prompt,
                    self._approve_write, status=self._set_status
                )
            except (OllamaError, AgentError) as exc:
                answer = f"Error: {exc}"
            except Exception as exc:
                answer = f"Unexpected error: {exc}"
            def finish():
                self._append("NOVA", answer, "nova")
                self.status.configure(text="Ready")
                self.busy = False
                self.send_button.configure(state="normal")
                self.refresh_button.configure(state="normal")
            self.root.after(0, finish)
        threading.Thread(target=task, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    NovaApp(root)
    root.mainloop()
