# Contributing

Nightdesk is meant to be readable in an afternoon. Please keep it that way.

## Setup

```sh
./install.sh            # virtual environment plus tests
.venv/bin/python -m unittest discover -s tests -t .
```

Run a private copy without touching your real data:

```sh
NIGHTDESK_DATA=/tmp/nd-data NIGHTDESK_CONFIG=/tmp/nd-config .venv/bin/nd serve --port 4748
```

## Rules

- **Read [SPEC.md](SPEC.md) first.** Each concept has one source of truth; the table there says
  where. If a change needs a second copy of a list, the design is wrong.
- **Hooks** (`hooks/`) use the standard library only, import nothing from `nightdesk`, print
  nothing on stdout unless that is the feature, and always exit 0.
- **Unknown is unknown.** Return `None` and draw a dash. Never 0, never a guess.
- **Status changes happen in `nightdesk/ledger.py`** and nowhere else.
- **Ending a process requires proof** that it is the one you mean (pid, start time and
  executable). Refuse with a plain sentence when you cannot prove it.
- **No shell ever parses user text.** Pass argv lists; put prompts in files.
- **Tests never touch a real session.** Use the temp folders in `tests/util.py`, a throwaway
  tmux socket, and `sleep` as the stand-in for an agent. Browser checks must block every
  non-GET request.
- **The page is one file with no build step.** Put data in the DOM with `textContent`.
- **Nothing personal in the repository:** no home paths, hostnames, tokens or transcripts. Run
  `scripts/privacy-check.sh` before you commit.

## Adding another agent CLI

One table in `agents.toml`, one module in `nightdesk/adapters/` with the same methods as
`claude.py`, and a hook installer for that CLI's settings format. If it needs an edit anywhere
else, open an issue: that is a design bug.

## Reporting what you verified

`WORKLOG.md` marks each claim **Verified** (you ran it and saw it) or **Assumed**. Keep doing
that in pull requests.
