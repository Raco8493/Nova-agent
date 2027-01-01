import base64
import json
import mimetypes
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from nova.agent import AgentError, run_task
from nova.computer_use import (
    ComputerUseError,
    action_description,
    build_messages,
    capture_screen,
    parse_plan,
    perform_action,
    scale_to_screen,
    validate_action,
)
from nova.integrations import IntegrationError, IntegrationManager
from nova.multi_provider import MultiProviderClient, ProviderError, install_provider_controls
from nova.ollama_client import OllamaError
from nova.workspace import Workspace

DEFAULT_MODEL = "qwen2.5-coder:1.5b"

COLORS = {
    "app": "#262624",
    "sidebar": "#1F1F1D",
    "panel": "#30302E",
    "panel_hover": "#3A3A37",
    "input": "#30302E",
    "border": "#3E3E3A",
    "text": "#ECECEC",
    "muted": "#9A9A96",
    "accent": "#D97757",
    "accent_hover": "#E28769",
    "user_bubble": "#30302E",
    "nova_bubble": "#262624",
    "green": "#22C55E",
    "red": "#EF4444",
    "yellow": "#EAB308",
}


class NovaApp:
    def __init__(self, root):
        self.root = root
        self.root.title("NOVA — AI Desktop Assistant")
        self.root.geometry("1280x820")
        self.root.minsize(920, 620)
        self.root.configure(bg=COLORS["app"])

        self.client = MultiProviderClient()
        self.integrations = IntegrationManager()
        self.model = tk.StringVar(value=DEFAULT_MODEL)
        self.attachments = []
        self.busy = False
        self._model_names = []
        self.chats = []
        self.active_chat = []

        self.settings_path = Path.home() / ".nexora" / "settings.json"
        self.saved_settings = self._load_settings()
        workspace_root = self.saved_settings.get("workspace", str(Path.home() / "NEXORA-Workspace"))
        full_access = bool(self.saved_settings.get("full_access", False))
        self.workspace = Workspace(Path(workspace_root), full_access=full_access)

        self._configure_styles()
        self._build()
        install_provider_controls(self)
        self._refresh_models()
        self.root.after(400, self._check_first_run_api_key)

    def _load_settings(self):
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.saved_settings["workspace"] = str(self.workspace.root)
        self.saved_settings["full_access"] = self.workspace.full_access
        self.settings_path.write_text(json.dumps(self.saved_settings, indent=2), encoding="utf-8")

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=COLORS["panel"],
            background=COLORS["panel"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            arrowcolor=COLORS["muted"],
        )

    def _build(self):
        # Left Sidebar (Claude Desktop style)
        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=250)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        top_pad = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        top_pad.pack(fill=tk.X, padx=12, pady=(14, 8))

        new_btn = tk.Button(
            top_pad,
            text="+  New",
            anchor="w",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            activebackground=COLORS["panel_hover"],
            activeforeground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            padx=12,
            pady=8,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._new_chat,
        )
        new_btn.pack(fill=tk.X)

        nav_items = [
            ("Search", self._focus_input),
            ("Projects", self._choose_workspace),
            ("Your library", self._open_plugins_dialog),
            ("Explore", self._open_plugins_dialog),
            ("Plugins", self._open_plugins_dialog),
        ]
        for label, cmd in nav_items:
            btn = tk.Button(
                self.sidebar,
                text=f"  {label}",
                anchor="w",
                bg=COLORS["sidebar"],
                fg=COLORS["muted"],
                activebackground=COLORS["panel"],
                activeforeground=COLORS["text"],
                relief=tk.FLAT,
                bd=0,
                padx=14,
                pady=6,
                font=("Segoe UI", 10),
                cursor="hand2",
                command=cmd,
            )
            btn.pack(fill=tk.X, padx=8, pady=1)

        tk.Label(
            self.sidebar,
            text="Chats",
            bg=COLORS["sidebar"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=16, pady=(16, 4))

        self.chats_list = tk.Listbox(
            self.sidebar,
            bg=COLORS["sidebar"],
            fg=COLORS["text"],
            selectbackground=COLORS["panel"],
            selectforeground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            font=("Segoe UI", 9),
        )
        self.chats_list.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))

        # Bottom profile & permission bar
        bottom_bar = tk.Frame(self.sidebar, bg=COLORS["sidebar"], highlightthickness=1, highlightbackground=COLORS["border"])
        bottom_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)

        self.access_btn = tk.Button(
            bottom_bar,
            text=self._access_label(),
            bg=COLORS["sidebar"],
            fg=COLORS["green"] if self.workspace.full_access else COLORS["yellow"],
            activebackground=COLORS["panel"],
            relief=tk.FLAT,
            bd=0,
            padx=8,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            command=self._toggle_full_access,
        )
        self.access_btn.pack(fill=tk.X)

        api_btn = tk.Button(
            bottom_bar,
            text="API Key & Settings",
            bg=COLORS["sidebar"],
            fg=COLORS["muted"],
            activebackground=COLORS["panel"],
            activeforeground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            padx=8,
            pady=4,
            font=("Segoe UI", 9),
            cursor="hand2",
            command=self._prompt_api_key,
        )
        api_btn.pack(fill=tk.X)

        # Main Content Area
        self.main_area = tk.Frame(self.root, bg=COLORS["app"])
        self.main_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Top status bar
        top_bar = tk.Frame(self.main_area, bg=COLORS["app"])
        top_bar.pack(fill=tk.X, padx=20, pady=(10, 0))

        self.status_label = tk.Label(
            top_bar,
            text="Ready",
            bg=COLORS["app"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
        )
        self.status_label.pack(side=tk.RIGHT)

        # Welcome + Chat container
        self.content_frame = tk.Frame(self.main_area, bg=COLORS["app"])
        self.content_frame.pack(fill=tk.BOTH, expand=True, padx=40, pady=(10, 10))

        self.welcome_frame = tk.Frame(self.content_frame, bg=COLORS["app"])
        self.welcome_frame.place(relx=0.5, rely=0.38, anchor="center")

        tk.Label(
            self.welcome_frame,
            text="✳  Here’s to what’s next",
            bg=COLORS["app"],
            fg=COLORS["text"],
            font=("Georgia", 24),
        ).pack(pady=(0, 12))

        self.chat_text = tk.Text(
            self.content_frame,
            bg=COLORS["app"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            padx=12,
            pady=12,
            state=tk.DISABLED,
        )

        # Bottom Input Box (Claude Desktop rounded style)
        input_outer = tk.Frame(self.main_area, bg=COLORS["app"])
        input_outer.pack(fill=tk.X, padx=80, pady=(0, 24))

        self.input_card = tk.Frame(
            input_outer,
            bg=COLORS["input"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        self.input_card.pack(fill=tk.X)

        self.prompt_box = tk.Text(
            self.input_card,
            height=3,
            bg=COLORS["input"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            padx=14,
            pady=10,
        )
        self.prompt_box.pack(fill=tk.X)
        self.prompt_box.bind("<Return>", self._on_enter)

        controls_row = tk.Frame(self.input_card, bg=COLORS["input"])
        controls_row.pack(fill=tk.X, padx=10, pady=(0, 8))

        tk.Button(
            controls_row,
            text="+",
            bg=COLORS["input"],
            fg=COLORS["muted"],
            activebackground=COLORS["panel_hover"],
            activeforeground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            font=("Segoe UI", 13, "bold"),
            cursor="hand2",
            command=self._attach_file,
        ).pack(side=tk.LEFT, padx=(2, 6))

        tk.Button(
            controls_row,
            text="Mouse / Screen",
            bg=COLORS["panel_hover"],
            fg=COLORS["text"],
            activebackground=COLORS["border"],
            relief=tk.FLAT,
            bd=0,
            padx=8,
            pady=3,
            font=("Segoe UI", 9),
            cursor="hand2",
            command=self._run_computer_use_prompt,
        ).pack(side=tk.LEFT, padx=4)

        self.send_btn = tk.Button(
            controls_row,
            text="↑",
            bg=COLORS["accent"],
            fg="#FFFFFF",
            activebackground=COLORS["accent_hover"],
            relief=tk.FLAT,
            bd=0,
            width=3,
            pady=2,
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
            command=self._send,
        )
        self.send_btn.pack(side=tk.RIGHT, padx=(6, 2))

        self.model_combo = ttk.Combobox(
            controls_row,
            textvariable=self.model,
            state="readonly",
            width=26,
            font=("Segoe UI", 9),
        )
        self.model_combo.pack(side=tk.RIGHT, padx=6)

    def _access_label(self):
        return "Full PC Access: ON" if self.workspace.full_access else "Full PC Access: OFF (Click to Grant)"

    def _toggle_full_access(self):
        if not self.workspace.full_access:
            ok = messagebox.askyesno(
                "Grant Full PC Access (One-Time)",
                "Allow NOVA to access files anywhere on your PC, run PowerShell commands, and control your mouse/keyboard without asking every time?",
            )
            if not ok:
                return
            self.workspace.full_access = True
        else:
            self.workspace.full_access = False
        self._save_settings()
        self.access_btn.config(
            text=self._access_label(),
            fg=COLORS["green"] if self.workspace.full_access else COLORS["yellow"],
        )

    def _check_first_run_api_key(self):
        try:
            has_groq = bool(self.client._groq_key())
        except Exception:
            has_groq = False
        if not has_groq and not self._model_names:
            self._prompt_api_key(first_run=True)

    def _prompt_api_key(self, first_run=False):
        win = tk.Toplevel(self.root)
        win.title("API Key Setup")
        win.geometry("460x210")
        win.configure(bg=COLORS["app"])
        win.transient(self.root)

        msg = (
            "Welcome to NOVA! Enter your own Groq API key (gsk_...) to get started.\n"
            "Your key is stored locally in Windows Credential Manager."
            if first_run
            else "Enter your Groq API key (gsk_...):"
        )
        tk.Label(win, text=msg, bg=COLORS["app"], fg=COLORS["text"], justify=tk.LEFT, wraplength=420, font=("Segoe UI", 10)).pack(padx=18, pady=(16, 10), anchor="w")

        row = tk.Frame(win, bg=COLORS["app"])
        row.pack(fill=tk.X, padx=18)

        entry = tk.Entry(row, bg=COLORS["input"], fg=COLORS["text"], insertbackground=COLORS["text"], relief=tk.FLAT, font=("Segoe UI", 10), show="*")
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        entry.focus_set()

        def paste_clip(_event=None):
            try:
                clip = win.clipboard_get().strip()
                entry.delete(0, tk.END)
                entry.insert(0, clip)
            except tk.TclError:
                pass
            return "break"

        entry.bind("<Control-v>", paste_clip)
        entry.bind("<Control-V>", paste_clip)

        tk.Button(row, text="Paste", bg=COLORS["panel_hover"], fg=COLORS["text"], relief=tk.FLAT, padx=10, pady=5, cursor="hand2", command=paste_clip).pack(side=tk.RIGHT)

        def save_key():
            key = entry.get().strip()
            if not key:
                return
            try:
                self.client._set_key("groq", "Groq", key)
                self._refresh_models()
                win.destroy()
                messagebox.showinfo("Saved", "API key saved securely in Windows Credential Manager.")
            except Exception as exc:
                messagebox.showerror("Error", str(exc))

        btn_row = tk.Frame(win, bg=COLORS["app"])
        btn_row.pack(fill=tk.X, padx=18, pady=(16, 12))
        tk.Button(btn_row, text="Save Key", bg=COLORS["accent"], fg="#FFFFFF", relief=tk.FLAT, padx=14, pady=6, font=("Segoe UI", 10, "bold"), cursor="hand2", command=save_key).pack(side=tk.RIGHT)
        tk.Button(btn_row, text="Cancel", bg=COLORS["panel"], fg=COLORS["muted"], relief=tk.FLAT, padx=12, pady=6, cursor="hand2", command=win.destroy).pack(side=tk.RIGHT, padx=(0, 8))

    def _open_plugins_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Plugins & Integrations")
        win.geometry("460x360")
        win.configure(bg=COLORS["app"])

        tk.Label(win, text="Connected Tools & Apps", bg=COLORS["app"], fg=COLORS["text"], font=("Segoe UI", 13, "bold")).pack(pady=(16, 10))

        def add_row(title, desc, btn_text, cmd):
            f = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
            f.pack(fill=tk.X, padx=16, pady=6)
            tk.Label(f, text=title, bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 10, "bold")).pack(anchor="w")
            tk.Label(f, text=desc, bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 9)).pack(anchor="w")
            tk.Button(f, text=btn_text, bg=COLORS["accent"], fg="#FFFFFF", relief=tk.FLAT, padx=10, pady=4, command=cmd).pack(anchor="e", pady=(6, 0))

        add_row("GitHub", "Connect your GitHub account or use gh CLI", "Set GitHub Token", self._set_github_token)
        add_row("Roblox Studio", "Launch Roblox Studio & edit scripts", "Open Roblox Studio", lambda: self._launch_app("roblox_studio"))
        add_row("Blender", "Launch Blender & run 3D Python scripts", "Open Blender", lambda: self._launch_app("blender"))

    def _set_github_token(self):
        tok = simpledialog.askstring("GitHub Token", "Enter your GitHub Personal Access Token:", show="*", parent=self.root)
        if tok and tok.strip():
            try:
                self.integrations.connect_github_token(tok.strip())
                messagebox.showinfo("GitHub", "GitHub token saved securely.")
            except Exception as exc:
                messagebox.showerror("GitHub Error", str(exc))

    def _launch_app(self, app_name):
        from nova.agent import _find_allowed_app
        import subprocess
        try:
            exe = _find_allowed_app(app_name)
            subprocess.Popen([exe], shell=False)
            self.status_label.config(text=f"Launched {app_name}")
        except Exception as exc:
            messagebox.showerror("Launch Error", str(exc))

    def _choose_workspace(self):
        folder = filedialog.askdirectory(initialdir=str(self.workspace.root))
        if folder:
            self.workspace.set_root(folder)
            self._save_settings()
            self.status_label.config(text=f"Project: {self.workspace.root.name}")

    def _focus_input(self):
        self.prompt_box.focus_set()

    def _new_chat(self):
        self.active_chat = []
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.delete("1.0", tk.END)
        self.chat_text.config(state=tk.DISABLED)
        self.chat_text.pack_forget()
        self.welcome_frame.place(relx=0.5, rely=0.38, anchor="center")

    def _attach_file(self):
        path = filedialog.askopenfilename()
        if not path:
            return
        mime, _ = mimetypes.guess_type(path)
        if mime and mime.startswith("image/"):
            data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
            self.attachments.append({"mime": mime, "data": data, "name": Path(path).name})
            self.status_label.config(text=f"Attached: {Path(path).name}")

    def _refresh_models(self):
        self.status_label.config(text="Loading models…")
        def worker():
            try:
                models = self.client.list_models()
                self._model_names = models
                self.root.after(0, lambda m=models: self._update_model_combo(m))
            except Exception as exc:
                err = str(exc)
                self.root.after(0, lambda e=err: self.status_label.config(text=f"Model error: {e[:60]}"))
        threading.Thread(target=worker, daemon=True).start()

    def _update_model_combo(self, models):
        self.model_combo["values"] = models
        if models:
            if self.model.get() not in models:
                self.model.set(models[0])
            self.status_label.config(text=f"Ready ({len(models)} models)")
        else:
            self.status_label.config(text="No models found — check API key or Ollama")

    def _on_enter(self, event):
        if not (event.state & 0x1):
            self._send()
            return "break"

    def _append_chat(self, sender, text):
        self.welcome_frame.place_forget()
        if not self.chat_text.winfo_ismapped():
            self.chat_text.pack(fill=tk.BOTH, expand=True)
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.insert(tk.END, f"\n{sender}:\n{text}\n")
        self.chat_text.see(tk.END)
        self.chat_text.config(state=tk.DISABLED)

    def _send(self):
        if self.busy:
            return
        prompt = self.prompt_box.get("1.0", tk.END).strip()
        if not prompt:
            return
        self.prompt_box.delete("1.0", tk.END)
        self._append_chat("You", prompt)
        if not self.active_chat:
            self.chats_list.insert(0, prompt[:32])
        self.active_chat.append(prompt)

        images = list(self.attachments)
        self.attachments.clear()
        self.busy = True
        self.send_btn.config(state=tk.DISABLED)
        self.status_label.config(text="Thinking…")

        def worker():
            try:
                reply = run_task(
                    self.client,
                    self.workspace,
                    self.model.get(),
                    prompt,
                    approve_write=lambda p, c: messagebox.askyesno("Approve File Write", f"Write to {p}?"),
                    status=lambda s: self.root.after(0, lambda: self.status_label.config(text=s)),
                    images=images,
                    approve_app=lambda a, e: messagebox.askyesno("Approve App Launch", f"Open {a}?"),
                )
            except (AgentError, ProviderError, OllamaError, Exception) as exc:
                reply = f"Error: {exc}"
            self.root.after(0, lambda: self._finish_turn(reply))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_turn(self, reply):
        self._append_chat("NOVA", reply)
        self.busy = False
        self.send_btn.config(state=tk.NORMAL)
        self.status_label.config(text="Ready")

    def _run_computer_use_prompt(self):
        goal = simpledialog.askstring("Mouse / Screen Control", "What should NOVA do on your screen?", parent=self.root)
        if not goal:
            return
        self._append_chat("You (Screen Control)", goal)
        self.status_label.config(text="Capturing screen…")

        def worker():
            try:
                shot, w, h = capture_screen()
                msgs = build_messages(goal, shot, w, h)
                raw = self.client.chat(msgs, model=self.model.get(), json_mode=True)
                plan = parse_plan(raw)
                action = validate_action(plan)
                sx, sy = scale_to_screen(action.get("x"), action.get("y"), w, h)
                action["x"], action["y"] = sx, sy
                desc = action_description(action)
                if self.workspace.full_access or messagebox.askyesno("Confirm Mouse/Key Action", desc):
                    perform_action(action)
                    self.root.after(0, lambda: self._append_chat("NOVA", f"Executed: {desc}"))
            except Exception as exc:
                self.root.after(0, lambda: self._append_chat("NOVA", f"Screen control error: {exc}"))
            finally:
                self.root.after(0, lambda: self.status_label.config(text="Ready"))

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    app = NovaApp(root)
    root.mainloop()
