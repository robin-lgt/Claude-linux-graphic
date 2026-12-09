#!/usr/bin/env bash
# Installs Claude GUI for the current user.
# Works on Fedora/RHEL, Debian/Ubuntu/Mint/Pop!_OS, Arch/Manjaro, openSUSE,
# Alpine and Void. On other distros, install the packages listed in the README
# yourself, then run:  ./install.sh --no-deps
#
#   ./install.sh              install (asks for your password to install packages)
#   ./install.sh --no-deps    install without touching system packages
#   ./install.sh --uninstall  remove the app (your conversations are kept)
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
APP_ID="io.github.claudegui.ClaudeGui"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN="$HOME/.local/bin"

say()  { printf '\033[1m→ %s\033[0m\n' "$*"; }
warn() { printf '\033[33m⚠ %s\033[0m\n' "$*"; }

if [ "${1:-}" = "--uninstall" ]; then
  rm -rf "$SHARE/claude-gui/app" "$BIN/claude-gui" \
         "$SHARE/applications/$APP_ID.desktop" \
         "$SHARE/icons/hicolor/scalable/apps/$APP_ID.svg"
  echo "✔ Uninstalled. Your conversations are still in $SHARE/claude-gui"
  echo "  (or in your sync folder); delete them by hand if you want."
  exit 0
fi

# Running the whole script with sudo would install for root, not for you.
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
  warn "Don't run this script with sudo: run ./install.sh as yourself."
  warn "It asks for your password itself when it installs packages."
  exit 1
fi

# --- system packages -------------------------------------------------------
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null; then SUDO="sudo"
  elif command -v doas >/dev/null; then SUDO="doas"
  fi
fi

install_pkgs() {  # $1 = install command, then core packages ; fonts after "--"
  local cmd="$1"; shift
  local core=() fonts=() target=core
  for p in "$@"; do
    if [ "$p" = "--" ]; then target=fonts; continue; fi
    if [ $target = core ]; then core+=("$p"); else fonts+=("$p"); fi
  done
  # shellcheck disable=SC2086
  $SUDO $cmd "${core[@]}" || {
    warn "Installing everything at once failed, trying one package at a time…"
    for p in "${core[@]}"; do $SUDO $cmd "$p" || warn "Could not install $p"; done
  }
  for p in "${fonts[@]}"; do  # fonts are optional
    $SUDO $cmd "$p" >/dev/null 2>&1 || warn "Optional font package $p not available"
  done
}

if [ "${1:-}" != "--no-deps" ]; then
  say "Installing GTK 4, libadwaita and Python bindings…"
  if command -v dnf >/dev/null; then
    install_pkgs "dnf install -y" python3-gobject python3-cairo gtk4 libadwaita librsvg2 \
      -- rsms-inter-fonts google-noto-serif-fonts
  elif command -v apt-get >/dev/null; then
    $SUDO apt-get update -q || true
    install_pkgs "apt-get install -y" python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 \
      librsvg2-common -- fonts-inter fonts-noto-core
  elif command -v pacman >/dev/null; then
    install_pkgs "pacman -S --needed --noconfirm" python-gobject python-cairo gtk4 libadwaita \
      librsvg -- inter-font noto-fonts
  elif command -v zypper >/dev/null; then
    install_pkgs "zypper --non-interactive install" python3-gobject python3-gobject-cairo \
      typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 gdk-pixbuf-loader-rsvg \
      -- google-inter-fonts google-noto-serif-fonts
  elif command -v apk >/dev/null; then
    install_pkgs "apk add" py3-gobject3 py3-cairo gtk4.0 libadwaita librsvg \
      -- font-inter font-noto
  elif command -v xbps-install >/dev/null; then
    install_pkgs "xbps-install -y" python3-gobject python3-cairo gtk4 libadwaita librsvg \
      -- noto-fonts-ttf
  else
    warn "Unknown package manager. Install GTK 4 (>= 4.6), libadwaita (>= 1.0),"
    warn "PyGObject with cairo support and an SVG loader for gdk-pixbuf (librsvg),"
    warn "then run: ./install.sh --no-deps"
  fi
fi

# --- find a Python that can load GTK 4 -------------------------------------
CHECK='import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1")
from gi.repository import Gtk, Adw; import cairo
v=(Gtk.get_major_version(), Gtk.get_minor_version()); print("%d.%d" % v)
raise SystemExit(0 if v >= (4, 6) else 3)'
PY=""
for cand in /usr/bin/python3 "$(command -v python3 || true)" /usr/bin/python3.[0-9]* \
            /usr/local/bin/python3; do
  [ -n "$cand" ] && [ -x "$cand" ] || continue
  if GTKV=$("$cand" -c "$CHECK" 2>/dev/null); then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  warn "No Python found that can load GTK 4 >= 4.6 and libadwaita."
  warn "Install the packages listed in the README, then run ./install.sh --no-deps"
  exit 1
fi
say "Using $PY (GTK $GTKV)"

# --- install the app -------------------------------------------------------
say "Copying the app…"
install -Dm644 "$DIR/claude_gui.py" "$SHARE/claude-gui/app/claude_gui.py"
# another program run with sudo may have left these folders owned by root
for d in "$SHARE/icons" "$SHARE/applications" "$BIN"; do
  if [ -e "$d" ] && [ ! -w "$d" ]; then
    warn "$d belongs to $(stat -c %U "$d"), not to you. Fix it with:"
    warn "    sudo chown -R $(id -un): $d"
  fi
done
install -Dm644 "$DIR/data/$APP_ID.svg" "$SHARE/icons/hicolor/scalable/apps/$APP_ID.svg" \
  2>/dev/null || warn "Could not install the app icon (the app still works)"
mkdir -p "$BIN"
# earlier versions used a symlink here and kept the script in $SHARE/claude-gui
rm -f "$BIN/claude-gui" "$SHARE/claude-gui/claude_gui.py"
cat > "$BIN/claude-gui" <<LAUNCH
#!/bin/sh
# Apps started from the menu don't always get the PATH of your shell.
PATH="\$HOME/.local/bin:\$HOME/.npm-global/bin:\$HOME/.volta/bin:\$HOME/bin:\$PATH"
export PATH
exec "$PY" "$SHARE/claude-gui/app/claude_gui.py" "\$@"
LAUNCH
chmod +x "$BIN/claude-gui"

say "Adding a launcher to the applications menu…"
mkdir -p "$SHARE/applications"
cat > "$SHARE/applications/$APP_ID.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Claude
GenericName=AI assistant
Comment=Desktop interface for Claude Code
Exec=$BIN/claude-gui
Icon=$APP_ID
Terminal=false
Categories=Development;Utility;
Keywords=AI;assistant;chat;code;
StartupWMClass=$APP_ID
StartupNotify=true
DESK
command -v update-desktop-database >/dev/null && \
  update-desktop-database "$SHARE/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && \
  gtk-update-icon-cache -qtf "$SHARE/icons/hicolor" 2>/dev/null || true

if ! command -v claude >/dev/null && [ ! -x "$HOME/.local/bin/claude" ]; then
  echo
  warn "Claude Code is not installed. Run:"
  echo "    curl -fsSL https://claude.ai/install.sh | bash"
  echo "    claude        # once, to sign in"
fi
echo
echo "✔ Installed. Look for \"Claude\" in your applications menu, or run: claude-gui"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "  ($BIN is not in your PATH: use $BIN/claude-gui)";; esac
