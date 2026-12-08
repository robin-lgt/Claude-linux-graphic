#!/usr/bin/env python3
"""Claude GUI — une interface graphique GTK4/libadwaita pour Claude Code.

Elle pilote la commande `claude` en mode headless (--print + stream-json),
donc elle utilise ta connexion Claude Code existante (abonnement ou clé API).
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "io.github.claudegui.ClaudeGui"
CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "claude-gui")
SESSIONS_FILE = os.path.join(CONFIG_DIR, "sessions.json")

PERMISSION_MODES = [
    ("default", "Demander (refuse ce qui n'est pas autorisé)"),
    ("acceptEdits", "Accepter les modifications de fichiers"),
    ("plan", "Mode plan (lecture seule)"),
    ("auto", "Auto"),
    ("bypassPermissions", "Tout autoriser (attention)"),
]
MODELS = [
    ("", "Modèle par défaut"),
    ("opus", "Opus"),
    ("sonnet", "Sonnet"),
    ("haiku", "Haiku"),
]

CSS = """
.bubble-user {
  background: alpha(@accent_bg_color, 0.18);
  border-radius: 14px;
  padding: 10px 14px;
}
.bubble-assistant { padding: 4px 6px; }
.codeblock {
  background: alpha(@view_fg_color, 0.07);
  border-radius: 8px;
  padding: 8px 10px;
}
.codeblock label { font-family: monospace; }
.tool-row {
  background: alpha(@view_fg_color, 0.05);
  border-radius: 8px;
  padding: 4px 10px;
}
.tool-row label { font-family: monospace; font-size: 0.9em; }
.result-line { font-size: 0.85em; }
.error-text { color: @error_color; }
.prompt-box {
  border-radius: 12px;
  padding: 6px;
  background: @view_bg_color;
  border: 1px solid alpha(@view_fg_color, 0.15);
}
"""


# --------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------

def find_claude():
    path = shutil.which("claude")
    if path:
        return path
    home = os.path.expanduser("~")
    for cand in (
        ".local/bin/claude",
        ".claude/local/claude",
        ".npm-global/bin/claude",
        ".volta/bin/claude",
        "bin/claude",
    ):
        full = os.path.join(home, cand)
        if os.access(full, os.X_OK):
            return full
    for cand in ("/usr/local/bin/claude", "/usr/bin/claude"):
        if os.access(cand, os.X_OK):
            return cand
    return None


def esc(text):
    return GLib.markup_escape_text(text, -1)


_INLINE_RE = re.compile(
    r"(`[^`\n]+`)"                      # code inline
    r"|(\*\*[^*\n]+\*\*)"               # gras
    r"|(\[[^\]\n]+\]\([^)\s]+\))"       # lien
    r"|((?<![\w*])\*[^*\n]+\*(?!\w))"   # italique *x*
    r"|((?<!\w)_[^_\n]+_(?!\w))"        # italique _x_
)


def inline_md(text):
    """Convertit le markdown inline en balisage Pango."""
    out, pos = [], 0
    for m in _INLINE_RE.finditer(text):
        out.append(esc(text[pos:m.start()]))
        tok = m.group(0)
        if m.group(1):
            out.append(f"<tt>{esc(tok[1:-1])}</tt>")
        elif m.group(2):
            out.append(f"<b>{inline_md(tok[2:-2])}</b>")
        elif m.group(3):
            label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok).groups()
            out.append(f'<a href="{esc(url)}">{esc(label)}</a>')
        else:
            out.append(f"<i>{esc(tok[1:-1])}</i>")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def md_to_segments(md):
    """Découpe le markdown en segments ('text', pango) et ('code', lang, src)."""
    segments, buf = [], []
    lines = md.split("\n")
    i = 0

    def flush():
        if buf:
            segments.append(("text", "\n".join(buf).strip("\n")))
            buf.clear()

    while i < len(lines):
        line = lines[i]
        fence = re.match(r"^\s*(```|~~~)\s*([\w+#.-]*)", line)
        if fence:
            flush()
            marker, lang = fence.group(1), fence.group(2)
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(marker):
                code.append(lines[i])
                i += 1
            segments.append(("code", lang, "\n".join(code)))
            i += 1
            continue
        h = re.match(r"^(#{1,6})\s+(.*)$", line)
        if h:
            size = {1: "x-large", 2: "large", 3: "large"}.get(len(h.group(1)), "medium")
            buf.append(f'<span size="{size}" weight="bold">{inline_md(h.group(2))}</span>')
        elif re.match(r"^\s*[-*+]\s+", line):
            indent = len(line) - len(line.lstrip())
            item = re.sub(r"^\s*[-*+]\s+", "", line)
            buf.append(" " * indent + "  •  " + inline_md(item))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            m = re.match(r"^(\s*)(\d+[.)])\s+(.*)$", line)
            buf.append(m.group(1) + "  " + m.group(2) + " " + inline_md(m.group(3)))
        elif re.match(r"^\s*>\s?", line):
            buf.append("<i>│ " + inline_md(re.sub(r"^\s*>\s?", "", line)) + "</i>")
        elif re.match(r"^\s*([-*_])\s*\1\s*\1[\s\1]*$", line):
            buf.append("─" * 30)
        else:
            buf.append(inline_md(line))
        i += 1
    flush()
    return [s for s in segments if not (s[0] == "text" and not s[1].strip())]


def summarize_tool(name, inp):
    if not isinstance(inp, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "url", "query",
                "description", "prompt", "skill"):
        if key in inp and isinstance(inp[key], str):
            val = inp[key].strip().splitlines()[0] if inp[key].strip() else ""
            return val[:160] + ("…" if len(val) > 160 else "")
    if name == "TodoWrite" and isinstance(inp.get("todos"), list):
        return f"{len(inp['todos'])} tâches"
    return ""


# --------------------------------------------------------------------------
# Stockage des conversations
# --------------------------------------------------------------------------

class SessionStore:
    def __init__(self):
        self.items = []
        try:
            with open(SESSIONS_FILE, encoding="utf-8") as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = []

    def save(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = SESSIONS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SESSIONS_FILE)

    def get(self, local_id):
        return next((s for s in self.items if s["id"] == local_id), None)

    def upsert(self, conv):
        existing = self.get(conv["id"])
        if existing:
            existing.update(conv)
        else:
            self.items.insert(0, conv)
        self.items.sort(key=lambda s: s.get("updated", 0), reverse=True)
        self.save()

    def delete(self, local_id):
        self.items = [s for s in self.items if s["id"] != local_id]
        self.save()


# --------------------------------------------------------------------------
# Widgets du fil de discussion
# --------------------------------------------------------------------------

class MarkdownView(Gtk.Box):
    """Affiche du markdown (texte + blocs de code) ; peut être mis à jour en continu."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.text = ""
        self._pending = False

    def append(self, chunk):
        self.text += chunk
        if not self._pending:
            self._pending = True
            GLib.timeout_add(60, self._flush)

    def set_text(self, text):
        self.text = text
        self._render()

    def _flush(self):
        self._pending = False
        self._render()
        return False

    def _render(self):
        child = self.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.remove(child)
            child = nxt
        for seg in md_to_segments(self.text):
            if seg[0] == "text":
                lbl = Gtk.Label(xalign=0, wrap=True, selectable=True)
                lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                try:
                    lbl.set_markup(seg[1])
                except GLib.Error:
                    lbl.set_text(seg[1])
                self.append_widget(lbl)
            else:
                self.append_widget(self._code_block(seg[1], seg[2]))

    def append_widget(self, w):
        Gtk.Box.append(self, w)

    def _code_block(self, lang, src):
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        frame.add_css_class("codeblock")
        head = Gtk.Box(spacing=6)
        lang_lbl = Gtk.Label(label=lang or "code", xalign=0, hexpand=True)
        lang_lbl.add_css_class("dim-label")
        lang_lbl.add_css_class("caption")
        copy_btn = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copier")
        copy_btn.add_css_class("flat")
        copy_btn.connect("clicked", lambda *_: Gdk.Display.get_default()
                         .get_clipboard().set(src))
        head.append(lang_lbl)
        head.append(copy_btn)
        code = Gtk.Label(label=src, xalign=0, selectable=True, wrap=True)
        code.set_wrap_mode(Pango.WrapMode.CHAR)
        frame.append(head)
        frame.append(code)
        return frame


