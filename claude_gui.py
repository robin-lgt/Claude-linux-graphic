#!/usr/bin/env python3
"""Claude GUI — a GTK4 desktop interface for Claude Code (Linux).

Drives the `claude` command in headless mode (--print + stream-json),
so it uses your existing Claude Code login (subscription or API key).
"""

import glob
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
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "io.github.claudegui.ClaudeGui"
CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "claude-gui")
SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")      # per machine
LEGACY_SESSIONS_FILE = os.path.join(CONFIG_DIR, "sessions.json")
DEFAULT_DATA_DIR = os.path.join(GLib.get_user_data_dir(), "claude-gui")
CHAT_DIR = os.path.join(GLib.get_user_data_dir(), "claude-gui", "chat")

# Older GTK / libadwaita (Debian 12, Ubuntu 22.04…) lack some newer widgets:
# fall back to the older APIs when needed. CLAUDE_GUI_LEGACY=1 forces them (for testing).
_FORCE_LEGACY = os.environ.get("CLAUDE_GUI_LEGACY") == "1"
HAS_FILE_DIALOG = hasattr(Gtk, "FileDialog") and not _FORCE_LEGACY
HAS_ALERT_DIALOG = hasattr(Gtk, "AlertDialog") and not _FORCE_LEGACY

# Palette
BG_MAIN = "#191919"
BG_SIDE = "#1f1f1f"
FG = "#efefef"
FG_DIM = "#9c9c9c"
GREEN = "#32d74b"
RED = "#ff6b6b"
ACCENT = "#257de0"

PERMS = [
    ("auto", "Auto", "Claude decides, risky actions are blocked"),
    ("acceptEdits", "Auto-edit", "Edits files without asking"),
    ("default", "Ask", "Denies anything not already allowed"),
    ("plan", "Plan", "Read-only: Claude proposes a plan"),
    ("bypassPermissions", "Unrestricted", "Everything is allowed (careful)"),
]
MODELS = [
    ("", "Default", "The model configured in Claude Code"),
    ("opus", "Opus", "Most capable"),
    ("sonnet", "Sonnet", "Fast and balanced"),
    ("haiku", "Haiku", "Fastest"),
]
EFFORTS = [
    ("", "Default", "Default effort level"),
    ("low", "Low", "Quick answers"),
    ("medium", "Medium", "Balanced"),
    ("high", "High", "Thinks more"),
    ("xhigh", "Extra high", "For hard tasks"),
    ("max", "Max", "Maximum effort"),
]

CSS = f"""
* {{
  font-family: "Inter", "Noto Sans", "Cantarell", sans-serif;
  -gtk-icon-shadow: none;
}}
window.claude, window.claude > contents {{ background-color: {BG_MAIN}; color: {FG}; }}
.main {{ background-color: {BG_MAIN}; }}
.sidebar {{ background-color: {BG_SIDE}; border-right: 1px solid #303030; }}
.rightpanel {{ background-color: {BG_MAIN}; border-left: 1px solid #303030; }}
.topbar {{ border-bottom: 1px solid #353535; min-height: 43px; }}
.serif-title {{
  font-family: "Tiempos Headline", "Source Serif 4", "Source Serif Pro", "Noto Serif",
               "DejaVu Serif", serif;
  font-size: 22px; font-weight: 500; color: {FG};
}}
.welcome {{
  font-family: "Tiempos Headline", "Source Serif 4", "Source Serif Pro", "Noto Serif",
               "DejaVu Serif", serif;
  font-size: 34px; font-weight: 400; color: {FG};
}}
label {{ color: {FG}; font-weight: 400; }}
button label, button {{ font-weight: 400; }}
.dim {{ color: {FG_DIM}; }}
.small {{ font-size: 13px; }}
.title15 {{ font-size: 15px; }}
.sect, button .sect {{ font-size: 14px; font-weight: 600; }}

button.flat, button.ib, button.nav, button.pill, button.seg, menubutton > button,
button.link-row, button.menuitem {{
  background: none; box-shadow: none; border: none; outline: none;
  min-height: 0; min-width: 0; color: {FG};
}}
button.ib {{ padding: 6px; border-radius: 8px; }}
button.ib:hover, menubutton.ib > button:hover {{ background-color: #2a2a2a; }}
menubutton.ib > button {{ padding: 6px; border-radius: 8px; }}
button.nav {{ padding: 7px 10px; border-radius: 8px; font-size: 15px; }}
button.nav:hover, button.nav.active {{ background-color: #2a2a2a; }}
.badge {{
  background-color: #2a2a2a; color: {FG_DIM}; border-radius: 7px;
  padding: 1px 7px; font-size: 12px;
}}
.segment {{ background-color: #2a2a2a; border-radius: 10px; padding: 3px; }}
button.seg {{ padding: 5px 7px; border-radius: 8px; }}
button.seg:checked {{ background-color: #404040; }}
button.seg:hover:not(:checked) {{ background-color: #333333; }}

list.recents, list.plain {{ background: none; }}
list.recents row {{
  border-radius: 8px; padding: 0 2px 0 10px; margin: 1px 0; min-height: 34px;
  background: none;
}}
list.recents row:hover {{ background-color: #2a2a2a; }}
list.recents row:selected {{ background-color: #404040; }}
list.recents row .rowmenu {{ opacity: 0; }}
list.recents row:hover .rowmenu, list.recents row:selected .rowmenu {{ opacity: 1; }}
list.recents row label {{ font-size: 15px; }}
list.plain row {{ border-radius: 10px; padding: 10px 12px; background: none; }}
list.plain row:hover {{ background-color: #252525; }}

button.account {{ background: none; border: none; box-shadow: none; padding: 10px 12px;
                  border-radius: 10px; }}
button.account:hover {{ background-color: #2a2a2a; }}
.avatar {{
  background-color: #d25f25; color: #fff4ec; border-radius: 999px;
  min-width: 24px; min-height: 24px; font-size: 12px; font-weight: 600;
}}

.userbubble {{
  background-color: #252525; border-radius: 14px; padding: 11px 16px;
  font-size: 15px;
}}
.assistant label {{ font-size: 15px; line-height: 1.5; }}
.codeblock {{
  background-color: #141414; border: 1px solid #303030; border-radius: 10px;
}}
.codehead {{ border-bottom: 1px solid #2a2a2a; padding: 4px 6px 4px 12px; }}
.codeblock .code {{ font-family: "JetBrains Mono", "Fira Code", "Source Code Pro",
                    monospace; font-size: 13px; padding: 10px 12px; line-height: 1.35; }}
button.toolhead {{
  background: none; border: none; box-shadow: none; padding: 2px 0; min-height: 0;
}}
button.toolhead label {{ font-size: 15px; color: {FG_DIM}; }}
button.toolhead:hover label.toolsum {{ color: #cfcfcf; }}
.tooldetail {{
  border-left: 2px solid #303030; margin-left: 4px; padding: 4px 0 4px 12px;
}}
.tooldetail label {{ font-family: "JetBrains Mono", "Source Code Pro", monospace;
                     font-size: 12.5px; color: {FG_DIM}; }}
.errortext {{ color: {RED}; font-size: 14px; }}

.composer {{
  background-color: #303030; border-radius: 18px; padding: 10px 10px 10px 8px;
  border: 1px solid #3a3a3a;
}}
.composer textview, .composer textview text {{
  background: transparent; color: #f0f0f0; font-size: 15px;
}}
.placeholder {{ color: #8a8a8a; font-size: 15px; }}
menubutton.pill > button, button.pill {{
  padding: 3px 8px; border-radius: 7px; font-size: 13.5px;
}}
menubutton.pill > button:hover, button.pill:hover {{ background-color: #2a2a2a; }}
button.scrolldown {{
  background-color: #303030; border: 1px solid #444; border-radius: 999px;
  padding: 6px; min-width: 0; min-height: 0; box-shadow: none;
}}
button.link-row, menubutton.link-row > button {{ padding: 6px 0; border-radius: 6px;
  background: none; border: none; box-shadow: none; min-height: 0; }}
button.link-row:hover label, menubutton.link-row > button:hover label {{ color: #ffffff; }}
.sep {{ background-color: #303030; min-height: 1px; }}

popover > contents {{
  background-color: #262626; border: 1px solid #3a3a3a; border-radius: 12px;
  color: {FG}; padding: 6px; box-shadow: 0 8px 24px rgba(0,0,0,.45);
}}
popover > arrow {{ background: none; border: none; }}
button.menuitem {{ padding: 7px 10px; border-radius: 8px; }}
button.menuitem:hover {{ background-color: #333333; }}

entry.search {{
  background-color: #252525; border: 1px solid #3a3a3a; border-radius: 12px;
  color: {FG}; min-height: 44px; font-size: 15px; padding: 0 12px; box-shadow: none;
}}
entry.rename {{ background-color: #1a1a1a; color: {FG}; border-radius: 8px;
               border: 1px solid #444; box-shadow: none; }}
.viewtitle {{
  font-family: "Tiempos Headline", "Source Serif 4", "Noto Serif", "DejaVu Serif", serif;
  font-size: 28px; color: {FG};
}}
textview.mono, textview.mono text {{
  background-color: #141414; color: #d8d8d8;
  font-family: "JetBrains Mono", "Source Code Pro", monospace; font-size: 13px;
}}
button.primary {{
  background-color: #efefef; color: #191919; border-radius: 10px; padding: 7px 14px;
  border: none; box-shadow: none;
}}
button.primary label {{ color: #191919; }}
button.primary:hover {{ background-color: #ffffff; }}
scrollbar {{ background: none; border: none; }}
scrollbar slider {{ background-color: #444; min-width: 6px; min-height: 6px;
                    border-radius: 6px; }}
windowcontrols button {{ background: none; box-shadow: none; color: {FG_DIM};
                         min-width: 28px; min-height: 28px; padding: 2px; }}
windowcontrols button:hover {{ background-color: #2a2a2a; color: {FG}; }}
windowcontrols button image {{ background: none; }}
"""

# --------------------------------------------------------------------------
# Icons (stroke SVG, "lucide" style)
# --------------------------------------------------------------------------

