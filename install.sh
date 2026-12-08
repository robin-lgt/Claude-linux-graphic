#!/usr/bin/env bash
# Installs Claude GUI for the current user (Fedora).
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "→ Dependencies (GTK4, libadwaita, PyGObject, fonts)…"
sudo dnf install -y python3-gobject python3-cairo gtk4 libadwaita librsvg2 \
  rsms-inter-fonts google-noto-serif-fonts

echo "→ Copying the app…"
install -Dm755 "$DIR/claude_gui.py" "$HOME/.local/share/claude-gui/claude_gui.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$HOME/.local/share/claude-gui/claude_gui.py" "$HOME/.local/bin/claude-gui"

echo "→ Adding a launcher to the applications menu…"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/io.github.claudegui.ClaudeGui.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Claude
Comment=Desktop interface for Claude Code
Exec=/usr/bin/python3 $HOME/.local/share/claude-gui/claude_gui.py
Icon=user-available-symbolic
Terminal=false
Categories=Development;Utility;
StartupWMClass=io.github.claudegui.ClaudeGui
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

if ! command -v claude >/dev/null && [ ! -x "$HOME/.local/bin/claude" ]; then
  echo
  echo "⚠ Claude Code is not installed. Run:"
  echo "    curl -fsSL https://claude.ai/install.sh | bash"
  echo "    claude        # once, to sign in"
fi
echo
echo "✔ Installed. Look for \"Claude\" in your applications menu, or run: claude-gui"
