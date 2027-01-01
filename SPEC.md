# Nightdesk specification

Status: **built.** All seven phases below work and are used daily; the release is the version in `pyproject.toml`
and the newest `v*` tag. This file is the design; [README.md](README.md) says how to install it, and
[CHANGELOG.md](CHANGELOG.md) what changed in each release.

Nightdesk is a self-hosted home for Claude Code agents. It runs on one always-on Linux machine or Mac
(see [docs/PLATFORMS.md](docs/PLATFORMS.md)), keeps every session inside tmux, and serves a web front end for
desktop and phone: a complete record of every session, a way to talk to any of them, and one short list of
decisions prepared by a chief-of-staff agent.

Inspired by the "NUMA board" by Ai Field Notes and his published build guide. Nightdesk's code,
names and docs are written from scratch.

This file describes the product. It holds no personal data; everything specific to one
installation lives in that installation's config and data folders.

## 1. Principles

1. **Take away something to type; do not add a place to look.** Every feature is judged on this.
2. **Agents report to the board. The board does not scrape agents.**
3. **One source of truth per concept** (table in section 4).
4. **Unknown is shown as unknown**, never as zero or a guess.
5. **Hooks can never block or break a session**, even with the server down.
6. **Nothing burns tokens unseen.** Every session has a name on the board and a way to end it.
7. **The board works without the chief.** The chief layer sits on top of a board that is already
   useful alone.

## 2. Shape

```
Claude Code session (in tmux)
   │ hooks + status line command: stdlib-only Python, write one file, exit
   ▼
<data>/inbox/<event_id>.json          (write .tmp, rename)
   ▼
nightdesk server (one process, 127.0.0.1 only)
   ├─ inbox drain (2 s)        → SQLite, the only writer
   ├─ liveness poll (5 s)      → tmux panes, /proc start times, Claude's own status files
   ├─ transcript import        → at start, then every 15 min
   ├─ clock (60 s)             → routines, parked items, night queue, standing sessions
   ├─ HTTP API + WebSocket     → the page, the in-page terminal
   └─ local CLI `nd`           → how sessions talk to the board
   ▼
tailscale serve (HTTPS, tailnet only) → desktop browser / installed phone app
```

### Stack

- **Python 3.11+**, Starlette and uvicorn. No other runtime dependencies beyond their own.
- **SQLite** in WAL mode with FTS5 for search.
- **One HTML page**, plain JavaScript and CSS, no build step, served fresh from disk.
  xterm.js is vendored as static files so the page works offline.
- **Hooks**: standard library only, no imports from the server package.

Reason: a contributor can read it in an afternoon, and every change is an edit and a reload.

### The in-page terminal

Each Claude session runs in **its own tmux session** on a dedicated tmux socket
(`tmux -L nightdesk`), so Nightdesk never touches a user's other tmux work and each viewer can
have its own window size. To show a terminal, the server opens a pty, runs
`tmux -L nightdesk attach -t <name>` in it, and relays bytes over an authenticated WebSocket to
xterm.js. Closing the tab ends only the attach client. A read-only attach mode is offered.

### Paths

| What | Where |
|---|---|
| Code | the repository |
| Config | `$XDG_CONFIG_HOME/nightdesk/` (default `~/.config/nightdesk/`) |
| Data | `$XDG_DATA_HOME/nightdesk/` (default `~/.local/share/nightdesk/`) |

The data folder holds `nightdesk.sqlite`, `inbox/`, `processed/`, `mail/`, `launches/`, `logs/`
and `backups/`. It must not be inside a synced folder; the installer checks and refuses.

## 3. Contracts

- **Identity.** `session_id = uuid5(NIGHTDESK_NS, "claude:" + <Claude session id>)`. The hook
  can compute it with the server down.
- **Event file.** Versioned JSON: event id, session id, event name, UTC timestamp, the Claude
  session id, transcript path, cwd, source or reason, launch token, the agent process's pid and
  start time, and the raw payload. Anything the hook cannot compute is `null`.
- **Hook events used:** SessionStart, UserPromptSubmit, Stop, Notification, PreCompact,
  PostCompact, SubagentStart, SubagentStop, SessionEnd.
- **Status line command.** Records the context-window figures and the vendor's rate-limit
  windows that Claude Code passes to it, then prints a short status line. This is the documented
  source for usage numbers; Nightdesk does not read stored credentials in the first version.
- **Statuses:** `starting`, `live`, `ended`, `lost`, `killed`. Activity (`working`, `waiting`,
  `idle`, `unknown`) is separate and comes from hook events and Claude's own status file.
