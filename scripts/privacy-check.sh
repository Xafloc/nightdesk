#!/bin/sh
# Refuse to commit personal data: home paths, this machine's name, tailnet names, tokens.
# Usage: scripts/privacy-check.sh            (checks tracked and staged files)
set -u
cd "$(dirname "$0")/.."
files=$(git ls-files --cached --others --exclude-standard 2>/dev/null | grep -v '^scripts/privacy-check.sh$')
[ -z "$files" ] && exit 0
user=$(id -un); host=$(hostname)
pattern="/home/[a-z0-9_-]+/|/Users/[A-Za-z0-9_-]+/|[a-z0-9-]+\\.[a-z0-9-]+\\.ts\\.net|sk-ant-[A-Za-z0-9_-]{8,}|session_01[A-Za-z0-9]{10,}"
# This machine's own user and host names: only on the owner's machine. On CI they are a build
# account ("runner") and a throwaway host, which say nothing about the owner and match words.
if [ -z "${CI:-}" ]; then
  pattern="$pattern|\\b${host}\\b"
  [ "$user" != "root" ] && pattern="$pattern|\\b${user}\\b"
fi
# shellcheck disable=SC2086
hits=$(grep -nEI -- "$pattern" $files 2>/dev/null | grep -vE '/home/x/|<machine>\.<tailnet>\.ts\.net|box\.tailnet-example\.ts\.net')
if [ -n "$hits" ]; then
  echo "privacy-check: possible personal data:"; echo "$hits"; exit 1
fi
echo "privacy-check: clean"
