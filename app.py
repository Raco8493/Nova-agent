import base64
import mimetypes
import json
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from nova.ollama_client import OllamaError
from nova.multi_provider import MultiProviderClient, ProviderError, install_provider_controls
from nova.workspace import Workspace
from nova.agent import run_task, AgentError

DEFAULT_MODEL = "qwen2.5-coder:1.5b"
COLORS = {
    "app": "#080D1C", "sidebar": "#0D1530", "panel": "#101B35",
    "panel_alt": "#18254A", "input": "#0B1530", "border": "#26365F",
    "text": "#F4F4F5", "muted": "#A1A1AA", "accent": "#7654FF",
    "accent_hover": "#6342EB", "user_bubble": "#17264B",
    "nova_bubble": "#0B1530", "green": "#22C55E", "red": "#EF4444",
    "yellow": "#EAB308",
}


class NovaApp:
    def __init__(self, root):
        self.root = root
        self.root.title("NEXORA — AI Desktop Assistant")
        self.root.geometry("1180x780")
        self.root.minsize(820, 580)
        self.root.configure(bg=COLORS["app"])
        self.client = MultiProviderClient()
        self.model = tk.StringVar(value=DEFAULT_MODEL)
        self.attachments = []
        self.settings_path = Path.home() / ".nexora" / "settings.json"
        saved_settings = {}
        try:
            saved_settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        workspace_root = saved_settings.get("workspace", str(Path.home() / "NEXORA-Workspace"))
        self.workspace = Workspace(Path(workspace_root))
        self.busy = False
        self._model_names = []
        self._configure_styles()
        self._build()
        install_provider_controls(self)
        self._refresh_workspace_files()
        self._refresh_models()

    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Nova.TCombobox", fieldbackground=COLORS["input"],
            background=COLORS["panel_alt"], foreground=COLORS["text"],
            arrowcolor=COLORS["text"], bordercolor=COLORS["border"],
            lightcolor=COLORS["border"], darkcolor=COLORS["border"], padding=7,
        )
        style.map(
            "Nova.TCombobox",
            fieldbackground=[("readonly", COLORS["input"]), ("!disabled", COLORS["input"])],
            foreground=[("readonly", COLORS["text"]), ("!disabled", COLORS["text"])],
            selectbackground=[("readonly", COLORS["input"])],
            selectforeground=[("readonly", COLORS["text"])],
        )
        style.configure(
            "Nova.Vertical.TScrollbar", background=COLORS["panel_alt"],
            troughcolor=COLORS["app"], bordercolor=COLORS["app"],
            arrowcolor=COLORS["muted"],
        )

    def _button(self, parent, text, command, primary=False, **kwargs):
        bg = COLORS["accent"] if primary else COLORS["panel_alt"]
        active = COLORS["accent_hover"] if primary else COLORS["border"]
        return tk.Button(
            parent, text=text, command=command, bg=bg,
            fg="#FFFFFF" if primary else COLORS["text"],
            activebackground=active, activeforeground="#FFFFFF",
            disabledforeground="#71717A", relief="flat", bd=0,
            padx=13, pady=9, cursor="hand2",
            font=("Segoe UI", 9, "bold" if primary else "normal"), **kwargs,
        )

    def _build(self):
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=1)

        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=270)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        brand.pack(fill="x", padx=18, pady=(22, 20))
        tk.Label(
            brand, text="✦", bg=COLORS["accent"], fg="#FFFFFF",
            font=("Segoe UI Symbol", 15, "bold"), width=2, height=1,
        ).pack(side="left", padx=(0, 10))
        brand_text = tk.Frame(brand, bg=COLORS["sidebar"])
        brand_text.pack(side="left")
        tk.Label(
            brand_text, text="NEXORA", bg=COLORS["sidebar"],
            fg=COLORS["text"], font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand_text, text="AI DESKTOP ASSISTANT", bg=COLORS["sidebar"],
            fg=COLORS["muted"], font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", pady=(2, 0))

        self._sidebar_heading("WORKSPACE")
        self._button(self.sidebar, "＋  Choose workspace", self._choose_workspace).pack(
            fill="x", padx=14, pady=(7, 8)
        )
        self._button(self.sidebar, "⚙  Settings", self._open_settings).pack(fill="x", padx=14, pady=3)
        self._button(self.sidebar, "↗  Integrations", self._open_integrations).pack(fill="x", padx=14, pady=3)
        self._button(self.sidebar, "＋  Attach image", self._attach_image).pack(fill="x", padx=14, pady=3)
        self.workspace_label = tk.Label(
            self.sidebar, text=self._short_path(self.workspace.root),
            bg=COLORS["sidebar"], fg=COLORS["muted"],
            font=("Segoe UI", 8), justify="left", anchor="w", wraplength=230,
        )
        self.workspace_label.pack(fill="x", padx=17, pady=(0, 14))

        files_header = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        files_header.pack(fill="x", padx=17, pady=(3, 6))
        tk.Label(
            files_header, text="Workspace files", bg=COLORS["sidebar"],
            fg=COLORS["text"], font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        self._small_link(files_header, "Refresh", self._refresh_workspace_files).pack(side="right")

        files_frame = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        files_frame.pack(fill="both", expand=True, padx=12, pady=(0, 14))
        self.files_list = tk.Listbox(
            files_frame, bg=COLORS["sidebar"], fg=COLORS["muted"],
            selectbackground=COLORS["panel_alt"], selectforeground=COLORS["text"],
            highlightthickness=1, highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"], relief="flat", bd=0,
            activestyle="none", font=("Consolas", 8), height=10,
        )
        self.files_list.pack(fill="both", expand=True)
        self.files_list.bind("<Double-Button-1>", self._open_selected_file)

        self._sidebar_heading("MODEL")
        model_frame = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        model_frame.pack(fill="x", padx=14, pady=(7, 7))
        self.model_entry = ttk.Combobox(
            model_frame, textvariable=self.model, values=[DEFAULT_MODEL],
            style="Nova.TCombobox", font=("Segoe UI", 9),
        )
        self.model_entry.pack(fill="x")
        self.refresh_button = self._button(
            self.sidebar, "↻  Refresh models", self._refresh_models
        )
        self.refresh_button.pack(fill="x", padx=14, pady=(0, 12))

        connection = tk.Frame(
            self.sidebar, bg=COLORS["panel"], highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        connection.pack(fill="x", padx=14, pady=(2, 12))
        connection_inner = tk.Frame(connection, bg=COLORS["panel"])
        connection_inner.pack(fill="x", padx=11, pady=10)
        self.connection_dot = tk.Label(
            connection_inner, text="●", bg=COLORS["panel"],
            fg=COLORS["yellow"], font=("Segoe UI", 10),
        )
        self.connection_dot.pack(side="left")
        self.connection_label = tk.Label(
            connection_inner, text="Checking Ollama…", bg=COLORS["panel"],
            fg=COLORS["muted"], font=("Segoe UI", 8),
        )
        self.connection_label.pack(side="left", padx=(7, 0))

        safety = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        safety.pack(fill="x", side="bottom", padx=16, pady=16)
        tk.Frame(safety, bg=COLORS["border"], height=1).pack(fill="x", pady=(0, 11))
        tk.Label(
            safety, text="🔒  YOUR FILES STAY IN YOUR CONTROL",
            bg=COLORS["sidebar"], fg=COLORS["muted"],
            font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w")
        tk.Label(
            safety, text="NEXORA asks for your approval before writing or changing files.",
            bg=COLORS["sidebar"], fg=COLORS["muted"], font=("Segoe UI", 8),
            wraplength=225, justify="left",
        ).pack(anchor="w", pady=(5, 0))

        main = tk.Frame(self.root, bg=COLORS["app"])
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        header = tk.Frame(main, bg=COLORS["app"])
        header.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 12))
        title_area = tk.Frame(header, bg=COLORS["app"])
        title_area.pack(side="left")
        tk.Label(
            title_area, text="NEXORA", bg=COLORS["app"], fg=COLORS["text"],
            font=("Segoe UI", 17, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_area, text="Your AI desktop workspace",
            bg=COLORS["app"], fg=COLORS["muted"], font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 0))
        self.status = tk.Label(
            header, text="Ready", bg=COLORS["app"], fg=COLORS["muted"],
            font=("Segoe UI", 9),
        )
        self.status.pack(side="right", anchor="center")

        chat_area = tk.Frame(main, bg=COLORS["app"])
        chat_area.grid(row=1, column=0, sticky="nsew", padx=(22, 14), pady=(0, 8))
        chat_area.grid_rowconfigure(0, weight=1)
        chat_area.grid_columnconfigure(0, weight=1)
        self.chat_canvas = tk.Canvas(
            chat_area, bg=COLORS["app"], highlightthickness=0, bd=0,
        )
        self.chat_canvas.grid(row=0, column=0, sticky="nsew")
        self.chat_scrollbar = ttk.Scrollbar(
            chat_area, orient="vertical", command=self.chat_canvas.yview,
            style="Nova.Vertical.TScrollbar",
        )
        self.chat_scrollbar.grid(row=0, column=1, sticky="ns")
        self.chat_canvas.configure(yscrollcommand=self.chat_scrollbar.set)
        self.chat = tk.Frame(self.chat_canvas, bg=COLORS["app"])
        self.chat_window = self.chat_canvas.create_window(
            (0, 0), window=self.chat, anchor="nw",
        )
        self.chat.bind("<Configure>", self._on_chat_configure)
        self.chat_canvas.bind("<Configure>", self._on_canvas_configure)
        self.chat_canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.chat.bind("<MouseWheel>", self._on_mousewheel)

        composer_outer = tk.Frame(main, bg=COLORS["app"])
        composer_outer.grid(row=2, column=0, sticky="ew", padx=26, pady=(5, 12))
        composer_outer.grid_columnconfigure(0, weight=1)
        composer = tk.Frame(
            composer_outer, bg=COLORS["input"], highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        composer.grid(row=0, column=0, sticky="ew")
        composer.grid_columnconfigure(0, weight=1)
        self.input = tk.Text(
            composer, height=4, wrap="word", undo=True,
            bg=COLORS["input"], fg=COLORS["text"],
            insertbackground=COLORS["text"], selectbackground=COLORS["accent"],
            relief="flat", bd=0, padx=14, pady=12, font=("Segoe UI", 10),
        )
        self.input.grid(row=0, column=0, sticky="nsew", padx=(2, 0), pady=2)
        self.input.insert("1.0", "Message NEXORA…")
        self.input.configure(fg=COLORS["muted"])
        self.input.bind("<FocusIn>", self._clear_placeholder)
        self.input.bind("<Return>", self._enter_to_send)
        self.input.bind("<Shift-Return>", self._newline)
        self.input.bind("<Control-Return>", self._send_event)
        self.send_button = self._button(
            composer, "Send  ➤", self._send, primary=True,
        )
        self.send_button.grid(row=0, column=1, padx=9, pady=9, sticky="se")
        tk.Label(
            composer_outer,
            text="Enter to send  ·  Shift+Enter for a new line  ·  Groq cloud or Ollama local",
            bg=COLORS["app"], fg=COLORS["muted"], font=("Segoe UI", 8),
        ).grid(row=1, column=0, sticky="w", pady=(7, 0))

        self._append(
            "NEXORA",
            "Ready. Describe a coding task and I can inspect your workspace and propose file changes.",
            "nova",
        )
        self._append(
            "Safety",
            "NEXORA can list and read workspace files. Every file write requires your approval. Terminal and administrator access are not enabled.",
            "system",
        )

    def _sidebar_heading(self, text):
        tk.Label(
            self.sidebar, text=text, bg=COLORS["sidebar"],
            fg=COLORS["muted"], font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", padx=17, pady=(4, 0))

    def _small_link(self, parent, text, command):
        return tk.Button(
            parent, text=text, command=command, bg=COLORS["sidebar"],
            fg=COLORS["muted"], activebackground=COLORS["sidebar"],
            activeforeground=COLORS["text"], relief="flat", bd=0,
            cursor="hand2", font=("Segoe UI", 8),
        )

    def _short_path(self, path, max_length=34):
        value = str(path)
        return value if len(value) <= max_length else "…" + value[-(max_length - 1):]

    def _on_chat_configure(self, _event=None):
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.chat_canvas.itemconfigure(self.chat_window, width=event.width)

    def _on_mousewheel(self, event):
        self.chat_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _clear_placeholder(self, _event=None):
        if self.input.get("1.0", "end-1c") == "Message NEXORA…":
            self.input.delete("1.0", "end")
            self.input.configure(fg=COLORS["text"])

    def _enter_to_send(self, _event):
        self._send()
        return "break"

    def _newline(self, _event):
        self.input.insert("insert", "\n")
        return "break"

    def _send_event(self, _event):
        self._send()
        return "break"

    def _append(self, who, text, tag=""):
        is_user = tag == "user"
        is_system = tag == "system"
        row = tk.Frame(self.chat, bg=COLORS["app"])
        row.pack(fill="x", padx=12, pady=(7, 5))
        bubble_bg = COLORS["user_bubble"] if is_user else (
            COLORS["panel"] if not is_system else COLORS["app"]
        )
        bubble = tk.Frame(
            row, bg=bubble_bg,
            highlightthickness=1 if not is_system else 0,
            highlightbackground=COLORS["border"],
        )
        bubble.pack(
            side="right" if is_user else "left",
            anchor="e" if is_user else "w",
            padx=(55, 0) if is_user else (0, 55),
            fill="x" if is_system else "none",
        )
        heading = tk.Frame(bubble, bg=bubble_bg)
        heading.pack(fill="x", padx=13, pady=(10, 3))
        label_color = COLORS["accent"] if is_user else (
            COLORS["yellow"] if is_system else COLORS["text"]
        )
        display_name = "YOU" if is_user else ("NOTICE" if is_system else "✦  NEXORA")
        tk.Label(
            heading, text=display_name, bg=bubble_bg, fg=label_color,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left")
        body = tk.Text(
            bubble, wrap="word",
            bg=bubble_bg, fg=COLORS["muted"] if is_system else COLORS["text"],
            relief="flat", bd=0, padx=13, pady=1,
            font=("Segoe UI", 9), cursor="arrow",
            height=max(1, min(18, text.count("\n") + 1)),
            width=76, state="normal",
        )
        self._insert_formatted_text(body, str(text))
        body.configure(state="disabled")
        body.pack(fill="x", padx=0, pady=(1, 11))
        body.bind("<MouseWheel>", self._on_mousewheel)
        self.root.update_idletasks()
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        self.chat_canvas.yview_moveto(1.0)

    def _insert_formatted_text(self, widget, text):
        widget.tag_configure(
            "code", background="#151519", foreground="#C4B5FD",
            font=("Consolas", 9), lmargin1=10, lmargin2=10,
            rmargin=10, spacing1=4, spacing3=4,
        )
        widget.tag_configure(
            "inline_code", background="#26365F",
            foreground="#C4B5FD", font=("Consolas", 9),
        )
        in_code = False
        for line in text.splitlines(keepends=True):
            if line.strip().startswith(chr(96) * 3):
                in_code = not in_code
                continue
            if in_code:
                widget.insert("end", line, "code")
            else:
                parts = line.split(chr(96))
                for index, part in enumerate(parts):
                    if part:
                        widget.insert("end", part, "inline_code" if index % 2 else ())
        if text and not text.endswith("\n"):
            widget.insert("end", "\n")

    def _set_connection(self, connected, message):
        self.connection_dot.configure(fg=COLORS["green"] if connected else COLORS["red"])
        self.connection_label.configure(
            text=message, fg=COLORS["green"] if connected else COLORS["red"],
        )

    def _choose_workspace(self):
        folder = filedialog.askdirectory(initialdir=str(self.workspace.root))
        if folder:
            self.workspace.set_root(folder)
            self.workspace_label.configure(text=self._short_path(self.workspace.root))
            self._refresh_workspace_files()
            self._append("NEXORA", f"Workspace set to {self.workspace.root}", "nova")

    def _refresh_workspace_files(self):
        try:
            files = self.workspace.list_files(limit=300)
            self.files_list.delete(0, "end")
            for item in files:
                self.files_list.insert("end", "  " + item)
            if not files:
                self.files_list.insert("end", "  No files yet")
        except Exception as exc:
            self._append("Workspace", f"Could not list files: {exc}", "system")

    def _open_selected_file(self, _event=None):
        selection = self.files_list.curselection()
        if not selection:
            return
        relative_path = self.files_list.get(selection[0]).strip()
        if not relative_path or relative_path == "No files yet":
            return
        try:
            content = self.workspace.read_text(relative_path)
            self._append("Workspace · " + relative_path, content, "system")
        except Exception as exc:
            messagebox.showerror("Workspace error", str(exc))

    def _refresh_models(self):
        self.refresh_button.configure(state="disabled")
        self.connection_label.configure(text="Checking Ollama…", fg=COLORS["muted"])
        self.connection_dot.configure(fg=COLORS["yellow"])

        def task():
            try:
                models = self.client.list_models()
                message = "AI providers ready"
                connected = True
                names = models or [DEFAULT_MODEL]
                error = None
            except (OllamaError, ProviderError) as exc:
                message = "Provider connection error"
                connected = False
                models = []
                names = [DEFAULT_MODEL]
                error = str(exc)

            def finish():
                self._model_names = names
                self.model_entry.configure(values=names)
                self._set_connection(connected, message)
                self.refresh_button.configure(state="normal")
                if error:
                    self._append("AI providers", error, "system")
                elif models:
                    self._set_status(f"{len(models)} model(s) available")
                    for provider_error in getattr(self.client, "last_provider_errors", []):
                        self._append("Provider notice", provider_error, "system")
                else:
                    self._set_status("No models available · check provider keys")
            self.root.after(0, finish)

        threading.Thread(target=task, daemon=True).start()

    def _show_files(self):
        try:
            files = self.workspace.list_files()
            self._append(
                "Workspace", "\n".join(files[:100]) if files else "No files yet.",
                "system",
            )
            self._refresh_workspace_files()
        except Exception as exc:
            messagebox.showerror("Workspace error", str(exc))

    def _approve_write(self, path, content):
        event = threading.Event()
        answer = {"approved": False}

        def ask():
            try:
                preview = content[:5000]
                suffix = "\n… (preview truncated)" if len(content) > 5000 else ""
                answer["approved"] = messagebox.askyesno(
                    "Approve file change",
                    f"NEXORA wants to write this file inside the selected workspace:\n\n{path}\n\n"
                    f"Preview (up to 5,000 characters):\n\n{preview}{suffix}\n\nApply this change?",
                    parent=self.root,
                )
            finally:
                event.set()

        self.root.after(0, ask)
        event.wait()
        return answer["approved"]

    def _set_status(self, text):
        self.root.after(0, lambda: self.status.configure(text=text))


    def _attach_image(self):
        paths = filedialog.askopenfilenames(
            title="Attach images",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp")],
        )
        for path in paths:
            if path not in self.attachments and len(self.attachments) < 4:
                self.attachments.append(path)
        if self.attachments:
            self._append("Attachments", "\n".join(Path(p).name for p in self.attachments), "system")

    def _open_settings(self):
        win = tk.Toplevel(self.root)
        win.title("NEXORA Settings")
        win.configure(bg=COLORS["app"])
        win.geometry("480x300")
        tk.Label(win, text="Settings", bg=COLORS["app"], fg=COLORS["text"],
                 font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=22, pady=18)
        var = tk.StringVar(value=str(self.workspace.root))
        tk.Label(win, text="Workspace folder", bg=COLORS["app"], fg=COLORS["muted"]).pack(anchor="w", padx=22)
        tk.Entry(win, textvariable=var, bg=COLORS["input"], fg=COLORS["text"],
                 insertbackground=COLORS["text"], relief="flat").pack(fill="x", padx=22, pady=8, ipady=8)
        def save():
            folder = Path(var.get()).expanduser()
            self.workspace.set_root(folder)
            self.workspace_label.configure(text=self._short_path(folder))
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(json.dumps({"workspace": str(folder)}, indent=2), encoding="utf-8")
            self._refresh_workspace_files()
            win.destroy()
        self._button(win, "Save settings", save, primary=True).pack(anchor="e", padx=22, pady=18)

    def _open_integrations(self):
        import webbrowser
        win = tk.Toplevel(self.root)
        win.title("NEXORA Integrations")
        win.configure(bg=COLORS["app"])
        win.geometry("460x340")
        tk.Label(win, text="Integrations", bg=COLORS["app"], fg=COLORS["text"],
                 font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=22, pady=18)
        tk.Label(win, text="Open official service pages. Account/API authorization is not configured yet.",
                 bg=COLORS["app"], fg=COLORS["muted"], wraplength=410).pack(anchor="w", padx=22, pady=(0, 12))
        for label, url in [("GitHub", "https://github.com/login"), ("Gmail", "https://mail.google.com/"),
                           ("Blender", "https://www.blender.org/"), ("Roblox Studio", "https://create.roblox.com/")]:
            row = tk.Frame(win, bg=COLORS["panel"])
            row.pack(fill="x", padx=22, pady=4)
            tk.Label(row, text=label, bg=COLORS["panel"], fg=COLORS["text"]).pack(side="left", padx=12, pady=9)
            self._button(row, "Open", lambda u=url: webbrowser.open(u)).pack(side="right", padx=8, pady=5)

    def _approve_app(self, app_name, executable):
        event = threading.Event()
        answer = {"approved": False}
        def ask():
            try:
                answer["approved"] = messagebox.askyesno(
                    "Approve application launch",
                    f"NEXORA wants to open {app_name}:\\n\\n{executable}\\n\\nAllow this action?",
                    parent=self.root,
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
        if not prompt or prompt == "Message NEXORA…":
            if not self.attachments:
                return
            prompt = "Please analyze the attached image(s) and describe what you can see."
        model = self.model.get().strip() or DEFAULT_MODEL
        self.input.delete("1.0", "end")
        self.input.configure(fg=COLORS["text"])
        self._append("You", prompt, "user")
        self._append("NEXORA", "Starting task…", "nova")
        self.busy = True
        self.send_button.configure(state="disabled", text="Working…")
        self.refresh_button.configure(state="disabled")
        self._set_status("Working…")

        def task():
            try:
                image_payloads = []
                for image_path in self.attachments:
                    raw = Path(image_path).read_bytes()
                    mime = mimetypes.guess_type(image_path)[0] or "image/png"
                    image_payloads.append({"mime": mime, "data": base64.b64encode(raw).decode("ascii")})
                answer = run_task(
                    self.client, self.workspace, model, prompt,
                    self._approve_write, status=self._set_status,
                    images=image_payloads, approve_app=self._approve_app,
                )
            except (OllamaError, ProviderError, AgentError) as exc:
                answer = f"Error: {exc}"
            except Exception as exc:
                answer = f"Unexpected error: {exc}"

            def finish():
                self._append("NEXORA", answer, "nova")
                self.status.configure(text="Ready")
                self.busy = False
                self.attachments.clear()
                self.send_button.configure(state="normal", text="Send  ➤")
                self.refresh_button.configure(state="normal")
            self.root.after(0, finish)

        threading.Thread(target=task, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    NovaApp(root)
    root.mainloop()