- **Liveness** is a poll. A run is alive only if its pid exists **and** its start time matches
  the one recorded. SessionEnd is a hint. The start time comes from the kernel: `/proc` on Linux
  (clock ticks since boot), `sysctl kern.proc.pid` on macOS (microseconds since the epoch), with a
  boot id from `/proc/sys/kernel/random/boot_id` or `kern.bootsessionuuid`. The hook reads them the
  same way (`nightdesk/procs.py` and its copy in the hook; a test checks they agree). Claude Code's
  own session file names a process by its start: clock ticks on Linux (must be equal), the `ps`
  time to the second on macOS (must be equal to the second).
- **Ending a session** requires proof: the pane belongs to Nightdesk's tmux socket, the pane's
  process is the Claude executable by full path, and pid plus start time match the run. If any
  check fails, Nightdesk refuses and says which one. The status is claimed as `killed` before
  the kill, and the result is confirmed by the process being gone.
- **Moving a session in ("adopt").** A session running somewhere else (a terminal tab, an SSH
  login) can be read on the board, but not typed into, ended or opened as a terminal. Moving it
  in ends that process and resumes the same conversation in Nightdesk's tmux. The proof needed
  first: Claude Code's own status file names the conversation for that pid, the start time
  matches, and the executable is Claude Code. The session must be idle. Nothing is forced.
- **Attachments** (screenshots, images, files) are stored under `uploads/` in the data folder,
  named by the hash of their bytes, and the session is given the path. They are pruned after
  30 days unused. They are never served back. Up to 500 MB each, written to disk as they arrive
  (never held whole in memory), and refused when less than 2 GB would be left free.
- **Pictures a session shows** (`nd show FILE`) go the other way: PNG or JPEG only, decided by
  the bytes, 10 MB at most, stored under `shown/` by their SHA-256 for 30 days, and drawn in that
  session's Interact conversation. The SessionStart hint tells every session the command exists.
