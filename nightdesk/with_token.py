"""Start Claude Code with the owner's long-lived token, read from a file inside the new process.

    python3 -I with_token.py TOKEN_FILE -- claude ARGS...

Nightdesk starts sessions through tmux, and anything passed to tmux is on a command line, which
every process listing shows. So the token is never passed: this script runs first in the session's
own process, reads the file, puts the token in CLAUDE_CODE_OAUTH_TOKEN and replaces itself with
Claude Code (same process id and start time, so the session's proof is unchanged).

The file must be a regular file, not a link, owned by this user, readable by no one else, and hold
one token. Otherwise the session starts without it and says why in one line, never with the token.
Standard library only; read only; nothing is written, logged or refreshed.
"""
import os
import re
import stat
import sys

VAR = "CLAUDE_CODE_OAUTH_TOKEN"
SHAPE = re.compile(r"^[A-Za-z0-9._~+/=-]{20,2048}$")


def read_token(path):
    """(token, None) or (None, reason). The reason never contains any of the file's bytes."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None, "there is no token file"
    except OSError as e:
        return None, "the token file cannot be opened (%s)" % (e.strerror or "error")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "the token file is not a regular file"
        if st.st_uid != os.getuid():
            return None, "the token file belongs to another user"
        if st.st_mode & 0o077:
            return None, "the token file can be read by others (it must be mode 600)"
        if st.st_size > 4096:
            return None, "the token file is too large to be one token"
        raw = os.read(fd, 4097)
    finally:
        os.close(fd)
    try:
        text = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None, "the token file holds something other than one token"
    if not SHAPE.match(text):
        return None, "the token file holds something other than one token"
    return text, None


def main(argv):
    if len(argv) < 4 or argv[2] != "--":
        sys.stderr.write("usage: with_token.py TOKEN_FILE -- COMMAND [ARGS...]\n")
        return 2
    path, cmd = argv[1], argv[3:]
    token, why = read_token(path)
    env = dict(os.environ)
    if token:
        env[VAR] = token
    else:
        sys.stderr.write("Nightdesk: starting without the long-lived Claude token: %s.\n" % why)
    try:
        os.execvpe(cmd[0], cmd, env)
    except OSError as e:
        sys.stderr.write("Nightdesk: could not start %s (%s).\n" % (os.path.basename(cmd[0]), e.strerror or "error"))
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv))