class ChatPage(Gtk.Box):
    """Une conversation : le fil + l'exécution du processus claude."""

    def __init__(self, window, conv):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.conv = conv            # dict sauvegardé dans SessionStore
        self.proc = None
        self.current_md = None
        self.tool_rows = {}
        self.busy = False

        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp(maximum_size=900, tightening_threshold=700)
        self.thread = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                              margin_top=18, margin_bottom=18,
                              margin_start=14, margin_end=14)
        clamp.set_child(self.thread)
        self.scroller.set_child(clamp)
        self.append(self.scroller)

        self.status = Adw.StatusPage(
            icon_name="user-available-symbolic",
            title="Que veux-tu faire ?",
            description="Claude travaille dans le dossier choisi en haut.\n"
                        "Entrée pour envoyer, Maj+Entrée pour aller à la ligne.",
        )
        self.status.set_vexpand(True)
        self.thread.append(self.status)

        for msg in conv.get("history", []):
            self._replay(msg)

    # ---- affichage -----------------------------------------------------

    def _hide_status(self):
        if self.status.get_parent():
            self.thread.remove(self.status)

    def _scroll_bottom(self):
        def do():
            adj = self.scroller.get_vadjustment()
            adj.set_value(adj.get_upper() - adj.get_page_size())
            return False
        GLib.timeout_add(30, do)

    def add_user(self, text):
        self._hide_status()
        row = Gtk.Box(halign=Gtk.Align.END)
        lbl = Gtk.Label(label=text, wrap=True, selectable=True, xalign=0)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(70)
        lbl.add_css_class("bubble-user")
        row.append(lbl)
        self.thread.append(row)
        self._scroll_bottom()

    def new_assistant_block(self):
        self._hide_status()
        md = MarkdownView()
        md.add_css_class("bubble-assistant")
        self.thread.append(md)
        self.current_md = md
        return md

    def add_tool(self, tool_id, name, summary):
        self._hide_status()
        row = Gtk.Box(spacing=8)
        row.add_css_class("tool-row")
        spinner = Gtk.Spinner(spinning=True)
        icon = Gtk.Image(icon_name="emblem-system-symbolic", visible=False)
        lbl = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        lbl.set_markup(f"<b>{esc(name)}</b>  {esc(summary)}")
        lbl.set_tooltip_text(summary or name)
        row.append(spinner)
        row.append(icon)
        row.append(lbl)
        self.thread.append(row)
        if tool_id:
            self.tool_rows[tool_id] = (spinner, icon)
        self.current_md = None
        self._scroll_bottom()

    def finish_tool(self, tool_id, is_error):
        if tool_id not in self.tool_rows:
            return
        spinner, icon = self.tool_rows.pop(tool_id)
        spinner.set_spinning(False)
        spinner.set_visible(False)
        icon.set_from_icon_name("dialog-error-symbolic" if is_error
                                else "object-select-symbolic")
        icon.set_visible(True)

    def add_info(self, text, error=False):
        lbl = Gtk.Label(label=text, xalign=0, wrap=True, selectable=True)
        lbl.add_css_class("result-line")
        lbl.add_css_class("error-text" if error else "dim-label")
        self.thread.append(lbl)
        self._scroll_bottom()

    def _replay(self, msg):
        kind = msg.get("kind")
        if kind == "user":
            self.add_user(msg["text"])
        elif kind == "assistant":
            self.new_assistant_block().set_text(msg["text"])
        elif kind == "tool":
            self.add_tool(None, msg["name"], msg.get("summary", ""))
            # ligne terminée : on remplace le spinner par une icône
            row = self.thread.get_last_child()
            spinner = row.get_first_child()
            spinner.set_spinning(False)
            spinner.set_visible(False)
            spinner.get_next_sibling().set_icon_name("object-select-symbolic")
            spinner.get_next_sibling().set_visible(True)
        elif kind == "info":
            self.add_info(msg["text"], msg.get("error", False))
        self.current_md = None

    def _record(self, entry):
        self.conv.setdefault("history", []).append(entry)

    # ---- exécution -----------------------------------------------------

    def send(self, prompt):
        claude = find_claude()
        if not claude:
            self.add_info("Commande « claude » introuvable. Installe Claude Code "
                          "(curl -fsSL https://claude.ai/install.sh | bash).", True)
            return
        cwd = self.conv.get("cwd") or os.path.expanduser("~")
        if not os.path.isdir(cwd):
            self.add_info(f"Dossier introuvable : {cwd}", True)
            return

        self.add_user(prompt)
        self._record({"kind": "user", "text": prompt})
        if not self.conv.get("title") or self.conv["title"] == "Nouvelle conversation":
            self.conv["title"] = prompt.strip().splitlines()[0][:60]
        self.conv["updated"] = time.time()
        self.win.store.upsert(self.conv)
        self.win.refresh_sidebar()

        args = [claude, "-p", prompt, "--output-format", "stream-json",
                "--verbose", "--include-partial-messages"]
        mode = self.conv.get("permission_mode", "default")
        if mode and mode != "default":
            args += ["--permission-mode", mode]
        if self.conv.get("model"):
            args += ["--model", self.conv["model"]]
        if self.conv.get("session_id"):
            args += ["--resume", self.conv["session_id"]]

        self.set_busy(True)
        self.current_md = None
        self._turn_text = ""
        try:
            self.proc = subprocess.Popen(
                args, cwd=cwd, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1, start_new_session=True,
            )
        except OSError as e:
            self.add_info(f"Impossible de lancer claude : {e}", True)
            self.set_busy(False)
            return
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()

    def _reader(self, proc):
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            GLib.idle_add(self._on_event, ev)
        err = proc.stderr.read()
        code = proc.wait()
        GLib.idle_add(self._on_exit, code, err)

    def _commit_text(self):
        if self._turn_text.strip():
            self._record({"kind": "assistant", "text": self._turn_text})
        self._turn_text = ""

    def _on_event(self, ev):
        t = ev.get("type")
        sub = ev.get("parent_tool_use_id")  # événements des sous-agents
        if ev.get("session_id") and t == "system" and ev.get("subtype") == "init":
            self.conv["session_id"] = ev["session_id"]

        if t == "stream_event" and not sub:
            e = ev.get("event", {})
            if e.get("type") == "content_block_start":
                if e.get("content_block", {}).get("type") == "text":
                    self._commit_text()
                    self.new_assistant_block()
            elif e.get("type") == "content_block_delta":
                d = e.get("delta", {})
                if d.get("type") == "text_delta":
                    if self.current_md is None:
                        self.new_assistant_block()
                    self.current_md.append(d.get("text", ""))
                    self._turn_text += d.get("text", "")
                    self._scroll_bottom()

        elif t == "assistant" and not sub:
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    self._commit_text()
                    summary = summarize_tool(block.get("name"), block.get("input"))
                    self.add_tool(block.get("id"), block.get("name", "outil"), summary)
                    self._record({"kind": "tool", "name": block.get("name", "outil"),
                                  "summary": summary})

        elif t == "user":
            content = ev.get("message", {}).get("content", [])
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        self.finish_tool(block.get("tool_use_id"),
                                         bool(block.get("is_error")))

        elif t == "result" or ("total_cost_usd" in ev and "duration_ms" in ev):
            self._commit_text()
            if ev.get("session_id"):
                self.conv["session_id"] = ev["session_id"]
            bits = []
            if ev.get("duration_ms"):
                bits.append(f"{ev['duration_ms'] / 1000:.1f} s")
            if ev.get("num_turns"):
                bits.append(f"{ev['num_turns']} tour(s)")
            if ev.get("total_cost_usd") is not None:
                bits.append(f"≈ {ev['total_cost_usd']:.3f} $")
            denials = ev.get("permission_denials") or []
            if denials:
                names = sorted({d.get("tool_name", "?") for d in denials})
                msg = ("Refusé faute de permission : " + ", ".join(names) +
                       ". Change le mode de permission en haut et redemande.")
                self.add_info(msg, True)
                self._record({"kind": "info", "text": msg, "error": True})
            if ev.get("is_error") and ev.get("result"):
                self.add_info(str(ev["result"]), True)
                self._record({"kind": "info", "text": str(ev["result"]), "error": True})
            if bits:
                self.add_info(" · ".join(bits))
        return False

    def _on_exit(self, code, err):
        self._commit_text()
        for tid in list(self.tool_rows):
            self.finish_tool(tid, False)
        if code not in (0, None) and code != -signal.SIGTERM:
            msg = (err or "").strip() or f"claude s'est arrêté (code {code})"
            self.add_info(msg[-2000:], True)
            self._record({"kind": "info", "text": msg[-2000:], "error": True})
        self.proc = None
        self.set_busy(False)
        self.conv["updated"] = time.time()
        self.win.store.upsert(self.conv)
        self.win.refresh_sidebar()
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                self.proc.terminate()
            self.add_info("Interrompu.")
            self._record({"kind": "info", "text": "Interrompu."})

    def set_busy(self, busy):
        self.busy = busy
        self.win.update_controls()


