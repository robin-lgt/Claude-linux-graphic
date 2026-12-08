#!/usr/bin/env bash
# Installe Claude GUI pour l'utilisateur courant (Fedora).
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "→ Dépendances (GTK4, libadwaita, PyGObject)…"
sudo dnf install -y python3-gobject gtk4 libadwaita

echo "→ Copie de l'application…"
install -Dm755 "$DIR/claude_gui.py" "$HOME/.local/share/claude-gui/claude_gui.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$HOME/.local/share/claude-gui/claude_gui.py" "$HOME/.local/bin/claude-gui"

echo "→ Raccourci dans le menu des applications…"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/io.github.claudegui.ClaudeGui.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Claude
Comment=Interface graphique pour Claude Code
Exec=/usr/bin/python3 $HOME/.local/share/claude-gui/claude_gui.py
Icon=user-available-symbolic
Terminal=false
Categories=Development;Utility;
StartupWMClass=io.github.claudegui.ClaudeGui
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

if ! command -v claude >/dev/null && [ ! -x "$HOME/.local/bin/claude" ]; then
  echo
  echo "⚠ Claude Code n'est pas installé. Fais :"
  echo "    curl -fsSL https://claude.ai/install.sh | bash"
  echo "    claude        # une seule fois, pour te connecter"
fi
echo
echo "✔ Installé. Cherche « Claude » dans le menu, ou lance : claude-gui"