ICONS = {
    "panel-left": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M8.5 4v16"/>',
    "panel-right": '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M15.5 4v16"/>',
    "chat": '<path d="M20.5 11.5a8.5 8.5 0 1 0-4.1 7.3L21 20l-1.3-4.2a8.4 8.4 0 0 0 .8-4.3z"/>',
    "code": '<path d="m17 16.5 4.5-4.5L17 7.5"/><path d="M7 7.5 2.5 12 7 16.5"/>'
            '<path d="m14 4-4 16"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20.5 20.5-4.5-4.5"/>',
    "projects": '<rect x="4" y="10" width="16" height="10.5" rx="2"/><path d="M6 6.5h12"/>'
                '<path d="M8 3h8"/>',
    "artifacts": '<rect x="9" y="3" width="11.5" height="14" rx="2"/>'
                 '<path d="M15 17v2a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2H9"/>',
    "plug": '<path d="m19 5-3.5 3.5"/><path d="M5 19l3.5-3.5"/>'
            '<path d="m7 10.5 6.5 6.5-1.8 1.8a4.6 4.6 0 0 1-6.5-6.5z"/>'
            '<path d="m10.5 7 1.8-1.8a4.6 4.6 0 0 1 6.5 6.5L17 13.5z"/>',
    "dots": '<circle cx="5" cy="12" r="1.3" fill="C"/><circle cx="12" cy="12" r="1.3" fill="C"/>'
            '<circle cx="19" cy="12" r="1.3" fill="C"/>',
    "cloud": '<path d="M17.5 19H9a7 7 0 1 1 6.7-9h1.8a4.5 4.5 0 1 1 0 9z"/>',
    "folder": '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2'
              'A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"/>',
    "gear": '<path d="M12.2 2h-.4a2 2 0 0 0-2 2v.2a2 2 0 0 1-1 1.7l-.4.3a2 2 0 0 1-2 0l-.2-.1'
            'a2 2 0 0 0-2.7.7l-.2.4a2 2 0 0 0 .7 2.7l.2.1a2 2 0 0 1 1 1.7v.5a2 2 0 0 1-1 1.7'
            'l-.2.1a2 2 0 0 0-.7 2.7l.2.4a2 2 0 0 0 2.7.7l.2-.1a2 2 0 0 1 2 0l.4.3a2 2 0 0 1 1'
            ' 1.7v.2a2 2 0 0 0 2 2h.4a2 2 0 0 0 2-2v-.2a2 2 0 0 1 1-1.7l.4-.3a2 2 0 0 1 2 0'
            'l.2.1a2 2 0 0 0 2.7-.7l.2-.4a2 2 0 0 0-.7-2.7l-.2-.1a2 2 0 0 1-1-1.7v-.5a2 2 0 0 1'
            ' 1-1.7l.2-.1a2 2 0 0 0 .7-2.7l-.2-.4a2 2 0 0 0-2.7-.7l-.2.1a2 2 0 0 1-2 0l-.4-.3'
            'a2 2 0 0 1-1-1.7V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
    "book": '<path d="M5 19.5v-14A2.5 2.5 0 0 1 7.5 3H19v15H7.5A2.5 2.5 0 0 0 5 20.5'
            ' 2.5 2.5 0 0 0 7.5 23"/><path d="M5 19.5A2.5 2.5 0 0 1 7.5 17H19"/>',
    "chev-right": '<path d="m9.5 17 5-5-5-5"/>',
    "chev-down": '<path d="m7 9.5 5 5 5-5"/>',
    "chev-updown": '<path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/>',
    "file": '<path d="M14.5 2.5H6.5a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7.5z"/>'
            '<path d="M14 2.5v5h5.5"/>',
    "image": '<rect x="3.5" y="3.5" width="17" height="17" rx="2.5"/>'
             '<circle cx="9" cy="9" r="2"/><path d="m20.5 15-3.5-3.5L6.5 20.5"/>',
    "share": '<path d="M12 3v12"/><path d="m7 8 5-5 5 5"/>'
             '<path d="M20.5 14.5v4a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-4"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6h.01M4 12h.01M4 18h.01"/>',
    "enter": '<path d="M20 5v6a4 4 0 0 1-4 4H5"/><path d="m9.5 10.5-4.5 4.5 4.5 4.5"/>',
    "mic": '<rect x="9" y="2.5" width="6" height="12" rx="3"/>'
           '<path d="M18.5 11a6.5 6.5 0 0 1-13 0"/><path d="M12 17.5v4"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2.5" fill="C"/>',
    "arrow-down": '<path d="M12 5v14"/><path d="m18 13-6 6-6-6"/>',
    "copy": '<rect x="8.5" y="8.5" width="12" height="12" rx="2"/>'
            '<path d="M15.5 8.5V5.5a2 2 0 0 0-2-2h-8a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h3"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "terminal": '<path d="m5 7.5 4.5 4.5L5 16.5"/><path d="M12 17h7"/>',
    "pencil": '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/>'
             '<path d="M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M9 7V4h6v3"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="2"/>'
                '<path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.5-4.5L4 8"/><path d="M4 4v4h4"/>'
               '<path d="M4 13a8 8 0 0 0 14.5 4.5L20 16"/><path d="M20 20v-4h-4"/>',
    "attach": '<path d="m20.5 11.5-8.6 8.6a5 5 0 0 1-7-7l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7'
              'l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/>',
    "sparkle": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8'
               'M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8"/>',
}

_TEXTURES = {}


def icon(name, size=18, color=FG, stroke=1.7):
    key = (name, size, color, stroke)
    tex = _TEXTURES.get(key)
    if tex is None:
        body = ICONS[name].replace('fill="C"', f'fill="{color}"')
        px = size * 3
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{px}" height="{px}" '
               f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="{stroke}" '
               f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(svg.encode()))
        _TEXTURES[key] = tex
    img = Gtk.Image.new_from_paintable(tex)
    img.set_pixel_size(size)
    return img


def icon_button(name, tooltip=None, size=18, color=FG, css="ib"):
    b = Gtk.Button()
    b.set_child(icon(name, size, color))
    b.add_css_class(css)
    if tooltip:
        b.set_tooltip_text(tooltip)
    b.set_valign(Gtk.Align.CENTER)
    return b


def label(text="", css=(), xalign=0, ellipsize=None, **kw):
    lbl = Gtk.Label(label=text, xalign=xalign, **kw)
    for c in ([css] if isinstance(css, str) else css):
        lbl.add_css_class(c)
    if ellipsize:
        lbl.set_ellipsize(ellipsize)
    return lbl


def separator():
    s = Gtk.Box()
    s.add_css_class("sep")
    return s


def clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def menu_popover(items, parent=None):
    """items: list of (icon|None, text, callback), or None for a separator."""
    pop = Gtk.Popover(has_arrow=False)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
    for it in items:
        if it is None:
            sep = separator()
            sep.set_margin_top(4)
            sep.set_margin_bottom(4)
            box.append(sep)
            continue
        ic, text, cb = it
        b = Gtk.Button()
        b.add_css_class("menuitem")
        row = Gtk.Box(spacing=10)
        if ic:
            row.append(icon(ic, 16, FG_DIM if ic != "trash" else RED))
        lbl = label(text)
        if ic == "trash":
            lbl.set_markup(f'<span foreground="{RED}">{esc(text)}</span>')
        row.append(lbl)
        b.set_child(row)

        def clicked(_b, cb=cb):
            pop.popdown()
            GLib.idle_add(lambda: cb() and False)
        b.connect("clicked", clicked)
        box.append(b)
    pop.set_child(box)
    if parent:
        pop.set_parent(parent)
    return pop


# --------------------------------------------------------------------------
# Utilities
# --------------------------------------------------------------------------

def find_claude():
    path = shutil.which("claude")
    if path:
        return path
    home = os.path.expanduser("~")
    for cand in (".local/bin/claude", ".claude/local/claude", ".npm-global/bin/claude",
                 ".volta/bin/claude", "bin/claude", "/usr/local/bin/claude", "/usr/bin/claude"):
        full = cand if cand.startswith("/") else os.path.join(home, cand)
        if os.access(full, os.X_OK):
            return full
    return None


def esc(text):
    return GLib.markup_escape_text(text or "", -1)


def list_clear(listbox):
    if hasattr(listbox, "remove_all") and not _FORCE_LEGACY:
        listbox.remove_all()
        return
    clear(listbox)


_KEEP = []  # keeps native file choosers alive while they are open


def _native_chooser(parent, title, action, initial, name, cb):
    dlg = Gtk.FileChooserNative.new(title, parent, action, None, None)
    if initial and os.path.isdir(initial):
        try:
            dlg.set_current_folder(Gio.File.new_for_path(initial))
        except (GLib.Error, TypeError):
            pass
    if name:
        dlg.set_current_name(name)

    def resp(d, r):
        f = d.get_file() if r == Gtk.ResponseType.ACCEPT else None
        d.destroy()
        if d in _KEEP:
            _KEEP.remove(d)
        if f and f.get_path():
            cb(f.get_path())
    dlg.connect("response", resp)
    _KEEP.append(dlg)
    dlg.show()


def _file_dialog(parent, title, initial, start, finish, cb, name=None):
    dlg = Gtk.FileDialog(title=title)
    if initial and os.path.isdir(initial):
        dlg.set_initial_folder(Gio.File.new_for_path(initial))
    if name:
        dlg.set_initial_name(name)

    def done(d, res):
        try:
            f = getattr(d, finish)(res)
        except GLib.Error:
            return
        if f and f.get_path():
            cb(f.get_path())
    getattr(dlg, start)(parent, None, done)


def pick_folder(parent, title, initial, cb):
    if HAS_FILE_DIALOG:
        _file_dialog(parent, title, initial, "select_folder", "select_folder_finish", cb)
    else:
        _native_chooser(parent, title, Gtk.FileChooserAction.SELECT_FOLDER, initial, None, cb)


def pick_file(parent, title, initial, cb):
    if HAS_FILE_DIALOG:
        _file_dialog(parent, title, initial, "open", "open_finish", cb)
    else:
        _native_chooser(parent, title, Gtk.FileChooserAction.OPEN, initial, None, cb)


def save_file(parent, title, name, cb):
    if HAS_FILE_DIALOG:
        _file_dialog(parent, title, None, "save", "save_finish", cb, name)
    else:
        _native_chooser(parent, title, Gtk.FileChooserAction.SAVE, None, name, cb)


def alert(parent, heading, body="", buttons=("OK",), cancel=0, cb=None):
    """Message box; cb(index of the button clicked)."""
    if HAS_ALERT_DIALOG:
        dlg = Gtk.AlertDialog(message=heading, detail=body, buttons=list(buttons),
                              cancel_button=cancel, default_button=cancel)

        def done(d, res):
            try:
                i = d.choose_finish(res)
            except GLib.Error:
                return
            if cb:
                cb(i)
        dlg.choose(parent, None, done)
        return
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, text=heading,
                            secondary_text=body or None)
    for i, b in enumerate(buttons):
        dlg.add_button(b, i)

    def resp(d, r):
        d.destroy()
        if cb and r >= 0:
            cb(r)
    dlg.connect("response", resp)
    dlg.present()


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def copy_if_newer(src, dst):
    """Copies src over dst when dst is missing or older. Returns True if copied."""
    try:
        if os.path.exists(dst) and os.path.getmtime(dst) + 1 >= os.path.getmtime(src):
            return False
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        return True
    except OSError:
        return False


# Claude Code keeps each session's transcript in
# ~/.claude/projects/<folder path with every non-alphanumeric char as "-">/<id>.jsonl.
# --resume needs that file on this machine, so the app copies it to and from its
# own (possibly synced) data folder.

