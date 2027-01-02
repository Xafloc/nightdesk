# Nightdesk runbook

Last worked on: 2026-12-27 by Claude Code (a takeover lifts a launch's own limits; owner item 620).

Read `SPEC.md` for what Nightdesk is and `WORKLOG.md` for what has been proven. This file is how
to work on it.

## Run and test

```sh
.venv/bin/python -W ignore -m unittest discover -s tests -t .     # all tests, about 2 seconds
NIGHTDESK_DATA=/tmp/nd-data NIGHTDESK_CONFIG=/tmp/nd-config .venv/bin/nd serve --port 4748   # scratch copy
systemctl --user restart nightdesk        # the real one; agent sessions keep running
journalctl --user -u nightdesk -n 50
```

Work lands on `dev`; `main` changes only through a pull request from `dev`, merged with the
owner's explicit yes (govkit's branch flow, below). The pre-push hook refuses a direct push to
`main` once `git config core.hooksPath .githooks` is set (`npm run prepare` does it).

A release (owner, item 514): after the dev-to-main merge, tag `vX.Y.Z` on main and push the tag, then publish its
GitHub Release entry from the CHANGELOG: `python3 scripts/release_notes.py X.Y.Z --repo https://github.com/Xafloc/nightdesk
> notes.md; gh release create vX.Y.Z --verify-tag --title "Nightdesk X.Y.Z" --notes-file notes.md`. The CHANGELOG is
public twice over: no private project or session names, clients, people, emails or hostnames in it.

Who approves a merge (DEC-003): the owner, or the chief under the owner's agreed rule (whiteboard
item 80, `nd rules`): CI green, Nightdesk only, and not sign-in, cookies, security headers, board
press rights, the host screen, or a database change that rebuilds or deletes data.
- Before asking for the go on any PR (rule 9, owner item 765): `nd checks PR --start` queues the review by an agent
  other than the one that wrote it (the project's card can name another), and with `--sensitive` (sign-in, security,
  permissions or data migrations, whatever the size) a second one; answer every finding, then mail the chief.
- Eligible: mail the chief, not the board: `nd mail send --to Chief "Nightdesk PR #N ready: <what it
  does>. CI green. Approve under the merge rule?"`. On its yes, merge, tag, restart, and post
  `nd board done "Nightdesk 0.1.x deployed: <what> (approved by the chief under the merge rule)"`.
- Not eligible, or the rule is not agreed yet: put it on the owner's board,
  `nd board ask "Merge and deploy nightdesk PR #N (what it does)?"`, and close it after the deploy.
- The owner saying "merge and deploy" in this window is always enough.

What CI runs (owner, item 470): pull requests and release PRs run the Linux tests and doc-sync only (`test.yml`).
The macOS tests and `smoke-macos` run in `mac.yml`: once a night at 08:00 UTC on dev, and by hand
(`gh workflow run mac.yml --ref BRANCH`, then `gh run list --workflow mac.yml --branch BRANCH`).
- A release (dev to main) never waits for a Mac run (rule 6, owner, item 535, replacing rule 5): it qualifies when
  its Linux tests and doc-sync pass. Mac runs keep running and are reported to the chief afterwards; a true Mac
  failure is fixed in the very next release. `.venv/bin/python scripts/mac_gate.py` says which code the last Mac
  run has not covered: information for that report, not a gate.
- A Mac job GitHub never gave a runner (cancelled, no step run) is not a failure, and not a pass either. The nightly
  run re-runs such jobs itself, up to three times (`scripts/mac_retry.py`); for a hand-started run, run
  `python3 scripts/mac_retry.py RUN_ID` rather than pressing re-run again and again.
