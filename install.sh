#!/bin/sh
# Nightdesk installer. Safe to run again.
#   ./install.sh             virtual environment, dependencies, tests
#   ./install.sh --service   also install and start the systemd user service
set -eu
cd "$(dirname "$0")"
REPO=$(pwd)

# Linux only for now (WSL2 is Linux). The same words as nightdesk/platforms.py; plan: docs/PLATFORMS.md.
case "$(uname -s)" in
  Linux) ;;
  Darwin)
    echo "Nightdesk runs on Linux for now, and this is macOS. macOS support is planned. Until then,"
    echo "run it on a Linux machine or VM and open the page from your Mac. Plan: docs/PLATFORMS.md."
    exit 1 ;;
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
need tmux "Install tmux with your package manager."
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
  exit 0
fi

cat <<MSG

Installed. Next:
  .venv/bin/nd passwd            set the passphrase for the page
  .venv/bin/nd hooks install     shows the change to Claude Code's settings, then asks
  ./install.sh --service         start at boot
  .venv/bin/nd doctor            check everything
MSG