def claude_config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def claude_project_dir(cwd):
    return os.path.join(claude_config_dir(), "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))


def find_local_transcript(sid, cwd):
    path = os.path.join(claude_project_dir(cwd), sid + ".jsonl")
    if os.path.exists(path):
        return path
    found = glob.glob(os.path.join(glob.escape(claude_config_dir()), "projects", "*",
                                   glob.escape(sid) + ".jsonl"))
    return found[0] if found else None


def export_transcript(store, sid, cwd):
    src = find_local_transcript(sid, cwd)
    if src:
        copy_if_newer(src, os.path.join(store.tx_dir, sid + ".jsonl"))


def import_transcript(store, sid, cwd):
    src = os.path.join(store.tx_dir, sid + ".jsonl")
    if not os.path.exists(src):
        return
    dst = find_local_transcript(sid, cwd) or os.path.join(claude_project_dir(cwd),
                                                          sid + ".jsonl")
    copy_if_newer(src, dst)


def short_path(p):
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p and p.startswith(home) else (p or "")


def pretty_model(m):
    if not m:
        return ""
    mt = re.match(r"(?:claude-)?(opus|sonnet|haiku|fable)-(\d+)(?:-(\d{1,2}))?(?:-|$|\[)", m)
    if mt:
        name = mt.group(1).capitalize() + " " + mt.group(2)
        return name + ("." + mt.group(3) if mt.group(3) else "")
    return m.capitalize() if m in ("opus", "sonnet", "haiku") else m


def git_repo_name(path):
    try:
        out = subprocess.run(["git", "-C", path, "config", "--get", "remote.origin.url"],
                             capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        try:
            top = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                                 capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        return os.path.basename(top) if top else None
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", out)
    return m.group(1) if m else out


def open_path(path):
    try:
        Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
    except GLib.Error:
        pass


_INLINE_RE = re.compile(
    r"(`[^`\n]+`)"
    r"|(\*\*[^*\n]+\*\*)"
    r"|(\[[^\]\n]+\]\([^)\s]+\))"
    r"|((?<![\w*])\*[^*\n]+\*(?!\w))"
    r"|((?<!\w)_[^_\n]+_(?!\w))"
)


def inline_md(text):
    out, pos = [], 0
    for m in _INLINE_RE.finditer(text):
        out.append(esc(text[pos:m.start()]))
        tok = m.group(0)
        if m.group(1):
            out.append('<span font_family="monospace" size="92%" background="#2c2c2c"'
                       f' foreground="#e6e6e6"> {esc(tok[1:-1])} </span>')
        elif m.group(2):
            out.append(f"<b>{inline_md(tok[2:-2])}</b>")
        elif m.group(3):
            lbl, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", tok).groups()
            out.append(f'<a href="{esc(url)}">{esc(lbl)}</a>')
        else:
            out.append(f"<i>{esc(tok[1:-1])}</i>")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def md_to_segments(md):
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
            buf.append(f'<span size="{size}" weight="600">{inline_md(h.group(2))}</span>')
        elif re.match(r"^\s*[-*+]\s+", line):
            indent = len(line) - len(line.lstrip())
            buf.append(" " * indent + "  •  " + inline_md(re.sub(r"^\s*[-*+]\s+", "", line)))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            m = re.match(r"^(\s*)(\d+[.)])\s+(.*)$", line)
            buf.append(m.group(1) + "  " + m.group(2) + "  " + inline_md(m.group(3)))
        elif re.match(r"^\s*>\s?", line):
            buf.append(f'<span foreground="{FG_DIM}">┃ '
                       + inline_md(re.sub(r"^\s*>\s?", "", line)) + "</span>")
        elif re.match(r"^\s*([-*_])\s*\1\s*\1[\s\1]*$", line):
            buf.append(f'<span foreground="#444">{"─" * 40}</span>')
        elif line.strip().startswith("|") and line.strip().endswith("|"):
            if re.match(r"^\s*\|[\s:|-]+\|\s*$", line):
                i += 1
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            buf.append(f'<span foreground="#555"> │ </span>'.join(inline_md(c) for c in cells))
        else:
            buf.append(inline_md(line))
        i += 1
    flush()
    return [s for s in segments if not (s[0] == "text" and not s[1].strip())]


def tool_item(name, inp):
    """Compact summary of a tool call, saved in the history."""
    inp = inp if isinstance(inp, dict) else {}
    item = {"name": name or "tool"}
    if name == "Bash":
        item["detail"] = "$ " + (inp.get("command") or "").strip()
    elif inp.get("file_path") or inp.get("notebook_path"):
        item["file"] = inp.get("file_path") or inp.get("notebook_path")
        item["detail"] = f"{name}  {item['file']}"
        if name == "Write":
            item["plus"] = len((inp.get("content") or "").splitlines())
        elif name == "Edit":
            item["plus"] = len((inp.get("new_string") or "").splitlines())
            item["minus"] = len((inp.get("old_string") or "").splitlines())
        elif name == "MultiEdit":
            edits = inp.get("edits") or []
            item["plus"] = sum(len((e.get("new_string") or "").splitlines()) for e in edits)
            item["minus"] = sum(len((e.get("old_string") or "").splitlines()) for e in edits)
    else:
        for key in ("pattern", "url", "query", "description", "prompt", "skill", "path"):
            if isinstance(inp.get(key), str) and inp[key].strip():
                item["detail"] = f"{name}  {inp[key].strip().splitlines()[0]}"
                break
        else:
            item["detail"] = name
    item["detail"] = item["detail"][:400]
    return item


def plural(n, one, many):
    return one if n == 1 else many.replace("N", str(n))


def group_summary(items):
    """'Ran 5 commands, created claude_gui.py +903' as Pango markup."""
    hi = lambda s: f'<span foreground="{FG}">{esc(s)}</span>'  # noqa: E731
    by = {}
    for it in items:
        by.setdefault(it["name"], []).append(it)
    parts = []
    for name, its in by.items():
        n = len(its)
        files = [os.path.basename(i.get("file", "")) for i in its if i.get("file")]
        if name == "Bash":
            parts.append(plural(n, "ran 1 command", "ran N commands"))
        elif name == "Read":
            parts.append("read " + hi(files[0]) if n == 1 and files else f"read {n} files")
        elif name == "Write":
            if n == 1 and files:
                plus = its[0].get("plus", 0)
                parts.append("created " + hi(files[0]) +
                             (f' <span foreground="{GREEN}">+{plus}</span>' if plus else ""))
            else:
                parts.append(f"created {n} files")
        elif name in ("Edit", "MultiEdit", "NotebookEdit"):
            if n == 1 and files:
                p, m = its[0].get("plus", 0), its[0].get("minus", 0)
                diff = ""
                if p:
                    diff += f' <span foreground="{GREEN}">+{p}</span>'
                if m:
                    diff += f' <span foreground="{RED}">−{m}</span>'
                parts.append("edited " + hi(files[0]) + diff)
            else:
                parts.append(f"edited {n} files")
        elif name in ("Grep", "Glob"):
            parts.append(plural(n, "ran 1 search", "ran N searches"))
        elif name in ("WebFetch", "WebSearch"):
            parts.append(plural(n, "browsed the web", "browsed the web N times"))
        elif name == "TodoWrite":
            parts.append("updated the task list")
        elif name in ("Task", "Agent"):
            parts.append(plural(n, "started 1 agent", "started N agents"))
        elif name == "Skill":
            parts.append("used a skill")
        else:
            parts.append(f"used {esc(name)}" + (f" ×{n}" if n > 1 else ""))
    text = ", ".join(parts)
    return text[:1].upper() + text[1:] if text else "Tools"


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------

class SessionStore:
    """One JSON file per conversation, in a folder that can be synced between machines.

    <data dir>/conversations/<id>.json   the conversations shown in the app
    <data dir>/transcripts/<session>.jsonl  copies of Claude Code's own transcripts
    """

    def __init__(self, data_dir):
        self.set_dir(data_dir)

    def set_dir(self, data_dir):
        self.dir = data_dir
        self.conv_dir = os.path.join(data_dir, "conversations")
        self.tx_dir = os.path.join(data_dir, "transcripts")
        os.makedirs(self.conv_dir, exist_ok=True)
        os.makedirs(self.tx_dir, exist_ok=True)
        self.items = []
        self.mtimes = {}
        self._migrate_legacy()
        self.reload()

    @staticmethod
    def _normalize(c):
        c.setdefault("mode", "code")
        c.setdefault("results", [])
        c.setdefault("add_dirs", [])
        c.setdefault("sessions", [c["session_id"]] if c.get("session_id") else [])
        hist = []
        for h in c.get("history", []):
            if h.get("kind") == "tool":  # format of the first version
                hist.append({"kind": "tools", "items": [
                    {"name": h.get("name", "tool"), "detail": h.get("summary", "")}]})
            else:
                hist.append(h)
        c["history"] = hist
        return c

    def _migrate_legacy(self):
        """The first versions kept everything in ~/.config/claude-gui/sessions.json."""
        old = read_json(LEGACY_SESSIONS_FILE, None)
        if not isinstance(old, list):
            return
        for c in old:
            if isinstance(c, dict) and c.get("id") and c.get("history"):
                path = self._path(c["id"])
                if not os.path.exists(path):
                    write_json(path, self._normalize(c))
        try:
            os.replace(LEGACY_SESSIONS_FILE, LEGACY_SESSIONS_FILE + ".migrated")
        except OSError:
            pass

    def _path(self, cid):
        return os.path.join(self.conv_dir, cid + ".json")

    def reload(self, keep=()):
        """Re-reads the folder. Returns the ids changed or deleted on disk since last read.

        Conversations whose id is in `keep` (Claude is running in them) stay as they are.
        """
        found = {}
        try:
            names = os.listdir(self.conv_dir)
        except OSError:
            names = []
        for name in names:
            if not name.endswith(".json") or name.startswith("."):
                continue
            path = os.path.join(self.conv_dir, name)
            c = read_json(path, None)
            if not isinstance(c, dict) or not c.get("id"):
                continue
            try:
                mt = os.path.getmtime(path)
            except OSError:
                continue
            prev = found.get(c["id"])  # sync conflict copies: keep the most recent
            if prev and prev[0].get("updated", 0) >= c.get("updated", 0):
                continue
            found[c["id"]] = (c, mt)

        old = {c["id"]: c for c in self.items}
        items, changed = [], []
        for cid, (c, mt) in found.items():
            if cid in old and (cid in keep or self.mtimes.get(cid) == mt):
                items.append(old[cid])
                continue
            if cid in old:
                changed.append(cid)
            items.append(self._normalize(c))
            self.mtimes[cid] = mt
        for cid, c in old.items():
            if cid in found:
                continue
            if not c.get("history") or cid in keep:  # not saved yet
                items.append(c)
            else:
                changed.append(cid)
                self.mtimes.pop(cid, None)
        items.sort(key=lambda x: x.get("updated", 0), reverse=True)
        self.items = items
        return changed

    def get(self, local_id):
        return next((s for s in self.items if s["id"] == local_id), None)

    def upsert(self, conv):
        for i, c in enumerate(self.items):
            if c["id"] == conv["id"]:
                self.items[i] = conv
                break
        else:
            self.items.insert(0, conv)
        self.items.sort(key=lambda s: s.get("updated", 0), reverse=True)
        if conv.get("history"):  # empty conversations are not written (nor synced)
            try:
                write_json(self._path(conv["id"]), conv)
                self.mtimes[conv["id"]] = os.path.getmtime(self._path(conv["id"]))
            except OSError as e:
                print("claude-gui: cannot save conversation:", e, file=sys.stderr)

    def delete(self, local_id):
        conv = self.get(local_id) or {}
        self.items = [s for s in self.items if s["id"] != local_id]
        self.mtimes.pop(local_id, None)
        for name in os.listdir(self.conv_dir):
            if name.startswith(local_id) and name.endswith(".json"):
                try:
                    os.remove(os.path.join(self.conv_dir, name))
                except OSError:
                    pass
        for sid in conv.get("sessions", []):
            try:
                os.remove(os.path.join(self.tx_dir, sid + ".jsonl"))
            except OSError:
                pass


def merge_folder(src, dst):
    """Copies the files of src into dst, never replacing a more recent file."""
    if not os.path.isdir(src) or os.path.abspath(src) == os.path.abspath(dst):
        return
    for name in os.listdir(src):
        if not name.startswith("."):
            copy_if_newer(os.path.join(src, name), os.path.join(dst, name))


# --------------------------------------------------------------------------
# Thread widgets
# --------------------------------------------------------------------------

class MarkdownView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add_css_class("assistant")
        self.text = ""
        self._pending = False

    def add_text(self, chunk):
        self.text += chunk
        if not self._pending:
            self._pending = True
            GLib.timeout_add(50, self._flush)

    def set_text(self, text):
        self.text = text
        self._render()

    def _flush(self):
        self._pending = False
        self._render()
        return False

    def _render(self):
        clear(self)
        for seg in md_to_segments(self.text):
            if seg[0] == "text":
                lbl = Gtk.Label(xalign=0, wrap=True, selectable=True)
                lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                try:
                    lbl.set_markup(seg[1])
                except GLib.Error:
                    lbl.set_text(seg[1])
                lbl.connect("activate-link", lambda _l, uri: (open_uri(uri), True)[1])
                self.append(lbl)
            else:
                self.append(self._code_block(seg[1], seg[2]))

    def _code_block(self, lang, src):
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.add_css_class("codeblock")
        head = Gtk.Box(spacing=6)
        head.add_css_class("codehead")
        head.append(label(lang or "code", ("dim", "small"), hexpand=True))
        copy_btn = icon_button("copy", "Copy", 15, FG_DIM)

        def do_copy(btn):
            Gdk.Display.get_default().get_clipboard().set(src)
            btn.set_child(icon("check", 15, GREEN))
            GLib.timeout_add(1200, lambda: btn.set_child(icon("copy", 15, FG_DIM)) and False)
        copy_btn.connect("clicked", do_copy)
        head.append(copy_btn)
        code = Gtk.Label(label=src, xalign=0, selectable=True, wrap=True)
        code.set_wrap_mode(Pango.WrapMode.CHAR)
        code.add_css_class("code")
        frame.append(head)
        frame.append(code)
        return frame


def open_uri(uri):
    try:
        Gio.AppInfo.launch_default_for_uri(uri, None)
    except GLib.Error:
        pass


class ToolGroup(Gtk.Box):
    """Collapsible line: 'Ran 3 commands, read x.py ›'."""

    def __init__(self, record, running=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.record = record          # {"kind":"tools","items":[...]}
        self.running = {}
        btn = Gtk.Button()
        btn.add_css_class("toolhead")
        btn.set_halign(Gtk.Align.START)
        row = Gtk.Box(spacing=6)
        self.sum = label("", "toolsum", wrap=True)
        self.sum.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.chev = icon("chev-right", 15, FG_DIM)
        self.spinner = Gtk.Spinner(spinning=running, visible=running)
        row.append(self.sum)
        row.append(self.chev)
        row.append(self.spinner)
        btn.set_child(row)
        btn.connect("clicked", lambda *_: self.set_expanded(not self.rev.get_reveal_child()))
        self.append(btn)
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.details.add_css_class("tooldetail")
        self.rev.set_child(self.details)
        self.append(self.rev)
        self.detail_rows = {}
        for it in record["items"]:
            self._add_detail(it, None)
        self._update()

    def set_expanded(self, on):
        self.rev.set_reveal_child(on)
        parent = self.chev.get_parent()
        new = icon("chev-down" if on else "chev-right", 15, FG_DIM)
        parent.insert_child_after(new, self.chev)
        parent.remove(self.chev)
        self.chev = new

    def _add_detail(self, item, tool_id):
        lbl = label(item.get("detail") or item["name"], wrap=True, selectable=True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        if item.get("error"):
            lbl.add_css_class("errortext")
        self.details.append(lbl)
        if tool_id:
            self.detail_rows[tool_id] = (lbl, item)

    def add(self, item, tool_id):
        self.record["items"].append(item)
        self._add_detail(item, tool_id)
        self.running[tool_id] = True
        self.spinner.set_visible(True)
        self.spinner.set_spinning(True)
        self._update()

    def finish(self, tool_id, is_error):
        self.running.pop(tool_id, None)
        if tool_id in self.detail_rows and is_error:
            lbl, item = self.detail_rows[tool_id]
            item["error"] = True
            lbl.add_css_class("errortext")
        if not self.running:
            self.spinner.set_spinning(False)
            self.spinner.set_visible(False)

    def finish_all(self):
        for tid in list(self.running):
            self.finish(tid, False)

    def _update(self):
        self.sum.set_markup(f'<span foreground="{FG_DIM}">'
                            f"{group_summary(self.record['items'])}</span>")


class ContextRing(Gtk.DrawingArea):
    def __init__(self, size=16):
        super().__init__()
        self.frac = 0.0
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_draw_func(self._draw)

    def set_fraction(self, f):
        self.frac = max(0.0, min(1.0, f or 0))
        self.queue_draw()

    def _draw(self, _a, cr, w, h):
        import math
        r = min(w, h) / 2 - 1.5
        cr.set_line_width(2)
        cr.set_source_rgb(0.30, 0.30, 0.30)
        cr.arc(w / 2, h / 2, r, 0, 2 * math.pi)
        cr.stroke()
        if self.frac > 0:
            cr.set_source_rgb(0.61, 0.61, 0.61)
            cr.arc(w / 2, h / 2, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * self.frac)
            cr.stroke()


class PillBar(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.frac = 0.0
        self.set_content_width(48)
        self.set_content_height(14)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

    def set_fraction(self, f):
        self.frac = max(0.0, min(1.0, f or 0))
        self.queue_draw()

    @staticmethod
    def _rounded(cr, x, y, w, h):
        import math
        r = h / 2
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, math.pi / 2)
        cr.arc(x + r, y + r, r, math.pi / 2, 3 * math.pi / 2)
        cr.close_path()

    def _draw(self, _a, cr, w, h):
        cr.set_source_rgb(0.28, 0.28, 0.28)
        self._rounded(cr, 0, 0, w, h)
        cr.fill()
        fw = max(h - 4, (w - 4) * self.frac)
        cr.set_source_rgb(0x25 / 255, 0x7d / 255, 0xe0 / 255)
        self._rounded(cr, 2, 2, fw, h - 4)
        cr.fill()


# --------------------------------------------------------------------------
# One conversation
# --------------------------------------------------------------------------

class ChatPage(Gtk.Overlay):
    def __init__(self, window, conv):
        super().__init__()
        self.win = window
        self.conv = conv
        self.proc = None
        self.current_md = None
        self.current_group = None
        self.groups = []
        self.tool_owner = {}
        self.busy = False
        self.stick = True
        self._turn_text = ""

        self.scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp(maximum_size=720, tightening_threshold=600)
        self.thread = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22,
                              margin_top=40, margin_bottom=40, margin_start=24, margin_end=24)
        clamp.set_child(self.thread)
        self.scroller.set_child(clamp)
        self.set_child(self.scroller)

        adj = self.scroller.get_vadjustment()
        adj.connect("value-changed", self._on_scrolled)
        adj.connect("changed", self._on_content_changed)

        self.down_btn = icon_button("arrow-down", "Jump to bottom", 16, FG, "scrolldown")
        self.down_btn.set_halign(Gtk.Align.CENTER)
        self.down_btn.set_valign(Gtk.Align.END)
        self.down_btn.set_margin_bottom(14)
        self.down_btn.set_visible(False)
        self.down_btn.connect("clicked", lambda *_: self.scroll_bottom(force=True))
        self.add_overlay(self.down_btn)

        self.welcome = None
        if conv.get("history"):
            for msg in conv["history"]:
                self._replay(msg)
        else:
            self._show_welcome()

    # ---- scrolling -----------------------------------------------------

    def _on_scrolled(self, adj):
        at_bottom = adj.get_value() >= adj.get_upper() - adj.get_page_size() - 40
        self.stick = at_bottom
        self.down_btn.set_visible(not at_bottom)

    def _on_content_changed(self, adj):
        if self.stick:
            adj.set_value(adj.get_upper() - adj.get_page_size())
        else:
            self.down_btn.set_visible(adj.get_upper() > adj.get_page_size() + 40)

    def scroll_bottom(self, force=False):
        if force:
            self.stick = True
        adj = self.scroller.get_vadjustment()
        if self.stick:
            adj.set_value(adj.get_upper() - adj.get_page_size())

    # ---- display -------------------------------------------------------

    def _show_welcome(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, vexpand=True,
                      valign=Gtk.Align.CENTER, margin_top=120)
        code = self.conv.get("mode", "code") == "code"
        box.append(label("What are we building?" if code else "How can I help?",
                         "welcome", xalign=0.5))
        sub = (f"Claude works in {short_path(self.win.local_path(self.conv.get('cwd', '')))}"
               if code else "Plain chat, no access to your files")
        box.append(label(sub, ("dim", "title15"), xalign=0.5))
        self.welcome = box
        self.thread.append(box)

    def _hide_welcome(self):
        if self.welcome is not None:
            self.thread.remove(self.welcome)
            self.welcome = None

    def add_user(self, text):
        self._hide_welcome()
        row = Gtk.Box(halign=Gtk.Align.END, margin_start=80)
        lbl = Gtk.Label(label=text, wrap=True, selectable=True, xalign=0)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.add_css_class("userbubble")
        row.append(lbl)
        self.thread.append(row)
        self.current_md = None
        self.current_group = None

    def new_assistant_block(self):
        self._hide_welcome()
        md = MarkdownView()
        self.thread.append(md)
        self.current_md = md
        self.current_group = None
        return md

    def new_group(self, record, running):
        self._hide_welcome()
        g = ToolGroup(record, running)
        self.thread.append(g)
        self.groups.append(g)
        self.current_group = g
        self.current_md = None
        return g

    def add_info(self, text, error=False):
        self._hide_welcome()
        lbl = label(text, "errortext" if error else ("dim", "small"), wrap=True, selectable=True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.thread.append(lbl)
        self.current_md = None
        self.current_group = None

    def _replay(self, msg):
        kind = msg.get("kind")
        if kind == "user":
            self.add_user(msg["text"])
        elif kind == "assistant":
            self.new_assistant_block().set_text(msg["text"])
        elif kind == "tools":
            self.new_group(msg, False)
        elif kind == "info":
            self.add_info(msg["text"], msg.get("error", False))
        self.current_md = None
        self.current_group = None

    def set_all_expanded(self, on):
        for g in self.groups:
            g.set_expanded(on)

    def _record(self, entry):
        self.conv.setdefault("history", []).append(entry)
        return entry

    # ---- running -------------------------------------------------------

    def send(self, prompt):
        claude = find_claude()
        if not claude:
            self.add_info("The \"claude\" command was not found. Install Claude Code: "
                          "curl -fsSL https://claude.ai/install.sh | bash", True)
            return
        chat = self.conv.get("mode") == "chat"
        if chat:
            os.makedirs(CHAT_DIR, exist_ok=True)
            cwd = CHAT_DIR
        else:
            cwd = self.win.local_path(self.conv.get("cwd")) or os.path.expanduser("~")
        if not os.path.isdir(cwd):
            if chat:
                self.add_info(f"Folder not found: {cwd}", True)
            else:  # conversation started on another computer: ask where the project is here
                self.win.locate_project(self.conv.get("cwd"), lambda: self.send(prompt))
            return

        self.add_user(prompt)
        self._record({"kind": "user", "text": prompt})
        if self.conv.get("title") in (None, "", "New conversation", "Nouvelle conversation"):
            self.conv["title"] = prompt.strip().splitlines()[0][:70]
        self.conv["updated"] = time.time()
        self.win.store.upsert(self.conv)
        self.win.refresh_sidebar()

        args = [claude, "-p", "--output-format", "stream-json", "--verbose",
                "--include-partial-messages"]
        if chat:
            args += ["--tools", ""]
        else:
            mode = self.conv.get("permission_mode", "auto")
            if mode and mode != "default":
                args += ["--permission-mode", mode]
            for d in self.conv.get("add_dirs", []):
                d = self.win.local_path(d)
                if os.path.isdir(d):
                    args += ["--add-dir", d]
        if self.conv.get("model"):
            args += ["--model", self.conv["model"]]
        if self.conv.get("effort"):
            args += ["--effort", self.conv["effort"]]
        if self.conv.get("session_id"):
            args += ["--resume", self.conv["session_id"]]
            # the conversation may come from another computer: bring its transcript here
            import_transcript(self.win.store, self.conv["session_id"], cwd)
        self._run_cwd = cwd

        self.current_md = None
        self.current_group = None
        self._turn_text = ""
        self.scroll_bottom(force=True)
        try:
            self.proc = subprocess.Popen(
                args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, bufsize=1, start_new_session=True)
            self.proc.stdin.write(prompt)
            self.proc.stdin.close()
        except OSError as e:
            self.add_info(f"Impossible de lancer claude : {e}", True)
            return
        self.set_busy(True)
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
        sub = ev.get("parent_tool_use_id")
        changed = False

        if t == "system" and ev.get("subtype") == "init":
            self.conv["session_id"] = ev.get("session_id") or self.conv.get("session_id")
            sessions = self.conv.setdefault("sessions", [])
            if self.conv["session_id"] and self.conv["session_id"] not in sessions:
                sessions.append(self.conv["session_id"])
            if ev.get("model"):
                self.conv["model_seen"] = ev["model"]
                self.win.settings["last_model"] = ev["model"]
            self.conv["connectors"] = [
                {"name": s.get("name"), "status": s.get("status")}
                for s in ev.get("mcp_servers") or []]
            changed = True

        elif t == "autocompact_state":
            win = (ev.get("value") or {}).get("effective_window")
            if win:
                self.conv.setdefault("context", {})["window"] = win
                changed = True

        elif t == "stream_event" and not sub:
            e = ev.get("event", {})
            et = e.get("type")
            if et == "message_start":
                u = (e.get("message") or {}).get("usage") or {}
                used = (u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                        + u.get("cache_read_input_tokens", 0))
                if used:
                    self.conv.setdefault("context", {})["used"] = used
                    changed = True
            elif et == "content_block_start":
                if e.get("content_block", {}).get("type") == "text":
                    self._commit_text()
                    self.new_assistant_block()
            elif et == "content_block_delta":
                d = e.get("delta", {})
                if d.get("type") == "text_delta":
                    if self.current_md is None:
                        self._commit_text()
                        self.new_assistant_block()
                    self.current_md.add_text(d.get("text", ""))
                    self._turn_text += d.get("text", "")

        elif t == "assistant" and not sub:
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") != "tool_use":
                    continue
                self._commit_text()
                item = tool_item(block.get("name"), block.get("input"))
                if self.current_group is None:
                    rec = self._record({"kind": "tools", "items": []})
                    self.new_group(rec, True)
                self.current_group.add(item, block.get("id"))
                self.tool_owner[block.get("id")] = self.current_group
                if item.get("file") and block.get("name") in (
                        "Write", "Edit", "MultiEdit", "NotebookEdit"):
                    res = self.conv.setdefault("results", [])
                    existing = next((r for r in res if r["path"] == item["file"]), None)
                    if existing:
                        res.remove(existing)
                    res.insert(0, {"path": item["file"], "time": time.time()})
                    changed = True

        elif t == "user":
            content = ev.get("message", {}).get("content", [])
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        g = self.tool_owner.pop(block.get("tool_use_id"), None)
                        if g:
                            g.finish(block.get("tool_use_id"), bool(block.get("is_error")))

        elif t == "result" or ("total_cost_usd" in ev and "duration_ms" in ev):
            self._commit_text()
            if ev.get("session_id"):
                self.conv["session_id"] = ev["session_id"]
            denials = ev.get("permission_denials") or []
            if denials:
                names = sorted({d.get("tool_name", "?") for d in denials})
                msg = ("Action denied for lack of permission (" + ", ".join(names) +
                       "). Change the mode below the input box and ask again.")
                self.add_info(msg, True)
                self._record({"kind": "info", "text": msg, "error": True})
            if ev.get("is_error") and ev.get("result"):
                self.add_info(str(ev["result"]), True)
                self._record({"kind": "info", "text": str(ev["result"]), "error": True})
            changed = True

        if changed and self.win.page is self:
            self.win.refresh_panel()
        return False

    def _on_exit(self, code, err):
        self._commit_text()
        for g in self.groups:
            g.finish_all()
        if code not in (0, None) and code != -signal.SIGTERM:
            msg = ((err or "").strip() or f"claude exited (code {code})")[-2000:]
            self.add_info(msg, True)
            self._record({"kind": "info", "text": msg, "error": True})
        self.proc = None
        self.conv["updated"] = time.time()
        self.set_busy(False)
        self.win.store.upsert(self.conv)
        if self.conv.get("session_id"):
            export_transcript(self.win.store, self.conv["session_id"],
                              getattr(self, "_run_cwd", CHAT_DIR))
        self.win.save_settings()
        self.win.refresh_sidebar()
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                self.proc.terminate()
            self.add_info("Stopped.")
            self._record({"kind": "info", "text": "Stopped."})

    def set_busy(self, busy):
        self.busy = busy
        if self.win.page is self:
            self.win.update_composer()
            self.win.refresh_panel()


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Claude")
        self.add_css_class("claude")
        self.set_default_size(1440, 900)
        self.settings = read_json(SETTINGS_FILE, {})
        if not isinstance(self.settings, dict):
            self.settings = {}
        data_dir = self.settings.get("data_dir") or DEFAULT_DATA_DIR
        try:
            self.store = SessionStore(data_dir)
        except OSError:  # sync folder unavailable (unmounted drive…)
            self._data_dir_error = data_dir
            self.store = SessionStore(DEFAULT_DATA_DIR)
        self.pages = {}
        self.page = None
        self.mode = "code"
        self.view = "chat"
        self._sidebar_updating = False
        self.account = {}

        root = Gtk.Box()
        self.set_content(root)

        self.sidebar_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_RIGHT,
                                        reveal_child=True)
        self.sidebar_rev.set_child(self._build_sidebar())
        self.sidebar_rev.set_hexpand(False)
        root.append(self.sidebar_rev)

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        main.add_css_class("main")
        main.append(self._build_topbar())
        body = Gtk.Box(vexpand=True)
        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=120)
        center.append(self.stack)
        self.composer_area = self._build_composer()
        center.append(self.composer_area)
        body.append(center)
        self.panel_rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT,
                                      reveal_child=True)
        self.panel_rev.set_child(self._build_panel())
        self.panel_rev.set_hexpand(False)
        body.append(self.panel_rev)
        main.append(body)
        root.append(main)

        self._build_views()
        self._shortcuts()

        self.refresh_sidebar()
        convs = [c for c in self.store.items if c.get("mode") == self.mode]
        if convs:
            self.open_conversation(convs[0]["id"])
        else:
            self.new_conversation()
        self._load_account()
        if not find_claude():
            GLib.idle_add(self._warn_no_claude)
        if getattr(self, "_data_dir_error", None):
            GLib.idle_add(lambda: alert(self, "Sync folder not available", (
                f"{self._data_dir_error} cannot be opened, so the local folder is used "
                "for now.")) and False)
        # pick up conversations synced from other computers
        self.connect("notify::is-active", lambda *_: self.is_active() and self.sync_reload())
        GLib.timeout_add_seconds(30, self._periodic_reload)

    # ---- construction --------------------------------------------------

    def _build_sidebar(self):
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=288)
        side.add_css_class("sidebar")

        head = Gtk.Box(spacing=8, margin_start=12, margin_end=10, margin_top=6, margin_bottom=8)
        hide = icon_button("panel-left", "Hide sidebar (Ctrl+B)", 18, FG_DIM)
        hide.connect("clicked", lambda *_: self.toggle_sidebar())
        head.append(hide)
        self.mode_title = label("Code", "serif-title", hexpand=True)
        head.append(self.mode_title)
        seg = Gtk.Box(spacing=2)
        seg.add_css_class("segment")
        self.btn_chat = Gtk.ToggleButton(tooltip_text="Chat")
        self.btn_chat.set_child(icon("chat", 17))
        self.btn_code = Gtk.ToggleButton(tooltip_text="Code", group=self.btn_chat, active=True)
        self.btn_code.set_child(icon("code", 17))
        for b in (self.btn_chat, self.btn_code):
            b.add_css_class("seg")
            seg.append(b)
        self.btn_chat.connect("toggled", lambda b: b.get_active() and self.set_mode("chat"))
        self.btn_code.connect("toggled", lambda b: b.get_active() and self.set_mode("code"))
        head.append(seg)
        side.append(Gtk.WindowHandle(child=head))

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                      margin_start=8, margin_end=8, margin_top=4)
        self.nav_buttons = {}

        def nav_btn(key, ic, text, cb, badge=None):
            b = Gtk.Button()
            b.add_css_class("nav")
            row = Gtk.Box(spacing=12)
            row.append(icon(ic, 18))
            row.append(label(text))
            if badge:
                row.append(label(badge, "badge"))
            b.set_child(row)
            b.connect("clicked", lambda *_: cb())
            nav.append(b)
            self.nav_buttons[key] = b
            return b

        nav_btn("new", "plus", "New", self.new_conversation)
        nav_btn("search", "search", "Search", lambda: self.show_view("search"))
        nav_btn("projects", "projects", "Projects", lambda: self.show_view("projects"), "Beta")
        nav_btn("artifacts", "artifacts", "Artifacts", lambda: self.show_view("artifacts"))
        nav_btn("plugins", "plug", "Plugins", lambda: self.show_view("plugins"))
        more = nav_btn("more", "dots", "More", lambda: self.more_pop.popup())
        self.more_pop = menu_popover([
            ("folder", "Change working folder…", self.choose_folder),
            ("share", "Export conversation…", self.export_conversation),
            ("cloud", "Sync between computers…", self.choose_sync_folder),
            None,
            ("keyboard", "Keyboard shortcuts", self.show_shortcuts),
            ("info", "About", self.show_about),
        ], more)
        side.append(nav)

        rec_head = Gtk.Button()
        rec_head.add_css_class("flat")
        rec_head.set_halign(Gtk.Align.START)
        rec_head.set_margin_start(14)
        rec_head.set_margin_top(22)
        rec_head.set_margin_bottom(4)
        rh = Gtk.Box(spacing=4)
        rh.append(label("Recents", ("dim", "small")))
        self.rec_chev = icon("chev-down", 13, FG_DIM)
        rh.append(self.rec_chev)
        rec_head.set_child(rh)
        rec_head.connect("clicked", self._toggle_recents)
        side.append(rec_head)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("recents")
        self.listbox.connect("row-selected", self._on_row_selected)
        self.rec_rev = Gtk.Revealer(reveal_child=True, vexpand=True)
        sc = Gtk.ScrolledWindow(vexpand=True, margin_start=8, margin_end=8)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_child(self.listbox)
        self.rec_rev.set_child(sc)
        side.append(self.rec_rev)

        acc = Gtk.Button()
        acc.add_css_class("account")
        acc.set_margin_start(6)
        acc.set_margin_end(6)
        acc.set_margin_bottom(6)
        arow = Gtk.Box(spacing=10)
        name = GLib.get_real_name()
        if not name or name == "Unknown":
            name = GLib.get_user_name()
        self.user_name = name
        av = label(name[:1].upper(), "avatar", xalign=0.5)
        av.set_valign(Gtk.Align.CENTER)
        arow.append(av)
        self.account_lbl = label("", ellipsize=Pango.EllipsizeMode.END, hexpand=True)
        self._set_account_label("Claude Code")
        arow.append(self.account_lbl)
        arow.append(icon("chev-updown", 15, FG_DIM))
        acc.set_child(arow)
        self.account_pop = Gtk.Popover(has_arrow=False)
        self.account_pop.set_parent(acc)
        acc.connect("clicked", lambda *_: self._show_account())
        side.append(acc)
        return side

    def _set_account_label(self, plan):
        self.account_lbl.set_markup(f"{esc(self.user_name)}"
                                    f'<span foreground="{FG_DIM}"> · {esc(plan)}</span>')

    def _build_topbar(self):
        bar = Gtk.Box(spacing=6, margin_start=10, margin_end=8)
        bar.add_css_class("topbar")
        self.show_side_btn = icon_button("panel-left", "Show sidebar", 18, FG_DIM)
        self.show_side_btn.connect("clicked", lambda *_: self.toggle_sidebar())
        self.show_side_btn.set_visible(False)
        bar.append(self.show_side_btn)
        self.title_lbl = label("", "title15", ellipsize=Pango.EllipsizeMode.END)
        self.title_lbl.set_margin_start(8)
        self.title_lbl.set_max_width_chars(60)
        bar.append(self.title_lbl)
        self.title_menu_btn = icon_button("dots", "Conversation options", 16, FG_DIM)
        self.title_menu_btn.connect("clicked", lambda *_: self._conv_menu(
            self.page.conv["id"], self.title_menu_btn) if self.page else None)
        bar.append(self.title_menu_btn)
        bar.append(Gtk.Box(hexpand=True))
        b = icon_button("share", "Export conversation as Markdown", 18, FG_DIM)
        b.connect("clicked", lambda *_: self.export_conversation())
        bar.append(b)
        self.expand_btn = Gtk.ToggleButton(tooltip_text="Expand tool details")
        self.expand_btn.set_child(icon("list", 18, FG_DIM))
        self.expand_btn.add_css_class("ib")
        self.expand_btn.set_valign(Gtk.Align.CENTER)
        self.expand_btn.connect("toggled", lambda b: self.page and
                                self.page.set_all_expanded(b.get_active()))
        bar.append(self.expand_btn)
        b = icon_button("panel-right", "Show / hide the right panel", 18, FG_DIM)
        b.connect("clicked", lambda *_: self.panel_rev.set_reveal_child(
            not self.panel_rev.get_reveal_child()))
        bar.append(b)
        bar.append(Gtk.WindowControls(side=Gtk.PackType.END, margin_start=6))
        return Gtk.WindowHandle(child=bar)

    def _build_composer(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        clamp = Adw.Clamp(maximum_size=770, tightening_threshold=600,
                          margin_start=16, margin_end=16, margin_bottom=10)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        clamp.set_child(inner)

        box = Gtk.Box(spacing=6)
        box.add_css_class("composer")
        plus = Gtk.MenuButton(valign=Gtk.Align.END, tooltip_text="Add")
        plus.add_css_class("ib")
        plus.set_child(icon("plus", 18, FG))
        plus.set_popover(menu_popover([
            ("attach", "Mention a file…", self.attach_file),
            ("folder", "Change working folder…", self.choose_folder),
            ("plus", "Add a folder to the session…", self.add_dir),
        ]))
        box.append(plus)

        self.entry = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8,
                                  bottom_margin=8, left_margin=4, right_margin=4)
        self.entry.set_accepts_tab(False)
        ov = Gtk.Overlay(hexpand=True)
        esc_sc = Gtk.ScrolledWindow(hexpand=True, propagate_natural_height=True,
                                    max_content_height=260)
        esc_sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        esc_sc.set_child(self.entry)
        ov.set_child(esc_sc)
        self.placeholder = label("Describe a task or ask a question", "placeholder",
                                 can_target=False)
        self.placeholder.set_valign(Gtk.Align.START)
        self.placeholder.set_margin_top(8)
        self.placeholder.set_margin_start(6)
        ov.add_overlay(self.placeholder)
        self.entry.get_buffer().connect("changed", lambda b: self.placeholder.set_visible(
            b.get_char_count() == 0))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)
        box.append(ov)

        self.send_btn = icon_button("enter", "Send (Enter)", 19, FG)
        self.send_btn.set_valign(Gtk.Align.END)
        self.send_btn.connect("clicked", lambda *_: self._send())
        self.stop_btn = icon_button("stop", "Stop (Esc)", 18, FG)
        self.stop_btn.set_valign(Gtk.Align.END)
        self.stop_btn.set_visible(False)
        self.stop_btn.connect("clicked", lambda *_: self.page and self.page.stop())
        mic = icon_button("mic", "Voice dictation (not available)", 18, FG)
        mic.set_valign(Gtk.Align.END)
        mic.set_sensitive(False)
        box.append(self.send_btn)
        box.append(self.stop_btn)
        box.append(mic)
        inner.append(box)

        opts = Gtk.Box(spacing=2, halign=Gtk.Align.END, margin_end=4)
        self.model_btn = self._pill_menu(MODELS, "model")
        self.effort_btn = self._pill_menu(EFFORTS, "effort")
        self.perm_btn = self._pill_menu(PERMS, "permission_mode")
        opts.append(self.model_btn)
        opts.append(self.effort_btn)
        opts.append(self.perm_btn)
        ring_box = Gtk.Box(margin_start=8, valign=Gtk.Align.CENTER)
        self.ring = ContextRing(15)
        self.ring_spinner = Gtk.Spinner(visible=False)
        ring_box.append(self.ring)
        ring_box.append(self.ring_spinner)
        opts.append(ring_box)
        inner.append(opts)
        outer.append(clamp)
        return outer

    def _pill_menu(self, options, key):
        mb = Gtk.MenuButton()
        mb.add_css_class("pill")
        mb.set_always_show_arrow(False)
        lbl = label("")
        mb.set_child(lbl)
        mb.lbl = lbl
        pop = Gtk.Popover(has_arrow=False)
        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        mb.checks = {}
        for value, name, desc in options:
            b = Gtk.Button()
            b.add_css_class("menuitem")
            row = Gtk.Box(spacing=12)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            col.append(label(name))
            col.append(label(desc, ("dim", "small")))
            row.append(col)
            chk = icon("check", 16, FG)
            row.append(chk)
            mb.checks[value] = chk
            b.set_child(row)

            def pick(_b, value=value):
                pop.popdown()
                if self.page:
                    self.page.conv[key] = value
                    self.store.upsert(self.page.conv)
                    self.update_composer()
            b.connect("clicked", pick)
            vb.append(b)
        pop.set_child(vb)
        mb.set_popover(pop)
        mb.key = key
        mb.options = options
        return mb

    def _build_panel(self):
        sc = Gtk.ScrolledWindow(width_request=316)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add_css_class("rightpanel")
        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0,
                             margin_start=16, margin_end=12, margin_top=14, margin_bottom=14)
        sc.set_child(self.panel)
        return sc

    def _build_views(self):
        # Search
        v = self._view_box("Search")
        self.search_entry = Gtk.Entry(placeholder_text="Search conversations…")
        self.search_entry.add_css_class("search")
        self.search_entry.connect("changed", lambda *_: self._fill_search())
        v.inner.append(self.search_entry)
        self.search_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.search_list.add_css_class("plain")
        self.search_list.connect("row-activated", lambda _l, r: self.open_conversation(r.cid))
        v.inner.append(self.search_list)
        self.stack.add_named(v, "view:search")

        v = self._view_box("Projects", "New project", self.new_project)
        self.projects_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.projects_list.add_css_class("plain")
        self.projects_list.connect("row-activated", lambda _l, r: self.new_conversation(r.path))
        v.inner.append(self.projects_list)
        self.stack.add_named(v, "view:projects")

        v = self._view_box("Artifacts")
        v.inner.append(label("Files created or edited by Claude in your conversations.",
                             ("dim", "title15")))
        self.artifacts_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.artifacts_list.add_css_class("plain")
        self.artifacts_list.connect("row-activated", lambda _l, r: open_path(r.path))
        v.inner.append(self.artifacts_list)
        self.stack.add_named(v, "view:artifacts")

        v = self._view_box("Plugins", "Refresh", self._fill_plugins)
        self.plugins_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        v.inner.append(self.plugins_box)
        self.stack.add_named(v, "view:plugins")

    def _view_box(self, title, action=None, cb=None):
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp(maximum_size=760)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                        margin_top=48, margin_bottom=40, margin_start=24, margin_end=24)
        head = Gtk.Box()
        head.append(label(title, "viewtitle", hexpand=True))
        if action:
            b = Gtk.Button(label=action)
            b.add_css_class("primary")
            b.set_valign(Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: cb())
            head.append(b)
        inner.append(head)
        clamp.set_child(inner)
        sc.set_child(clamp)
        sc.inner = inner
        return sc

    def _shortcuts(self):
        sc = Gtk.ShortcutController(scope=Gtk.ShortcutScope.GLOBAL)

        def add(trigger, fn):
            sc.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(trigger),
                                             Gtk.CallbackAction.new(lambda *_: fn() or True)))
        add("<Control>n", self.new_conversation)
        add("<Control>k", lambda: self.show_view("search"))
        add("<Control>b", self.toggle_sidebar)
        add("Escape", lambda: self.page and self.page.busy and self.page.stop())
        self.add_controller(sc)

    # ---- navigation ----------------------------------------------------

    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self.mode_title.set_label("Chat" if mode == "chat" else "Code")
        self.refresh_sidebar()
        if self.page and self.page.conv.get("mode") == mode and self.view == "chat":
            return
        convs = [c for c in self.store.items if c.get("mode") == mode]
        if convs:
            self.open_conversation(convs[0]["id"])
        else:
            self.new_conversation()

    def toggle_sidebar(self):
        on = not self.sidebar_rev.get_reveal_child()
        self.sidebar_rev.set_reveal_child(on)
        self.show_side_btn.set_visible(not on)

    def _toggle_recents(self, *_):
        on = not self.rec_rev.get_reveal_child()
        self.rec_rev.set_reveal_child(on)
        parent = self.rec_chev.get_parent()
        new = icon("chev-down" if on else "chev-right", 13, FG_DIM)
        parent.insert_child_after(new, self.rec_chev)
        parent.remove(self.rec_chev)
        self.rec_chev = new

    def show_view(self, name):
        self.view = name
        for k, b in self.nav_buttons.items():
            (b.add_css_class if k == name else b.remove_css_class)("active")
        self.stack.set_visible_child_name("view:" + name)
        self.composer_area.set_visible(False)
        self._select_row(None)
        titles = {"search": "Search", "projects": "Projects", "artifacts": "Artifacts",
                  "plugins": "Plugins"}
        self.title_lbl.set_label(titles.get(name, ""))
        self.title_menu_btn.set_visible(False)
        if name == "search":
            self._fill_search()
            self.search_entry.grab_focus()
        elif name == "projects":
            self._fill_projects()
        elif name == "artifacts":
            self._fill_artifacts()
        elif name == "plugins":
            self._fill_plugins()

    # ---- conversations -------------------------------------------------

    def new_conversation(self, cwd=None):
        prev = self.page.conv if self.page else {}
        if cwd is not None and self.mode == "chat":
            self.mode = "code"
            self.btn_code.set_active(True)
        if cwd is None:
            cwd = (prev.get("cwd") if prev.get("mode") == "code" else None) or next(
                (c.get("cwd") for c in self.store.items if c.get("mode") == "code"
                 and c.get("cwd")), os.path.expanduser("~"))
        # reuse an existing empty conversation instead of creating another one
        for c in self.store.items:
            if (not c.get("history") and c.get("mode") == self.mode
                    and (self.mode == "chat" or c.get("cwd") == cwd)):
                self.open_conversation(c["id"])
                return
        conv = {
            "id": uuid.uuid4().hex,
            "title": "New conversation",
            "mode": self.mode,
            "cwd": cwd if self.mode == "code" else "",
            "add_dirs": [],
            "permission_mode": prev.get("permission_mode", "auto"),
            "model": prev.get("model", ""),
            "effort": prev.get("effort", ""),
            "session_id": None,
            "history": [],
            "results": [],
            "updated": time.time(),
        }
        self.store.upsert(conv)
        self.refresh_sidebar()
        self.open_conversation(conv["id"])

    def open_conversation(self, local_id):
        conv = self.store.get(local_id)
        if not conv:
            return
        if conv.get("mode") != self.mode:
            self.mode = conv.get("mode", "code")
            self.mode_title.set_label("Chat" if self.mode == "chat" else "Code")
            (self.btn_chat if self.mode == "chat" else self.btn_code).set_active(True)
            self.refresh_sidebar()
        if local_id not in self.pages:
            page = ChatPage(self, conv)
            self.pages[local_id] = page
            self.stack.add_named(page, local_id)
        self.page = self.pages[local_id]
        self.view = "chat"
        for b in self.nav_buttons.values():
            b.remove_css_class("active")
        self.stack.set_visible_child_name(local_id)
        self.composer_area.set_visible(True)
        self.title_menu_btn.set_visible(True)
        self._select_row(local_id)
        self.expand_btn.set_active(False)
        self.update_composer()
        self.refresh_panel()
        self.entry.grab_focus()

    def delete_conversation(self, local_id):
        page = self.pages.pop(local_id, None)
        if page:
            page.stop()
            self.stack.remove(page)
        self.store.delete(local_id)
        was_current = self.page is page or (self.page and self.page.conv["id"] == local_id)
        if was_current:
            self.page = None
        self.refresh_sidebar()
        if was_current:
            convs = [c for c in self.store.items if c.get("mode") == self.mode]
            if convs:
                self.open_conversation(convs[0]["id"])
            else:
                self.new_conversation()

    def refresh_sidebar(self):
        self._sidebar_updating = True
        list_clear(self.listbox)
        for conv in self.store.items:
            if conv.get("mode", "code") != self.mode:
                continue
            if not conv.get("history") and not (self.page and self.page.conv is conv):
                continue
            row = Gtk.ListBoxRow()
            row.cid = conv["id"]
            box = Gtk.Box(spacing=4)
            title = label(conv.get("title") or "Untitled", hexpand=True,
                          ellipsize=Pango.EllipsizeMode.END, width_chars=1, max_width_chars=1)
            title.set_tooltip_text(conv.get("title"))
            box.append(title)
            page = self.pages.get(conv["id"])
            if page and page.busy:
                box.append(Gtk.Spinner(spinning=True))
            mbtn = icon_button("dots", "Options", 16, FG)
            mbtn.add_css_class("rowmenu")
            mbtn.connect("clicked", lambda b, cid=conv["id"]: self._conv_menu(cid, b))
            box.append(mbtn)
            row.set_child(box)
            self.listbox.append(row)
        if self.page and self.view == "chat":
            self._select_row(self.page.conv["id"])
        self._sidebar_updating = False

    def _select_row(self, local_id):
        self._sidebar_updating = True
        if local_id is None:
            self.listbox.unselect_all()
        row = self.listbox.get_first_child()
        while row and local_id:
            if getattr(row, "cid", None) == local_id:
                self.listbox.select_row(row)
                break
            row = row.get_next_sibling()
        self._sidebar_updating = False

    def _on_row_selected(self, _lb, row):
        if self._sidebar_updating or row is None:
            return
        self.open_conversation(row.cid)

    def _conv_menu(self, cid, anchor):
        pop = menu_popover([
            ("pencil", "Rename", lambda: self._rename(cid, anchor)),
            ("folder", "Open folder", lambda: open_path(
                self.local_path((self.store.get(cid) or {}).get("cwd")) or CHAT_DIR)),
            None,
            ("trash", "Delete", lambda: self._confirm_delete(cid)),
        ], anchor)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def _rename(self, cid, anchor):
        conv = self.store.get(cid)
        if not conv:
            return
        pop = Gtk.Popover(has_arrow=False)
        e = Gtk.Entry(text=conv.get("title", ""), width_chars=30)
        e.add_css_class("rename")

        def done(*_):
            t = e.get_text().strip()
            if t:
                conv["title"] = t
                self.store.upsert(conv)
                self.refresh_sidebar()
                self.update_composer()
            pop.popdown()
        e.connect("activate", done)
        pop.set_child(e)
        pop.set_parent(anchor if anchor.get_root() else self.title_lbl)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()
        e.grab_focus()

    def _confirm_delete(self, cid):
        conv = self.store.get(cid)
        alert(self, "Delete this conversation?", (conv or {}).get("title", ""),
              ("Cancel", "Delete"), 0, lambda i: i == 1 and self.delete_conversation(cid))

    # ---- panels --------------------------------------------------------

    def update_composer(self):
        if not self.page:
            return
        conv = self.page.conv
        busy = self.page.busy
        self.send_btn.set_visible(not busy)
        self.stop_btn.set_visible(busy)
        self.ring.set_visible(not busy)
        self.ring_spinner.set_visible(busy)
        self.ring_spinner.set_spinning(busy)
        self.title_lbl.set_label(conv.get("title") or "New conversation")
        code = conv.get("mode") == "code"
        self.perm_btn.set_visible(code)
        for mb in (self.model_btn, self.effort_btn, self.perm_btn):
            val = conv.get(mb.key, "auto" if mb.key == "permission_mode" else "")
            for v, chk in mb.checks.items():
                chk.set_opacity(1 if v == val else 0)
            name = next((o[1] for o in mb.options if o[0] == val), val)
            if mb is self.model_btn:
                seen = conv.get("model_seen") or self.settings.get("last_model")
                if not val:
                    name = pretty_model(seen) or "Model"
                elif seen and seen.lower().find(val) >= 0:
                    name = pretty_model(seen)
                mb.lbl.set_markup(f"{esc(name)}")
            elif mb is self.effort_btn:
                mb.lbl.set_markup(f'<span foreground="{FG_DIM}">'
                                  f'{esc(name if val else "Effort")}</span>')
            else:
                mb.lbl.set_markup(esc(name))
        ctx = conv.get("context") or {}
        if ctx.get("used"):
            self.ring.set_fraction(ctx["used"] / (ctx.get("window") or 200000))
            self.ring.set_tooltip_text(f"Context: {ctx['used']:,} tokens".replace(",", " "))
        else:
            self.ring.set_fraction(0)

    def refresh_panel(self):
        clear(self.panel)
        if not self.page:
            return
        conv = self.page.conv
        code = conv.get("mode") == "code"

        def sect(text, top=6):
            lbl = label(text, "sect")
            lbl.set_margin_top(top)
            lbl.set_margin_bottom(8)
            self.panel.append(lbl)

        def item_row(ic, text, tooltip=None, action=None, dim=False):
            row = Gtk.Box(spacing=12, margin_top=5, margin_bottom=5)
            row.append(icon(ic, 18, FG_DIM if dim else FG))
            lbl = label(text, "title15" if not dim else ("title15", "dim"), hexpand=True,
                        ellipsize=Pango.EllipsizeMode.MIDDLE)
            if tooltip:
                lbl.set_tooltip_text(tooltip)
            row.append(lbl)
            if action:
                row.append(action)
            self.panel.append(row)

        def sep():
            s = separator()
            s.set_margin_top(14)
            s.set_margin_bottom(14)
            self.panel.append(s)

        def link_row(text, value_widget, popover_items):
            b = Gtk.MenuButton()
            b.add_css_class("link-row")
            row = Gtk.Box(spacing=6)
            row.append(label(text, "sect"))
            row.append(icon("chev-right", 14, FG_DIM))
            row.append(Gtk.Box(hexpand=True))
            row.append(value_widget)
            b.set_child(row)
            pop = Gtk.Popover(has_arrow=False)
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6,
                         margin_bottom=6, margin_start=6, margin_end=6)
            for t, d in popover_items:
                vb.append(label(t, "dim" if d else (), wrap=True, max_width_chars=40))
            pop.set_child(vb)
            b.set_popover(pop)
            self.panel.append(b)

        sect("Environment", 0)
        if code:
            gear = icon_button("gear", "Change working folder", 17, FG)
            gear.connect("clicked", lambda *_: self.choose_folder())
            cwd = self.local_path(conv.get("cwd", ""))
            item_row("folder", os.path.basename(cwd.rstrip("/")) or "/", cwd, gear)
            repo = git_repo_name(cwd) if cwd else None
            add = icon_button("plus", "Add a folder to the session", 17, FG)
            add.connect("clicked", lambda *_: self.add_dir())
            item_row("book", repo or "No git repository", cwd, add, dim=not repo)
            for d in conv.get("add_dirs", []):
                rm = icon_button("x", "Remove", 15, FG_DIM)
                rm.connect("clicked", lambda _b, d=d: self._remove_dir(d))
                item_row("folder", short_path(d), d, rm)
        else:
            item_row("cloud", "Chat", "Chat with no tools and no file access")
            item_row("info", "No file access", dim=True)
        sep()

        ctx = conv.get("context") or {}
        used, window = ctx.get("used", 0), ctx.get("window") or 200000
        pct = round(100 * used / window) if used else 0
        val = Gtk.Box(spacing=8)
        val.append(label(f"{pct} %", ("dim", "title15")))
        bar = PillBar()
        bar.set_fraction(used / window if used else 0)
        val.append(bar)
        link_row("Context", val, [
            ("Context window used", False),
            (f"{used:,} / {window:,} tokens", True),
            ("Claude Code compacts it automatically when it fills up.", True)])
        sep()

        conns = conv.get("connectors") or []
        ok = [c for c in conns if c.get("status") == "connected"]
        items = [("MCP servers in this session", False)]
        items += [(f"{c['name']} — {c.get('status')}", True) for c in conns] or [
            ("None. Add one with \"claude mcp add\".", True)]
        link_row("Connectors", label(f"Connected: {len(ok)}", ("dim", "title15")), items)
        sep()

        sect("Results", 0)
        results = conv.get("results") or []
        if not results:
            self.panel.append(label("Files created or edited will show up here.",
                                    ("dim", "small"), wrap=True))
        for r in results[:40]:
            self.panel.append(self._file_button(r["path"]))

    def _file_button(self, path, subtitle=None):
        b = Gtk.Button()
        b.add_css_class("link-row")
        row = Gtk.Box(spacing=12)
        ext = os.path.splitext(path)[1].lower()
        ic = ("image" if ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
              else "code" if ext in (".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".c",
                                     ".cpp", ".h", ".java", ".sh", ".rb", ".php", ".css",
                                     ".html", ".json", ".toml", ".yaml", ".yml")
              else "file")
        exists = os.path.exists(path)
        row.append(icon(ic, 18, FG if exists else FG_DIM))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.append(label(os.path.basename(path), "title15" if exists else ("title15", "dim"),
                         ellipsize=Pango.EllipsizeMode.MIDDLE))
        if subtitle:
            col.append(label(subtitle, ("dim", "small"), ellipsize=Pango.EllipsizeMode.MIDDLE))
        row.append(col)
        b.set_child(row)
        b.set_tooltip_text(path if exists else path + " (not found)")
        b.connect("clicked", lambda *_: open_path(path))
        return b

    # ---- views ---------------------------------------------------------

    def _fill_search(self):
        q = self.search_entry.get_text().strip().lower()
        list_clear(self.search_list)
        for c in self.store.items:
            if not c.get("history"):
                continue
            hay = (c.get("title", "") + " " + " ".join(
                h.get("text", "") for h in c["history"] if "text" in h)).lower()
            if q and q not in hay:
                continue
            row = Gtk.ListBoxRow()
            row.cid = c["id"]
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            col.append(label(c.get("title", ""), "title15", ellipsize=Pango.EllipsizeMode.END))
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(c.get("updated", 0)))
            where = ("Chat" if c.get("mode") == "chat"
                     else short_path(self.local_path(c.get("cwd", ""))))
            col.append(label(f"{where} · {when}", ("dim", "small"),
                             ellipsize=Pango.EllipsizeMode.MIDDLE))
            row.set_child(col)
            self.search_list.append(row)

    def _fill_projects(self):
        list_clear(self.projects_list)
        projects = {}
        for c in self.store.items:
            if c.get("mode") == "code" and c.get("cwd") and c.get("history"):
                p = projects.setdefault(c["cwd"], {"n": 0, "updated": 0})
                p["n"] += 1
                p["updated"] = max(p["updated"], c.get("updated", 0))
        if not projects:
            self.projects_list.append(Gtk.ListBoxRow(child=label(
                "No projects yet. Click \"New project\".", "dim"),
                activatable=False))
        for path, p in sorted(projects.items(), key=lambda kv: -kv[1]["updated"]):
            row = Gtk.ListBoxRow()
            row.path = path
            box = Gtk.Box(spacing=14)
            box.append(icon("folder", 20))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            col.append(label(os.path.basename(path.rstrip("/")) or "/", "title15"))
            col.append(label(f"{short_path(path)} · "
                             f"{plural(p['n'], '1 conversation', 'N conversations')}",
                             ("dim", "small"), ellipsize=Pango.EllipsizeMode.MIDDLE))
            box.append(col)
            box.append(icon("plus", 16, FG_DIM))
            row.set_child(box)
            row.set_tooltip_text("New conversation in this folder")
            self.projects_list.append(row)

    def _fill_artifacts(self):
        list_clear(self.artifacts_list)
        seen = []
        for c in self.store.items:
            for r in c.get("results", []):
                seen.append((r.get("time", 0), r["path"], c.get("title", "")))
        seen.sort(reverse=True)
        done = set()
        for _t, path, title in seen:
            if path in done:
                continue
            done.add(path)
            row = Gtk.ListBoxRow()
            row.path = path
            btn = self._file_button(path, f"{short_path(os.path.dirname(path))} · {title}")
            btn.set_can_target(False)
            row.set_child(btn)
            self.artifacts_list.append(row)
        if not done:
            self.artifacts_list.append(Gtk.ListBoxRow(
                child=label("No files yet.", "dim"), activatable=False))

    def _fill_plugins(self):
        clear(self.plugins_box)
        claude = find_claude()
        if not claude:
            self.plugins_box.append(label("Claude Code is not installed.", "dim"))
            return
        for title, args in (("MCP servers", ["mcp", "list"]),
                            ("Plugins", ["plugin", "list"])):
            self.plugins_box.append(label(title, "sect"))
            tv = Gtk.TextView(editable=False, cursor_visible=False, top_margin=12,
                              bottom_margin=12, left_margin=14, right_margin=14,
                              wrap_mode=Gtk.WrapMode.WORD_CHAR)
            tv.add_css_class("mono")
            tv.get_buffer().set_text("Loading…")
            frame = Gtk.Frame(child=tv)
            frame.add_css_class("codeblock")
            self.plugins_box.append(frame)

            def run(args=args, tv=tv):
                try:
                    out = subprocess.run([claude] + args, capture_output=True, text=True,
                                         timeout=60, stdin=subprocess.DEVNULL)
                    text = (out.stdout + out.stderr).strip() or "(nothing)"
                except (OSError, subprocess.SubprocessError) as e:
                    text = str(e)
                GLib.idle_add(lambda: tv.get_buffer().set_text(text) and False)
            threading.Thread(target=run, daemon=True).start()
        self.plugins_box.append(label(
            "To add more, run \"claude mcp add …\" or \"claude plugin install …\" "
            "in a terminal.", ("dim", "small"), wrap=True))

    # ---- actions -------------------------------------------------------

    def choose_folder(self):
        if not self.page:
            return

        def done(path):
            conv = self.page.conv if self.page else None
            if conv and not conv.get("history") and conv.get("mode") == "code":
                conv["cwd"] = path
                self.store.upsert(conv)
                page = self.pages.pop(conv["id"], None)
                if page:
                    self.stack.remove(page)
                self.open_conversation(conv["id"])
            else:
                self.new_conversation(path)
        pick_folder(self, "Claude's working folder",
                    self.local_path(self.page.conv.get("cwd")), done)

    new_project = choose_folder

    def add_dir(self):
        if not self.page or self.page.conv.get("mode") != "code":
            return

        def done(path):
            if self.page:
                dirs = self.page.conv.setdefault("add_dirs", [])
                if path not in dirs:
                    dirs.append(path)
                self.store.upsert(self.page.conv)
                self.refresh_panel()
        pick_folder(self, "Extra folder Claude can access",
                    self.local_path(self.page.conv.get("cwd")), done)

    def _remove_dir(self, d):
        if self.page and d in self.page.conv.get("add_dirs", []):
            self.page.conv["add_dirs"].remove(d)
            self.store.upsert(self.page.conv)
            self.refresh_panel()

    def attach_file(self):
        cwd = self.local_path(self.page.conv.get("cwd")) if self.page else None

        def done(path):
            if cwd and path.startswith(cwd.rstrip("/") + "/"):
                path = os.path.relpath(path, cwd)
            self.entry.get_buffer().insert_at_cursor(f"@{path} ")
            self.entry.grab_focus()
        pick_file(self, "Mention a file", cwd, done)

    def export_conversation(self):
        if not self.page:
            return
        conv = self.page.conv
        lines = [f"# {conv.get('title', 'Conversation')}", ""]
        for h in conv.get("history", []):
            if h["kind"] == "user":
                lines += ["## Me", "", h["text"], ""]
            elif h["kind"] == "assistant":
                lines += ["## Claude", "", h["text"], ""]
            elif h["kind"] == "tools":
                lines += [f"- `{i.get('detail') or i['name']}`" for i in h["items"]] + [""]
            elif h["kind"] == "info":
                lines += [f"> {h['text']}", ""]

        def done(path):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines))
        name = re.sub(r"[^\w-]+", "-", conv.get("title", "conversation"))[:50] + ".md"
        save_file(self, "Export conversation", name, done)

    def show_shortcuts(self):
        alert(self, "Keyboard shortcuts", (
            "Enter — send\nShift+Enter — new line\nEsc — stop Claude\n"
            "Ctrl+N — new conversation\nCtrl+K — search\n"
            "Ctrl+B — show/hide the sidebar"))

    def show_about(self):
        alert(self, "Claude for Linux", (
            "Unofficial desktop interface for Claude Code.\n"
            "It uses the \"claude\" command installed on your computer.\n\n"
            f"Conversations are stored in {short_path(self.store.dir)}"))

    # ---- storage & sync ------------------------------------------------

    def save_settings(self):
        try:
            write_json(SETTINGS_FILE, self.settings)
        except OSError:
            pass

    def local_path(self, path):
        """Where a project folder (as recorded in a conversation) is on this computer."""
        if not path:
            return path
        return self.settings.get("path_map", {}).get(path, path)

    def locate_project(self, path, then):
        name = os.path.basename(path.rstrip("/")) or path

        def chosen(new):
            mapping = self.settings.setdefault("path_map", {})
            if new == path:
                mapping.pop(path, None)
            else:
                mapping[path] = new
            self.save_settings()
            self.refresh_panel()
            then()

        alert(self, "Project folder not found", (
            f"This conversation works in {path}, which does not exist on this computer.\n\n"
            f"Where is the \"{name}\" project here? The app will remember it."),
            ("Cancel", "Choose folder…"), 0,
            lambda i: i == 1 and pick_folder(self, f"Where is \"{name}\" on this computer?",
                                             os.path.expanduser("~"), chosen))

    def _periodic_reload(self):
        if self.is_active():
            self.sync_reload()
        return True

    def sync_reload(self):
        busy = {cid for cid, p in self.pages.items() if p.busy}
        before = [c["id"] for c in self.store.items]
        changed = self.store.reload(keep=busy)
        if not changed and before == [c["id"] for c in self.store.items]:
            return False
        reopen = None
        for cid in changed:
            page = self.pages.pop(cid, None)
            if page:
                self.stack.remove(page)
                if self.page is page:
                    self.page = None
                    reopen = cid
        self.refresh_sidebar()
        if reopen:
            if self.store.get(reopen):
                self.open_conversation(reopen)
            else:
                convs = [c for c in self.store.items if c.get("mode") == self.mode]
                if convs:
                    self.open_conversation(convs[0]["id"])
                else:
                    self.new_conversation()
        elif self.view != "chat":
            self.show_view(self.view)
        return False

    def choose_sync_folder(self):
        cur = self.store.dir
        body = (f"Conversations are stored in:\n{cur}\n\n"
                "To find them on all your computers, pick a folder kept in sync by a sync "
                "tool (Nextcloud, Syncthing, Dropbox, Google Drive, a network share…), then "
                "pick the same folder in this app on every computer.\n\n"
                "Your current conversations are copied into the new folder.")
        buttons = ["Cancel", "Choose folder…"]
        if os.path.abspath(cur) != os.path.abspath(DEFAULT_DATA_DIR):
            buttons.append("Back to local folder")

        def answer(i):
            if i == 1:
                pick_folder(self, "Folder to store conversations in", os.path.expanduser("~"),
                            self.set_data_dir)
            elif i == 2:
                self.set_data_dir(DEFAULT_DATA_DIR)
        alert(self, "Sync between computers", body, buttons, 0, answer)

    def set_data_dir(self, path):
        if os.path.abspath(path) == os.path.abspath(self.store.dir):
            return
        if any(p.busy for p in self.pages.values()):
            alert(self, "Claude is still working", "Wait for it to finish, then try again.")
            return
        old = self.store
        try:
            for sub in ("conversations", "transcripts"):
                os.makedirs(os.path.join(path, sub), exist_ok=True)
                merge_folder(os.path.join(old.dir, sub), os.path.join(path, sub))
            self.store = SessionStore(path)
        except OSError as e:
            alert(self, "Cannot use this folder", str(e))
            return
        self.settings["data_dir"] = path
        self.save_settings()
        for page in list(self.pages.values()):
            self.stack.remove(page)
        self.pages.clear()
        self.page = None
        self.refresh_sidebar()
        convs = [c for c in self.store.items if c.get("mode") == self.mode]
        if convs:
            self.open_conversation(convs[0]["id"])
        else:
            self.new_conversation()
        alert(self, "Sync folder set", (
            f"Conversations are now stored in {path}.\n\n"
            "On your other computers, choose this same folder in More → Sync between "
            "computers."))

    def _load_account(self):
        claude = find_claude()
        if not claude:
            return

        def run():
            try:
                out = subprocess.run([claude, "auth", "status"], capture_output=True,
                                     text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
                data = json.loads(out)
            except (OSError, ValueError, subprocess.SubprocessError):
                return
            GLib.idle_add(self._on_account, data)
        threading.Thread(target=run, daemon=True).start()

    def _on_account(self, data):
        self.account = data if isinstance(data, dict) else {}
        plan = (self.account.get("subscriptionType") or self.account.get("plan")
                or self.account.get("organizationName"))
        if plan:
            self._set_account_label(str(plan).capitalize())
        elif not self.account.get("loggedIn", True):
            self._set_account_label("Signed out")
        return False

    def _show_account(self):
        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6,
                     margin_bottom=6, margin_start=8, margin_end=8)
        a = self.account
        vb.append(label(self.user_name, "sect"))
        if a.get("email"):
            vb.append(label(a["email"], ("dim", "small")))
        state = "Signed in" if a.get("loggedIn") else (
            "Signed out — run \"claude\" in a terminal" if a else "Unknown status")
        vb.append(label(state, ("dim", "small")))
        if a.get("authMethod"):
            vb.append(label(f"Method: {a['authMethod']}", ("dim", "small")))
        claude = find_claude()
        vb.append(label(f"Command: {claude or 'not found'}", ("dim", "small"),
                        ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=40))
        vb.append(label(f"Conversations: {short_path(self.store.dir)}", ("dim", "small"),
                        ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=40))
        self.account_pop.set_child(vb)
        self.account_pop.popup()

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
        self.refresh_sidebar()

    def _warn_no_claude(self):
        alert(self, "Claude Code not found", (
            "This app uses the \"claude\" command.\n"
            "Install it, then sign in once from a terminal:\n\n"
            "curl -fsSL https://claude.ai/install.sh | bash\nclaude"))
        return False


class ClaudeApp(Adw.Application):
    def __init__(self):
        flags = getattr(Gio.ApplicationFlags, "DEFAULT_FLAGS", Gio.ApplicationFlags.FLAGS_NONE)
        super().__init__(application_id=APP_ID, flags=flags)

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        Gtk.Window.set_default_icon_name(APP_ID)
        provider = Gtk.CssProvider()
        if hasattr(provider, "load_from_string"):  # GTK >= 4.12
            provider.load_from_string(CSS)
        else:
            try:
                provider.load_from_data(CSS.encode())
            except TypeError:  # GTK 4.10 signature
                provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)

    def do_activate(self):
        win = self.get_active_window() or MainWindow(self)
        win.present()


if __name__ == "__main__":
    sys.exit(ClaudeApp().run(sys.argv))