- **Documents a session hands over** (`nd show FILE.md|.txt|.pdf`) follow the same path in their own
  table, `shared`: UTF-8 text by name (.md, .markdown, .txt, no NUL bytes) or a PDF by its bytes,
  nothing key-shaped, 10 MB, 30 days. The page draws text in the conversation with Copy and Download
  (markdown through the page's own renderer, never as HTML from the file); a PDF is a download only.
- **Audio, video and other files** (`nd show FILE` for anything that is not a picture or document under 10 MB)
  go to their own table, `media`: the kind from the bytes (m4a, mp3, wav, ogg, flac; mp4, mov, webm), else `file`.
  Streamed into `shown/` by SHA-256 while hashed, up to 500 MB, never leaving less than 2 GB free, 30 days. A
  `file` is read for key-shaped text first. Audio and video play in the conversation; a `file` is a download only.
  The Chief page's Files button lists every session's pictures, documents and files (`/api/files`).
  Everything a session shared is also listed behind the Interact window's Files button, and every
  session's shares for a project on that project's card, each with Open and Download.
- **Transcripts** are copied into the database (prose turns, timestamps, usage figures), since
  Claude Code deletes old transcript files. The format is undocumented and unstable, so the
  importer ignores entry types it does not know and records what it skipped.

## 4. Sources of truth

| Concept | Lives in |
|---|---|
| Sessions, runs, events | `nightdesk.sqlite`, changed only through the ledger module |
| Which sessions are standing (restored at boot) | `standing` table |
| Agent CLIs and their adapters | `agents.toml` in the repo (Claude Code; Grok Build, docs/SECOND-AGENT.md) |
| Which agents may work in a project | `projects.agents`, the owner's choice on the project's card (`allow.py`); Claude Code always |
| Which agent works in a project's own folder | `projects.primary_agent`, the owner's choice on the card (`allow.primary`); others are guests in their own worktrees (`guard.py`) |
| Named agents (roles) | `~/.claude/agents/<name>.md`, installed from templates |
| Workspaces | `workspaces` table, edited in the page |
| Projects (folders) and the workspace each is filed in | `projects` table; a folder with no row is an unfiled project |
| A session's workspace | its own `sessions.workspace_id` if it was moved on its own, otherwise its project's |
| Notification channels | `channels` table, edited in the page |
| Messages between sessions | `messages` table; mail files are delivery copies |
| Whiteboard lines (decisions, In process, Done, notes, rule proposals) | `items` table; its id is the line's permanent number |
| The owner's button presses | `presses` table, written only by the signed-in page |
| Agreed triage rules | `rules` table, a row only after the owner's YES |
| Draft of the day | `drafts` table |
| Triage rules | `rules` table, each approved by the owner |
| Routines and queued night work | `jobs` table (one list for both) |
| Routine health | each job's own log, read-only |
| Usage and context numbers | `readings` table, filled from status-line readings, each with its age |
| Settings | `config.toml` in the config folder |

## 5. Security

- The server binds to `127.0.0.1` only and refuses to start on any other address.
- Remote access is `tailscale serve` on a dedicated HTTPS port, tailnet only. Other private
  networks work the same way; public exposure is unsupported and documented as such.
- **Login is required** from the first version that can launch or type into anything: a
  passphrase hashed with scrypt, a session cookie (HttpOnly, Secure, SameSite=Strict), login
  rate limiting, and an Origin check on every non-GET request and WebSocket.
- Requests whose host name is not localhost, an IP address, or in `[server] allowed_hosts`
  (default `*.ts.net`) are refused, so DNS rebinding cannot reach the open paths. Responses
  carry a strict Content-Security-Policy (scripts from the page's own origin only) and refuse
  framing. Request bodies are capped. Login guesses are counted before they are checked, one at
  a time. Signing out or a new passphrase also ends an open terminal.
- **The same-user boundary.** Sessions run as the owner's Unix user, and the `nd` command opens
  the database directly. Rules about what a session may do (it cannot press whiteboard buttons,
  flip NIGHT, AFK or autopilot, queue night work outside its own folder, or send mail as the
  owner) hold against a session that uses `nd` as given, for example one allowed only `nd`
  commands. A session with a general shell can do anything the owner's user can. Workspaces
  group work; they are not isolation.
- `nd` decides who is calling: a session by `CLAUDE_CODE_SESSION_ID`; the owner only when a
  person is at a terminal. Anything else is refused, never assumed to be the owner. Mail from
  `nd` is always framed with its sender; only the signed-in page sends the owner's own,
  unframed replies.
- Text typed into a pane has control characters removed. Names never become options of
  `claude`: a name starting with a dash is refused, and names are passed as one token.
- Every launch, end, typed line and button press is written to `logs/actions.log`, one line
  per entry.
- **The host screen** is off by default. When on, the page can show the desktop the agents'
  browser draws on (found from the owner's Chrome) and send it mouse and keyboard, for sign-ins
  only the owner can do. x11vnc runs per viewer on a unix socket in an owner-only folder, with
  every TCP listener disabled (checked after start), no clipboard, and options that leave key
  repeat, screen size and power settings alone, so other remote desktops keep working. The
  WebSocket has the terminal's checks plus the switch; opening and closing are logged.
- Prompts are passed as arguments, never through a shell. Launch folders must resolve inside a
  configured root.
- **The health monitor** (a timer, not a session) reaches Support only through
  `<data>/monitor/outbox/`: Nightdesk's own 0700 folder, read only while nobody else can write it.
  Plain `*.txt` files, no symlinks, 4 KB and 5 files a drain, mailed as one message from `monitor`
  to the Support desk (by role) and to no one else, framed as a script's findings, never the owner.
- **Shown pictures, documents and files** are the only files the page serves from the data folder.
  `/api/media/{id}` serves the `media` table the same way, with byte ranges (video seeks) and the hash checked again
  whenever the file's size or time changes. `/api/shown/{id}`
  takes a row number only; the file name comes from that row's own hash and kind, and the bytes
  are re-hashed before they are sent. Signed in only, exact image type, `nosniff`, a
  `default-src 'none'; sandbox` policy, private caching. `/api/shared/{id}` works the same way for
  documents: text inline as `text/plain`, an attachment with `?download=1`, and a PDF only ever as an
  attachment, named from the stored plain-character name.

## 6. Coexistence with Claude's own apps

Sessions are launched as `claude --session-id <uuid> --remote-control <name>` and restored as
`claude --resume <uuid> --remote-control <name>`, so they stay reachable from the Claude desktop
and mobile apps. Verified on Claude Code 2.1.341: a session started inside tmux registers with
Remote Control. Remote Control needs the owner's full claude.ai sign-in: a session running on the long-lived
token (`claude setup-token`) is refused it, so that token is only the fallback for a session that asks for /login
or when no stored sign-in is usable. Claude Code's background sessions and agent view (research preview) are not
used and not shown in the first version.

**Remote Control by kind of session.** Project sessions (started from the page, Up next, launch routines, or by the
owner at a terminal) get `[launch] remote_control` (on by default). Short-lived workers (review desks, night tasks,
handoffs, failovers, and sessions another session starts) get `[launch] remote_control_workers` (off by default);
that choice is recorded per worker and can only keep Remote Control off, follows the worker through `/clear` (the
ledger carries it, with the session's tool blocks, to the new session id of the conversation that process ran last), and is cleared when the owner takes a worker over (`--detach`). A standing
desk gets Remote Control only while both its own setting and `[launch] remote_control` are on. "Off" only leaves out
the flag: Claude Code's own `remoteControlAtStartup` setting overrides it.

**Standing sessions and reboot.** A systemd user service (a launchd agent on macOS) starts Nightdesk at boot. Nightdesk
then recreates one tmux session per row in `standing` and resumes each conversation by its
exact id. Resuming by id, not "most recent in this folder", is what guarantees the right
conversation comes back. A resumed or restored session gets every `--disallowedTools` block its launch had (a night
task's, a review's read-only list) and the guard rules, from one builder (`guard.resume_rules`). Only the owner lifts the
launch's own blocks, on the signed-in page (the session's Interact window, "Lift its starting limits", or "Keep at a desk"); a
terminal cannot prove it is the owner, so `--detach` and `nd standing add` keep them. The guard rules stay (owner,
item 620).

## 7. Talking to sessions

- Everything said to a session through Nightdesk is a row in `messages`: the owner's replies,
  broadcasts, and mail between sessions. The Agent mail window is the read-only log of it.
- **Delivery** types the message into the session's own input box, as one paste followed by
  Enter, only when the session is idle and no dialog is on screen. Otherwise it waits in the
  queue with its reason, and the owner can cancel it. A dialog counts only at the bottom of the screen with no
  input box drawn (`control.dialog_open`); a background shell still running does not hold mail.
- **Held mail**: when a running session's oldest message has waited 30 minutes (not while it is in a working
  turn), the clock puts one In process line on the board naming why and any background command it still runs,
  with how long; the line finishes itself once the queue empties (`held.py`).
- The SessionStart hint also tells sessions to wait on a PID in the background, not on `pgrep -f "text"`, which
  matches its own loop and never ends.
- The owner's replies go in as typed. A broadcast is marked as one. Mail from another session
  starts with `[Nightdesk mail from <name>]` and ends with the exact command to answer it.
- Claude Code shows a delivered multi-line message to the model as pasted content, and acts on
  pasted instructions only as far as its own instructions allow. So a session follows mail
  from another session only when its role says to (the chief's and support's templates do).
  This is the right default: any session can send mail, and mail is not the owner.
- Sessions use the `nd` command (`nd live`, `nd read`, `nd mail send`, `nd mail log`,
  `nd launch`). `nd` knows which session is running it from `CLAUDE_CODE_SESSION_ID`, which
  Claude Code sets for every command a session runs; from a plain terminal it is the owner.
- A session may send at most 30 messages an hour, and never to itself.
- Keystrokes typed directly (`tmux send-keys`) remain for slash commands only.

### Questions a session is waiting on

Claude Code's Notification hook says *that* a session is waiting (`permission_prompt`); the
dialog itself is read from the session's screen every 3 seconds (`nightdesk/prompts.py`) and
shown on its card and in its conversation view, with one button per option and the arrow,
Enter and Esc keys. A key is sent only if the screen still shows the question the owner saw.
If it stays unanswered for 20 seconds, one notification is sent (quiet hours hold it; a
private workspace shows only its name). The link opens that session. An auto-mode block ("Blocked by
auto mode ... ctrl+x o to allow once and retry") is treated the same way, with one button,
"Allow once and retry". Claude Code's folder-trust question (an unnumbered list, read for sessions still starting
too) gets two buttons, "Yes, I trust this folder" and "No, exit", and no raw keys: each moves the cursor to its line
before Enter, because a bare Enter on that list quits. A multiple-choice question with several parts is shown as a form
(checkboxes, radio buttons, a text box for "something else") and answered in one submit; the
answers are compared with Claude Code's own summary before it is submitted.

## 8. Workspaces, agents and the office

- A **workspace** groups projects that share rules (for example personal, a client, an
  employer). Every session and whiteboard item belongs to one. Each workspace sets what night
  work may do and whether its content may appear in summaries.
- Workspaces are managed in the page, with no restart: create, rename, recolour, reorder,
  archive and delete (only when empty). A project in no workspace is shown as **Unassigned**,
  never guessed into one. Moving a project re-files its sessions, except any session that was
  moved on its own. Every move is logged.
- **A project is a folder on disk.** Every folder a session ran in is a project. New projects
  can be created from the page on an existing folder, or on a new folder made inside one of
  the launch roots. A session launched while a workspace is selected files an unfiled folder
  into that workspace.
- A workspace filter at the top of the page applies to every view: Now, Sessions, search,
  Projects, Heatmap, token usage and the office. The usage band stays account-wide, because
  the vendor's limits are per account.
- Built ahead of phase 4. Per-workspace night-shift rules arrive with phase 6.
- A **project card** says what a project is: the owner's note (written only on the signed-in page,
  including in New project) and, read fresh each time, the opening of its README.md and CLAUDE.md and
  its git and govkit facts, its verify skills, its PRODUCT, DESIGN and SECURITY documents, and whether it has a
  threat model (`docs/UPKEEP.md`). Agents read cards with `nd projects [NAME]`, and follow a moved folder with
  `nd projects NAME --move NEWPATH [--rename NAME]`; a conversation that starts in the project's folder is
  handed the owner's note.
- A **desk** is a standing conversation shown in the office. Two kinds: **project desks** (one
  per project) and **role desks** (a named agent such as the chief or support).
- Role agents are Claude Code agent files created from templates in `templates/agents/`. The
  agent is fixed when the conversation is created; a desk is never resumed as a different agent.
- Agent files never carry an auto-submitted first prompt. The board sends one shared greeting.
- "Break time" ends the process and keeps the conversation.
- **Workers** are temporary sessions started by a desk through `nd launch`. Each appears on the
  board with a name, its parent and an End button.

Shipped templates: `chief`, `support`, and a blank role. Installing copies one into
`~/.claude/agents/`, never over an existing file, with the path of this install's `nd` filled
in. The owner edits the installed file to make the role their own.

- **Role desks** run in one folder, `<data>/office`, so Claude Code asks to trust a folder only
  once. The first call creates the conversation with `claude --agent <role>` and the greeting
  "greet the owner in one short line, then wait"; every later call resumes that conversation.
- The office shows role desks first (the chief, then A to Z), then project desks in the owner's
  order. An installed role that was never called in is shown dark, ready to call.
- **Workers** started with `nd launch` from inside a session carry that session as their parent,
  shown on their card as "worker of <name>". A session the owner asked for is launched with `--for-owner` and has
  no parent. `nd session SESSION --detach` makes an existing worker an ordinary session; `--rename NAME` changes
  Nightdesk's name for it (never to a desk's or a running session's name, so mail by name stays unambiguous).

**Model tiers and roles** (#187, owner item 647). Four tiers, light, normal, hard and premium, each a model and an
effort level per provider (config.toml `[tiers.<provider>]`, one line each; `tiers.TABLES` holds the defaults). A
session is started on a tier (New session, `nd launch --tier`), or on its role's tier (`[roles]`: the chief when its
desk is first made, sessions the owner starts with nothing picked (New session on Auto, Queue, Timer, `nd launch`), workers, night tasks, quick chat, the morning brief, Claude Code's /code-review and Grok's or Claude Code's second
review; who reviews is rule 9's, set on each project's card, not a role); "default" adds no flag, everywhere on the page. A model or effort the owner named always wins over a role; beside a
named tier it replaces only that half (`tiers.launch_opts`). A tier applies at a start, and on the start after a
switch from the page (below); any other resume, restore and /clear
pass no model or effort to Claude Code, which keeps the model a conversation was saved on and the owner's own /model
or /effort (a restart may return effort to Claude Code's default). Grok keeps no saved model, so its resume passes the
recorded one (`tiers.resume_opts`). The tier, model and effort are recorded per session for its card. A line Nightdesk cannot use keeps the defaults and says why.
The owner switches a session's tier on the page only (Interact, Tier; `/api/sessions/{sid}/tier`). Claude Code's
`/model X` and `/effort X` also save X as the owner's default for new sessions, so they are never typed: the session is
ended and resumed, passing the new tier's model and effort that once, when nothing would be cut off (idle 50 s, a saved conversation, nothing typed in its
box, no question, mail or background command) and only if it can be resumed; until then the switch waits (kv `tier_pending_<sid>`) and
the clock moves it (`tiers.apply_pending`); a move claims the waiting mark, so only one mover acts. A failed move,
or an end refused after it stopped the chat, is said on the Tier button and not retried; the switch's flags go with
the next start whichever it is (the owner's Resume, a restore), once, and that start clears the note. Default keeps the
current model (an explicit record). The chief's and support desks are roles too, and a Models save moves a desk that follows its
role (marked "role" when made by its role or handled by a save; "hand" once the owner uses its Tier button, Default
included, which it then keeps; the mark follows the desk through /clear).

## 9. The chief and the whiteboard

- The chief keeps the whiteboard through `nd` commands; it does not write a file the board
  parses. Items get a permanent number from the board.
- Sections: **Waiting on you**, **In process**, **You said you'd do**, **Waiting on others**,
  **Done**, **Parked**, and a draft of the day.
- A session stopped at a question or permission check in its own window shows under Waiting on you, naming
  the session and the step, with Open its window; a session can post one itself (`nd board ask ... --session-own-window`).
  It is answered in that window, never with YES or NO, and leaves the board when the session moves on.
- **Done** shows today's finished lines by default; Yesterday, Last 7 days, Last 30 days or a picked day show more
  (92 days at most), grouped by day, each tagged with its project (the folder of the session it names or that
  posted it; the chief's and Nightdesk's own lines are the Office's). A project filter narrows it.
- The page opens on the whiteboard (a device that last used Now opens there). Waiting on you is oldest first;
  each line says how long it has waited, and a decision whose asking session is idle or stopped at a question says
  so. LATER brings a line back by itself: in an hour, tomorrow morning or in a week.
- Any section but Waiting on you can be folded by clicking its header. Folds are saved on the server (kv
  `board_folds`), so every tab and device shows the same.
- **Waiting on others** (`nd board waiting "WHAT" --on WHO [--session NAME] [--follows N] [--chase DAYS]`): what the
  work needs from someone outside the office, with who and since when. After its chase days (default 3) it is
  marked "chase?" and the chief gets one clock message to ask the owner whether to nudge; `nd board waiting N
  --chase DAYS` re-arms it. It closes with `nd board done N`, any line posted `--follows N`, or the owner's DONE
  (a press, verifiable like the others). CHAT asks the session it names or the chief.
- Each waiting item: a one-line summary, a "more" expander, the chief's recommendation and
  reasoning, and **YES / NO / LATER / CHAT**. LATER asks how long and parks the item. CHAT
  sends a typed reply to the chief.
- **Sticky notes** carry answers to questions. DISMISS and REPLY. Never counted as waiting.
- **The board owns the record of presses.** A press is written to `presses`, then mailed to the
  chief. The chief must run `nd press verify <item>` and act only on what the board returns.
- The chief works from summaries. Its template forbids copying client or personal data from a
  restricted workspace into items.
- **Rules.** On request the chief reviews past presses and proposes triage rules as waiting
  items. A rule exists only after a YES.
- **What is built (phase 5).** Sessions write the board with `nd board ask | note | doing | done |
  withdraw | draft | rule`. Only the signed-in page writes `presses`; a test checks that no other
  code does. Each press is mailed to the chief's desk as `[Nightdesk whiteboard]` with the exact
  `nd press verify N` to run. LATER parks a line for an hour, until 08:00 tomorrow, or a week,
  and the clock brings it back. A line not tied to a workspace shows in every workspace. The
  Chief tab glows and shows the count while anything waits. Routines, autopilot and Talk are
  shown inactive until phases 6 and 7.
- **Quick question.** A small chat backed by `claude -p` on the small model, with no tools, for
  questions that should not spend the chief's context.

## 10. The clock

- One `jobs` table holds routines (call a desk, start a session, run a command), timed launches
  and queued night work; `job_runs` records each run. A job is claimed (its next time written)
  before it fires, so it never fires twice. Health is read from the runs: healthy, running,
  failed, late (should have run and has not), waiting, manual, paused.
- Only the owner may schedule a command. A session may queue night work (`nd night add`).
- **NIGHT** is automatic (22:00 to 07:00 by default) or set by hand. While it is on, routines not
  allowed at night are skipped, and queued night work runs one task at a time.
- **Night work** starts only when there is a recent reading of the weekly limit and tonight's
  use is under the budget (30% by default); unknown or stale means it does not start. Each task
  runs as a worker with Claude Code's `--disallowedTools` blocking push, deploy and cloud
  commands (push can be allowed per workspace), and is told the same in its brief. It works on
  a local `night/` branch. A worker idle after replying is finished and ended; one stuck at a
  question is set aside for the morning. A folder Claude Code does not yet trust is never
  started at night (nobody could answer the trust question); the task stays queued with a note.
- **The morning report**: when the night ends the chief is called with a fixed first line
  asking for `nd night report`, Waiting on you, Done, and the draft of the day.
- **Autopilot** (off by default). Nightdesk itself watches every session all the time, at no
  cost: turns that finished, sessions stuck at a prompt, sessions that stopped unexpectedly,
  routines that failed (`clock.pulse`). The chief is a model session and never polls; it is
  woken only when the pulse shows a change, no more often than the set gap (20 minutes by
  default), within the autopilot hours (07:00 to 22:00), only while the chief is idle, and
  not while the weekly limit is at or above the ceiling (90%). A turn that ended under a
  minute ago waits one tick, so a flurry becomes one wake. Night work is left to the morning
  report.
- **AFK** and **NIGHT** reach sessions through the hook, once per change, as context at their
  next prompt. While either is on, a session stuck at a permission prompt for three minutes
  gets a sticky note on the whiteboard.
- **Questions reach the whiteboard.** At the start of every session the hook adds one line of
  context: when it needs the owner to decide or do something, post it with `nd board ask` (which
  names the asking session) as well as saying it. A turn that ends on a question to the owner,
  unanswered for three minutes with nothing on the board for that session, is reported to the
  chief once (`asks.py`), who posts it.
- **Checkpoints**: at the set context level (75% by default) an idle session is asked for a
  handoff note in `<data>/handoffs/`, then `/compact` is typed; after the compact the hook
  points it at the note.
- **The morning brief** (a system routine, weekdays 07:30 by default): one `claude -p` run that
  may only search and read the web, on topics the owner edits in Admin. Nightdesk posts the
  answer as a sticky note headed with a one-line TL;DR, withdraws yesterday's, and the note
  sends a notification titled "Morning brief". It is not a session, so it cannot stop at a
  question or run anything.
- Timed launches are once-jobs, shown at the top of Up next with a countdown.
- Routines Nightdesk does not run (system cron, other schedulers) are out of scope: their health
  is not read.

## 11. The page

- Views: **Whiteboard**, **Sessions** (search, deep search, resume), **Projects**, **Activity**
  (heat map), **Settings**. A usage band and the office sit above every view.
- Phone first for the whiteboard, notes and conversation view; desktop first for the terminal.
- Installable web app with push notifications for new waiting items, and quiet hours.
- **What is built (phase 7).** Web push (RFC 8291 encryption, VAPID; the key in
  `<data>/push/`, owner-only) to browsers that turn it on in Admin, Notifications; on an
  iPhone, from the Home Screen app. ntfy as a second channel. A notification is sent for each
  new decision, rule proposal or sticky note, batched per clock tick; a workspace marked
  private shows only its name. Quiet hours (22:00 to 07:00) hold every channel and send one
  notice when they end, leaving out lines answered meanwhile. Dark themes Noir, Amber, Ice,
  Violet, Phosphor and High contrast; light themes Paper, Daylight and Ledger (the masthead is a dusk
  grey and the Night Office is drawn by day, with grey window glass); Auto follows the device between a chosen day and
  night theme; the theme choice is saved with the install, so every tab and device starts with it;
  in the installed app, pulling down from the top reloads the page; motion off, subtle or lively; seasonal touches in the masthead, or one of 25 scene packs, picked or
  shuffled on a timer, where the incoming scene fights the old one for the sky; a celebration when
  the waiting count is seen to reach zero. Quick chat (the round chat button, and Talk on the
  whiteboard, which can also send the draft to the chief).
- **Notification channels** sit behind one small interface (`send(title, body, link)`), so a
  channel is one file and one row. Web push ships first. Others, such as WhatsApp, Telegram or
  ntfy, can be added without touching the rest. A notification carries a summary and a link,
  never the content of a restricted workspace. Quiet hours apply to every channel.
- The sessions are managed entirely from the page and the Claude apps; Nightdesk opens no
  terminal window on the host's own desktop.
- The poll repaints status in place. Confirmations are the page's own, and always awaited.
- **Delight is a requirement:** themes, seasonal decoration, and a celebration at inbox zero.
  Default theme: tech noir. Matte black, one hot accent colour, condensed display type,
  monospaced labels and framed panels, drawn from scratch. Fonts are bundled, not fetched.
  Themes are CSS variable sets, so a new one is a single file. Motion is subtle by default and
  can be turned up or off.

## 11a. Interface

The layout, density and component vocabulary follow the board that inspired the project. The
identity is Nightdesk's own: its wordmark, tagline, accent colour and agent names.

**One frame on every screen, top to bottom:**

1. **Masthead.** A large centred wordmark in a heavy condensed face, the second word in the
   accent colour with wide letter spacing, and a small spaced tagline.
2. **Tab row.** Now, Chief, Sessions, Projects, Heatmap, Admin as squared tabs, the active
   one outlined in the accent. A search box at the right whose placeholder follows the tab,
   with a DEEP toggle inside it on Sessions and a disabled state where search does not apply.
3. **Action row.** Six round buttons (refresh, new session, open project folder, broadcast,
   mailbox, quick chat); two pill switches, NIGHT and AFK; and the usage band: a legend and
   one cell per agent CLI with two thin bars per limit window, share used and share of the
   window elapsed.
4. **Office strip.** "THE OFFICE" on the left, one chip per desk on the right. Lit means that
   desk's session is running.
5. **Content** for the active tab.

At phone width the same frame stacks: smaller wordmark, tabs in one scrolling row, round
buttons beside the usage cells, switches on their own line, office chips wrapped, then
single-column cards.

**Visual language.** Near-black page; panels and cards one step lighter with thin borders and
gently rounded corners. One accent, used sparingly: active tab, primary buttons, live state,
thin bars. A working card glows at its edge. Three type roles: heavy condensed display for the
wordmark, titles and section names; monospace small capitals for labels, chips, buttons and
metadata; a clean sans for body text. The whiteboard alone uses a handwritten face for its
headings and paper-textured notes. Buttons are small squared outlines. Agent tags and statuses
are pill chips; status pills carry a dot. Rows and cards are dense.

**Show only what is real.** A tab, button, switch or cell for a phase not yet built is visibly
inactive and says which phase brings it. Nothing is ever filled with sample data.

**The theme lives in one place:** `web/static/theme.css` (colours, fonts) and
`web/static/theme.js` (wordmark words, tagline). Another user's branding is a change to those
two files.

**Screens and the phase that builds each:**

| Screen | Phase |
|---|---|
| Frame, Sessions table, usage band, office chips for standing sessions | 1 |
| Now (Up next and In process cards), Interact (conversation, reply, terminal), New session | 2 |
| Projects, Heatmap, Admin (weekly token usage) | 3 |
| Named-agent desks, Broadcast, Agent mail | 4 |
| Chief's whiteboard and sticky notes | 5 |
| Routines and night shift, NIGHT and AFK switches | 6 |
| Weekly upkeep per project, ticked on its card (`docs/UPKEEP.md`) | built |
| Quick chat, further themes, celebrations | 7 |

The Now tab (once called Sprint; its id is still `sprint`) is fed from Nightdesk's own database:
live sessions are "In process" cards, planned and timed work is "Up next" (filed with the Queue
button in New session), and stopped sessions that can be resumed are under "Pick up again". No outside task tool is involved.

## 12. Installing hooks

`nd hooks install` shows the exact change, asks, backs up `settings.json` into the data folder,
merges its entries without touching others, and marks them so `nd hooks uninstall` removes
exactly those. It also offers the status line command, and leaves an existing one alone.

## 13. Phases

Each phase is usable on real sessions and has a gate before the next begins.

1. **Record.** Hooks, database, transcript import, liveness, read-only session list with
   search. Sessions launched and restored in tmux by a boot service. Login is included here
   because the page shows transcripts.
   *Gate: every past session is listed; starting, ending and killing a session changes its
   status within 5 seconds; a reboot brings back every standing session with its conversation.*
2. **Control.** Launch, resume, end; the in-page terminal; the phone conversation view with
   reply; mail.
   *Gate: a session is launched, named, replied to from a phone, resumed and ended, and its
   pane is gone.*
3. **Insight.** Usage band, context bars, projects, heat map, deep search.
   *Gate: the numbers match what Claude Code itself shows.*
4. **Office.** Workspaces, named agents, desks, the message bus and its log.
5. **Chief.** Whiteboard, waiting items, sticky notes, parked, in process, done today, rules.
6. **Clock.** Routines, queued night work, budget, morning report, checkpoints.
7. **Delight.** Themes, celebrations, notifications, quick chat.

## 14. Testing

- Offline tests per module with temporary folders and databases.
- tmux tests run on a separate throwaway socket and never the real one.
- Browser checks block every non-GET request and never click a control on a real session.
- `WORKLOG.md` marks each claim **Verified** or **Assumed**.

## 15. Repository

README (the idea, credit, screenshots), `LICENSE` (MIT proposed), `install.sh` (one command),
a systemd user unit, `templates/agents/`, `CONTRIBUTING.md`, `SPEC.md`, `WORKLOG.md`, and a
`CLAUDE.md` runbook. Runtime data never enters the repository; a pre-commit check scans for
home paths, hostnames and tokens.

## 16. Not in the first version

Agent CLIs beyond Claude Code and Grok Build (docs/SECOND-AGENT.md), a
reporter for sessions on other machines, voice, syncing with an outside task tool, Claude Code
background sessions,
reading stored credentials, and any public-internet access.

## 17. Settled with the owner

1. Remote access: `tailscale serve`, tailnet only, plus the Nightdesk login.
2. Existing sessions move into tmux in phase 1, replacing the current boot scripts.
3. Notifications: web push first, behind a channel interface open to others.
4. Night work: local commits only by default, 30% weekly budget, both configurable.
5. No terminal window on the host desktop.
6. Theme: dark tech noir, subtle motion, laid out as section 11a describes.
7. Workspaces are edited in the page.
8. First agents: one chief, project desks grouped by workspace, then a support desk.
9. Launched sessions use the permission mode the owner's sessions use today.
10. Licence: MIT (proposed, not yet confirmed).
