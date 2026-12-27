"""Start a session with its first prompt read from a file, so the prompt is never on tmux's command line.

tmux caps the command it is given (about 16 KB), and a session's own rules (`--disallowedTools`) already take part of
that; a long prompt beside them would not start. `control.launch` writes the prompt to `<data>/launches/<token>.prompt.txt`
(the record of what was asked) and puts a marker in its place; this replaces the marker with the file's text and execs
the command, so the session keeps this process's pid and start time (proof still holds).

    python3 -I with_prompt.py PROMPT_FILE -- COMMAND ARGS... (one ARG is MARK)

Standard library only, run with -I: it never imports Nightdesk.
"""
import os
import sys

MARK = "@nightdesk-prompt-from-file"


def main(argv: list[str]) -> None:
    if len(argv) < 4 or argv[2] != "--":
        sys.exit("usage: with_prompt.py PROMPT_FILE -- COMMAND ARGS...")
    path, cmd = argv[1], argv[3:]
    try:
        with open(path, encoding="utf-8") as f:
            prompt = f.read()
    except OSError as e:
        sys.exit(f"Nightdesk could not read this session's first prompt ({type(e).__name__}); start it again.")
    cmd = [prompt if a == MARK else a for a in cmd]
    try:
        os.execvp(cmd[0], cmd)
    except OSError as e:                  # in the pane, where the owner sees it (launch checks the size first)
        sys.exit(f"Nightdesk could not start this session: {e.strerror or type(e).__name__}"
                 + (" (the first prompt is too long for one argument; put the long part in a file)."
                    if e.errno == 7 else "."))


if __name__ == "__main__":
    main(sys.argv)
