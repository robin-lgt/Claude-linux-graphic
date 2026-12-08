# Claude GUI (Linux / GTK4)

A desktop interface for Claude Code on Linux. It runs the `claude` command in
the background, so it uses your existing login (subscription or API key).

Unofficial project, not affiliated with Anthropic.

![Screenshot](capture.png)

## Install (Fedora)

```bash
./install.sh
```

Requirement: Claude Code installed and signed in once (run `claude` in a terminal).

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
- Conversations are saved in `~/.config/claude-gui/sessions.json` and resume where
  they left off.

## Uninstall

```bash
rm -rf ~/.local/share/claude-gui ~/.local/bin/claude-gui ~/.local/share/applications/io.github.claudegui.ClaudeGui.desktop ~/.config/claude-gui
```