# --------------------------------------------------------------------------
# Fenêtre principale
# --------------------------------------------------------------------------

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Claude")
        self.set_default_size(1100, 760)
        self.store = SessionStore()
        self.pages = {}
        self.page = None
        self._sidebar_updating = False

        # --- barre latérale ---
        side_header = Adw.HeaderBar(show_end_title_buttons=False)
        side_header.set_title_widget(Adw.WindowTitle(title="Conversations"))
        new_btn = Gtk.Button(icon_name="list-add-symbolic",
                             tooltip_text="Nouvelle conversation (Ctrl+N)")
        new_btn.connect("clicked", lambda *_: self.new_conversation())
        side_header.pack_start(new_btn)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.connect("row-selected", self._on_row_selected)
        side_scroll = Gtk.ScrolledWindow(vexpand=True)
        side_scroll.set_child(self.listbox)
        side_view = Adw.ToolbarView()
        side_view.add_top_bar(side_header)
        side_view.set_content(side_scroll)

        # --- contenu ---
        header = Adw.HeaderBar()
        self.title_widget = Adw.WindowTitle(title="Claude", subtitle="")
        header.set_title_widget(self.title_widget)

        self.folder_btn = Gtk.Button(tooltip_text="Choisir le dossier de travail")
        folder_content = Adw.ButtonContent(icon_name="folder-symbolic", label="Dossier")
        self.folder_btn.set_child(folder_content)
        self.folder_content = folder_content
        self.folder_btn.connect("clicked", self._choose_folder)
        header.pack_start(self.folder_btn)

        self.perm_drop = Gtk.DropDown.new_from_strings([m[1] for m in PERMISSION_MODES])
        self.perm_drop.set_tooltip_text("Ce que Claude a le droit de faire sans demander")
        self.perm_drop.connect("notify::selected", self._on_perm_changed)
        header.pack_end(self.perm_drop)

        self.model_drop = Gtk.DropDown.new_from_strings([m[1] for m in MODELS])
        self.model_drop.connect("notify::selected", self._on_model_changed)
        header.pack_end(self.model_drop)

        self.stack = Gtk.Stack(vexpand=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE)

        # zone de saisie
        self.entry = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                  top_margin=6, bottom_margin=6,
                                  left_margin=8, right_margin=8)
        self.entry.set_accepts_tab(False)
        entry_scroll = Gtk.ScrolledWindow(hexpand=True, propagate_natural_height=True,
                                          max_content_height=220)
        entry_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        entry_scroll.set_child(self.entry)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)

        self.send_btn = Gtk.Button(icon_name="mail-send-symbolic",
                                   tooltip_text="Envoyer (Entrée)", valign=Gtk.Align.END)
        self.send_btn.add_css_class("suggested-action")
        self.send_btn.add_css_class("circular")
        self.send_btn.connect("clicked", lambda *_: self._send())
        self.stop_btn = Gtk.Button(icon_name="media-playback-stop-symbolic",
                                   tooltip_text="Arrêter (Échap)", valign=Gtk.Align.END,
                                   visible=False)
        self.stop_btn.add_css_class("destructive-action")
        self.stop_btn.add_css_class("circular")
        self.stop_btn.connect("clicked", lambda *_: self.page and self.page.stop())

        prompt_box = Gtk.Box(spacing=6)
        prompt_box.add_css_class("prompt-box")
        prompt_box.append(entry_scroll)
        prompt_box.append(self.stop_btn)
        prompt_box.append(self.send_btn)
        prompt_clamp = Adw.Clamp(maximum_size=900, margin_start=12, margin_end=12,
                                 margin_bottom=12, margin_top=6)
        prompt_clamp.set_child(prompt_box)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content_box.append(self.stack)
        content_box.append(prompt_clamp)
        content_view = Adw.ToolbarView()
        content_view.add_top_bar(header)
        content_view.set_content(content_box)

        split = Adw.NavigationSplitView()
        split.set_sidebar(Adw.NavigationPage(child=side_view, title="Conversations"))
        split.set_content(Adw.NavigationPage(child=content_view, title="Claude"))
        split.set_min_sidebar_width(220)
        self.split = split
        self.set_content(split)

        # raccourcis
        sc = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)
        sc.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control>n"),
            Gtk.CallbackAction.new(lambda *_: self.new_conversation() or True)))
        sc.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("Escape"),
            Gtk.CallbackAction.new(lambda *_: (self.page and self.page.stop()) or True)))
        self.add_controller(sc)

        self.refresh_sidebar()
        if self.store.items:
            self.open_conversation(self.store.items[0]["id"])
        else:
            self.new_conversation()

        if not find_claude():
            GLib.idle_add(self._warn_no_claude)

    # ---- conversations -------------------------------------------------

    def new_conversation(self):
        last_cwd = self.page.conv.get("cwd") if self.page else None
        conv = {
            "id": uuid.uuid4().hex,
            "title": "Nouvelle conversation",
            "cwd": last_cwd or os.path.expanduser("~"),
            "permission_mode": (self.page.conv.get("permission_mode", "default")
                                if self.page else "default"),
            "model": self.page.conv.get("model", "") if self.page else "",
            "session_id": None,
            "history": [],
            "updated": time.time(),
        }
        self.store.upsert(conv)
        self.refresh_sidebar()
        self.open_conversation(conv["id"])

    def open_conversation(self, local_id):
        conv = self.store.get(local_id)
        if not conv:
            return
        if local_id not in self.pages:
            page = ChatPage(self, conv)
            self.pages[local_id] = page
            self.stack.add_named(page, local_id)
        self.page = self.pages[local_id]
        self.stack.set_visible_child_name(local_id)
        self._select_row(local_id)
        self.split.set_show_content(True)
        self.update_controls()
        self.entry.grab_focus()

    def delete_conversation(self, local_id):
        page = self.pages.pop(local_id, None)
        if page:
            page.stop()
            self.stack.remove(page)
        self.store.delete(local_id)
        if self.page is page:
            self.page = None
        self.refresh_sidebar()
        if self.page is None:
            if self.store.items:
                self.open_conversation(self.store.items[0]["id"])
            else:
                self.new_conversation()

    def refresh_sidebar(self):
        self._sidebar_updating = True
        self.listbox.remove_all()
        for conv in self.store.items:
            row = Gtk.ListBoxRow()
            row.local_id = conv["id"]
            box = Gtk.Box(spacing=6, margin_top=4, margin_bottom=4)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            title = Gtk.Label(label=conv.get("title") or "Sans titre", xalign=0,
                              ellipsize=Pango.EllipsizeMode.END)
            sub = Gtk.Label(label=self._short_path(conv.get("cwd", "")), xalign=0,
                            ellipsize=Pango.EllipsizeMode.MIDDLE)
            sub.add_css_class("dim-label")
            sub.add_css_class("caption")
            texts.append(title)
            texts.append(sub)
            del_btn = Gtk.Button(icon_name="user-trash-symbolic",
                                 tooltip_text="Supprimer", valign=Gtk.Align.CENTER)
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", lambda _b, lid=conv["id"]:
                            self._confirm_delete(lid))
            box.append(texts)
            box.append(del_btn)
            row.set_child(box)
            self.listbox.append(row)
        if self.page:
            self._select_row(self.page.conv["id"])
        self._sidebar_updating = False

    def _select_row(self, local_id):
        self._sidebar_updating = True
        row = self.listbox.get_first_child()
        while row:
            if getattr(row, "local_id", None) == local_id:
                self.listbox.select_row(row)
                break
            row = row.get_next_sibling()
        self._sidebar_updating = False

    def _on_row_selected(self, _lb, row):
        if self._sidebar_updating or row is None:
            return
        self.open_conversation(row.local_id)

    def _confirm_delete(self, local_id):
        conv = self.store.get(local_id)
        dlg = Adw.MessageDialog(transient_for=self, heading="Supprimer la conversation ?",
                                body=conv.get("title", "") if conv else "")
        dlg.add_response("cancel", "Annuler")
        dlg.add_response("delete", "Supprimer")
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.connect("response", lambda _d, r: r == "delete" and
                    self.delete_conversation(local_id))
        dlg.present()

    # ---- contrôles -----------------------------------------------------

    @staticmethod
    def _short_path(p):
        home = os.path.expanduser("~")
        return "~" + p[len(home):] if p.startswith(home) else p

    def update_controls(self):
        if not self.page:
            return
        conv = self.page.conv
        busy = self.page.busy
        self.send_btn.set_visible(not busy)
        self.stop_btn.set_visible(busy)
        self.title_widget.set_title(conv.get("title") or "Claude")
        self.title_widget.set_subtitle(self._short_path(conv.get("cwd", "")))
        self.folder_content.set_label(os.path.basename(conv.get("cwd", "").rstrip("/"))
                                      or "/")
        # le dossier ne peut plus changer une fois la session démarrée
        self.folder_btn.set_sensitive(not conv.get("session_id") and not busy)
        modes = [m[0] for m in PERMISSION_MODES]
        mode = conv.get("permission_mode", "default")
        self.perm_drop.set_selected(modes.index(mode) if mode in modes else 0)
        models = [m[0] for m in MODELS]
        model = conv.get("model", "")
        self.model_drop.set_selected(models.index(model) if model in models else 0)

    def _on_perm_changed(self, drop, _p):
        if self.page:
            self.page.conv["permission_mode"] = PERMISSION_MODES[drop.get_selected()][0]
            self.store.upsert(self.page.conv)

    def _on_model_changed(self, drop, _p):
        if self.page:
            self.page.conv["model"] = MODELS[drop.get_selected()][0]
            self.store.upsert(self.page.conv)

    def _choose_folder(self, *_):
        dlg = Gtk.FileDialog(title="Dossier de travail de Claude")
        if self.page and self.page.conv.get("cwd"):
            dlg.set_initial_folder(Gio.File.new_for_path(self.page.conv["cwd"]))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and self.page:
                self.page.conv["cwd"] = f.get_path()
                self.store.upsert(self.page.conv)
                self.refresh_sidebar()
                self.update_controls()
        dlg.select_folder(self, None, done)

    def _on_key(self, _ctrl, keyval, _code, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not (
                state & Gdk.ModifierType.SHIFT_MASK):
            self._send()
            return True
        return False

    def _send(self):
        if not self.page or self.page.busy:
            return
        buf = self.entry.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if not text:
            return
        buf.set_text("")
        self.page.send(text)

    def _warn_no_claude(self):
        dlg = Adw.MessageDialog(
            transient_for=self, heading="Claude Code introuvable",
            body="Cette application utilise la commande « claude ».\n"
                 "Installe-la puis connecte-toi une fois dans un terminal :\n\n"
                 "curl -fsSL https://claude.ai/install.sh | bash\nclaude")
        dlg.add_response("ok", "OK")
        dlg.present()
        return False


class ClaudeApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS) if hasattr(provider, "load_from_string") \
            else provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = self.get_active_window() or MainWindow(self)
        win.present()


if __name__ == "__main__":
    sys.exit(ClaudeApp().run(sys.argv))
