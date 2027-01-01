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
from nova.integrations import IntegrationManager, IntegrationError
from nova.computer_use import (ComputerUseError, capture_screen, build_messages, parse_plan, validate_action, scale_to_screen, action_description, perform_action)

DEFAULT_MODEL = "qwen2.5-coder:1.5b"
COLORS = {
    # Flat, high-contrast palette inspired by ChatGPT's dark interface.
    "app": "#000000", "sidebar": "#171717", "panel": "#212121",
    "panel_alt": "#2A2A2A", "input": "#212121", "border": "#3A3A3A",
    "text": "#ECECEC", "muted": "#A1A1AA", "accent": "#E5E5E5",
    "accent_hover": "#FFFFFF", "user_bubble": "#2F2F2F",
    "nova_bubble": "#000000", "green": "#22C55E", "red": "#EF4444",
    "yellow": "#EAB308",
}


class NovaApp:
    def __init__(self, root):
        self.root = root
        self.root.title("NEXORA — AI Desktop Assistant")
        self.root.geometry("1280x820")
        self.root.minsize(900, 620)
        self.root.configure(bg=COLORS["app"])
        self.client = MultiProviderClient()
        self.integrations = IntegrationManager()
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
            fg="#111111" if primary else COLORS["text"],
            activebackground=active, activeforeground="#111111" if primary else "#FFFFFF",
            disabledforeground="#71717A", relief="flat", bd=0,
            padx=13, pady=9, cursor="hand2",
            font=("Segoe UI", 9, "bold" if primary else "normal"), **kwargs,
        )

    def _build(self):
        # Main chat takes the flexible left area; the navigation rail sits on the right.
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=0)

        self.sidebar = tk.Frame(self.root, bg=COLORS["sidebar"], width=270)
        self.sidebar.grid(row=0, column=1, sticky="nsew")
        self.sidebar.grid_propagate(False)

        # Fixed footer keeps model and connection controls available while browsing files.
        footer = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        footer.pack(side="bottom", fill="x", padx=14, pady=(8, 14))
        tk.Frame(footer, bg=COLORS["border"], height=1).pack(fill="x", pady=(0, 10))
        tk.Label(
            footer, text="MODEL", bg=COLORS["sidebar"], fg=COLORS["muted"],
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(0, 5))
        self.model_entry = ttk.Combobox(
            footer, textvariable=self.model, values=[DEFAULT_MODEL],
            style="Nova.TCombobox", font=("Segoe UI", 9),
        )
        self.model_entry.pack(fill="x")
        self.refresh_button = self._button(
            footer, "↻  Refresh models", self._refresh_models,
        )
        self.refresh_button.pack(fill="x", pady=(6, 9))

        connection = tk.Frame(footer, bg=COLORS["sidebar"])
        connection.pack(fill="x", pady=(2, 4))
        self.connection_dot = tk.Label(
            connection, text="●", bg=COLORS["sidebar"],
            fg=COLORS["yellow"], font=("Segoe UI", 9),
        )
        self.connection_dot.pack(side="left")
        self.connection_label = tk.Label(
            connection, text="Checking Ollama…", bg=COLORS["sidebar"],
            fg=COLORS["muted"], font=("Segoe UI", 8),
        )
        self.connection_label.pack(side="left", padx=(7, 0))
        tk.Label(
            footer, text="Your files stay in your control.",
            bg=COLORS["sidebar"], fg=COLORS["muted"],
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(7, 0))

        brand = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        brand.pack(fill="x", padx=17, pady=(21, 17))
        tk.Label(
            brand, text="NEXORA", bg=COLORS["sidebar"],
            fg=COLORS["text"], font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="AI DESKTOP ASSISTANT", bg=COLORS["sidebar"],
            fg=COLORS["muted"], font=("Segoe UI", 7, "bold"),
        ).pack(anchor="w", pady=(2, 0))

        self._button(
            self.sidebar, "＋  New chat", self._new_chat, primary=True,
        ).pack(fill="x", padx=12, pady=(0, 15), ipady=1)

        self._sidebar_heading("TOOLS")
        self._button(
            self.sidebar, "▣  Computer Use", self._open_computer_use,
        ).pack(fill="x", padx=10, pady=(6, 2))
        self._button(
            self.sidebar, "↗  Integrations", self._open_integrations,
        ).pack(fill="x", padx=10, pady=2)
        self._button(
            self.sidebar, "⚙  Settings", self._open_settings,
        ).pack(fill="x", padx=10, pady=2)
        self._button(
            self.sidebar, "＋  Attach image", self._attach_image,
        ).pack(fill="x", padx=10, pady=2)
        self._button(
            self.sidebar, "▤  Choose workspace", self._choose_workspace,
        ).pack(fill="x", padx=10, pady=(2, 9))

        tk.Frame(self.sidebar, bg=COLORS["border"], height=1).pack(
            fill="x", padx=15, pady=(8, 10)
        )
        self._sidebar_heading("WORKSPACE FILES")
        self.workspace_label = tk.Label(
            self.sidebar, text=self._short_path(self.workspace.root),
            bg=COLORS["sidebar"], fg=COLORS["muted"],
            font=("Segoe UI", 8), justify="left", anchor="w", wraplength=230,
        )
        self.workspace_label.pack(fill="x", padx=16, pady=(6, 7))

        files_header = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        files_header.pack(fill="x", padx=15, pady=(0, 5))
        tk.Label(
            files_header, text="Files", bg=COLORS["sidebar"],
            fg=COLORS["text"], font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        self._small_link(
            files_header, "Refresh", self._refresh_workspace_files,
        ).pack(side="right")

        files_frame = tk.Frame(self.sidebar, bg=COLORS["sidebar"])
        files_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.files_list = tk.Listbox(
            files_frame, bg=COLORS["sidebar"], fg=COLORS["muted"],
            selectbackground=COLORS["panel_alt"], selectforeground=COLORS["text"],
            highlightthickness=1, highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"], relief="flat", bd=0,
            activestyle="none", font=("Consolas", 8), height=6,
        )
        self.files_list.pack(fill="both", expand=True)
        self.files_list.bind("<Double-Button-1>", self._open_selected_file)

        # Chat header is deliberately quiet, like the reference interface.
        main = tk.Frame(self.root, bg=COLORS["app"])
        main.grid(row=0, column=0, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        header = tk.Frame(main, bg=COLORS["app"])
        header.grid(row=0, column=0, sticky="ew", padx=30, pady=(17, 8))
        tk.Label(
            header, text="NEXORA", bg=COLORS["app"], fg=COLORS["text"],
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")
        self.status = tk.Label(
            header, text="Ready", bg=COLORS["app"], fg=COLORS["muted"],
            font=("Segoe UI", 9),
        )
        self.status.pack(side="right", anchor="center")

        chat_area = tk.Frame(main, bg=COLORS["app"])
        chat_area.grid(row=1, column=0, sticky="nsew", padx=34, pady=(0, 8))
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

        # Wide, understated composer anchored to the bottom of the chat area.
        composer_outer = tk.Frame(main, bg=COLORS["app"])
        composer_outer.grid(
            row=2, column=0, sticky="ew", padx=76, pady=(7, 8),
        )
        composer_outer.grid_columnconfigure(0, weight=1)
        composer = tk.Frame(
            composer_outer, bg=COLORS["input"], highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        composer.grid(row=0, column=0, sticky="ew")
        composer.grid_columnconfigure(1, weight=1)

        self.attach_button = tk.Button(
            composer, text="+", command=self._attach_image,
            bg=COLORS["input"], fg=COLORS["muted"],
            activebackground=COLORS["panel_alt"], activeforeground=COLORS["text"],
            relief="flat", bd=0, font=("Segoe UI", 18), width=2,
            cursor="hand2",
        )
        self.attach_button.grid(row=0, column=0, padx=(8, 2), pady=7)
        self.input = tk.Text(
            composer, height=2, wrap="word", undo=True,
            bg=COLORS["input"], fg=COLORS["text"],
            insertbackground=COLORS["text"], selectbackground=COLORS["accent"],
            relief="flat", bd=0, padx=8, pady=10, font=("Segoe UI", 10),
        )
        self.input.grid(row=0, column=1, sticky="nsew", padx=2, pady=3)
        self.input.insert("1.0", "Message NEXORA…")
        self.input.configure(fg=COLORS["muted"])
        self.input.bind("<FocusIn>", self._clear_placeholder)
        self.input.bind("<Return>", self._enter_to_send)
        self.input.bind("<Shift-Return>", self._newline)
        self.input.bind("<Control-Return>", self._send_event)
        self.send_button = tk.Button(
            composer, text="↑", command=self._send,
            bg="#F4F4F4", fg="#111111",
            activebackground="#FFFFFF", activeforeground="#111111",
            disabledforeground="#737373", relief="flat", bd=0,
            font=("Segoe UI", 13, "bold"), width=3, height=1,
            cursor="hand2",
        )
        self.send_button.grid(row=0, column=2, padx=8, pady=7, sticky="e")
        tk.Label(
            composer_outer,
            text="NEXORA can make mistakes. Review proposed changes before approving them.",
            bg=COLORS["app"], fg=COLORS["muted"],
            font=("Segoe UI", 8),
        ).grid(row=1, column=0, pady=(6, 0))

        self._append(
            "NEXORA",
            "Hi! What would you like to work on?",
            "nova",
        )
        self._append(
            "Safety",
            "NEXORA can list and read workspace files. Every file write requires your approval. Terminal and administrator access are not enabled.",
            "system",
        )

    def _new_chat(self):
        if self.busy:
            messagebox.showinfo(
                "NEXORA", "Wait for the current task to finish before starting a new chat.",
                parent=self.root,
            )
            return
        for child in self.chat.winfo_children():
            child.destroy()
        self.attachments.clear()
        self.input.delete("1.0", "end")
        self.input.insert("1.0", "Message NEXORA…")
        self.input.configure(fg=COLORS["muted"])
        self._append("NEXORA", "Hi! What would you like to work on?", "nova")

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
        row.pack(fill="x", padx=10, pady=(13, 9))

        bubble_bg = COLORS["user_bubble"] if is_user else COLORS["app"]
        bubble = tk.Frame(
            row, bg=bubble_bg,
            highlightthickness=1 if is_user else 0,
            highlightbackground=COLORS["border"],
        )
        bubble.pack(
            side="right" if is_user else "left",
            anchor="e" if is_user else "w",
            padx=(75, 0) if is_user else (0, 75),
            pady=2,
        )

        if not is_user:
            heading = tk.Frame(bubble, bg=bubble_bg)
            heading.pack(fill="x", padx=0, pady=(0, 5))
            display_name = "NOTICE" if is_system else "✦  NEXORA"
            label_color = COLORS["muted"] if is_system else COLORS["text"]
            tk.Label(
                heading, text=display_name, bg=bubble_bg, fg=label_color,
                font=("Segoe UI", 8, "bold"),
            ).pack(side="left")

        self.root.update_idletasks()
        canvas_width = max(420, self.chat_canvas.winfo_width())
        text_width = max(44, min(90, int((canvas_width - 190) / 8.2)))
        message_text = str(text)
        visual_lines = sum(
            max(1, (len(line) + text_width - 1) // text_width)
            for line in (message_text.splitlines() or [""])
        )
        body = tk.Text(
            bubble, wrap="word",
            bg=bubble_bg,
            fg=COLORS["muted"] if is_system else COLORS["text"],
            relief="flat", bd=0,
            padx=13 if is_user else 0,
            pady=9 if is_user else 1,
            font=("Segoe UI", 10), cursor="arrow",
            height=max(1, min(22, visual_lines)),
            width=text_width, state="normal",
        )
        self._insert_formatted_text(body, message_text)
        body.configure(state="disabled")
        body.pack(fill="x", padx=0, pady=(0, 0))
        body.bind("<MouseWheel>", self._on_mousewheel)
        self.root.update_idletasks()
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        self.chat_canvas.yview_moveto(1.0)

    def _insert_formatted_text(self, widget, text):
        widget.tag_configure(
            "code", background="#202020", foreground="#E5E5E5",
            font=("Consolas", 9), lmargin1=10, lmargin2=10,
            rmargin=10, spacing1=4, spacing3=4,
        )
        widget.tag_configure(
            "inline_code", background="#303030",
            foreground="#E5E5E5", font=("Consolas", 9),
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

    def _approve_computer_action(self, description):
        event = threading.Event()
        answer = {"approved": False}
        def ask():
            try:
                answer["approved"] = messagebox.askyesno(
                    "Approve Computer Use action",
                    description + "\n\nAllow NEXORA to perform this action on the visible desktop?",
                    parent=self.root,
                )
            finally:
                event.set()
        self.root.after(0, ask)
        while not event.wait(0.1):
            if getattr(self, "_computer_stop_event", None) and self._computer_stop_event.is_set():
                return False
        return answer["approved"]

    def _open_computer_use(self):
        win = tk.Toplevel(self.root)
        win.title("NEXORA · Computer Use")
        win.configure(bg=COLORS["app"])
        win.geometry("620x600")
        win.minsize(540, 500)
        win.transient(self.root)
        tk.Label(win, text="Computer Use", bg=COLORS["app"], fg=COLORS["text"],
                 font=("Segoe UI", 21, "bold")).pack(anchor="w", padx=22, pady=(20, 4))
        tk.Label(win, text="NEXORA can inspect your screen and propose clicks, typing, scrolling and navigation.",
                 bg=COLORS["app"], fg=COLORS["muted"], wraplength=560,
                 justify="left").pack(anchor="w", padx=22, pady=(0, 12))
        notice = tk.Frame(win, bg=COLORS["panel"], highlightthickness=1,
                          highlightbackground=COLORS["border"])
        notice.pack(fill="x", padx=20, pady=(0, 12))
        tk.Label(notice, text="VISIBLE CONTROL · YOU APPROVE EVERY ACTION",
                 bg=COLORS["panel"], fg=COLORS["green"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        tk.Label(notice, text="Do not use on password, payment, banking, recovery-code, or security-prompt screens. No shell, admin, hidden control, or background access is available. Move the mouse to the top-left corner for PyAutoGUI's emergency stop.",
                 bg=COLORS["panel"], fg=COLORS["muted"], wraplength=540,
                 justify="left", font=("Segoe UI", 8)).pack(anchor="w", padx=12, pady=(0, 10))
        tk.Label(win, text="What should NEXORA do?", bg=COLORS["app"],
                 fg=COLORS["text"]).pack(anchor="w", padx=22)
        task_entry = tk.Entry(win, bg=COLORS["input"], fg=COLORS["text"],
                              insertbackground=COLORS["text"], relief="flat")
        task_entry.pack(fill="x", padx=22, pady=(5, 12), ipady=9)
        task_entry.insert(0, "Open the website and find the settings page")
        tk.Label(win, text="Vision model (must support images)", bg=COLORS["app"],
                 fg=COLORS["text"]).pack(anchor="w", padx=22)
        selected_model = self.model.get().strip()
        preferred_vision_model = (
            "groq:qwen/qwen3.8-27b"
            if selected_model == "groq:qwen/qwen3.8-27b"
            else "qwen2.5vl:3b"
        )
        model_var = tk.StringVar(value=preferred_vision_model)
        model_entry = ttk.Combobox(
            win, textvariable=model_var,
            values=["groq:qwen/qwen3.8-27b", "qwen2.5vl:3b"],
            style="Nova.TCombobox", font=("Segoe UI", 9),
        )
        model_entry.pack(fill="x", padx=22, pady=(5, 8))
        tk.Label(
            win,
            text="Cloud: groq:qwen/qwen3.8-27b (requires your saved Groq key).  "
                 "Local: qwen2.5vl:3b (download with: ollama pull qwen2.5vl:3b).",
            bg=COLORS["app"], fg=COLORS["muted"], font=("Segoe UI", 8),
            wraplength=560, justify="left",
        ).pack(anchor="w", padx=22)
        output = tk.Text(win, height=10, bg=COLORS["input"], fg=COLORS["muted"],
                         relief="flat", wrap="word", state="disabled")
        output.pack(fill="both", expand=True, padx=22, pady=12)
        buttons = tk.Frame(win, bg=COLORS["app"])
        buttons.pack(fill="x", padx=22, pady=(0, 18))
        state = {"running": False}
        def log(message):
            def write():
                output.configure(state="normal")
                output.insert("end", message + "\n")
                output.see("end")
                output.configure(state="disabled")
            if win.winfo_exists():
                self.root.after(0, write)
        def stop():
            event = getattr(self, "_computer_stop_event", None)
            if event:
                event.set()
            log("Stop requested. No further actions will be started.")
        def start():
            if state["running"]:
                return
            task = task_entry.get().strip()
            vision_model = model_var.get().strip()
            if not task:
                messagebox.showinfo("Computer Use", "Describe the task first.", parent=win)
                return
            if not vision_model:
                messagebox.showinfo("Computer Use", "Enter an image-capable vision model.", parent=win)
                return
            if not messagebox.askyesno(
                "Start Computer Use",
                "NEXORA will capture the current screen and send it to the selected AI model for analysis. Continue?",
                parent=win,
            ):
                return
            state["running"] = True
            self._computer_stop_event = threading.Event()
            start_button.configure(state="disabled", text="Running…")
            stop_button.configure(state="normal")
            log("Computer Use started. Screen capture is active only for this task.")
            def worker():
                messages = None
                max_rounds = 20
                try:
                    for round_no in range(max_rounds):
                        if self._computer_stop_event.is_set():
                            break
                        screen = capture_screen()
                        if messages is None:
                            messages = build_messages(task, screen)
                        else:
                            messages.append({
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": f"Updated screen, dimensions {screen['width']} x {screen['height']}. Continue the task. Propose only the next safe action."},
                                    {"type": "image_url", "image_url": {"url": "data:" + screen["mime"] + ";base64," + screen["data"]}},
                                ],
                            })
                        raw = self.client.chat(messages, model=vision_model, json_mode=True)
                        plan = parse_plan(raw)
                        log(plan["message"] or f"Analyzed screen (step {round_no + 1}/{max_rounds}).")
                        actions = plan["actions"]
                        if plan["done"] or not actions:
                            log("Task finished.")
                            break
                        executed = []
                        for raw_action in actions[:1]:
                            if self._computer_stop_event.is_set():
                                break
                            action = validate_action(raw_action, screen["width"], screen["height"])
                            action = scale_to_screen(action, screen)
                            if action["type"] == "finish":
                                log("Task finished.")
                                self._computer_stop_event.set()
                                break
                            description = action_description(action)
                            if not self._approve_computer_action(description):
                                log("Action declined or stopped. No further action was performed.")
                                self._computer_stop_event.set()
                                break
                            perform_action(action, self._computer_stop_event)
                            executed.append(action)
                            log("Approved and performed: " + description)
                        messages.append({"role": "assistant", "content": raw})
                        if executed:
                            messages.append({"role": "user", "content": "The approved actions were performed. Inspect the next screenshot before deciding what to do next."})
                        if self._computer_stop_event.is_set():
                            break
                    else:
                        log(f"Reached the {max_rounds}-step limit. Start a new task to continue.")
                except Exception as exc:
                    log("Computer Use stopped: " + str(exc))
                finally:
                    state["running"] = False
                    def reset():
                        if win.winfo_exists():
                            start_button.configure(state="normal", text="Start task")
                            stop_button.configure(state="disabled")
                    self.root.after(0, reset)
                    self.root.after(0, lambda: self.status.configure(text="Ready"))
            threading.Thread(target=worker, daemon=True).start()
        start_button = self._button(buttons, "Start task", start, primary=True)
        start_button.pack(side="left")
        stop_button = self._button(buttons, "Stop", stop)
        stop_button.configure(state="disabled")
        stop_button.pack(side="left", padx=8)
        def close_window():
            active_stop = getattr(self, "_computer_stop_event", None)
            if active_stop:
                active_stop.set()
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", close_window)
        self._button(buttons, "Close", close_window).pack(side="right")

    def _integration_card(self, parent, title, subtitle):
        card = tk.Frame(parent, bg=COLORS["panel"], highlightthickness=1,
                        highlightbackground=COLORS["border"])
        card.pack(fill="x", padx=18, pady=7)
        tk.Label(card, text=title, bg=COLORS["panel"], fg=COLORS["text"],
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(11, 2))
        tk.Label(card, text=subtitle, bg=COLORS["panel"], fg=COLORS["muted"],
                 font=("Segoe UI", 8), wraplength=570, justify="left").pack(
                     anchor="w", padx=14, pady=(0, 9))
        return card

    def _run_integration_task(self, label, work, on_success=None):
        self.status.configure(text=label + "…")
        def task():
            try:
                result = work()
                error = None
            except Exception as exc:
                result, error = None, str(exc)
            def finish():
                self.status.configure(text="Ready")
                if error:
                    messagebox.showerror(label, error, parent=self.root)
                else:
                    if on_success:
                        on_success(result)
                    else:
                        self._append("Integrations", str(result), "system")
            self.root.after(0, finish)
        threading.Thread(target=task, daemon=True).start()

    def _open_integrations(self):
        win = tk.Toplevel(self.root)
        win.title("NEXORA · Integrations")
        win.configure(bg=COLORS["app"])
        win.geometry("700x760")
        win.minsize(600, 620)

        canvas = tk.Canvas(win, bg=COLORS["app"], highlightthickness=0)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        canvas.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", pady=8)
        canvas.configure(yscrollcommand=scroll.set)
        body = tk.Frame(canvas, bg=COLORS["app"])
        body_id = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(body_id, width=e.width))

        tk.Label(body, text="Integrations", bg=COLORS["app"], fg=COLORS["text"],
                 font=("Segoe UI", 21, "bold")).pack(anchor="w", padx=22, pady=(18, 3))
        tk.Label(body, text="Connect your accounts and desktop tools. Credentials stay on this PC.",
                 bg=COLORS["app"], fg=COLORS["muted"], font=("Segoe UI", 9),
                 wraplength=620).pack(anchor="w", padx=22, pady=(0, 12))

        github = self._integration_card(
            body, "GitHub",
            "Sign in with GitHub in your browser, then choose the repository NEXORA should use."
        )
        github_id = tk.StringVar(value=self.integrations.get_setting("github_client_id", ""))
        github_repo = tk.StringVar(value=self.integrations.get_setting("github_target_repo", ""))
        tk.Label(
            github, text="NEXORA OAuth App Client ID (one-time setup)",
            bg=COLORS["panel"], fg=COLORS["muted"],
        ).pack(anchor="w", padx=14)
        tk.Entry(
            github, textvariable=github_id, bg=COLORS["input"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat",
        ).pack(fill="x", padx=14, pady=(4, 7), ipady=7)

        def open_github_developer_settings():
            import webbrowser
            webbrowser.open("https://github.com/settings/developers")

        setup_row = tk.Frame(github, bg=COLORS["panel"])
        setup_row.pack(fill="x", padx=14, pady=(0, 7))
        self._button(
            setup_row, "Create / manage OAuth App",
            open_github_developer_settings,
        ).pack(side="left")
        tk.Label(
            github,
            text=(
                "Create the app once, enable Device Flow, and paste its Client ID above. "
                "NEXORA then opens GitHub's official authorization page; you never enter "
                "your GitHub password inside NEXORA. ChatGPT's separate GitHub connection "
                "cannot be reused by another desktop app."
            ),
            bg=COLORS["panel"], fg=COLORS["muted"], wraplength=570,
            justify="left", font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(0, 9))
        tk.Label(
            github,
            text=(
                "Permission note: this OAuth App currently requests repo access. "
                "Choosing a default repository does not narrow the token's access to "
                "other repositories you authorize."
            ),
            bg=COLORS["panel"], fg=COLORS["yellow"], wraplength=570,
            justify="left", font=("Segoe UI", 8),
        ).pack(anchor="w", padx=14, pady=(0, 9))
        tk.Label(github, text="Default repository (owner/name)", bg=COLORS["panel"], fg=COLORS["muted"]).pack(anchor="w", padx=14)
        tk.Entry(github, textvariable=github_repo, bg=COLORS["input"], fg=COLORS["text"],
                 insertbackground=COLORS["text"], relief="flat").pack(fill="x", padx=14, pady=(4, 9), ipady=7)
        tk.Label(github, text="Your repositories", bg=COLORS["panel"], fg=COLORS["muted"]).pack(anchor="w", padx=14)
        repo_list = tk.Listbox(
            github, height=4, bg=COLORS["input"], fg=COLORS["text"],
            selectbackground=COLORS["accent"], selectforeground="#FFFFFF",
            relief="flat", highlightthickness=0, exportselection=False,
            font=("Segoe UI", 8),
        )
        repo_list.pack(fill="x", padx=14, pady=(4, 6))
        repo_rows = []
        def load_github_repositories():
            def show_repositories(repositories):
                repo_rows.clear()
                repo_list.delete(0, "end")
                for item in repositories:
                    full_name = item.get("full_name")
                    if not full_name:
                        continue
                    repo_rows.append(item)
                    visibility = "private" if item.get("private") else "public"
                    repo_list.insert("end", f"{full_name}  ·  {visibility}")
                if not repo_rows:
                    repo_list.insert("end", "No repositories were returned.")
            self._run_integration_task(
                "Loading GitHub repositories",
                self.integrations.github_repositories,
                show_repositories,
            )
        def select_github_repository(_event=None):
            selected = repo_list.curselection()
            if selected and selected[0] < len(repo_rows):
                full_name = repo_rows[selected[0]].get("full_name", "")
                github_repo.set(full_name)
                self.integrations.set_setting("github_target_repo", full_name)
        repo_list.bind("<<ListboxSelect>>", select_github_repository)
        self._button(github, "Load my repositories", load_github_repositories).pack(anchor="w", padx=14, pady=(0, 8))
        github_actions = tk.Frame(github, bg=COLORS["panel"])
        github_actions.pack(fill="x", padx=14, pady=(0, 12))
        def connect_github():
            client_id = github_id.get().strip()
            self.integrations.set_setting("github_client_id", client_id)
            self.integrations.set_setting("github_target_repo", github_repo.get().strip())
            def begin():
                flow = self.integrations.begin_github_device_flow(client_id)
                def show_code():
                    import webbrowser
                    code_win = tk.Toplevel(win)
                    code_win.title("Authorize GitHub")
                    code_win.configure(bg=COLORS["app"])
                    code_win.transient(win)
                    tk.Label(code_win, text="Enter this code on GitHub",
                             bg=COLORS["app"], fg=COLORS["text"],
                             font=("Segoe UI", 12, "bold")).pack(padx=22, pady=(18, 6))
                    code_label = tk.Label(code_win, text=flow["user_code"],
                                          bg=COLORS["panel"], fg=COLORS["text"],
                                          font=("Consolas", 24, "bold"), padx=18, pady=12)
                    code_label.pack(padx=22, pady=8)
                    self._button(code_win, "Copy code", lambda: (self.root.clipboard_clear(),
                        self.root.clipboard_append(flow["user_code"])), primary=True).pack(pady=5)
                    self._button(code_win, "Open GitHub authorization",
                        lambda: webbrowser.open(flow.get("verification_uri", "https://github.com/login/device"))).pack(pady=5)
                    tk.Label(code_win, text="Keep this code private. NEXORA will finish connecting after you approve it.",
                             bg=COLORS["app"], fg=COLORS["muted"], wraplength=360).pack(padx=22, pady=10)
                    code_win.update_idletasks()
                    # Open GitHub's official device page after showing the one-time code.
                    webbrowser.open(flow.get("verification_uri", "https://github.com/login/device"))

                    def github_connected(user):
                        if code_win.winfo_exists():
                            code_win.destroy()
                        messagebox.showinfo(
                            "GitHub connected",
                            "Connected as " + user.get("login", "GitHub user") + ".",
                            parent=win,
                        )
                        load_github_repositories()

                    self._run_integration_task(
                        "Waiting for GitHub authorization",
                        lambda: self.integrations.complete_github_device_flow(flow),
                        github_connected,
                    )
                self.root.after(0, show_code)
            self._run_integration_task("Starting GitHub sign-in", begin)
        self._button(github_actions, "Connect GitHub", connect_github, primary=True).pack(side="left")
        def disconnect_github():
            if messagebox.askyesno("Disconnect GitHub", "Remove the saved GitHub session from this PC?", parent=win):
                self.integrations.disconnect_github()
                messagebox.showinfo("GitHub", "GitHub session removed.", parent=win)
        self._button(github_actions, "Disconnect", disconnect_github).pack(side="left", padx=8)
        self._button(github_actions, "Push selected file", self._push_selected_to_github).pack(side="left", padx=8)

        gmail = self._integration_card(
            body, "Gmail", "Uses Google's official desktop OAuth flow. Create an OAuth Desktop app in Google Cloud and enable the Gmail API."
        )
        gmail_actions = tk.Frame(gmail, bg=COLORS["panel"])
        gmail_actions.pack(fill="x", padx=14, pady=(0, 12))
        def connect_gmail():
            path = filedialog.askopenfilename(
                parent=win, title="Choose Google OAuth Desktop credentials",
                filetypes=[("OAuth credentials", "*.json"), ("All files", "*.*")]
            )
            if not path:
                return
            self._run_integration_task(
                "Connecting Gmail",
                lambda: self.integrations.connect_gmail(path),
                lambda _result: messagebox.showinfo("Gmail connected",
                    "Gmail is connected. NEXORA will ask before sending each message.", parent=win)
            )
        self._button(gmail_actions, "Connect Gmail", connect_gmail, primary=True).pack(side="left")
        def disconnect_gmail():
            if messagebox.askyesno("Disconnect Gmail", "Remove saved Gmail credentials from this PC?", parent=win):
                self.integrations.disconnect_gmail()
                messagebox.showinfo("Gmail", "Gmail session removed.", parent=win)
        self._button(gmail_actions, "Disconnect", disconnect_gmail).pack(side="left", padx=8)
        self._button(gmail_actions, "Compose email", self._compose_email).pack(side="left", padx=8)

        desktop = self._integration_card(
            body, "Blender & Roblox Studio", "Detect installed desktop apps, choose a custom executable, and open a project file."
        )
        for app_name, label, extensions in (
            ("blender", "Blender", "*.blend"),
            ("roblox_studio", "Roblox Studio", "*.rbxl *.rbxlx"),
        ):
            row = tk.Frame(desktop, bg=COLORS["panel"])
            row.pack(fill="x", padx=14, pady=5)
            path = self.integrations.app_path(app_name)
            status = "Detected: " + path if path else "Not detected · locate the app"
            tk.Label(row, text=label, bg=COLORS["panel"], fg=COLORS["text"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
            tk.Label(row, text=status, bg=COLORS["panel"], fg=COLORS["muted"],
                     font=("Segoe UI", 7), wraplength=570).pack(anchor="w", pady=(2, 5))
            controls = tk.Frame(row, bg=COLORS["panel"])
            controls.pack(anchor="w", pady=(0, 5))
            def locate(name=app_name):
                path = filedialog.askopenfilename(
                    parent=win, title="Locate " + name.replace("_", " ").title(),
                    filetypes=[("Windows application", "*.exe")]
                )
                if path:
                    try:
                        self.integrations.set_app_path(name, path)
                        messagebox.showinfo("Application saved", path, parent=win)
                        win.destroy()
                        self._open_integrations()
                    except IntegrationError as exc:
                        messagebox.showerror("Application", str(exc), parent=win)
            def launch(name=app_name):
                try:
                    executable = self.integrations.launch_app(name)
                    self._append("Desktop app", "Opened " + executable, "system")
                except IntegrationError as exc:
                    messagebox.showerror("Desktop app", str(exc), parent=win)
            def open_project(name=app_name, exts=extensions):
                patterns = [("Project files", exts), ("All files", "*.*")]
                path = filedialog.askopenfilename(parent=win, title="Open " + name + " project",
                                                  filetypes=patterns)
                if not path:
                    return
                try:
                    executable = self.integrations.launch_app(name, path)
                    self._append("Desktop app", "Opened project in " + executable, "system")
                except IntegrationError as exc:
                    messagebox.showerror("Desktop app", str(exc), parent=win)
            self._button(controls, "Locate", lambda n=app_name: locate(n)).pack(side="left")
            self._button(controls, "Launch", lambda n=app_name: launch(n)).pack(side="left", padx=6)
            self._button(controls, "Open project", lambda n=app_name, e=extensions: open_project(n, e)).pack(side="left")

        tk.Label(body, text="Setup notes: GitHub needs an OAuth App Client ID with Device Flow enabled. Gmail needs a Google Cloud OAuth Desktop client and the Gmail API enabled. No passwords or API keys should be pasted into chat.",
                 bg=COLORS["app"], fg=COLORS["muted"], wraplength=620,
                 justify="left", font=("Segoe UI", 8)).pack(anchor="w", padx=22, pady=14)

    def _push_selected_to_github(self):
        selection = self.files_list.curselection()
        if not selection:
            messagebox.showinfo("GitHub", "Select a workspace file first.", parent=self.root)
            return
        relative_path = self.files_list.get(selection[0]).strip()
        try:
            content = self.workspace.read_text(relative_path, max_chars=100000)
        except Exception as exc:
            messagebox.showerror("GitHub", str(exc), parent=self.root)
            return
        repo = self.integrations.get_setting("github_target_repo", "")
        if not repo:
            messagebox.showinfo("GitHub", "Set owner/repository in Integrations first.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Confirm GitHub upload",
            f"Upload this file to {repo}?\n\n{relative_path}\n\nThis will create a commit on the repository's default branch.",
            parent=self.root
        ):
            return
        self._run_integration_task(
            "Uploading file to GitHub",
            lambda: self.integrations.push_github_file(relative_path, content),
            lambda result: messagebox.showinfo(
                "GitHub upload complete",
                f"Uploaded {result['path']} to {result['repo']} ({result['branch']}).\n\n{result['commit']}",
                parent=self.root
            )
        )

    def _compose_email(self):
        win = tk.Toplevel(self.root)
        win.title("Compose email · Gmail")
        win.configure(bg=COLORS["app"])
        win.geometry("540x480")
        tk.Label(win, text="New email", bg=COLORS["app"], fg=COLORS["text"],
                 font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=20, pady=(18, 12))
        fields = tk.Frame(win, bg=COLORS["app"])
        fields.pack(fill="x", padx=20)
        tk.Label(fields, text="To", bg=COLORS["app"], fg=COLORS["muted"]).pack(anchor="w")
        to_entry = tk.Entry(fields, bg=COLORS["input"], fg=COLORS["text"],
                            insertbackground=COLORS["text"], relief="flat")
        to_entry.pack(fill="x", pady=(3, 9), ipady=7)
        tk.Label(fields, text="Subject", bg=COLORS["app"], fg=COLORS["muted"]).pack(anchor="w")
        subject_entry = tk.Entry(fields, bg=COLORS["input"], fg=COLORS["text"],
                                 insertbackground=COLORS["text"], relief="flat")
        subject_entry.pack(fill="x", pady=(3, 9), ipady=7)
        tk.Label(fields, text="Message", bg=COLORS["app"], fg=COLORS["muted"]).pack(anchor="w")
        body = tk.Text(fields, height=10, bg=COLORS["input"], fg=COLORS["text"],
                       insertbackground=COLORS["text"], relief="flat", wrap="word")
        body.pack(fill="both", expand=True, pady=(3, 10))
        def send():
            recipient, subject, message = to_entry.get().strip(), subject_entry.get().strip(), body.get("1.0", "end-1c")
            if not messagebox.askyesno(
                "Confirm email",
                f"Send this email using your connected Gmail account?\n\nTo: {recipient}\nSubject: {subject}\n\nPlease check the recipient and message before continuing.",
                parent=win
            ):
                return
            self._run_integration_task(
                "Sending Gmail message",
                lambda: self.integrations.send_email(recipient, subject, message),
                lambda result: (win.destroy(), messagebox.showinfo(
                    "Email sent", "Gmail accepted the message for sending.", parent=self.root))
            )
        self._button(win, "Send email", send, primary=True).pack(anchor="e", padx=20, pady=12)


    def _approve_app(self, app_name, executable):
        event = threading.Event()
        answer = {"approved": False}
        def ask():
            try:
                answer["approved"] = messagebox.askyesno(
                    "Approve application launch",
                    f"NEXORA wants to open {app_name}:\n\n{executable}\n\nAllow this action?",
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
