#!/bin/sh
# launchd starts agents with a bare environment. Load the PATH saved by `nd env capture`
# (KEY=VALUE lines, # comments) and run the command given. The macOS stand-in for systemd's
# EnvironmentFile=.
env_file="$1"; shift
if [ -f "$env_file" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|\#*) ;; *=*) export "$line" ;; esac
  done < "$env_file"
fi
exec "$@"
