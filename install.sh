#!/bin/sh
# Nightdesk installer. Safe to run again.
#   ./install.sh             virtual environment, dependencies, tests
#   ./install.sh --service   also install and start the boot service (systemd on Linux, launchd on macOS)
set -eu
cd "$(dirname "$0")"
REPO=$(pwd)

# Linux (WSL2 is Linux) and macOS. The same words as nightdesk/platforms.py; plan: docs/PLATFORMS.md.
OS=$(uname -s)
case "$OS" in
  Linux|Darwin) ;;
  MINGW*|MSYS*|CYGWIN*)
    echo "Nightdesk runs on Linux for now, and this is Windows. Install WSL2 (wsl --install in an"
    echo "administrator terminal), then install Claude Code and Nightdesk inside it. Plan: docs/PLATFORMS.md."
    exit 1 ;;
  *)
    echo "Nightdesk runs on Linux for now. Run it on a Linux machine or VM. Plan: docs/PLATFORMS.md."
    exit 1 ;;
esac

need() { command -v "$1" >/dev/null 2>&1 || { echo "Missing: $1. $2"; exit 1; }; }
need python3 "Install Python 3.11 or newer."
if [ "$OS" = Darwin ]; then
  need tmux "Install tmux with Homebrew: brew install tmux."
else
  need tmux "Install tmux with your package manager."
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Python 3.11 or newer is needed."; exit 1; }
command -v claude >/dev/null 2>&1 || echo "Note: the 'claude' command is not on PATH yet."

if command -v uv >/dev/null 2>&1; then
  [ -d .venv ] || uv venv .venv -q
  uv pip install -q --python .venv/bin/python -e '.[dev]'
else
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/pip install -q -e '.[dev]'
fi

echo "Running tests..."
.venv/bin/python -W ignore -m unittest discover -s tests -t . 2>&1 | tail -3

# The chief of staff (owner, item 521): offered once at the end of --service, after the tmux service is up. Asked
# only at a terminal (CI and scripts never wait on it) and only while there is no chief desk; Enter means yes.
# Calling it starts a Claude Code session, so it is never done without this answer.
offer_chief() {
  .venv/bin/nd desk chief --has 2>/dev/null && return 0
  later="Later: .venv/bin/nd desk chief --install, or Call the chief on the page's Chief tab."
  if [ ! -t 0 ] || [ ! -t 1 ]; then echo "$later"; return 0; fi
  command -v claude >/dev/null 2>&1 || { echo "The chief needs the 'claude' command on PATH. $later"; return 0; }
  printf "Install the chief of staff and call it to its desk now? It keeps your whiteboard and runs as a Claude Code session on your plan. [Y/n] "
  answer=n; read -r answer || answer=n
  case "$answer" in
    ""|y|Y|yes|Yes|YES)
      if .venv/bin/nd desk chief --install; then
        echo "If Claude Code asks to trust the chief's folder, answer on its card on the page (Now tab)."
      else
        echo "$later"
      fi ;;
    *) echo "$later" ;;
  esac
}

if [ "${1:-}" = "--service" ] && [ "$OS" = Darwin ]; then
  # launchd agents, the macOS twins of the systemd units below.
  agents="$HOME/Library/LaunchAgents"
  mkdir -p "$agents"
  config_dir="${NIGHTDESK_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/nightdesk}"
  logs="${NIGHTDESK_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/nightdesk}/logs"
  mkdir -p "$logs"
  .venv/bin/nd env capture
  for label in com.nightdesk.tmux com.nightdesk.server; do
    sed -e "s|@REPO@|$REPO|g" -e "s|@CONFIG@|$config_dir|g" -e "s|@LOGS@|$logs|g" \
      "packaging/macos/$label.plist" > "$agents/$label.plist"
    if launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1; then
      # Already loaded. Never reload the tmux job: it holds the sessions. The server is reloaded
      # so a changed plist takes effect.
      if [ "$label" = com.nightdesk.server ]; then
        launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
        launchctl bootstrap "gui/$(id -u)" "$agents/$label.plist"
      fi
    else
      launchctl bootstrap "gui/$(id -u)" "$agents/$label.plist"
    fi
  done
  echo "Service started. It starts again when you log in. Logs: $logs"
  echo "Restart: launchctl kickstart -k gui/$(id -u)/com.nightdesk.server"
  offer_chief
  exit 0
fi

if [ "${1:-}" = "--service" ]; then
  if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null && ! command -v systemctl >/dev/null 2>&1; then
    echo "WSL2 without systemd: add 'systemd=true' under [boot] in /etc/wsl.conf, run 'wsl --shutdown' from Windows, then try again."
    exit 1
  fi
  need systemctl "The boot service needs systemd. Run '.venv/bin/nd serve' another way."
  unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  mkdir -p "$unit_dir"
  config_dir="${NIGHTDESK_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/nightdesk}"
  # systemd starts services with a bare PATH; sessions need the one this shell has.
  .venv/bin/nd env capture
  for unit in nightdesk-tmux.service nightdesk.service; do
    sed -e "s|@REPO@|$REPO|g" -e "s|@CONFIG@|$config_dir|g" "packaging/$unit" > "$unit_dir/$unit"
  done
  systemctl --user daemon-reload
  systemctl --user enable --now nightdesk-tmux.service
  systemctl --user enable nightdesk.service
  systemctl --user restart nightdesk.service
  echo "Service started. Logs: journalctl --user -u nightdesk -f"
  if command -v loginctl >/dev/null 2>&1 && [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != "yes" ]; then
    echo "To start at boot without logging in, run: sudo loginctl enable-linger $(id -un)"
  fi
  offer_chief
  exit 0
fi

cat <<MSG

Installed. Next:
  .venv/bin/nd passwd            set the passphrase for the page
  .venv/bin/nd hooks install     shows the change to Claude Code's settings, then asks
  ./install.sh --service         start at boot; then offers to call the chief of staff
  .venv/bin/nd doctor            check everything
MSG
