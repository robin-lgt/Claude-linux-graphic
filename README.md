# Claude GUI (Fedora / GTK4)

Interface graphique pour Claude Code. Elle pilote la commande `claude` en
arrière-plan, donc elle utilise ta connexion existante (abonnement ou clé API).

## Installation

```bash
./install.sh
```

Prérequis : Claude Code installé et connecté une fois (`claude` dans un terminal).

## Utilisation

- **Dossier** (en haut à gauche) : le projet dans lequel Claude travaille.
  Il se fige après le premier message de la conversation.
- **Modèle** et **mode de permission** : en haut à droite.
  En mode « Demander », Claude ne peut pas modifier de fichiers ni lancer de
  commandes non autorisées ; l'app te le signale, tu changes le mode et tu redemandes.
- Entrée = envoyer, Maj+Entrée = nouvelle ligne, Échap = arrêter, Ctrl+N = nouvelle conversation.
- Les conversations sont sauvegardées dans `~/.config/claude-gui/sessions.json`
  et reprennent là où elles en étaient.

## Désinstallation

```bash
rm -rf ~/.local/share/claude-gui ~/.local/bin/claude-gui ~/.local/share/applications/io.github.claudegui.ClaudeGui.desktop ~/.config/claude-gui
```
