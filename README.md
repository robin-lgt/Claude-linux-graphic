# Claude GUI (Linux / GTK4)

A desktop interface for Claude Code on Linux. It runs the `claude` command in
the background, so it uses your existing login (subscription or API key).

Unofficial project, not affiliated with Anthropic.

![Screenshot](capture.png)

## Install

```bash
./install.sh
```

The script installs the system packages it needs, then adds **Claude** to your
applications menu and a `claude-gui` command. It knows these package managers:

| Distribution | Package manager |
|---|---|
| Fedora, RHEL, CentOS Stream, Nobara… | `dnf` |
| Debian 12+, Ubuntu 22.04+, Linux Mint, Pop!_OS, elementary… | `apt` |
| Arch, Manjaro, EndeavourOS… | `pacman` |
| openSUSE Tumbleweed / Leap | `zypper` |
| Alpine, postmarketOS | `apk` |
| Void | `xbps` |

On another distribution, install these yourself, then run `./install.sh --no-deps`:
GTK 4.6 or newer, libadwaita 1.0 or newer, PyGObject with cairo support, and the
librsvg loader for gdk-pixbuf. The Inter and Noto Serif fonts are optional.

You can also run the app without installing it: `python3 claude_gui.py`.

Requirement: Claude Code installed and signed in once (run `claude` in a terminal).

To remove the app (your conversations are kept): `./install.sh --uninstall`

## Usage

- **Chat / Code** (buttons at the top of the sidebar): "Code" gives Claude access
  to the project folder and its tools; "Chat" is a plain conversation with no tools.
- **New, Search, Projects, Artifacts, Plugins, More**: new conversation, search through
  history, recent folders, files created by Claude, installed MCP servers and plugins,
  options menu.
- **Right panel**: working folder (gear to change it, "+" to give access to an extra
  folder), git repository, context usage, MCP connectors, and the files created or
  edited in the conversation.
- **Below the input box**: model, effort level and permission mode.
  In "Ask" mode, Claude cannot edit files or run commands that are not already
  allowed; the app tells you, you switch the mode and ask again.
- Enter = send, Shift+Enter = new line, Esc = stop, Ctrl+N = new conversation,
  Ctrl+K = search, Ctrl+B = hide the sidebar.

## Conversations and syncing between computers

Every conversation is saved, and you can pick it up again later: the app shows the
whole history and Claude remembers it.

By default they are stored on this computer, in `~/.local/share/claude-gui`:

- `conversations/` — one file per conversation, as shown in the app;
- `transcripts/` — a copy of Claude Code's own record of each session, which
  Claude needs to remember the conversation.

**To use them on several computers**, open **More → Sync between computers** and pick
a folder that a sync tool keeps up to date (Nextcloud, Syncthing, Dropbox,
Google Drive, a network share…). Do the same on each computer with the same folder.
Your existing conversations are copied into it.

- If a project folder is not at the same place on the other computer, the app asks
  where it is the first time and remembers the answer on that computer.
- The app picks up changes from the other computers when its window gets the focus,
  and every 30 seconds.
- Don't continue the same conversation on two computers at the same time: the last
  one saved wins.
- The app does not sync your project files themselves: use git or your sync tool
  for those.

Settings that only concern one computer (sync folder, where projects are) live in
`~/.config/claude-gui/settings.json`.