- A change that touches install, launch or anything Mac-specific (`install.sh`, `packaging/macos/`, launchd,
  Homebrew, paths, `procs.py`, `platforms.py`, `tmuxctl.py`, `standing.py`, `control.py`, the hook, the Claude
  adapter's process reads) gets the Mac jobs started by hand on its own branch, and the PR links the run. The
  release does not wait for it.

Commit messages end with the `Co-Authored-By` line only. The owner decided session links
(`Claude-Session: ...`) stay out of this public history.

Restart the real server only through systemd. Never kill by matching a name or command line.

## Layout

| Path | Job |
|---|---|
| `hooks/nightdesk_hook.py` | hook event -> one file in `<data>/inbox/`. Standalone, stdlib only. |
| `hooks/nightdesk_statusline.py` | records context and usage readings to `<data>/status/`. |
| `nightdesk/ledger.py` | the only place session status changes. |
| `nightdesk/inbox.py` | drains event files into the ledger. |
| `nightdesk/liveness.py` | the poll: the agent's own status files plus `/proc`. |
| `nightdesk/importer.py` | copies transcript prose into the database, incrementally. |
| `nightdesk/adapters/claude.py` | everything Claude-specific. |
| `nightdesk/platforms.py` | which system this is; `nd` and `install.sh` refuse native Windows and others in plain words. Plan: `docs/PLATFORMS.md`. |
| `packaging/macos/` | the launchd agents (tmux server, server) and `with-env.sh`, the macOS twins of the systemd units. |
| `nightdesk/tmuxctl.py`, `standing.py` | tmux on the `nightdesk` socket; restore after boot. |
| `nightdesk/control.py` | launch, resume, end. Folder checks, proof before ending, the actions log. |
| `nightdesk/mail.py` | replies: typed into an idle session, queued otherwise. The `messages` table. |
| `nightdesk/held.py` | mail held 30 minutes: one board line naming why and the background command still running. |
| `nightdesk/workspaces.py` | workspaces, filing projects and sessions, creating project folders. |
| `nightdesk/uploads.py` | attachments, stored by the hash of their bytes. Never executed, never served back. Streamed to disk as they arrive (`Incoming`): `MAX_BYTES` 500 MB, `FREE_AFTER` 2 GB left free; `UPLOAD_MAX_MB` in app.js matches (a test checks). |
| `nightdesk/monitor.py` | the health monitor's outbox: files a timer writes, mailed to the Support desk only. |
| `nightdesk/shown.py` | `nd show`: pictures (PNG/JPEG), documents (.md, .txt, .pdf; table `shared`) and audio, video and other files (table `media`) a session shows the owner in its Interact window and the Files list. Signed in only. |
| `nightdesk/term.py` | the in-page terminal: a pty running `tmux attach`, over a WebSocket. |
| `nightdesk/auth.py`, `server.py`, `queries.py` | login, API, read queries. |
| `nightdesk/readings.py` | context and usage figures from the status line, never estimated. |
| `web/index.html` | the page skeleton: masthead, tab row, action row, office strip, content. |
| `web/static/theme.css`, `theme.js` | the theme: colours, fonts, wordmark, tagline. Nothing else holds them. |
| `web/static/app.css`, `app.js` | components and behaviour. No build step. |
| `nightdesk/notify.py` | what deserves a notification, what it may say, quiet hours. |
| `nightdesk/channels/` | one module per channel (`webpush.py`, `ntfy.py`) and the `CHANNELS` list. |
| `nightdesk/plugins.py`, `templates/plugins.json` | plugins from a session's window; the suggestions list. |
| `nightdesk/screen.py`, `web/static/screen.js` | the host screen: x11vnc per viewer on a unix socket; a small RFB client in the page. |
| `nightdesk/floor.py`, `web/static/floor.js` | the Night Office: each live session's heartbeat and last action; the lit building. |
| `nightdesk/looks.py`, `web/static/looks.js` | each project's 8-bit window animation: assigned at random, changed with the pencil. |
| `web/static/season.js` | seasons: a pixel renderer, every sprite as rows of letters, one scene per season; shuffle and its battle. |
| `web/static/packs.js` | scene packs: 25 pixel scenes to pick or shuffle, each with a champion and a shot colour for the battle. |
| `nightdesk/updates.py` | Claude Code updated once a night; sessions behind moved by end + resume, only when safe. |
| `nightdesk/releases.py` | Not released yet: each project's working branch ahead of its release branch, from local git. Each commit's kind comes from its paths (`is_docs`): only code is listed on the whiteboard and in `nd board show` (no section when none is waiting); docs-only work shows on the project's card (`unreleased_code`, `unreleased_docs`). |
| `nightdesk/asks.py` | a question a session asked only in its own window, unanswered 3 min: the chief is told, once. |
| `nightdesk/loops.py` | open loops: mail that expects an answer, watched until it comes back. |
| `nightdesk/registers.py` | govkit decision registers on GitHub, read only, shown on the Chief page. |
| `nightdesk/prompts.py` | the question a waiting session has on screen; one notification; answering by key. |
| `nightdesk/news.py` | the morning brief: web-only `claude -p`, posted as a note. |
| `nightdesk/quick.py` | quick chat: `claude -p`, small model, no tools, no settings, nothing saved. |
| `nightdesk/cards.py` | project cards: the owner's note (`projects.note`, page only) plus README/CLAUDE.md openings, git and govkit, verify skills, PRODUCT/DESIGN/SECURITY and the threat-model flag, read when asked (`nd projects NAME`). Plan: `docs/UPKEEP.md`. |
| `nightdesk/relabel.py` | `nd session SESSION --rename NAME / --detach`: Nightdesk's name for a session (never a desk's or a running session's), and clearing a worker's parent. `nd launch --for-owner` starts one with no parent. |
| `nightdesk/moves.py` | `nd projects NAME --move NEWPATH [--rename NAME]`: every record follows a folder that already moved, in one transaction. `--workspace WS` files it (`workspaces.file_by_name`). |
| `nightdesk/logins.py` | a session asking for /login: restarted with the token when safe, or one host-screen line. |
| `nightdesk/with_prompt.py` | a launch's first prompt, read from `<data>/launches/<token>.prompt.txt` and exec'd in place: never on tmux's command line (capped near 16 KB). Stdlib, run with `-I`. |
| `nightdesk/claude_token.py`, `with_token.py` | the owner's long-lived Claude token (`<config>/claude-token`, 600): read inside each new session's own process, never passed on a command line. |
| `nightdesk/grok_runner.py`, `adapters/grok.py` | a Grok Build session: the runner in its pane, and the adapter that reads its files. |
| `nightdesk/tiers.py` (Admin, Models; a project card's tier) | model tiers (light, normal, hard, premium: a model and effort per provider) and the tier each role uses, from config.toml's `[tiers]` and `[roles]`; a session's own in kv `tier_<sid>` (its card; /clear carries it); a tier applies at a start and on the start after a switch from the page, never on another resume (#187). |
| `nightdesk/claude_default.py` | Claude Code's own default model, the top-level `model` line in its settings.json, set from Admin, Models (owner item 725): only that value changes (every other byte kept), only a model its catalogue lists or one of its aliases (`choices`), backed up first to `<data>/backups/claude-settings.*.json` (created 600 with `O_EXCL` under a name no other backup has, the folder 700; only the one Undo points to is kept, `_prune`, and it goes once Undo's record does, `_forget`: old copies may hold rotated keys), written atomically (a link followed), Undo puts the backup back if the file is unchanged, else only the old model value exactly as written, and only while the model is still the one set here (a later /model is the owner's: refused). A file error is refused in words. The page is its only writer. |
| `nightdesk/worktrees.py`, `handoff.py`, `budget.py` | a second agent's own worktree, its handoff report (from git, tests Nightdesk ran), its weekly budget. |
| `nightdesk/upkeep.py`, `templates/upkeep.json` | weekly upkeep: routines the owner ticks on a project's card (`upkeep` table, page only), armed as night tasks on the chosen day, reported as a Done line or a branch for the chief to hand on. Plan: `docs/UPKEEP.md`. |
| `nightdesk/checks.py` | verify runs and reviews recorded on a commit (`checks` table): `nd verify`, `nd reviewed`, `nd checks PR` for the chief. Plan: `docs/UPKEEP.md`. |
| `nightdesk/weekly.py`, `cleanup.py` | Sunday chores: the survey of worktrees Nightdesk made, removed only on the owner's YES (`nd worktrees prune --item N`). Plan: `docs/UPKEEP.md`. |
| `nightdesk/grokcost.py` | what Grok costs, from Grok's own `usage.json` per session (`grok_turns`, `sync` each tick; `costUsdTicks` is 1e-10 USD): the usage card, a review's cost, the week's Grok review budget and the per-review cap (Admin, Agents; owner item 801). |
| `nightdesk/reviewq.py` | the review queue and its desk slots, Reviewer (Claude's /code-review), Grok Reviewer and Second Reviewer (a plain Claude Code review, for a sensitive change's second review after a /code-review; the table's CHECK was rebuilt for it, owner item 692): one card per slot, one fresh read-only session per review, ended and its worktree removed once it has recorded. |
| `nightdesk/allow.py` | which agents may work in a project: Claude Code always, others only by the owner's choice on the project's card (`projects.agents`). Plan: `docs/SECOND-AGENT.md`. |
| `nightdesk/leaks.py` | key-shaped text (Anthropic, OpenAI, GitHub, AWS, Slack, Google, Stripe, private keys): refused by the board, mail and quick chat. |
| `nightdesk/prefs.py` | the owner's theme choice, saved on the server (`/api/look`) so every tab and device starts with it. |
| `web/sw.js`, `web/static/themes/` | the service worker (push only, caches nothing); one CSS file per theme. |
| `scripts/demo.py` | a demo copy with made-up data and no background loops; README screenshots come from it. |
| `scripts/shot.py` | read-only screenshots with headless Chrome (refuses every non-GET). |

## Contracts that must not drift

- `session_id = uuid5(NIGHTDESK_NS, "claude:<Claude session id>")`. The namespace is in
  `nightdesk/ids.py` and copied into the hook; a test checks they match.
- The hook and `nightdesk/paths.py` must agree on the data folder; a test checks that too.
- A process is `(pid, start time, boot id)`. A pid alone is never proof.
- Statuses are `starting, live, ended, lost, killed`. The page maps them to display words;
  nothing else renames them.
- "Noise" has one definition: `NOISE_SQL` in `nightdesk/queries.py`.

## Traps met so far

- A hook command that fails to start can return exit code 2, which Claude Code treats as
  "block". The installed command ends in `|| true` for that reason. Keep it.
- A tmux server inherits the environment of whoever starts it, and panes inherit from the
  server. `tmuxctl` scrubs agent environment markers on every call, or a session launched
  from inside a Claude session believes it is nested.
- `tmux new-session` with one command argument runs it through a shell; with two or more it
  executes directly. `tmuxctl.new_session` relies on the second form.
- Under systemd, restarting a service kills everything in its control group. The unit sets
  `KillMode=process` so the tmux server and the agent sessions survive a Nightdesk restart.
- Claude Code's `status` in `~/.claude/sessions/<pid>.json` gains words: 2.1.346 added `shell` (turn done, a
  background shell running). `STATUS_TO_ACTIVITY` maps it to idle; an unlisted word is unknown and holds mail.
- Transcript entries with model `<synthetic>` carry zero usage. They are not context readings.
- Claude Code wraps pasted text (and mail typed as a paste) in `<pasted_content id="…">` tags in the
  transcript. They are the only sign that words were pasted, not typed by the owner, so storage keeps
  them. The page draws a PASTED block (`userText`), `nd read`, titles and search show `[pasted]`
  (`adapters.claude.mark_pasted`). Never strip them: a pasted "the owner said yes" must not read as typed.
- After a compact there is no context figure until the next turn. The value is unknown, not 0.
- A process started from a transient systemd scope (a cron job, another agent's shell) is
  killed when that scope ends. The tmux server therefore runs as its own unit,
  `nightdesk-tmux.service`; sessions fork from it and belong to it wherever they were
  requested from. Never start the `nightdesk` tmux server by hand.
- systemd starts user services with a bare PATH, and every session Nightdesk starts inherits
  the service's environment. `nd env capture` (run by `install.sh --service`) saves the
  owner's PATH to `<config>/env`, which both units read. The Claude adapter also checks the
  usual install folders. Without both, `claude` is not found after a reboot.
- tmux gives a new session the environment of the client that asked for it, not the
  server's. A session started from a shell gets that shell's PATH; one started by the
  service gets the service's.
- A launched or resumed session can stop at a question (the folder-trust prompt, for one)
  before Claude Code reports in, so it has no run yet. `control.starting_panes()` finds it by
  the tmux session recorded in `launches`; `prove()` uses that for a `starting` session, so its
  terminal can be opened and it can be ended. It is never expired while that pane lives, and
  `resume()` refuses while one exists, or a second copy of the conversation would start.
- A resumed session can reattach to its old Remote Control link only for a few hours. After
  that it starts with Remote Control off and its screen says to run /remote-control.
  `standing.reconnect_remote()` does that for idle standing sessions with an empty input box, never for one on the
  long-lived token (it would get "requires a full-scope login" or, with an old link, Claude Code's "Remote Control
  isn't connected" box). That is `procs.env_has`; the refusal text counts only where it is None (macOS), since a
  resumed conversation redraws old refusals from its history. `standing.close_rc_dialogs` presses Esc on that exact box after a minute; it reads as
  `waiting`, so `prompts.extract_any` must not read it as a question (it would be a Waiting on you line).
- `pane_current_command` reads `tmux` for a moment after a pane starts.
- macOS: the kernel's process start is microseconds since the epoch (`procs._mac_start`, kinfo_proc's
  first field), Claude Code writes `procStart` as `ps -o lstart` text ("Sat Dec 12 22:42:30 2026",
  local time), so the session file is matched to the second (`adapters.claude._proven_start`). The hook
  has its own copy of the macOS reads and walks parents with one `ps` call. Temp folders live under
  `/var`, a link to `/private/var`: tests resolve paths. The CI job `smoke-macos` (`mac.yml`, nightly and by hand)
  installs for real, restarts through launchd, and proves a real Claude Code session; it is the only Mac this project has.
- On macOS never reload `com.nightdesk.tmux` (it holds the sessions); `install.sh --service` reloads
  only `com.nightdesk.server`. Restart: `launchctl kickstart -k gui/$(id -u)/com.nightdesk.server`.
- Claude Code's transcript format and `~/.claude/sessions/<pid>.json` are undocumented. Read
  them defensively and expect them to change.

## Workspace rules

- A session's workspace is `queries.SESSION_WS`: its own override, else its project's. Every
  query that lists sessions takes `ws` and applies `queries.ws_clause()`. A new view must too.
- `ws` is None (every workspace), "none" (Unassigned) or an id; `?ws=` carries it in the API.
- A role desk (the chief: `standing.role` set) works for the whole office. It matches every workspace
  filter (`ws_clause(..., office=OFFICE_SQL)` in the session list, live list and desks) and is left out
  of the workspace and Unassigned counts. Search and the heat map still file it by its folder.
- A project folder is only ever created inside a launch root, one level deep, with a plain
  name. Nothing is ever filed into a workspace by guessing.

## Counting rules

- Token figures are the vendor's, read from each reply in the transcripts and counted once per
  message id (a reply is written as several lines that repeat the same figures).
- "Tokens" means input + output + cache writes. Cache reads are reported beside it.
- Sub-agent transcripts (`<project>/<session id>/subagents/*.jsonl`) contribute token figures
  only, filed under the parent session.
- When the importer learns to read something new, bump `IMPORT_VERSION` in `db.py`; every
  transcript is then read again on the next start.

## Control rules

- A refusal is `control.Refused` with a sentence for the person; the API returns it as 409.
- `control.prove()` is the only way to get a pane for a session. End, reply and the terminal
  all go through it.
- A reply is typed only when the session is `idle` and no numbered dialog is on screen. Typing
  into a permission prompt could answer it. Anything else stays queued with its reason.
- "A dialog is on screen" is `control.dialog_open(screen)`, never `DIALOG.search` on a whole capture: the owner's
  own earlier messages sit in the scrollback as "❯ Yes, ..." and held a session's and the chief's mail for a day. It is
  False whenever the input box (rule, ❯ line, rule) is drawn at the bottom, and reads only the last `DIALOG_TAIL`
  lines otherwise.
- `held.py` (clock): one board line per session whose oldest mail waited `HELD_AFTER`, with its hold note and the
  agent's background commands (`procs.children`, the command read out of Claude Code's `eval '...'` wrapper).
  Never for a working turn; settles itself when the queue is empty.
- The one way to answer a dialog from the page is `prompts.press`: one key from a fixed list,
  only if the screen still shows the exact question the owner saw (its hash). Option numbers
  differ between prompts (No may be 3 or 4), so the page shows each option's own label.
- A multiple-choice question (AskUserQuestion: tabs and a Submit step) is answered as a form.
  Claude Code writes a pending question to the transcript only after it is answered, so
  `prompts.scan` reads the questions from the screen by moving between tabs with ← and → (they
  change no answer and do not wrap). `prompts.answer` then ticks boxes with digits (multi-select
  toggles and stays; single-select picks and moves on), types free text only for single-select,
  and presses "Submit answers" only when the Submit tab's summary equals the answers. Never Esc:
  it cancels the whole question. Observed in Claude Code 2.1; re-check when it changes. On "Type something else" the line is a text
  field (2.1.358): ← and → do nothing there, so every tab move steps out with ↑ first (`prompts._tab`,
  `in_text_field`), and a scan whose tabs read the same question twice is refused, never shown as repeats.
- Auto mode's "Blocked ... ctrl+x o to allow once and retry" is not a numbered dialog and leaves
  the session idle. `prompts.extract_blocked` finds it (idle sessions are read too); its one
  answer, "allow", sends Ctrl+X then o, and only to a screen that shows that block.
- Auto mode has a second block with no shortcut: "Blocked by auto mode … · /permissions to review".
  No key approves it, so its one answer, "approve", types the owner's approval into the
  conversation as their own reply (`prompts.approval`), only while the screen shows that exact
  block (hash) and the session is idle; the session then retries. Kinds: `prompts.kind_of`.
- A blocked command can be long (a heredoc, a script): `extract_blocked` looks up to `BLOCK_SPAN`
  lines below "Blocked by auto mode" for the allow hint, screens are read `CAPTURE` lines deep,
  and `press` re-reads the same depth so the hash matches. A long body is shortened in the middle.
  A session with any prompt shows as waiting in the Night Office, even when Claude Code says idle.
- The folder-trust question (Claude Code 2.1.352) is an unnumbered list with the cursor on "No, exit": a bare Enter
  quits. `prompts.extract_trust` reads it (kind `trust`); its two answers, `trust` and `untrust`, move the cursor to
  that line and only then press Enter, and no other key is accepted for it. `prompts.refresh` reads `starting`
  sessions too (the question comes before Claude Code reports in), and the Night Office shows them as needing you.
- `prompts.extract` counts a dialog only when it is the last thing on screen; an answered one
  stays in the scrollback above the new output. Claude Code 2.1.352 draws a single question as "Ask · Header" with
  a rule under it carrying the session's name; that closing rule is allowed (and dropped), any other line is not.
- The HTTP gate does not cover WebSockets. `ws_term` checks the cookie and the Origin itself.
- Remote Control by kind (owner, via the chief): project sessions get `[launch] remote_control` (on), workers get
  `remote_control_workers` (off): `control.launch(..., worker=True)` for review desks, night tasks, handoffs, failovers
  and `nd launch` from a session. Recorded for workers only (kv `remote_control_<sid>`, which can only keep it off, and follows `/clear` (only, to the conversation the process ran last) to the new
  id in `ledger.apply_event`, found by the process even after the old id's SessionEnd; project sessions follow the current setting) so `control.resume` keeps it
  (`remote_of`: a standing desk's own column first, and only while `[launch] remote_control` is on too, as in
  `standing.remote_allowed` for restore and reconnect; `relabel.detach` clears the record, parent or not, so a worker the owner takes
  over resumes with the project setting). "Off" only omits the flag: Claude Code's `remoteControlAtStartup` overrides it.
- Options offered in New session come from Claude Code: models from its catalogue cache,
  effort levels from `claude --help`. "Default" adds no flag. A tier (`tiers.py`, #187) names a model and effort
  from config.toml's table (`tiers.launch_opts`): a model or effort the owner named always wins over a role, and beside
  a named tier replaces only that half; Claude Code's own aliases (haiku, sonnet, opus) are accepted. Claude Code's
  model and effort lists are required (unreadable refuses, as before tiers); Grok's come from its own
  `models_cache.json` (`grok.Adapter.catalogue`: hidden models left out, each model's own efforts, `efforts_for`), and
  an effort one model does not take is refused (`tiers.model_efforts`); while that file cannot be read Grok takes what
  config.toml names, and no effort flag. The page picks models and efforts from dropdowns only (`modelField`,
  `effortField`: the saved value always offered; typing only when a list cannot be read). A `role` gives the tier when nothing is named; "default" adds no
  flag; review1 is the tier of Claude Code's /code-review, review2 of Grok's reviews and Claude Code's second review.
  Who reviews is not a tier setting (rule 9, `checks.reviewers`): review2's provider and `[reviews] other_than_author`
  are still read, so old configs load, and no longer used. A night task whose start is
  refused is never disabled: it waits `NIGHT_RETRY_AFTER` behind the others, shows its reason under Lined up
  (`night_refused:<id>`, cleared by `forget_refusals`) and in the night's note, read live (`clock.night_note_now`), so a start
  or a Remove drops it at once; any enabled night task reads as queued (`clock.health`); a role's
  effort is dropped, not refused, when Claude Code's levels cannot be read (a failed read is not cached), and the card
  says so (`dropped` in the record, `tier_note`). The tier, model and effort are kept per session (`tiers.record`) for
  its card. `control.resume` and `standing.restore` pass no model or effort to Claude Code (`tiers.resume_opts`): it
  keeps the saved model and the owner's own /model or /effort; guessing those from the transcript found a new hole in
  every review. Grok keeps no saved model or effort, so its resume passes the recorded ones (`--reasoning-effort`). The server's copy is in force
  (`tiers.use`, read by quick chat and the brief through `in_force`, as by launches), and the owner's page settings
  lie over it (`tiers.effective`, kv `model_settings`: Admin, Models; `projects.tier`: a project's card, for
  `PROJECT_ROLES` only; `tiers.tier_owner`: the nearest folder at or above with a tier set, read only; a save writes
  the folder's own project (`allow.project_of`), never a parent's, and returns `tier_view` for the card to redraw; plans and launch jobs saved before the column with no model or effort were set to `default`). A saved setting that cannot be used (a provider whose table left config.toml) is left out on its own
  (`tiers.overlay`: each kept only if the result still loads), said on the card of each start (`dropped`) and beside
  it in Admin, Models, and kept by a Save until the owner drops it. While config.toml's tiers cannot be read (`tiers_error`), a Save is
  refused (`CONFIG_FIRST`): the form sends only what differs from the base, so a saved value equal to a default would
  be dropped. `tiers.save_settings` and `tiers.save_project_tier` have one caller each, the page's
  routes (a test checks): a tier spends the owner's plan. A page change applies at once; a config.toml edit needs a
  restart.
  `tiers.problems` names a Claude line Claude Code would refuse (`nd tiers`, New session); quick chat and the brief
  never pass an unlisted model to `claude -p` (`role_opts(adapter=)` keeps their own).
- A role (`[roles]`, Admin, Models) or a project's card may name a model of its own instead of a tier,
  `agent:model effort` (`tiers.parse_custom`, owner: "select the model and the tier"): it applies only to that agent
  (`tiers.fits`; others keep their role's tier, or no flag), is checked against what that agent lists when saved
  (`check_custom`, with the server's adapters), and a session's card shows it as custom. The chief and the support
  desk are roles (`DESK_ROLES`): desks are only ever resumed, so a Models save that changes what either starts on
  (its choice, or the tier it names redefined: compared by `resolve`) marks the desk through `tiers.switch(...,
  move=False)` (`move_desks`); the clock's `apply_pending` moves it once its turn is over, never the request, and a
  failure after the save is said in its reply. Default keeps the model it is on. Only a desk still on its role's
  previous choice moves: a desk is marked (kv `desk_follows_<sid>`, carried by /clear) "role" when made by its role
  (`agents.call`) or handled by a Models save, and "hand" by the page's Tier button (Default too), which it then
  keeps, said. A desk with no mark yet is judged once by the tier name it recorded (`tiers.on_role`: no record is
  Default, never a role's model it never ran on), never by model and effort, and marked either way ("kept" when off
  its role: it keeps its model, said without claiming a Tier-button pick). A refused move is said and owed
  (kv `desk_retry_<sid>`): the next Models save tries it again, whatever it changes. A card reads the agents' model
  lists only when its Model… opens (`/api/models/agents`: Claude Code's levels come from `claude --help`). A project's
  change applies to new starts only.
- What Default (no flag) starts an agent on is `tiers.default_shown` (owner item 715), shown beside each Default chip:
  `adapter.default_choice()` reads only `model` and `effortLevel`: for Claude Code `ANTHROPIC_MODEL`, else the folder's
  `.claude/settings.local.json` and `.claude/settings.json` (the project card), else the user's settings.json (an alias
  named by the newest main model of that family, by version; an `env` block naming or remapping the model is said as
  "set by env in settings.json", never guessed; managed settings are not read, and the title says the source and
  what can override it);
  Grok's `settings_cache.json` `default_model` and `models_cache.json` (never `auth.json`). `tiers.role_defaults`: quick
  chat and the brief show their own no-tier model (`quick.NO_TIER_MODEL`, `news.NO_TIER_MODEL`), the chief and the first
  reviewer Claude Code's. Unreadable or failing is said as unknown, never guessed, never an error.
- A live session's tier is switched only from the page (`api_session_tier`, refused while the review queue or the
  night shift owns it) by end + resume, never by typing `/model` or `/effort`: in Claude Code 2.1 both save the choice
  as the owner's default for every new session. `tiers.switch` moves it at once when `tiers._why_wait` is None
  (inside Nightdesk, a saved transcript to resume, `updates.why_not` with a 50 s settle past `loops.FINISH_GRACE`, a
  fresh idle reading from `adapter.live()`, an empty input box), else it waits
  (`tier_pending_<sid>`, moved by /clear to the new id) for `tiers.apply_pending` (clock, `PER_TICK`, each refusal its own). It
  asks `control.resume_blockers` before ending, keeps the long-lived token if the process ran on it, and says a failed
  move in `tier_failed_<sid>` (the Tier button), an end refused after it stopped the chat too. The last check, the claim and the end run under mail's `_DELIVERING` lock,
  so no mail is typed into a chat about to be ended. `control.resume` claims the start with one conditional UPDATE
  (status not live or starting), so a Resume click and a tier move never start one conversation twice.
  `standing.restore` runs once at startup and does not claim: a status left at starting by a pane that died must
  not stop the next restore. A move claims the
  pending mark first (`_claim`), so the page and the clock never both move one chat. A switch's model and effort go
  with the next start only, whichever it is (`tiers.switch_opts`: its own move, the owner's Resume, a restore); that
  start calls `tiers.started` with the flags it read, which ends the wait and the failure note only if no newer
  switch came in meanwhile (when the pane opens: a start that then dies is #159). The move restores the wait before
  resuming, so a switch picked during its end wins. A live status other than exactly idle (or none: an unreadable status file) holds the move; any exception while moving is caught, said and never retried. A failed move keeps the wait, so a Resume
  still takes the new tier, and its note stops the clock retrying. Default stores an explicit `default` record: no flag, so the chat
  keeps the model it is on.
- Live checks that need a real agent use a scratch data folder, a scratch tmux socket, the
  small model and `remote_control = false`.

## Interface rules

- The frame and its vocabulary are specified in `SPEC.md` section 11a. Each phase builds its
  screen inside that frame.
- A control for an unbuilt phase is rendered with the `off` class and a title naming the
  phase. Never fill a screen with sample data.
- Only `working` and `waiting` earn a tint or glow. Idle and ended stay dark.
- Before a session's first reply the status line reports 0 tokens and 0%. That is stored as
  unknown, and the page shows a dash or the transcript's token count.
- The Night Office reads only what the agent writes: `beat` is seconds since the transcript was
  last written (None if unknown, never 0), `doing` is the last tool call in a few words, read
  from the transcript's last 96 KB only while working and cached on mtime and size. Windows are
  updated in place, never redrawn, so their flicker does not restart on each poll.
- The Night Office folds to name plates (`data-size="compact"`, kept per browser): a small pane and the name per
  session, never bare lights. The street's summary is the fold button (`#towersize`, ▾ / ▸, `aria-expanded`).
- Sprites are drawn here as rows of palette letters; never copy art from elsewhere. A season has
  a calendar day in `theme.js` (`T.season`) and a scene in `season.js`; a test checks both, and
  that every sprite uses only palette letters. Sprites scale by whole pixels only.
- Scene packs live in `packs.js` (loaded before `season.js`), drawn the same way and never copied from a show,
  film or game: original scenes in a genre, not its characters. The exceptions, the owner's own decision, are Star Wars (the
  `starwars` theme and season, May 4), Star Trek (the `startrek` theme and season, September 8) and
  Battlestar Galactica (the `galactica` theme and season, September 17). Never name anyone outside the project in connection
  with them, in the repository, its history, release notes or pull requests: how the owner decided is private. Their sprites are still drawn here, pixel by pixel; the
  exception covers the subject, not copying art. No other franchise without the owner's word. A franchise is a
  scene, not a season (`FRANCHISES` in season.js): listed under Scenes and shuffled with the packs (so it has a
  `champ` and a `shot`), and still shown by the calendar on its day.
- Star Trek's away teams are one sprite each (`awayTeam`: standing, stride, firing, transporter, gone) played by
  `Season.away`: a new spot each round, an alien ahead, then out. Timers, not CSS, because the spot changes; the loop
  ends when its element leaves the page, and never runs with Motion off (frame 0 shows them standing). Warp (`.fly.warp`) and cloak (`.fly.cloak`) are sky flags, and so is Galactica's jump (`.fly.ftl`: a flash in, a
  crossing, a flash out). A `pile`
  street entry heaps copies of a sprite by the hour (`Pixel.pile`, `Season.heapSize`); `tick` redraws it when it grows.
  Shuffle (`seasonal = shuffle`) walks a fixed shuffled order by time slot (`Season.pickFor`), so every device agrees; the handover battle runs only when visible and
  never with Motion off. A scene picked while shuffling is held, not pinned (owner, item 490): `shuffle_hold` is
  `<end of the slot, epoch seconds>-<id>` (an end time, so time zones agree), saved with the look, shown until then.
  The scene's name: `Season.draw` calls `window.NIGHTDESK_ON_SCENE` (app.js `sceneTag`): a caption only when a
  shuffled draw follows a shuffled draw (a load picking up Shuffle is no arrival), tap or hover for Keep this one /
  Back to shuffle (`setLook`, the one writer of a look setting from the page), signed in only. A test runs `node` over every pack: palette, sprites, champion, shot.
- A look belongs to a project folder (`looks.key_of`), so every session there shares it. A role desk is
  keyed `role:<role>` instead, so the chief and support have their own windows; the chief keeps the look
  its folder had. New keys get
  a random look among the least used. `LOOKS` in `looks.py` and the ids in `looks.js` match (a
  test checks), and every look has two or more frames.
- README screenshots (`docs/screenshots/`) are taken from `scripts/demo.py` only, never from a
  real install.
- Nothing may widen the page: grid and flex children that hold text get `min-width: 0`, and
  notes wrap long links (`overflow-wrap: anywhere`). Check `document.documentElement.scrollWidth`
  equals `innerWidth` in `shot.py --eval` when a layout changes.
- Check interface work with `scripts/shot.py` at 1600x1000 and at 390x844 `--mobile`, against a
  scratch server (`NIGHTDESK_DATA=... nd serve --port 4799`), never the real one. Reference
  screenshots of other people's boards stay outside the repository.

## Office rules

- Agent templates are in `templates/agents/`. `{{ND}}` is replaced with the path of this
  install's `nd` when installed. A template must never contain `initialPrompt` (a test checks).
- A role desk is created once as its agent and only ever resumed; `standing.role` records it.
- Calling the chief in (owner, item 521) costs the owner's plan, so it is always asked: `./install.sh --service` ends
  with `offer_chief` (only at a terminal, only with no chief desk; never in CI), and the empty Chief tab has Call the
  chief. Both use `agents.call_in`, which installs the template only when there is neither a desk nor an agent
  file, never replacing one. `nd desk chief --install` refuses until the hooks are installed.
- `mail.framed()` is what a recipient actually sees. The reply hint must use the full path to
  `nd`: sessions do not have it on their PATH.
- Anything started from inside a session must not inherit `NIGHTDESK_LAUNCH_TOKEN`,
  `NIGHTDESK_SESSION_NAME`, `TMUX` or `TMUX_PANE`: `tmuxctl.clean_env()` drops them.
- A scratch server must use its own tmux socket (`[tmux] socket` in its config). With the real
  socket, its mail loop would type into the owner's real sessions.

## Whiteboard rules

- `board.press()` is the only writer of `presses`, and `server.api_press` (signed in, same
  origin) is its only caller. A test greps for this. Never add a CLI or mail path that presses.
- A rule whose agreed text begins "Replaces rule N." (or "Replaces rules 2 and 4.") retires N when the owner says
  YES (`board.retire_replaced`, `rules.retired_by`); only the start of the text counts. Reopening it gives N back.
  `board.settle_replaced` runs at startup for rules agreed earlier. `nd rules` lists retired rules as one line each.
- A press is mailed to the chief; the mail is a notice, not proof. The chief template tells it
  to run `nd press verify N`. Keep that sentence in the template.
- In process is `board.view`'s `following` (answered lines still going on) plus open tasks; the page and `nd board show`
  both read it, so they always agree. "Still going on" is `board.follow_pending`: open follow-up work (not the owner's
  to-do, not Waiting on others, never a note), or an open loop until a done office task reports the work. `nd board
  done N` (`finish`) also closes an answered decision; its answer and press are kept.
- The board page never redraws while an inline LATER or CHAT box is open.
- The page opens on Chief (`landingTab`), except a first look (no saved tab, no link) with no chief and every board
  list empty (`emptyBoard`; `BOARD_LISTS` matches `board.view`, a test checks): that opens on Now, unsaved. A device whose last tab was Now opens there (localStorage
  `nightdesk.tab`, only `LANDING` tabs). A tab in the link wins. Waiting on you is oldest first (`ORDER BY id`) and
  each line says how long it has waited (`waitedChip`, from `created_at`). An open decision carries its asker's state
  (`_row`), except a role desk's (idle by design); the page shows it only when the asker is idle or at a question.
- Done is `board.done_lines` (a span of local days, at most `MAX_DONE_DAYS`), not `view()["done"]`: each line's
  `project` is the folder of its session (or its poster), never guessed from its words; role desks and Nightdesk
  are `OFFICE`. The old read ticks (`items.read`, `/api/items/N/read`) are no longer drawn.
- Folds: `prefs.save_fold` (kv `board_folds`, `/api/board/fold`), keyed by the section's class key. Waiting on you
  (`NEVER_FOLDED`, in prefs.py and app.js) is never folded, so a decision cannot hide.
- Waiting on you in a session's own window (owner via the chief): `board.view`'s `in_window`, drawn under Waiting on you
  with Open its window (`windowLine`, `interact`) and counted on the Chief tab (`waiting_count`). Two kinds: a session's
  own `nd board ask ... --session-own-window` (`items.own_window`, `board.is_own_window`: no YES or NO, never in
  `waiting`), and every session stopped at a question or permission check on screen (`prompts.waiting_lines`, from the
  `prompts` table, so it goes when the screen does; a tmux error keeps the row, so it never flickers, a pane that
  cannot be proven drops it; left out for a session with its own ask). A live session `waiting` `UNREAD_WAIT` (3 min) with no question read gets a
  line saying Nightdesk could not read it (replaces the old away-mode note's fallback; Remote Control's box closes first),
  and one notification per wait (`notify.questions`, kv `notified_unread_<sid>`). `board.settle_own_window` (clock) closes an
  own-window ask once its session moves on: the owner's own message in its `turns` after the line was posted
  (`board.owner_turn`: mail.framed's headers for the chief, sessions, the clock, the board and the monitor do not count), a question seen on its
  screen while the line was open gone again or replaced by another (kv `own_window_q_<id>`, its telling line and option labels, `prompts.identity`, not
  the screen hash, so moving the cursor is the same question; recorded as the screen is read, `prompts.stand_for`, so a
  quick answer is seen: Ctrl+X o and numbered dialogs add no message), or the session not running. One with no question ever seen waits for the
  owner's message: stuck at something unreadable looks the same as a dialog already gone. A closed one stays out of Done (`view`, `done_lines`). Its board line is the one
  notification: `notify.questions` sends none for the question it stands for (same identity); another step rings. `press` refuses YES, NO and
  LATER on one. `--session-own-window` names the caller's own session (the chief's too), or `--session NAME`.
  The agent templates and the hook tell sessions to post one in the same turn their permission check stops a step.
- Waiting on others is a `task` line with `items.waiting_on` set (`board.is_waiting`): never In process. `board.chase`
  (clock) marks one past `chase_days` once (`chased_at`, compare-and-set) and mails the chief; `rearm` clears it. Any
  line posted `--follows N` closes it (`_settle_waiting`). The owner's DONE on it is a `done` press, so
  `press` accepts `done` for `is_todo` or `is_waiting` lines only.
- In process and You said you'd do lines have CHAT: "Ask the chief" is the `chat` press; "Ask <session>" is the
  owner's own reply with `item` (`api_reply`), which names the line and asks for the answer as a `--follows` note.
- Every board line is built by `boardRow` (or `itemRow` for an item): lead, text, one meta line, actions.
  Never append chips or buttons to a `.cline2` directly; they go in `meta` or `acts`.
- The board is panels in CSS columns (`.cgrid`): `chalkSection` gives each a class from its title (`s-<slug>`),
  and `RANK` in `drawBoard` orders them; a new section needs a place in `RANK` (a test checks). Panels scroll inside.

## Clock rules

- `clock.tick()` runs every 30 s; each part is separate so one failing never stops the rest.
- Autopilot is the free pulse plus a gated wake. Never make the chief poll: a model on a loop
  spends the owner's limit and fills its own context.
- Claim before fire: `fire_due` writes the next time with a compare-and-set before firing.
- A session's blocks last: `guard.record(..., blocks=)` keeps the launch's own `--disallowedTools` (the night list, a
  review's read-only list), and `guard.resume_rules` gives them, with the guard rules, to `control.resume` and to
  `standing.restore` (which gave none before). `/clear` carries the guard record (never its one-time `rewrite_item`) to the new id: the
  conversation this process ran last, kept per process at each SessionStart (kv `proc_conv_<pid>_<start>`; latest event
  only for a process started before that was kept). The launch's own blocks are lifted only on the signed-in page
  (owner, item 620, and the chief: a terminal cannot prove it is the owner): the Interact window's "Lift its starting limits"
  (`/api/sessions/{sid}/lift-limits`) or "Keep at a desk" (`standing.add(..., by_owner=True)`), through
  `guard.lift_blocks` (Grok's read-only marker too); the guard rules stay, and a running session keeps them until its
  next start. `nd session --detach` and `nd standing add` keep them and say where to lift them (`guard.has_limits`). `standing.add` clears a worker's
  Remote Control record when the desk may have it, and writes "0" when it is set off. `standing.restore` wraps
  with the Claude token only for Claude Code.
- Night workers get `--disallowedTools` early in their argv: it takes a list, and anything after
  it that is not an option (the prompt) would be swallowed.
- Claude Code asks to trust a folder again when it becomes a git repository. Unattended work
  checks `adapter.folder_trusted()` first; nobody can answer at night.
- A scratch server imports the owner's real transcripts too. When checking a live test, filter
  by the test's own session names.
- Installed agent files are the owner's. `nd agents update` replaces one only if it is unchanged
  since install (hash in `<data>/agents.json`); otherwise it writes `<name>.md.new` beside it.
- Weekly upkeep (`upkeep.py`, owner item 562): `upkeep.save` is the only writer of the `upkeep` table and
  `server.api_project_upkeep` its only caller (a test checks); nothing is ticked by default. `upkeep.arm` (clock) queues
  each tick once per ISO week from `ARM_FROM_HOUR` on its day as a `kind='night'` job keyed `system='upkeep:<key>:<id>'`;
  the night shift runs the owner's own queued tasks first. `_start_night` records where it started (`night_start:<run>`:
  branch, base, sha), so `upkeep.finished` counts only the worker's own commits: one Done line, plus a note to the chief
  to hand a branch with commits to the project's session for a PR. A routine's text never asks to push, open a PR,
  merge or deploy (a test checks); the night blocks stop them anyway. A drafting routine (verify skill, threat model)
  is offered and armed only while there is nothing to keep.

## Delight rules

- A notification is a title, a short summary and a link. Never a session's content. A line in a
  private workspace becomes "Something in <workspace> needs you." `notify.compose` is the only
  place that decides the wording.
- Web push goes only to the browsers' push services (`webpush.PUSH_HOSTS`). The VAPID subject
  names the software, never the owner.
- Quiet hours hold; they never drop. Lines answered meanwhile are not sent.
- Quick chat runs with `--tools ""` and `--setting-sources ""`, so no hooks fire and it is not
  a session. Claude Code still creates an empty project folder for `<data>/quick`.
- The morning brief is the only print-mode run with tools, and only `WebSearch,WebFetch`. Its
  topics live in kv `news_topics` (runtime data); repository defaults stay generic.
- Print mode writes `~/.claude/sessions/<pid>.json` too; liveness skips `entrypoint: sdk-cli`.
- Theme colours live in `theme.css` and `themes/*.css` only. A light theme (`light: true` in `theme.js`) must also set
  the light-page variables (`--on-accent`, `--shadow`, `--grain` and the rest; a test lists them); under
  `data-light` the masthead is a dusk grey (`--sky`, mixed from the theme's ink and page) and window panes are grey
  glass (`--glass`, `--glass-2`, `--glass-edge`; dark themes fall back to black). Auto is a mode (`theme_light`, `theme_dark`), not a theme. Those three keys are saved on
  the server (`prefs.py`, kv `look_*`) and copied to localStorage, which draws the page first; motion and seasons stay per browser. Components use `var(--accent)` and
  `color-mix()`, never a literal accent colour (a test checks).
- The celebration fires on a seen transition to zero, never on a page that loads at zero.

## Host screen rules

- Linux and X11 only: on macOS `screen.x11vnc()` is None and opening it says so.
- Off until the owner turns it on (kv `host_screen`). The WebSocket has the terminal's checks plus
  that switch, and closes when either goes.
- The display is the one the owner's Chrome draws on. Chrome rewrites its own environment block,
  so `screen.find_display` reads `DISPLAY` and `XAUTHORITY` from its parent processes.
- x11vnc listens on no TCP port. This build listens on IPv6 by default and ignores `-rfbport 0`
  there; only `-rfbport 0 -rfbportv6 0 -no6 -noipv6` together close every port (`-localhost`
  re-adds `::1`). `screen.start` checks `/proc` for a listening socket and stops it if one exists.
- Other remote desktops (Splashtop, RDP, the VM console) must keep working. Never add an option
  that changes the display for others: x11vnc turns key auto-repeat off by default, so `-repeat`
  is required; no `-xrandr`, DPMS, `-scale`, `-solid`, `-blackout`, or clipboard sharing. A test
  lists the forbidden ones.
- A `--screen` question's YES means "start the sign-in" (or "look at this there"): the line stays under
  In process with its Open host screen button (`board.screen_running`, `view()["signing_in"]`) until a
  session closes it with `nd board done N`, or a follow-up replaces it. A follow-up replaces it for
  good: when that follow-up is done (`finish`, a Done press, or `nd board done "..." --follows N`),
  `board._settle_parent` moves the host-screen line to Done; only a withdrawn or dismissed follow-up
  hands the button back. Sessions start the sign-in on the owner's
  display with `eval "$(nd screen env)"`, so the browser opens where the owner can watch.
- Done on screen (`board.screen_done`, `/api/items/N/screen-done`) is not a press: it mails the asking session the
  owner's own reply about the line (a loop) and the chief a notice, and changes nothing on the item. The line still
  closes only as above. Its chip is `asker_name`/`asker_activity` from `_row`.
- The viewer zooms itself (`screen.js`: −, Fit, +, a two-finger pinch, Ctrl+wheel); the picture has `touch-action:
  none`, so a finger never scrolls the page and drags on the screen at once. A touch is a gesture first: a tap clicks,
  a drag pans when zoomed in and drags on the screen at Fit, a finger held still `HOLD_MS` is a press held until it
  lifts. A mouse or pen goes straight to the screen.
- One viewer at a time, `-once`; Nightdesk stops x11vnc by its own process group, never by name.
- Check input on a throwaway display (`Xvfb :77` with an xterm, `screen.find_display` patched),
  never on the owner's real desktop. Screenshots of the real one are blurred and deleted.
- Starlette's test client sends `Host: testserver` on WebSockets; tests pass `host: localhost`.

## Update rules

- Off until the owner turns it on (kv `updates`). While on, sessions Nightdesk starts get
  `DISABLE_AUTOUPDATER=1` (`updates.session_env`, used by `control` and `standing`), and the system
  routine `update` runs `claude update` at `updates_at`. `reap_commands` leaves system routines alone.
- A session's version is its process's executable (`/proc/<pid>/exe` → `versions/<v>`). Behind =
  older than the installed one. It is moved (control.end, then control.resume: the conversation is
  kept) only by `updates.why_not` returning None: live, idle 10 minutes or more, no prompt, no
  queued mail, inside Nightdesk, no background command or dialog on its screen. Two per tick, and
  only within three hours after the update time, unless the owner presses the button in Admin.
- The night's moves are collected (kv `updates_moved`) and posted as one Done line when everyone is
  current or the window closes, naming anyone still behind and why.

## To-do rules

- `items.yours`: the work is the owner's. A `todo` line (task) or a YES on an `ask --yours` line
  shows under **You said you'd do** until the owner presses Done (`press` action `done`, mailed to
  the chief and verifiable) or the chief closes it with `nd board done N`. `board.is_todo` is the
  one definition. In process never shows the owner's own work.

## Loop rules

- Mail from the chief (`kind='mail'`) or the owner's own reply from the page (`kind='reply'`) to
  any session but the chief opens a loop once delivered, unless sent `--fyi`. Broadcasts never do.
  The first pass on a database only sets the starting message id, so old mail is never reported.
- A loop closes as answered when the recipient mails the chief. Otherwise the clock closes it as
  finished (a Stop after delivery, then idle for 45 s), waiting (at a question 2 minutes),
  stopped (ended or lost) or quiet (90 minutes), and the chief gets one `Open loops` message
  listing them. Each loop is told once. Detection is free; only the chief's reply costs.
- A loop's board item is `messages.item_id` (`nd mail send --item N`), else the first "item N"
  in the chief's own words. An answered item with an open loop, or with an open follow-up
  (`items.follows`), is drawn under In process until it settles.

## Token rules

- The long-lived token from `claude setup-token` lives only in `<config>/claude-token` (regular file, ours, mode
  600, one token). The owner puts it there; Nightdesk never writes, copies, logs, shows or refreshes it.
- Anything handed to tmux is on a command line. So `claude_token.wrap` adds only the file's path: `with_token.py`
  (stdlib, run with `-I`) reads it inside the session's own process, sets `CLAUDE_CODE_OAUTH_TOKEN` and execs
  Claude Code (same pid and start time, so proof holds). Every `tmux.new_session` for an agent goes through it (a
  test counts them). An unusable file starts the session without it and says why, never what the file holds.
- `CLAUDE_CODE_*` is a scrubbed marker, so the token never reaches the tmux server or a nested launch.
- A session's own commands do inherit it, as with any environment variable: an agent printing its environment
  would show it.
- The token is the fallback, never the default: Claude Code refuses Remote Control to a session on it. `wrap` uses
  the wrapper only when the stored claude.ai login is missing, unreadable (macOS Keychain) or lapses within a day
  (`stored_login_until`, expiry fields only, never a token), or when forced (`resume(..., with_token=True)`).
- `logins.py` (clock): a session showing Claude Code's sign-in error is ended and resumed with the token when it
  started before the token file was saved or runs without the token variable (`procs.env_has`), safely and once per token; otherwise one `screen` task line asks for a new token and
  finishes itself when one is saved. Never type into a login prompt. The error is matched by its shape (an error
  phrase, then `·`, then `run /login`, at a line start): sessions quote "Please run /login" in prose.

## Leak rules

- `leaks.refuse_secrets` runs on every board line, chat, reply and draft (`board._clean`, `_opt`), every message
  (`mail.send`) and quick chat. A key-shaped text is refused with the kind it looked like, never the text, so it is
  never stored, mailed or typed into a session. Tests assemble key-shaped values at run time: never commit one.
- Cleaning up a leak: find it by hash, never print it; mask in place; then checkpoint the WAL, `optimize` the fts
  index and VACUUM (`secure_delete` is on). Text in a live screen or already sent to the API cannot be taken back.

## Card rules

- A project card is built when read (`cards.card`), never stored, so it cannot go stale. The one stored part is
  the owner's note, `projects.note`, written only by `/api/projects/card` and New project (signed in, same origin);
  no CLI or mail path writes it, so a session cannot put words in the owner's mouth. A session may draft it
  (`nd projects NAME --suggest`, `projects.suggested`); the page offers the draft, and only the owner's Save makes
  it the note (and clears the draft). The hook never reads drafts.
- The hook hands a new conversation (`startup`, `clear`) its project's note from `<data>/cards/<key>.txt`, nearest
  parent folder first. `cards.key_of` and the hook's `card_key` must agree (a test checks); `cards.sync_files`
  rewrites the copies on every start. A remote URL is shown without any user name or token in it.
- Checks on a card (docs/UPKEEP.md, owner item 562) are read from disk when the card is read, never stored, and say
  only whether a thing is there: `verify_skills` (`.claude/skills/verify/SKILL.md` at the top or nested, a bounded walk
  that follows no links and skips `VERIFY_SKIP`), `project_docs` (PRODUCT, DESIGN, SECURITY from `docs/` then the top;
  a missing one is missing, never empty) and `threat_model` (a SECURITY.md heading naming threats or what is not
  protected; None when there is no SECURITY.md). The card never rates a document. The flag is never a board line.

## Agent rules

- A second agent: `docs/SECOND-AGENT.md` (Grok Build). `registry.rows()` is what runs, `registry.known()` what the
  allow-list offers (an agent can be known before it is enabled).
- A Grok session is `grok_runner.py` (stdlib, `-I`) in a tmux pane: each prompt is one headless `grok -p` turn on the
  same session id (`-s` until a turn exits 0, then `--resume`). It writes `<data>/grok/run/<pid>.json` (state),
  `transcripts/<id>.jsonl` (its own format; `adapters/grok.py` scans it) and `done/*.json` (one per turn). The adapter
  is `typed = False`: nothing is ever typed into its pane; `mail._deliver` calls `adapter.send` (an inbox file) after
  `budget.check`, and `prompts.refresh` and `standing._live` skip it. It is proved by the runner's command line
  (`--session-id <id>`), never by a pid alone.
- A second agent never shares a tree: `control.launch` makes a worktree beside the repository
  (`worktrees.create`: `<repo>.<agent>-<slug>`, branch `agent/<agent>/<slug>`) and refuses outside git;
  `allow.project_of` maps a worktree to its repository's project. Nightdesk never removes a worktree by itself:
  only `nd worktrees prune --item N` does, after the owner's YES on the Sunday survey's line (`cleanup.py`). It moves
  each to `<worktree's parent>/.nightdesk-archive/` (`git worktree move`: files, refs and reflogs stay; kv
  `worktree_archived:<path>`, read by `cleanup.archived`), and `cleanup.sweep` (clock, Sundays) deletes it `ARCHIVE_DAYS`
  (30) later, owner item 610: `why_kept(..., archived_at=)` again (every survey check except `_ours`, plus "used since it
  was archived", from the newest HEAD reflog entry's own time and sessions' last_seen, `_archived_use`, never file
  times: git gc rewrites logs/HEAD), the live and status checks just before, then `git worktree remove` (never --force; a refusal or
  any reason keeps it and says so) and `git branch -d` on the recorded agent/... branch if it is still on it. A
  record whose folder is gone is dropped; a folder git no longer lists is never deleted. The sweep deletes only while the survey line is still answered (or
  closed) YES (`_yes_taken_back`). The record is written before
  the move; Done lines (`_report`) carry counts in the summary and paths in the detail, a refused one is kept for
  `_retry_notes`; the sweep files its line by `_workspace_of` at sweep time.
- The Sunday survey (`cleanup.py`, `weekly.py`; owner items 562 and 577): `cleanup.post` looks only at worktrees in the
  `worktrees` table, and only the one Nightdesk made at that path (`_ours`: its admin folder's `commondir` was
  written at most `SAME_WORKTREE` before the row's created_at and never after it); rows git no longer lists are dropped. Kept: a worktree the owner said NO to (`_declined`: never offered again until used since it was listed); a live session (its recorded folder, or the current folder of its proven process or its
  descendants at any depth, `_proc_cwds`, every open run whatever its session's status, plus every process of this user (`_own_cwds`; one that hides its folder is unknown unless its comm is in `HIDDEN_DAEMONS` (ssh-agent, gpg-agent,
  systemd) or the owner's `[worktrees] skip_processes` in config.toml (empty by default); the kept reason names the
  process and that setting; `_proc_cwds` applies the same list to a session's descendants, never the agent itself, `_skippable`). A
  survey still blocked after `FAIL_TRIES` posts one note naming every such process (`_blockers`, once per pid; all counted and advised, `MAX_NAMED` shown, never "?"; anything unknown without a name is carried as `UNNAMED` + why, so a partial list never reads as the whole cause; macOS lsof giving up names nobody, and each process it missed is read again before it is named; a process is named only when lsof listed it without a folder, never when lsof failed (`LSOF_FAILED`), and only an absolute path from lsof is a folder (it writes errors there); every open run's pid whose start and boot agree (or cannot be read) is named as a session's agent; session reads, their descendant walk and macOS's re-read of what lsof missed stop `SCAN_BUDGET` after the first unknown (a healthy scan is never cut); a skippable child is skipped before an lsof failure counts, and only the time such failures take has its own limit (so a readable scan is never cut); an lsof failure names its process in the reason, never as advice (`_lsof_failed`); prune rescans a blocked worktree once, and holds it and the rest only if that is blocked too) and what fixes it (`_unread_fix`: the
  setting, or ending a session whose own agent hides its folder), and a repository git could not list, in a workspace
  whose line was not written (nothing to offer, or refused), gets its own note filed there: never a silent week. Notes come after the decision lines,
  each claimed once a week by a kv marker before it is written; a refused one is logged, never raised, and tried again on the next ticks (`_retry_notes`, `NOTE_TRIES` in all); a refused later line still writes them; a refused first line gives the week back and holds them, since the next tick may write the line, until it has been refused `FAIL_TRIES` times or the week cannot be given back): /proc, lsof on macOS; one that cannot be read, or whose children cannot be listed, keeps every worktree, and the week is not claimed for
  `FAIL_TRIES` ticks); submodule data in the worktree's git folder (`modules/`, left by a deinit); a git operation in progress (`IN_PROGRESS`: a rebase's autostash lives only there); HEAD reflog commits no ref reaches, a reflog over `REFLOG_MAX`, or refs of its own (`refs/worktree`, bisect,
  rewritten) (`_unreachable_reflog`: remove deletes all of those), desk, enabled launch job or any night job (`jobs.target`; a night job waits disabled),
  upkeep tick (`upkeep.cwd`) or unstarted Up next card (`plans.cwd`) inside; a checked-out submodule (gitlinks from
  `ls-files --stage -z`; git refuses to remove one unforced); anything uncommitted, untracked or ignored (`--ignored`: an
  `.env`); skip-worktree or assume-unchanged entries (`ls-files -v`); files in an uninitialised submodule's folder;
  a commit not in the working branch (govkit's, else `origin/HEAD`'s, never HEAD; unknown keeps it; a review
  worktree too); a use within 7 days (2 for `review/`): git's index, HEAD or reflog, or a session's `last_seen`/`ended_at` there
  (`last_use`). A check that raises keeps that worktree only; output is decoded with surrogateescape. Every git call has a timeout. `weekly.due(claim=False)`
  looks, the survey runs (a repository git cannot list is `failed`: nothing is claimed for `FAIL_TRIES` ticks, then the line lists
  what could be read and names the failed ones), then `weekly.due` claims the
  week; a board line that is refused gives it back (`weekly.release`). Generated cache files (`_cache_file`: `*.pyc`/`*.pyo`
  in `__pycache__`, and the files pytest, mypy and ruff write in their cache folders, by name, `TOOL_FILES`) are the one
  kind of ignored file that keeps nothing; `git worktree remove` deletes them itself (never cleared by hand: a
  committed cache is tracked). One line per workspace (`_workspace_of`: the
  nearest project row at or above the repository and any inside it or inside the worktree, by real path; folders in two workspaces get no line). The line counts
  ended sessions in those folders (they
  cannot resume). `cleanup.prune` checks each again and moves it to the archive (never `--force`); the sweep runs `git branch -d`
  only on the recorded `agent/...` branch the worktree is still on; prune uses the YES only once something was moved (git's refusal is quoted, and a `branch -d` refusal too), and marks the line
  tried (`worktree_tried_N`) before its first removal so the next Sunday is not held; a YES line closed by `nd board done` (state `done`) holds nothing.
- A second agent's transcript path is known before it starts (`adapter.transcript_for`), so `control.launch` records
  it and `import_live` reads its turns at once. `handoff.signin`: a turn that failed for want of a sign-in posts one
  `screen` task line (kv `signin_item_<agent>`); the next turn that works finishes it.
- Primary and guests (item 549): `allow.primary` (Claude Code unless the owner chose another allowed agent; only
  `allow.set_primary`, from the page). `control.launch` makes any non-primary agent a guest: own worktree, guest rules;
  everyone gets the no-rewrite rules unless `--allow-rewrite N` passes `guard.rewrite_ok`. `guard.record` keeps the
  choice per session (kv `guard_<sid>`) and `control.resume` reapplies it. Grok: `--deny` plus the ACP runner's own
  answers (`grok_runner.refuse`, `--confine`); Claude Code: `--disallowedTools`. What this cannot stop is listed in
  docs/SECOND-AGENT.md; keep that list honest when adding a rule. Never add a blocking hook for it.
- No Claude token on another agent: `claude_token.wrap` is applied only when `adapter.name == "claude"`.
- `budget.totals` (owner item 698): a second agent's usage card is its own per-turn figures from `agent_spend` (Grok's from
  `grokcost.totals` once it has any, owner item 801; `tokens` =
  input + output + cache writes, `cache_read` beside, from Grok's `--output-format json` usage; NULL is unknown), over
  5 hours and 7 days. No percent: Grok reports no plan limit, and the card says so.
- `budget.py`: how the owner pays, set only from Admin, Agents (`/api/agents/second`). `plan` (default; owner: "it
  just spends until I get blocked, kind of like claude"): `check` holds nothing; the plan's own limit stops it.
  `cap` (pay per use): a weekly dollar ceiling; none set means it does not run, and a turn with no reported cost is
  unknown (NULL in `agent_spend`) and holds new work until the owner's Carry on.
- `handoff.drain` (clock): each finished turn records its cost and mails a report built from git (branch, base,
  diff stat, uncommitted files, tests Nightdesk ran via `nd report --tests`), the agent's words last and marked
  unchecked, to the asker, the parent and the project's desks (`fyi`). The receiver reruns the tests. A send that
  raises leaves the file for the next tick to try again; its cost is recorded once all the same (kv
  `spend_recorded:<agent>:<file>`, cleared when the file is handled).
- `_me` knows a second agent's commands by `NIGHTDESK_AGENT` and `NIGHTDESK_AGENT_SESSION_ID` (set by the runner),
  only for an agent in `agents.toml`. `nd handoff --to grok "TASK"` starts one from a session, which gets its report.
- `review.start` (`nd review PR`): the other agent reviews, in a worktree at the PR head (`worktrees.create(...,
  base=, prefix="review", unique=True)`: a path never used before, `pr-N-<head7>-<time>`, so no review finds an earlier
  review's /code-review result in a reused folder and records it as its own, #159), read-only: Grok in plan mode with `READ_ONLY_DENY` (remembered in
  `<data>/grok/readonly/<id>` so a resume stays read-only), Claude Code with `control.READ_ONLY_DISALLOWED`. The
  review goes to the asker and the chief (`handoff.recipients`), never to GitHub.
- Failover (`failover.py`): `notice` (clock) mails the chief once per window when Claude's own reading is at 100%
  (unknown never counts). `start` (`nd failover`) runs only for the chief or the owner at a terminal, and only on a
  board decision answered YES with a recorded press, about that session (its `session_id` or its name), used once.
  Never automatic, never at night (owner, item 527).
- ACP mode (`[grok] mode = "acp"`, `grok_runner.AcpRunner`): one `grok agent stdio`, JSON-RPC lines (ACP v1). The
  client offers no fs or terminal capability. Agent mode has no --permission-mode or --deny, so Grok asks
  (`session/request_permission`) and `_rule_match` answers from the same deny rules: `reject_once` or `allow_once`,
  never "always"; read-only refuses edit/delete/move. `session/load` only when the agent says `loadSession`, and its
  replay is not counted as a reply. Cost from `usage_update` when sent, taken as reported (over-counts if
  cumulative); otherwise unknown. Tool calls are `{"type": "tool"}` transcript lines, which `floor.last_action` reads.
- `allow.save` is the only writer of `projects.agents` and `server.api_project_agents` its only caller (a test
  checks); no CLI or mail path. `control.launch` and `control.resume` call `allow.check`. Nothing is excluded by
  name: never add a rule that refuses an agent for a kind of project; the owner decides, warned on the card.
- Grok Build runs Claude Code's hooks by default. `nightdesk_hook.py` returns at once when `GROK_HOOK_EVENT` is set;
  keep that line first in `main()` until a Grok adapter files those events itself. A review's runner turns them off
  (`GROK_CLAUDE_HOOKS_ENABLED=false` when read-only, owner item 770): govkit's session-close and tracker hooks only
  cost a reviewer turns; Grok's own hooks in `~/.grok` still run.
- Recorded checks (`checks.py`, docs/UPKEEP.md): Nightdesk never runs a verify skill (it is instructions for an
  agent). `nd verify pass|fail` records one against the commit the caller's folder is on and refuses uncommitted
  tracked changes, and refuses when git cannot say (a failed status is never clean); `nd reviewed PR` is accepted
  only from the review session `review.start` made for that PR (`review.of`), against the head commit recorded when
  it started, and only from a folder still on it. A merged PR's range starts at its first commit's parent
  (`review.pr_info`), not at the merge base. `nd checks` reads verify skills from the PR head's tree
  (`ls-tree -z`, into submodules through `<common git folder>/modules/<path>`; None, shown as unknown, when git
  cannot read it). Each row keeps `project` (`allow.project_of`), which `moves.move` swaps like any folder and then
  re-keys `repo`. Reviewers mail by session id, and the chief is found
  by its role (`board.chief_session`), never by the name "Chief". Rows are keyed by the main repository (`checks.repo_of`, a worktree's
  common git folder) and never edited. `nd review PR --code-review` is Claude Code running /code-review medium,
  read-only, whoever built the PR; never with --fix or --comment. `nd checks PR` counts only records on the PR's
  current head, against rule 9 (owner item 765; `checks.reviewers`): the author is the PR's branch's agent
  (`agent/<x>/...`, a night branch is Claude Code's) else the project's primary (`checks.author_of`); the review is
  by the project's choice (`projects.reviewer`, `allow.reviewer`, set only on its card through
  `/api/projects/agents`), else an agent other than the author that is enabled and allowed there (Claude Code first),
  else the author's own, said as a note for the approval. Size no longer asks for anything. `--sensitive` (sign-in,
  security, permissions or data migrations) asks for a second review by a third agent, else Claude Code (its
  /code-review, or the Second Reviewer's plain review when the first was the /code-review). A record counts by its kind
  (`checks.kind_of`: a /code-review, else the agent). One review per session and commit counts: its latest record
  (`checks.latest_reviews`; rows are never edited, an earlier one is left out and said), and the brief says to record once,
  only after the review has finished (#159: a partial result, then the finished one; on #221 a result not from its run).
  `--start` (`checks.start_missing`) queues only what the current head lacks and nothing already running on that head; a refused start is reported, never hides the other, and
  `review._unused_worktree` reuses the worktree it left; `--project NAME`
  lets the chief read it from its own folder. The chief's template checks it before approving; the checks gate
  nothing until the owner agrees a rule that says so (decision 1).
- Grok reviews cost (owner item 801, after 77 full reviews cost about $266 as Grok recorded them): a Grok review is
  diff-only by default (`review.diff_prompt`: the diff, or only the commits after the last Grok review on an ancestor
  head (`reviewq._earlier`), plus git-grep call sites of the names it changes; `grok -p --tools "" --max-turns 1`,
  medium effort, headless whatever `[grok] mode` says), recorded by Nightdesk from its reply's `FINDINGS: N` line
  (`review.record_diff`, from `handoff.drain`); `nd review --deep` is the full agentic review, its `--max-turns` what
  the per-review cap buys (`grokcost.steps`, `PER_CALL` measured). Grok writes a turn's cost only when the turn ends,
  so the cap cannot stop a deep review's single turn part-way: `--max-turns` is what limits it, and the cap check
  afterwards only hands an unrecorded one to Claude Code. A recorded deep review covers a diff-only request on the
  same head (`reviewq._covers`), never the other way. Before a Grok review starts, a spent weekly
  budget (`grokcost.over_budget`, the week from Monday 00:00 UTC, owner item 812: Grok's pool resets weekly and no file
  Nightdesk may read says when; kv `grok_review_weekly`, default $10, never the old monthly key; every turn in a folder a Grok review ran in) hands it to Claude Code's
  /code-review (`reviewq._to_claude`, one line to the chief and the caller); a running one that cost the cap or more
  without recording, or a diff-only reply with no count (`_grok_stop`), is ended and handed over the same way; a
  Grok turn that failed (exit not 0: sign-in, network; `review_failed_<sid>`) is said with its cause and queued once more
  (`_retry_grok`, `RETRY_AFTER`), then handed over; one that ran out of steps (Grok's stopReason `max_turn_requests`,
  `review.STEP_LIMIT`) is handed over at once, never retried. A review's report is one message, its words cut at `WORDS_MAX`
  with a line that the full reply is in the review's window (the chief, on #225: no parts). A re-review after a diff cut
  at `DIFF_MAX` (`truncated` in its record) reads only the new commits (`after_cut`), and both reports say `nd review PR
  --deep` covers the rest; a diff-only review never cancels a queued `--deep` one; call sites stop at `CALLERS_SECONDS`. The
  usage card reads `grokcost.totals` (every Grok turn on this machine) once any are copied.
- Reviews go through the queue (`reviewq.py`, owner via the chief, 2026-12-24): `nd review` and `nd checks --start`
  only enqueue (one item per PR head and kind, never a duplicate). `reviewq.dispatch` (clock) runs one review per slot
  at a time as `review.start(..., name=<slot name>)`, so the board shows one card per reviewer. It ends the session and
  removes the review worktree (no --force; only `__pycache__` is cleared first; the review/... branch is deleted only
  while it still points at the reviewed head) once a review is recorded on that head; it ends and marks failed one that
  ends, sits idle `IDLE_GIVE_UP` after replying, or runs past `MAX_RUN`, and mails the chief. A running review whose PR
  has moved on is ended and cancelled (`reviewq._moved_on`, owner item 770). GitHub decides (`review.head_now`, at
  most every `HEAD_CHECK`; a failed read is no move); a review queued for another head only makes it ask at once,
  since a queue row's head can be older than the live one. Its callers move to a review of the new head: the one
  already queued (they join its callers), else one queued for them; each is told in one line (`_requeue_moved`). A
  desk's recovery command is `requeue_command` (the Second Reviewer's carries `--sensitive`). A review's brief (`review.prompt_for`) keeps it to the diff and the direct callers of what it changes, and
  leaves the full suite to CI: at most the tests for the files it touches. A slot runs only once
  called in (`nd reviewers on`, the owner or the chief: it costs the plan). Size asks for nothing (rule 9); a PR whose base
  cannot be read queues no review at all, since a review needs its range, and `nd checks` says so.

## Move rules

- `moves.move` follows a move; it never moves files. The new folder must exist and the old one must be gone or a link
  to it, so a session cannot carry a note to another folder. The project row keeps its name, workspace, note and
  draft; a row already at the new folder takes the old one's values where it has none, and two different notes or
  names are refused. Sessions (and sub-folders, by prefix, never by LIKE), desks, launches, Up next cards, launch and
  night routines and the look all follow. Transcripts stay where Claude Code wrote them.
- Claude Code resumes a conversation only from the folder it is saved under (`projects/<folder with every
  non-alphanumeric as "-">`, checked on every recorded session). `adapter.resume_problem` refuses a resume that would
  fail, or that would load a copy shorter and older than the transcript Claude Code last wrote. Nightdesk never
  copies or edits Claude Code's files to fix that.
- `nd projects NAME --workspace WS|none` is the page's own filing (`assign_project`) by name. Only the owner at a
  terminal files a project into or out of a private workspace: it changes what notifications may say.

## Register rules

- A project's decision register is the GitHub issue its `govkit.json` names
  (`guardrails.tracker.issues.register`, tracker enabled). Nightdesk reads it with `gh` every ten
  minutes and never edits it. An owner's answer is mailed to a live session in that repository
  (its desk first), else the chief, with the exact edit to make; the register stays the record.
- The chief mentions how many register items are open; it does not copy them onto the board.
- Every register row has CHAT beside Decide or Done (`registers.answer` kind `chat`): a question or a
  change, mailed to the same session. It answers on the owner's whiteboard (`nd board note`) and edits
  the register row itself only if the item changes; a chat never decides anything.

## Monitor rules

- A timer cannot use `nd mail` (`_me` refuses a caller that is neither a session nor a person). It
  writes `*.txt` into `<data>/monitor/outbox/`; `clock.tick` drains them (`monitor.drain`) into one
  message from the fixed sender `monitor` to the desk whose `standing.role` is `support`, never a
  session found by name, and to no one else. No Support desk: the files wait.
- The folder is read only while it is a real directory, ours, and not group or other writable. Files:
  regular, ours, opened with `O_NOFOLLOW`, plain names, 4 KB each, 5 per drain. Read files go to
  `done/`, refused ones to `refused/`, both kept 7 days. The message is framed as a script's
  findings, not the owner, with no reply hint, and opens no loop (`fyi`).

## Picture rules

- Audio, video and other files (`media`): kind from the bytes, never the name; anything unknown is `file`, served
  only as an attachment. Copied by streaming (never read whole), `MAX_MEDIA`, `FREE_AFTER` left free; a `file` is
  scanned for key-shaped text with chunk overlap. `/api/media/{id}` takes a row number, proves the hash (cached per
  size, time and inode) and serves with ranges. `shared` and `shown` keep their CHECKed kinds: never rebuild them.

- Documents (`nd show FILE.md|.txt|.pdf`) follow the same rules in their own table, `shared`: text is UTF-8 by name,
  a PDF by its bytes, key-shaped text refused. `/api/shared/{id}` serves text inline as text/plain and a PDF only as
  an attachment; the page draws text with textContent (markdown through `md()`), never as HTML from the file.

- `nd show FILE` is the one way a session puts a picture in front of the owner (the Claude app's file
  tool does not reach the page). Only PNG and JPEG, by their bytes (`shown.kind_of`), 10 MB at most,
  stored as `<data>/shown/<sha256>.<png|jpg>`, kept 30 days.
- `/api/shown/{id}` takes a row number only. The file name is built from the hash and kind in that row,
  never from the request; the bytes are re-hashed before they are served. Behind the sign-in gate,
  with the exact type, `nosniff`, `default-src 'none'; sandbox` and private caching. Owner uploads
  (`uploads.py`) are still never served back.

## Plugin rules

- Claude Code installs, enables and removes plugins (`claude plugin ... --json`); Nightdesk never
  edits plugin files or `enabledPlugins` itself. Only plugins in a catalog Claude Code knows, or
  in `templates/plugins.json`, can be installed from the page; a marketplace is added only from
  that file. A marketplace-declared install command is never accepted for the owner (no `-y`).
- Project and local scopes run in the session's own folder.
- Installed is not set up. `setup` in `templates/plugins.json` names, per plugin, the file at the
  repository root that shows it is set up and the slash command that sets it up. "Set up here"
  types only that command, only where the file is missing, only into an idle empty input.
- `/reload-plugins` is typed only into an idle session whose input line is empty.
  `tmuxctl.input_is_empty` reads the styled screen: Claude Code's grey suggested prompt (SGR 2)
  does not count as a draft; normal-weight text does.
- govkit (a suggested plugin) adds SessionStart and Stop hooks that run `node`; `node` must be on
  the saved service PATH (`nd env capture`). Its Stop hook can hold a turn open once to remind
  about trackers; Nightdesk reads that from Claude Code's own status, so nothing breaks.

## Short read forms for agents

Sessions use the `nd` command, not the HTTP API: `nd live` (who is running, a few lines),
`nd sessions --q WORDS`, `nd read NAME --turns N`, `nd mail send --to NAME "TEXT"`,
`nd mail log`, `nd launch [--tier T]`, `nd tiers`, `nd board ...`, `nd press verify N`, `nd rules`, `nd registers`, `nd projects [NAME]`, `nd projects NAME --move NEWPATH`, `nd session SESSION --rename NAME|--detach`, `nd show FILE`, `nd verify`,
`nd reviewed`, `nd checks PR`. The templates
name these; keep them in step.

<!-- govkit:start -->
# Nightdesk — Engineering Guardrails

> Scaffolded by [govkit](https://github.com/techsilon-oss/govkit) `/govkit-init`. This block is delimited by `govkit:start`/`govkit:end` markers so re-running init won't duplicate it. Edit freely — but keep the markers if you want idempotent updates.

## Standards lineage — where these rules come from

This project's guardrails are **not local inventions**. They come from upstream, and a change belongs in whichever one owns it. Read this before "fixing" a guardrail here — a local patch forks it silently and the fix never reaches the other projects.

**Follow [`docs/STANDARDS.md`](docs/STANDARDS.md)**, govkit's default working standard, and your house standard when `govkit.json` → `standards.house` names one. A house standard adds rules or makes named ones stricter; it never drops one.

| Upstream | Owns | Change it when |
|---|---|---|
| [**release-gate-kit**](https://github.com/techsilon-oss/release-gate-kit) | `scripts/release-gate.ts` — the local CI-fallback gate, and nothing else. Standalone by design: usable in any project with zero governance buy-in | The gate itself is wrong or missing a feature. **Never patch the vendored copy here** |
| [**govkit**](https://github.com/techsilon-oss/govkit) | The guardrail spine: `/govkit-init`, `/govkit-session`, `/govkit-doctor`, the hook, the doc-sync runners, `docs/STANDARDS.md`, this block | Any project would want the change |
| **Your house standard** (when `standards.house` names one) | Rules only your company or team uses: stack runbooks, review rules, adoption notes | The change is specific to your company or team, not universal |

**Dependencies run one way only:** release-gate-kit ← govkit ← your house standard ← this project. Nothing upstream references a consumer.

`govkit.json` records which guardrails are installed and which were deliberately skipped. Run **`/govkit-doctor`** to see what this project is actually missing versus what it declares — that is the difference between a recorded decision and an unnoticed gap.

## Branch Strategy

```
feature/* (optional)  →  dev  →  main
```

- **`dev`** is the working branch — all new code lands here first.
- **`main`** is production. **Never push directly to `main`** — always via a PR.
- **Every merge requires explicit per-merge approval.** Green CI is necessary but NOT sufficient; wait for an explicit "merge it" / "ship it".
- Feature branches are optional for small changes, recommended for larger/riskier work.

## Tests-With-Features Policy

Every feature or bug fix ships with its tests in the same change — not as a follow-up. At minimum: happy path + one error/edge case; cover any new pure function, and the edge cases of any money/security/permission logic. Never commit with failing tests.

## Local Release Gate — CI-fallback (MANDATORY when CI is unavailable)

CI runs on metered GitHub Actions (Free: 2,000 min/month, **resets on the 1st**). When minutes are exhausted — or during an outage — jobs fail to start and the "CI passing" merge gate can't run. The local release gate is its **substitute**, not a way around it.

**While CI is unavailable, before any merge to `dev` or `main`:**

1. Run the gate and confirm a **GREEN** verdict:
   ```bash
   npm run release-gate                 # core checks (lint, types, tests, build, …)
   npm run release-gate:full            # also E2E/Lighthouse — use before a production release
   npm run release-gate -- --pr <num>   # also posts the evidence as a comment on PR <num>
   ```
2. **Attach the evidence** to the PR (`-- --pr <number>`) — the green checkmarks won't appear otherwise. The report is also written to `test-results/release-gate-report.md`.
3. **Never merge on a RED verdict.** Fix it first, exactly as for failing CI.

**Still works without Actions:** your host deploys on push to `main` (its own integration), and CLI-based DB/function deploys — both independent of Actions. Any production-deploy approval rule still applies.

The gate's checks live in `release-gate.config.json` — edit them to match this project's CI jobs.

## Work tracking (when the tracker module is on)

When `govkit.json` → `guardrails.tracker.enabled` is `true`, work is tracked in GitHub Issues:

- **Issues and milestones are the source of truth** for what to work on and its status. Docs keep the why. If a doc and the issues disagree, the issues are right; fix the doc.
- **Every open issue has exactly one launch-category label**, one of `guardrails.tracker.issues.categories`, assigned when it's created. An issue without one counts as "to triage" (except the decision register and the status report's issue, which aren't planned work). Where the repo names a type label differently (`guardrails.tracker.issues.labelAliases`, e.g. `docs` → `documentation`), use the repo's name.
- **Milestones are themed outcomes** ("Launch Readiness", "Search & Discovery"), never "Phase 1". One-off bugs go in "Maintenance & Bugs".
- **The decision register** (issue `guardrails.tracker.issues.register`) holds everything only an owner can do or decide. Record an open question there as `D-###` and label its issue `needs-decision`. **Never invent an owner's answer:** write the assumption down, build under it, and say so.
- **Close an issue with a summary comment:** `Completed: <what the user gains, in plain words>` and, optionally, `Technical: <migrations, tests, deploy notes>`.
- Never change an issue's priority; that's the owners' call.

## Project Context

- Architecture decisions, current status, and session handoffs live in [`docs/PROJECT-HUB.md`](docs/PROJECT-HUB.md).
- What to work on next lives in [`docs/PRIORITY-ROADMAP.md`](docs/PRIORITY-ROADMAP.md).
- Run `/govkit-session status` (govkit skill) at session start for a current-state read.
<!-- govkit:end -->
