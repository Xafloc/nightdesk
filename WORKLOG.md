# Worklog

Each entry says what was done, what was **Verified** (run and seen) and what is only
**Assumed**, and what is unfinished.

## 2026-12-10 · Phase 1 (Record), first build · Claude Code

### Done

- Spec written and approved.
- Hook script, status line script, ledger, inbox drain, liveness poll, transcript importer,
  Claude adapter, tmux control, standing sessions, login, HTTP API, the page, the `nd` command,
  installer, systemd unit, 43 offline tests.

### Verified on Claude Code 2.1.341, Linux

- A session started in tmux with `--remote-control` reports "remote-control is active" and
  registers a bridge id in its status file, the same as a session started in a terminal tab.
- `~/.claude/sessions/<pid>.json` exists per interactive session and carries `sessionId`,
  `procStart`, `status` (`busy`, `idle` seen), `kind`, `name`, `nameSource`. `procStart` equals
  field 22 of `/proc/<pid>/stat`.
- Child processes of a session have `CLAUDE_PID`, `CLAUDECODE`, `CLAUDE_CODE_*` and
  `CLAUDE_CODE_SESSION_ID` in their environment.
- Main transcripts are `projects/<slug>/<id>.jsonl`; sub-agent transcripts sit one folder
  deeper. Lines are compact JSON (`"type":"user"` with no spaces).
- Importing a real history (17 main transcripts, about 550 MB on disk) takes under 2 seconds
  and yields a 4 MB database.
- The liveness poll found all ten running sessions from the status files with no hooks
  installed.
- Ending a tmux server on its own socket removes the session's process and status file.
- All 43 tests pass, including: resume on the same id, `/clear`, crash, recycled pid,
  duplicate event, Stop before Start, hook with garbage input, settings merge and exact
  uninstall, sign-in lockout, cross-origin POST refused, shell text not executed by tmux.

- The server answers over HTTP on 127.0.0.1: unsigned requests get 401, a POST without a
  matching Origin gets 403, sign-in works, and the page lists and searches sessions in Chrome
  with no script errors of its own. (Seen through the accessibility tree; no screenshot was
  possible, so the layout itself has not been looked at.)
- Both systemd user units install and start. A session started from an unrelated shell lands
  in `nightdesk-tmux.service`'s control group with no `CLAUDE*` variables, and survives
  `systemctl --user restart nightdesk`.

### Assumed (from documentation, not yet seen here)

- Hook payload fields and the `source` / `reason` values. The hook has not yet fired inside a
  real session.
- Running sessions pick up a changed `settings.json` without a restart.
- `Notification` with `notification_type: permission_prompt` means "waiting on the person".
- The status line receives `rate_limits` and `context_window` as documented.
- `claude --resume <id> --remote-control <name>` restores a conversation in tmux with Remote
  Control on. Only a fresh session was tried.
- The name passed to `--remote-control` is the one shown in the Claude apps. The status file
  showed a folder-derived name instead.
- Transcripts are deleted after 30 days by default. Files older than that exist on this
  machine, so the rule is not simply "by modified time".
- The session appears in the Claude mobile app when started in tmux. Local signs say yes; the
  app was not checked.

### Unfinished in phase 1

- Hooks not yet installed into real settings (needs the owner's yes).
- No passphrase set yet (the owner types it; `nd passwd`).
- An existing watchdog on this machine reopens terminal tabs when it does not see the old
  command lines. It must be switched off before sessions move into tmux, or it will open a
  second copy of each conversation.
- Existing sessions not yet moved into tmux; old boot launcher still in place.
- Service not yet proven across a real reboot.
- Private-network access not yet set up.
- The page has not been looked at in a real browser on a phone.
- Fonts are a system stack; bundled fonts come with the theme work in phase 7.

## 2026-12-10 · Phase 1, live on the first machine · Claude Code

### Verified

- Hooks installed into real settings (9 events plus the status line), with a backup.
- **Running sessions pick up the new hooks without a restart:** a session started hours
  earlier fired `SessionEnd` through the hook when it was ended.
- `SessionStart` with `source: resume` arrives from a session resumed inside tmux, carrying
  the tmux socket and pane id. Hook run time is about 2 ms.
- The status line receives `context_window` (with `used_percentage` and
  `context_window_size`) and, once a session has had an API response, `rate_limits` with
  `five_hour` and `seven_day`, each with `used_percentage` and `resets_at`.
- `claude --resume <id> --remote-control <name>` in tmux restores the same conversation. Nine
  sessions were moved this way, one at a time, each only while idle. The helper stopped the
  old tab wrapper first, so it could not start a fresh session when the old process exited.
- tmux 3.7 puts each pane in its own systemd scope (`tmux-spawn-*.scope`).
- Published on a private network with `tailscale serve` on its own HTTPS port; an unsigned
  request through it gets 401.

### Found

- **Resuming does not always reconnect Remote Control to the same remote session.** Five of
  nine kept their remote session id. Four showed "Couldn't reconnect to your Remote Control
  session" and were given a new one. The conversation is intact either way, but in the Claude
  apps those four appear as new entries. Cause unknown; expect the same after a reboot.
- The name in Claude's status file is its own generated title, not the `--remote-control`
  name. Nightdesk's own name (from the standing list) is what the board shows.

### Still unfinished in phase 1

- A real reboot has not been tried. Until it has, "standing sessions come back at boot" is
  assumed.
- The page has not been looked at by a person on a desktop or a phone.
- Moving a running session into tmux was done with a one-off script. It should become a
  command (`nd adopt`) with the phase 2 proof-before-ending rules.

## 2026-12-10 · Interface rebuilt around the reference frame · Claude Code

### Done

- `SPEC.md` section 11a records the frame, the visual language, the "show only what is real"
  rule, where the theme lives, and which phase builds which screen. The Sprint board is now in
  scope, fed from Nightdesk's own database.
- The page is now a frame (masthead, tab row, action row, office strip, content) with the
  Sessions table inside it. Theme split into `theme.css` and `theme.js`.
- Real data moved forward because it already existed: the usage band (5-hour and 7-day, used
  and time elapsed), context bars from Claude Code's own percentage, and office chips for
  standing sessions.
- Sortable columns, server side. `scripts/shot.py` for read-only screenshots.

### Verified

- Screenshots at 1600x1000 and 390x844 compared side by side with the two reference images.
- 48 tests pass.

### Known differences from the reference

- Fonts are a system stack, so the display face varies by device and is lighter than the
  reference's. Bundled fonts are the fix.
- No "closed" column (Nightdesk has no closeout concept yet) and no agent filter (one agent).
- The usage cell is labelled with the agent's short name instead of a vendor logo.
- Tabs and buttons for unbuilt phases are dimmed.

## 2026-12-10 · Phase 2 (Control) · Claude Code

### Done

- Compact one-line masthead. Bundled fonts (Barlow Condensed, JetBrains Mono) and xterm.js.
- Launch, resume and end from the page; the Sprint board (plan and in-process cards); the
  Interact window (conversation, reply box, queued messages); the in-page terminal; the New
  session window with options read from Claude Code; office chips open or resume a desk.

### Verified

- Live, on a scratch server with a real session on the small model: launched from the API
  with a prompt; `SessionStart` arrived 2 s later and the row went from `starting` to `live`;
  the first reply was read from the transcript; a reply typed through tmux arrived as the
  next turn and was answered; a second copy was refused; a read-only terminal attach received
  the screen; ending it removed the process and left the row `killed`.
- A reply pasted with tmux (bracketed paste, then Enter) is taken by Claude Code as one prompt.
- The terminal shows a real standing session, including Nightdesk's status line.
- Screenshots of Sprint, Interact, New session and Terminal at desktop width, and Sprint and
  Interact at phone width.
- 58 tests pass.

### Assumed

- WebSockets pass through `tailscale serve`. Not tried from another device.
- Typing in the in-page terminal from a phone keyboard works. Only read-only attach and
  rendering were checked.
- Remote Control stays on for sessions launched from the page (the live test turned it off
  to keep the owner's apps clean).

### Unfinished in phase 2

- Pasting screenshots and attaching files in the Interact window.
- `nd adopt`, to move a session running elsewhere into tmux.
- Timed launches (the Timer button is inactive until phase 6).
- Waking a session with mail from another agent (phase 4); only owner replies exist.

## 2026-12-10 · Phase 2 leftovers and phase 3 (Insight) · Claude Code

### Done

- Message box: paste, drop or pick images and files; dictation where the browser offers it.
- Moving a session that runs outside Nightdesk into its tmux: `nd adopt`, and a button on the
  card and in the Interact window. Such sessions are marked "outside".
- Projects, Heatmap and Admin (weekly token usage by project, with sub-agents' share).

### Verified

- Live, scratch server, small model: an uploaded PNG containing two words was named in a
  reply as "Attached image: <path>", and the session answered with those words.
- Live: a session started in a different tmux server showed as "outside"; End refused it; a
  reply queued with the reason; after the move the same conversation was live inside
  Nightdesk's tmux and the queued reply was delivered and answered.
- Token counting on the real history: one week's figures and the per-project split render.
- 68 tests pass. Screenshots of Projects, Heatmap and Admin viewed.

### Assumed

- Dictation: the button is built on the browser's speech recognition, which headless Chrome
  cannot exercise. Not heard working. Safari on iOS may not offer it inside an installed app.
- Attachment types other than PNG (HEIC photos from an iPhone, PDFs) reach the session as a
  path it can read. Only PNG was tried.

### Unfinished

- Project attribution is by the folder a session ran in. Sessions that work across folders
  are filed under where they started.
- No history of the vendor's allowance percentage, so past weeks show none.
- Timed launches (phase 6).

## 2026-12-10 · Workspaces (ahead of phase 4) · Claude Code

### Done

- Workspaces group projects; a project is a folder; a session follows its project unless it
  was moved on its own. A workspace bar filters every view. Projects are grouped by workspace
  under All. Projects and sessions can be moved; new projects can be made on an existing or a
  new folder; workspaces are managed in Admin. `nd workspace list|add|assign`.

### Verified

- 76 tests pass, including: sessions follow their project; a session moved on its own stays
  put when its project moves; folder creation refuses names with `..`, hidden names, existing
  folders and parents outside the launch roots; a launch files only an unfiled folder.
- On a copy of the real data: the owner's split (5 personal, 3 client, 1 partner) renders on
  the Projects tab, the Sprint tab filters to one workspace, and the office shows only that
  workspace's desks. Desktop and phone screenshots viewed.

### Assumed

- Folder creation from the page on the real machine. Tested only in temporary folders.

## 2026-12-10 · Drag between workspaces; keep at a desk · Claude Code

- Project tiles drag between workspace groups; project tiles, session cards and table rows
  drop on workspace chips. HTML5 drag and drop: desktop browsers only. On a phone the
  workspace tags do the same.
- "Keep at a desk" in the Interact window adds or removes a standing session from the page.
- Verified: in headless Chrome, a synthetic drag of a tile into a group sent
  `POST /api/projects/move`, and a session dropped on a chip sent
  `POST /api/sessions/<id>/workspace` (both blocked by the screenshot tool, as designed).
  A real mouse drag has not been tried. 77 tests pass.

## 2026-12-10 · Bug: the service could not find `claude` · Claude Code

- Found when the owner pressed Move into Nightdesk: the refusal "could not prove" came from
  the service's bare systemd PATH, which lacks `~/.local/bin`. The same cause would have
  stopped every standing session from coming back after a reboot, and would have given
  sessions launched from the page a PATH without the owner's tools.
- Fixed: `nd env capture` saves the shell's PATH to `<config>/env`; both units read it;
  `install.sh --service` runs it. The Claude adapter also checks the usual install folders.
  Refusals now say which proof failed.
- Verified: with the service's own environment, a probe pane on the real socket got the
  owner's PATH; with a bare PATH the adapter finds `claude` and proves a running session.
  The tmux service was not restarted, so no session was touched. 78 tests pass.
- Still assumed until the reboot test: standing sessions come back.

## 2026-12-10 · Bug: a moved session stuck at the trust prompt, then started twice · Claude Code

- What happened: Move into Nightdesk ended the old process and resumed the conversation in
  tmux, where Claude Code stopped at its "trust this folder" prompt. Nightdesk only offered a
  terminal for running sessions, so the prompt could not be answered from the page. After two
  minutes the start was marked lost, and Resume started a second copy, which stopped at the
  same prompt. Neither had loaded the conversation; both were closed. The owner had meanwhile
  resumed it in a terminal outside Nightdesk.
- Fixed: a starting session is reachable (Terminal, End) through the pane its launch recorded;
  its card says what it is waiting on, read from the screen; it is not expired while its pane
  lives; Resume refuses while it exists.
- Verified: a test pane showing the trust prompt is found, described, kept, refused a second
  start, and ended. 83 tests pass.
- Not known: why the prompt appeared for a folder an earlier session had worked in. The
  folder is marked trusted now.

## 2026-12-10 · Invisible typing; resizable windows · Claude Code

- Text areas did not inherit the page's text colour, so typed text was black on black. Fixed
  for every text area and input, with a visible caret and placeholder.
- The Interact, New session and Terminal windows resize from the bottom-right corner on
  desktop and remember their size per kind of window. The conversation grows with the window.
- Verified by screenshot on a scratch copy. A real drag-resize has not been tried.
- This session was moved into Nightdesk and is answering from tmux session nd-nightdesk; the
  owner's queued reply was delivered to it as its next turn.

## 2026-12-10 · Phase 4 (Office) · Claude Code

### Done

- Markdown in the conversation view, built as DOM nodes (no HTML from replies is ever parsed).
- Agent templates (chief, support, blank); install from Admin or `nd agents install`.
- Role desks in the office: called in once as their agent with one shared greeting, resumed
  after; installed roles never called in are shown dark.
- The message bus: `nd mail send`, framing, a 30-an-hour limit per session, the Agent mail log,
  and Broadcast. `nd live`, `nd sessions`, `nd read`, `nd launch` (workers with their parent).

### Verified

- Live, scratch server and socket, small model, two sessions: the sender ran `nd mail send`
  itself and was identified as the sender; the message was typed into the receiver as its next
  turn; the receiver answered through `nd mail send`, and the answer reached the sender's log.
- First run of that test failed: the reply hint said `nd`, which is not on a session's PATH.
  The hint now carries the full path.
- Claude Code wraps a delivered multi-line message as pasted content; the receiver acted on it
  because its own first prompt said to. Documented in SPEC section 7.
- 82 tests pass. Screenshots of Markdown, Broadcast, Agent mail and the Admin agents panel.

### Assumed

- `claude --agent chief` resumed later keeps acting as the chief. Unit tests show Nightdesk
  never re-creates a desk; the live behaviour of `--agent` was not exercised, because doing so
  writes an agent file into the owner's real Claude Code folder. The owner installs the first.
- The first call of any role desk will ask Claude Code's folder-trust question for the office
  folder; the card says so and the terminal answers it.

## 2026-12-10 · Before the first reboot test · Claude Code

- Pre-flight: both units enabled, linger on, saved PATH in both units, `nd doctor` clean, ten
  standing sessions (all folders trusted), nothing queued, old tab launchers off.
- Added: restore waits up to 90 s for the network, so sessions do not come back without
  Remote Control when they start before it is up.

## 2026-12-10 · Bug: a reply typed twice · Claude Code

- The owner's reply was stored once and typed twice: the reply route delivers at once, the
  background loop every 2 s, and both read the message as queued before either marked it.
- Fixed: a message is claimed in the database (queued -> delivered, only if still queued)
  before it is typed, and put back if typing fails; delivery passes are serialised.
- Also: every delivery used the same named tmux paste buffer, so overlapping deliveries could
  wipe or swap each other's text, which hid the race in tests. Each delivery now has its own.
- Verified: with unique buffers, a test with three simultaneous deliveries types the message
  three times on the old delivery code and once on the new.

## 2026-12-10 · First reboot test · Claude Code

### Verified

- After a reboot, both units started with no login; 6 s after boot Nightdesk restored all ten
  standing sessions. Each process: `--resume` of the same conversation id the standing list
  holds, the owner's full PATH, no duplicate copy, no question on screen, no retry needed,
  idle. Ten SessionStart hooks arrived. No run from the old boot was left open. The page
  answers locally and over the tailnet. The old tab launcher opened nothing; Hermes desktop
  started as before.
- Remote Control came back on 4 of 10. The other 6 said "Couldn't reconnect to your Remote
  Control session ... run /remote-control". Typing `/remote-control` into one idle session
  reconnected it at once, to its same remote session id, with no model turn.

### Done

- `standing.reconnect_remote()`: every minute, a standing session that should have Remote
  Control, is idle, shows the disconnected line, has an empty input box and no dialog, gets
  `/remote-control` typed, at most once per ten minutes. Typing is limited to one-line slash
  commands (`tmuxctl.type_command`).

## 2026-12-10 · Phase 5 (Chief) · Claude Code

### Done

- The whiteboard: Waiting on you (YES, NO, LATER, CHAT, "more"), Parked, In process, Done
  with read ticks, earlier days and answered today, sticky notes (DISMISS, REPLY), draft of the
  day, rule proposals and agreed rules. `nd board`, `nd press verify`, `nd rules`. The Chief tab
  glows with the waiting count. Open, Poke work; routines, autopilot and Talk are inactive.
- The chief template now carries the whiteboard commands and the verify-before-acting rule.

### Verified

- Live, isolated scratch server, small model as a stand-in chief told to verify every press:
  a YES pressed through the page's route was mailed, verified and confirmed ("VERIFIED-YES 1");
  another session's forged mail claiming a YES on item 2 was checked and refused
  ("NOT-VERIFIED 2"); item 2 stayed waiting with no press recorded.
- 90 tests pass, including a check that only the page's route can record a press.
- Screenshots at desktop and phone width.

### Assumed

- The real chief agent, installed from the template, follows the verify rule as the stand-in
  did. It has not been installed on this machine yet.

## 2026-12-10 · Bug: the board did not update while a window was open · Claude Code

- The owner asked the chief, through its Open window, to put things on the board; six lines
  arrived but the board stayed as it was until a manual reload. The board and the lists only
  redrew when no window was open, and closing a window did not redraw them.
- Fixed: views redraw behind open windows (windows are not inside the view), and closing a
  window refreshes at once. The board still holds still while a LATER or CHAT box is open.
- Verified on an isolated copy: a line added by a session while a window was open appeared on
  the board behind it within one poll.

## 2026-12-10 · Phase 6 (Clock) · Claude Code

### Done

- Routines, timed launches, the night shift with budget and command blocks, the morning
  report, autopilot, NIGHT and AFK (told to sessions by the hook), notes for sessions stuck at
  a prompt while away, checkpoints. Routines panel, New routine, Timer, clock settings, push
  per workspace. `nd night`, `nd switch`, `nd routines`, `nd agents update`.
- The chief template and the owner's installed chief (unchanged since install; backed up)
  now carry the night shift and routines.

### Verified

- Live, isolated scratch server, NIGHT forced on, small model: a night task in a git repository
  with a working push remote committed to `night/2026-12-10-push-test` and was refused
  `git push`; the remote still had only `main`; the run was recorded ok and the worker ended.
- Found live: the same task first sat at Claude Code's folder-trust question, because a folder
  is asked about again once it is a git repository. Unattended work now checks trust first and
  gives up on a stuck start after ten minutes. This also explains the trust prompt the moved
  nightdesk session met earlier (the repository was created that afternoon).
- 103 tests pass. Screenshots of the routines panel, the sprint timer card and New routine.

### Assumed

- The morning report and autopilot wakes against the real chief: tested with stand-ins only.
- Checkpoints on a real session: the hook's handoff hint is tested; the full ask, note,
  /compact, carry-on cycle has not run on a real session yet.

## 2026-12-10 · Phase 7 (Delight) · Claude Code

### Done

- Autopilot reworked. The owner asked whether the chief should watch the pulse all the time.
  Nightdesk now does the watching for free (turns finished, stuck at a prompt, stopped
  unexpectedly, failed routines) and wakes the chief on a change: at most every 20 minutes,
  07:00 to 22:00, only while the chief is idle, resting at 90% of the weekly limit. All four
  are settings.
- Notifications: web push (own RFC 8291/VAPID code on `cryptography`, a new server
  dependency; the hooks stay stdlib only), ntfy as a second channel, quiet hours with a held
  digest, private workspaces, a test button, a list of devices and recent notices. PNG icons
  for the iPhone Home Screen.
- Themes (Noir, Amber, Ice, Violet), motion setting, seasonal touches, the inbox-zero
  celebration, quick chat, Talk on the whiteboard.

### Verified

- Encryption equals the worked example in RFC 8291 byte for byte; the VAPID token verifies.
- 123 tests pass (16 new): channels, quiet hours, private wording, dropped subscriptions,
  quick chat argv and refusals, routes, theme files.
- Quick chat on an isolated scratch server with the real `claude`: answered in about 2 s; no
  session was recorded and no transcript saved.
- The checkpoint cycle (ask, handoff note, /compact, carry on) ran on a real session: this
  build session itself, at 75%.
- Screenshots at desktop and phone width in Noir, Amber, Ice and Violet.
- A real iPhone: the owner turned push on from the Home Screen app and sent a test. Apple's
  push service accepted it (recorded as delivered, no error; the VAPID subject is accepted),
  and the owner reports, through the chief, that it arrived.

### Assumed

- The real chief's behaviour on autopilot wakes (stand-ins only so far).

## 2026-12-10 · Bug: autopilot reported test debris and quick chat as "stopped unexpectedly" · Claude Code

- The real chief's first autopilot wake (20:15) listed four sessions as stopped unexpectedly:
  stand-ins from earlier live tests in scratch folders, and "qc", a quick-chat test.
- Cause 1: print mode (`claude -p`) writes `~/.claude/sessions/<pid>.json` like an interactive
  session, so liveness recorded quick chat as a session, then as lost when it exited.
  Liveness now skips `entrypoint: sdk-cli`.
- Cause 2: the pulse's lost list did not exclude the chief or noise. It does now.
- Found by the test: `NOISE_SQL` treated a session with no folder as unknown (SQL NULL), and
  `NOT NULL` hid it everywhere. Fixed with COALESCE.
- Verified: 124 tests pass, including a check that a print-mode file is not a session.
- Out of scope, by the owner's decision: other schedulers' routines (Hermes, cron).

## 2026-12-10 · The morning brief · Claude Code

- The owner's last open item: a weekday TL;DR of news on AI coding agents, Anthropic and
  Claude, and the owner's business field, on the board and as a notification, topics editable.
- Built as a system routine (Admin, Morning brief): topics, time, days, model, "write one now".
  One `claude -p` run with only web search and fetch; Nightdesk posts the answer as a note and
  withdraws yesterday's. Looks back to the last good brief (24 to 96 hours, so Monday covers
  the weekend).
- Verified: 8 tests; a live run on a scratch database with the three topics took 27 s and
  returned linked items under each topic in the expected shape.
- Assumed: the first scheduled run on the real install (next weekday 07:30).

## 2026-12-10 · Pre-release security review · Claude Code

A separate read-only review of the whole codebase. Fixed, each with a test in
`tests/test_security.py`:

- A session name starting with a dash could become an option of `claude` (the value of
  `--remote-control` is optional). Such names are refused, `--name=` is one token, and a dash
  name from a transcript is never passed on. Checked live: `claude --name=--bogus` takes it as
  a name.
- `nd` assumed the owner whenever `CLAUDE_CODE_SESSION_ID` was unset, so a session could send
  unframed mail that looked typed by the owner. Now the owner only at a terminal; otherwise
  refused. Mail from `nd` is always framed.
- Login: guesses are counted before they are checked, one at a time (a burst could slip past
  the limit). Host allow-list against DNS rebinding (localhost, IPs, `*.ts.net`, configurable).
  Body size cap. CSP, nosniff, no-referrer, no framing. Sign-out ends open terminals.
- Control characters are stripped from mail before it is typed (older tmux passes them through
  a paste). The reply hint shell-quotes the sender's name.
- `nd switch` is owner-only; a session queues night work only in its own folder.
- `actions.log` entries are always one line.
- SPEC section 5 claimed a Unix socket, tailnet identity allow-list and prompts in files; none
  existed. Rewritten, with the same-user boundary stated plainly, also in SECURITY.md.

Verified: 141 tests; the page, quick chat, the admin panels, the celebration and xterm under the
new CSP with no console errors (`scripts/shot.py --console`, on the demo).

## 2026-12-10 · Questions surface where the owner looks · Claude Code

- The owner found this session waiting on a two-part question (publish, session links) only
  by chance, in the terminal. Nightdesk had the signal (a `permission_prompt` Notification at
  02:00:33, status waiting) but showed only an amber pill.
- Now: the dialog is read from the screen and shown on the card and in the conversation view,
  with a button per option and keys; a notification goes out if it is unanswered for 20 s; the
  notification opens that session.
- Verified: 148 tests, including a real tmux pane that shows a dialog and records the key it
  gets, a refusal when the screen changed, and a screen captured from Claude Code 2.1. Live on a
  throwaway socket with the small model in default permission mode: the real permission prompt
  was read with its four options. That probe also showed option numbers vary (3 was "switch to
  auto mode", No was 4): the probe's blind "3" ran `touch` in a scratch folder. The page shows
  labels and refuses stale screens for that reason. The owner's settings were not touched.
- Screenshots on the demo: the card and the phone view opened from a notification link.
- Same day, second miss: a push refused by Claude Code's auto mode waited in the terminal as
  "Blocked by auto mode ... ctrl+x o to allow once and retry". That is not a numbered dialog
  and the session goes idle, so the new panel missed it. Now found on idle sessions too and
  offered as "Allow once and retry" (Ctrl+X, o), only while it is the latest thing on screen.
  Verified with the screen from the owner's screenshot and a real pane that records the keys.

## 2026-12-10 · Plugins, and working with govkit · Claude Code

- The owner uses the govkit plugin in other sessions. Checked: it is installed at user scope
  (0.24.0), so Nightdesk sessions load it; its SessionStart and Stop hooks run `node`, which is
  on the saved service PATH; its Stop hook may hold one turn open as a reminder, which Nightdesk
  handles. Nightdesk's own quick chat and morning brief run with no settings, so no plugins.
- Built a Plugins window in each session's window: suggestions (govkit, from
  `templates/plugins.json`), installed plugins with on/off and uninstall, catalog search, install
  by scope, and "Load into this session" (`/reload-plugins`, idle and empty input only).
- Found on the way: the Remote Control reconnect treated Claude Code's grey suggested prompt as
  a typed draft and skipped such sessions. Both it and the reload use a style-aware check now.
- Verified: tests with a fake Claude; a real install, re-install, failure and uninstall at
  local scope in a throwaway folder (JSON shapes taken from that); the real catalog (4,578)
  and this session's view read live; a screenshot on an isolated scratch server.
- The owner noticed govkit showed as installed while this repo was never initialised. Installed
  (the plugin is loaded) and set up (its `/govkit-init` has written `govkit.json` here) are now
  shown apart, with "Set up here" typing the plugin's own setup command. govkit and docs-kit are
  listed. Checked live: nightdesk set up for neither, another project for govkit.

## 2026-12-10 · govkit adopted · Claude Code

- The owner chose a tailored init: `dev` working branch, `main` protected by the pre-push hook
  (active in this clone), trackers (`docs/PROJECT-HUB.md`, `PRIORITY-ROADMAP.md`, `STANDARDS.md`,
  `LESSONS.md`, filled from this log), doc-sync mapped to our code and docs, the release gate
  running the Python tests and the privacy check through a dev-only `package.json`, CI recorded
  as `test.yml`. Versioning and Supabase skipped with reasons in `govkit.json`.
- Opt-ins: agents (CLAUDE.md as the instruction file; force-push denied in the committed
  `.claude/settings.json`; no sensitive-path check on a solo repo, reason recorded); the evidence
  pack (default control mapping); the GitHub Issues tracker (17 labels created, decision register
  #1 created, seeded with two owner items and pinned, issue forms; no daily report, reason
  recorded).
- Verified: `govkit-doctor` 9 ok, 2 skipped by decision, 0 missing; tests and privacy check pass;
  `docs:sync-check` reads the repo and finds the trackers current. The evidence pack's first run
  on v0.1.0 reported 28 commits on `main` without a pull request and `main` and tags unprotected:
  true of everything before today.
- Not done (govkit leaves these to the owner): `npm i -D tsx` so the release gate runs; GitHub
  protection for `main` and `v*` tags; merge settings for the `dev` → `main` pair.

## 2026-12-10 · Multiple-choice questions as a form · Claude Code

- The owner could not answer a multi-select question from the page: the panel had one button
  per option but no way to tick several and move on. Now such a question is a form.
- Learned on a throwaway session (Claude Code 2.1, small model): a digit toggles a multi-select
  box and stays; → moves tabs; a single-select digit picks and moves on; the digit after the
  last option opens a text field; the Submit tab lists every answer; Esc cancels everything.
  A pending question is not in the transcript until answered, so the form is read from the
  screen.
- Verified live: the two-question probe was read as a form and answered through the code
  (Apple and Cherry ticked, "Green, darker" typed); the session received exactly that. Tests
  from the captured screens. A phone screenshot found a variable clash that blanked the panel
  for every such question; fixed before release. `scripts/shot.py --console` now reports
  console.error and exceptions in its own --eval script.

## 2026-12-11 · Search on every tab · Claude Code

- The owner (via the chief, item 110): the search box should search whatever tab it is on. Added
  `board.search` (all words, any day or state, including the owner's CHAT and reply texts),
  `queries.heatmap(q=)` (the full-text index, words only), and an Admin filter that opens every
  section and hides what does not mention the words. Checked on a copy of the real board:
  "crosswalk" finds 7 lines and one day of 7 prompts.

## 2026-12-11 · The night's moves on the board · Claude Code

- The chief asked that the first night's moves show on the board so the owner can see context was
  kept. `updates.tick` now collects the moved names and posts one Done line when all are current
  or the window closes (still-behind sessions listed with their reason).

## 2026-12-11 · Claude Code updates, once a night · Claude Code

- The owner saw "Auto-update failed" in many sessions. `claude doctor`: native 2.1.345, auto-updates
  on, last attempt failed (install_failed) today; `claude update`: already the latest. Likely a
  dozen sessions' updaters racing; the banner stays until a session restarts, and running sessions
  never change version on their own.
- Built `updates.py`: a nightly system routine runs `claude update`; Nightdesk's sessions get
  DISABLE_AUTOUPDATER=1; sessions behind the installed version (read from /proc/<pid>/exe) are moved
  by end + resume, only when idle 10+ minutes with no prompt, mail, background command or dialog,
  two per tick, within three hours of the update. Admin shows who is behind and why they wait.
  All 11 real sessions read as 2.1.345 (current).

## 2026-12-11 · Not released yet · Claude Code

- The owner asked where the UI shows a pending release ("it will go out with the next release").
  It did not: unreleased commits were visible only in git or GitHub. Found four projects waiting,
  two of them since Dec 6 and 7.
- `releases.py` reads each project's govkit branches and counts working-branch commits the release
  branch lacks (locally, or as last fetched; merges excluded), cached two minutes, about 80 ms for
  all projects; the Chief page shows them with age and a link to the session. The chief mentions
  anything older than a day in the morning report.

## 2026-12-11 · Questions don't hide in a session's window · Claude Code

- The owner noticed that "merge and deploy?" waited only in the nightdesk window: nothing on the
  whiteboard said a release was pending. The same is true of any session's question.
- Now: the hook tells every session at start to use `nd board ask` for what it needs from the
  owner (a project session's ask names itself); `asks.py` reports, once, a turn that ended on a
  question unanswered for 3 minutes with nothing on the board, and the chief posts it; this repo's
  runbook puts pending merges on the board.

## 2026-12-11 · The block with no allow-once · Claude Code

- A session's production apply was refused by auto mode in a second form, "Blocked by auto mode:
  Destructive or Unwanted Actions · /permissions to review", with no ctrl+x o line. Nightdesk
  only knew the allow-once form, so the card showed nothing and the owner could not find where to
  approve; the chief told them to type yes in the window.
- Now `prompts._review` recognises it (the newest block, nothing after it), shows the blocked
  command, and offers Approve it and retry, which types the owner's approval as their reply. Checked
  read-only on that session's real screen: found, with its command. Nothing was sent.

## 2026-12-11 · The sign-in button, where it can be seen · Claude Code

- The owner pressed YES on item 74 and found no way to open the host screen. The session had started
  the sign-in correctly (`nd screen env`, gcloud in the background, a tab in the host Chrome) and
  the board did list 74 as signing in, with its button: on a copy of the real board the button
  was there, but last on a row of four or five chips, smallest on the line, alongside three stale
  sign-in lines (40, 43, 55) that the chief had never closed.
- Now sign-ins under way come first, boxed, the button full size right after the words; `/` is
  served no-cache like /static. The chief was asked to close 40, 43 and 55.

## 2026-12-11 · Sign-ins in the right order · Claude Code

- The owner tried a session's Google Cloud sign-in (item 55): the host screen showed nothing before
  YES; after YES the session only found its old credentials expired and answered within seconds, so the
  answered loop dropped the line, and its button, from In process; the replacement to-do had no
  button. Nobody ever started the sign-in.
- Now YES on a `--screen` question means start it: the line stays in process with its button
  until a session closes it or a follow-up replaces it, and `nd screen env` gives sessions the
  owner's display so `gcloud auth ... login` opens Chrome on the host screen. The chief template
  spells out the four steps.

## 2026-12-11 · A long blocked command went unseen · Claude Code

- The owner saw a session say it was waiting on them while the board showed nothing. It was
  stopped at auto mode's block on a production write; the command (a heredoc script plus the
  write) was about 17 lines, and `extract_blocked` only looked 8 lines below "Blocked" for the
  allow hint, so no prompt was recorded: the card offered no Allow, the window read idle. Also,
  the chief left item 66 waiting after the owner's CHAT had settled it.
- Fixed: look up to 80 lines, read 140, the same depth when answering; shorten long bodies;
  any prompt turns the window amber. The chief template now closes a line a CHAT settles and
  points blocked commands to the session's card. Checked read-only on that session's real screen:
  found as blocked. Nothing was pressed.

## 2026-12-11 · A character for every project · Claude Code

- The owner liked the typing figure in the windows and asked for 20 to 30 different ones, picked
  at random per new project and easy to change from the window itself.
- Built: 28 looks in `looks.js` (2 to 3 frames each, drawn at 3x), `looks.py` assigns one per
  project folder from the least used and stores it (table `looks`), the poll carries it, and a
  pencil on each window opens a picker with every look running and Surprise me. The window is
  now a div holding two buttons (open, pencil): a button inside a button is not allowed.
- Verified: tests (least-used assignment, folder sharing, the owner's choice and refusals, ids
  match, palette, frames); the demo's windows and picker, desktop and phone.

## 2026-12-11 · The Night Office and 8-bit seasons · Claude Code

- The owner wanted running sessions obvious on the whole dashboard, "outside the box", and
  seasons far more present ("super fun and funky", 8-bit, many seasons).
- Built: `floor.py` adds a heartbeat (transcript age) and the last action (last tool call, from
  the transcript tail, cached) to the page's poll, about 1 ms for 11 sessions. `floor.js` draws a
  building with one window per session: working glows and flickers at its heartbeat with a
  typing figure and a caption, waiting pulses amber with "?", idle is dark with an unread dot,
  workers on the floor above, a spark from + when one starts, lights out when one ends, and the
  tab title and icon carry the count. `season.js` renders sprites from rows of letters; eleven
  seasons with something every day of the year.
- Verified: tests (labels, the transcript tail, enrich, every sprite's palette, every season has
  a calendar day); every season and the arrival of a worker on the demo, desktop and phone.

## 2026-12-11 · You said you'd do · Claude Code

- The owner saw "<session> is standing by" under In process and could not tell what it waited
  on: it waited on them (items 42 and 45, both YES to doing it themselves). The board had no
  place for the owner's own work, so the chief put it under In process.
- Now `items.yours`: `nd board todo`, or `ask --yours` then YES, shows under You said you'd do
  with Done (a press, mailed to the chief, verifiable) and Chat. The `presses` CHECK gained
  'done'; SQLite cannot alter a CHECK, so the table is rebuilt in one transaction, ids kept.
  Tried on a copy of the real database first: 20 presses before and after, integrity ok.

## 2026-12-11 · Line numbers on the board · Claude Code

- The owner saw "follows 41" with no numbers anywhere, and a line saying a sign-in was needed
  without the host screen button. The board had never shown numbers (only the chief's text and
  `nd board show` did), 41 had been withdrawn when the chief re-posted it as 43, and the line
  without the button was an In process task, which could not carry `--screen`. Now: numbers on
  every line, the follows chip names the earlier line's fate and shows its words in place, and
  `doing` lines take `--screen`. The chief refers only to lines still on the board.

## 2026-12-11 · Host screen follow-ups · Claude Code

- The owner found a chicken-and-egg: the Open host screen button vanished on YES, and before YES
  the agent had not opened the sign-in page. The button now stays on an answered `--screen` line
  under In process until a loop about it is answered; the chief template has the session put the
  page in front first. Checked on the demo board.
- The App Store sign-in through the host screen did not take: one Chrome, Default profile (the
  extension's), but no Apple session cookie was ever set (names checked, never values), so it
  failed at Apple's end, not in Nightdesk. Cause not established; the owner submitted by hand.

## 2026-12-11 · The host screen · Claude Code

- A mobile-app session asked twice for an App Store Connect sign-in and got Apple's sign-in page both times.
  The browser it drives (Chrome with the Claude extension) runs on this machine's desktop,
  display :1; the owner had no easy way to reach that window, and a YES on the board cannot sign
  in. The owner asked for a way from the page, without breaking Splashtop or the VM's console.
- Built: the host screen. x11vnc per viewer on a unix socket, relayed over the signed-in
  WebSocket to a small RFB client in the page (Raw and CopyRect over a compressed WebSocket).
  Admin switch, a Screen button on the Chief page, `nd board ask --screen` for an Open host
  screen button on a line. The chief template says sign-ins are on the host's screen.
- Found on the way: this x11vnc listens on `[::]:5900` even with `-rfbport 0` and `-unixsock`;
  only `-rfbportv6 0 -noipv6` as well closes it. `-localhost` re-adds `::1`. Chrome's own
  environment shows no DISPLAY; its parents do.
- Verified: tests (options, display discovery, the port check, refusals, the WebSocket gate);
  live on the real display :1 with key repeat, DPMS and the screen-saver timeout unchanged and
  Splashtop running, no TCP port, x11vnc gone after close; typing, Shift, Enter, a click and the
  phone text box end to end on a throwaway Xvfb display; layout at desktop and phone size.

## 2026-12-12 · The health monitor's outbox · Claude Code

- The chief asked for a way for Support's health monitor (a systemd timer) to reach Support: `nd`
  rightly refuses a caller that is neither a session nor a person. The clock now drains
  `<data>/monitor/outbox/*.txt` into one message from `monitor` to the Support desk only.
- Changed from the request: the folder is Nightdesk's own (under its data folder, made 0700),
  not one the monitor chose, and Support is found by its role, never by name.
- Verified: tests for one message to Support only, no desk (files wait), symlinks, other names,
  big files, the per-drain cap, a folder others can write, the framing, pruning.

## 2026-12-12 · nd show: pictures in Interact · Claude Code

- The owner could not see screenshots a session "sent": the Claude app's file tool does not reach
  the Nightdesk page. Now `nd show FILE --caption "..."` puts a PNG or JPEG in that session's
  Interact conversation, placed among its turns by time. The owner said YES on item 156; the chief
  set the scope (bytes-checked type, size cap, hash storage, signed in only, no path from input).
- Verified: tests for each of those, including a `.png` that is SVG, path-like requests, a row
  with a bad hash, and a file changed under it; on the demo, 200 `image/png` signed in, 401
  signed out, and the picture drawn in Interact with its caption.

## 2026-12-11 · Open loops: nothing lost in a session · Claude Code

- The owner pressed YES on "sign in to App Store Connect" and saw nothing come back. In fact
  The session answered the chief in 30 s and the chief posted a follow-up (item 33) a minute later,
  but nothing tied 33 to 23, item 23 just read "answered YES", and nothing would have noticed
  had the session said nothing.
- Now: mail from the chief, and the owner's own replies from the page, open a loop that is
  watched for free until the session answers. Finishing without an answer, stopping at a
  question, stopping, or 90 minutes busy sends the chief one `Open loops` message. An answered
  item stays under In process with "<session>: waiting for its answer" (or answered, or finished
  without answering · chief told) and "→ 33 waiting on you"; the follow-up shows "follows 23".
  The chief template asks for `--item`, `--fyi` and `--follows`.
- Verified: tests for each outcome, told-once, FYI, broadcasts, queued mail picked up on
  delivery, and the links; the demo board at desktop and phone size.

## 2026-12-10 · Decision registers on the Chief page · Claude Code

- The owner asked whether govkit's decision registers should be on the Chief page. Found five
  projects with a register on GitHub, holding open decisions and owner-only actions nobody saw
  in Nightdesk. Now: a section under Waiting on you lists them per project, read with `gh`
  every ten minutes (never edited by Nightdesk); Decide and Done mail the answer to a live
  session in that repository (its desk first), else the chief, with the exact edit to make, so
  the register stays the record. A new decision sends a notification. `nd registers`; the
  chief's morning report counts open items.
- Verified: tests (parsing, discovery from a subfolder, routing to the project's session or the
  chief, refusals, one notification per new decision); the real registers read on an isolated
  scratch copy and shown on the page.
- D-001 decided by the owner: tag v0.1.1. Version bumped to 0.1.1 with a changelog entry, to be
  tagged on main after the merge.

## 2026-12-12 · The platform layer (step 1 of every platform) · Claude Code

- The owner asked what happens on a Mac or Windows, then pressed YES on item 178: put a plan for
  every platform on the roadmap and start with a platform layer and a clear message. Before this,
  `nd` on macOS would start and then mark every session lost (no `/proc`, so no proof), and on native
  Windows the installer could not run at all.
- Now: `nightdesk/platforms.py` (standard library only, nothing POSIX-only) names the system (Linux,
  WSL2, macOS, Windows, other). Every `nd` command except `doctor` stops on an unsupported system with
  a sentence saying why and what to do; `install.sh` does the same before checking anything else, and
  on WSL2 without systemd `--service` says how to turn it on. `nd doctor` lists the platform, process
  proof, boot service and host screen. The plan is `docs/PLATFORMS.md`; the roadmap has it in Tier 2.
- Not touched: `procs.py`, `control.py` (End and the proof behind it), the host screen. On Linux the
  only visible change is four new lines at the top of `nd doctor`.
- Verified: 10 new tests (names, sentences, every command refuses on macOS except doctor, Linux runs
  on, no POSIX-only import in the module, `nd` does not load the terminal module, the installer's
  check comes first); 260 tests pass; `nd doctor` on this machine; `sh -n install.sh`. Not tried on a
  real Mac or Windows machine.

## 2026-12-12 · Nightdesk on macOS (step 3 of every platform) · Claude Code

- The owner chose native support over a Docker image (DEC-004) and asked for macOS next, tested on
  GitHub's Mac machines (free for public repositories).
- Now: `procs.py` reads the macOS kernel through ctypes (kinfo_proc's start time in microseconds,
  `kern.bootsessionuuid`, `proc_pidpath`); the hook has its own copy and walks parents with one `ps`
  call. Claude Code's session file is matched by its `procStart`, which on macOS is `ps -o lstart`
  text, to the second; if that cannot be read, the process must not be younger than `startedAt`.
  `updates.py` reads the executable through `procs.exe`. launchd agents in `packaging/macos/`;
  `install.sh --service` installs them and never reloads the tmux one. The host screen is off on macOS.
- Verified on GitHub's macOS (arm64) runners, Python 3.11 and 3.13: the whole suite, new real-process
  tests (this process, a child that ends, no such pid, boot id, executable, the hook agreeing with
  `procs`), `plutil -lint` on the agents. The `smoke-macos` job: `install.sh` and `--service`, the page
  answers, a tmux session survives `launchctl kickstart -k` of the server, and a real Claude Code
  2.1 session started in Nightdesk's tmux (dummy key, empty trusted folder) is proven:
  `procStart 'Sat Dec 12 22:42:30 2026'`, kernel start 1797115350.407376, `startedAt` 4.4 s later.
  Linux unchanged: the same suite passes here and on ubuntu.
- Not tried: a Mac someone uses every day (sleep, login at boot, a full night of agents), and
  ending a real session on macOS outside the tests' tmux panes.

## 2026-12-12 · Sprint renamed to Now · Claude Code

- The owner found "Sprint" read as agile. The chief and I argued it out (WORK collides with workspace
  names, QUEUE undersells a tab that is half running work); the owner pressed YES on item 189.
- Now: the tab is **Now**; its left column is **Up next** (queued and timed cards) with a **Pick up
  again** sub-heading for resumable sessions; the right column stays In process. The New session
  button is **Queue**. Labels and strings only: the tab id `sprint`, `/api/plans` and the CSS class
  names are unchanged, so saved links and the API keep working.
- Found on the way: the sub-heading first used the class `sub`, which a page-wide rule hides; it is
  `again` now. The demo seeds two queued cards; all five README screenshots retaken from it
  (`sprint.png` is now `now.png`). Page width checked at 1600 and 390.

## 2026-12-13 · Chief page rows tidied · Claude Code

- The owner liked the panels but found what is inside them jumbled. A usability review (a separate
  agent, read-only, from the owner's screenshot and the code) found the cause: each line was one
  wrapping flex row of text, chips and buttons, so every row broke differently and buttons landed in a
  new place each time; the bullet floated on multi-line rows; history chips were the loudest thing on
  the line; rows had no separation; the registers panel had its own anatomy.
- Now: `boardRow` / `itemRow` in `app.js` build every board line (all panels, the search page, the
  night-shift panel) as a grid of lead (number, tick or id badge), text, one meta line, and actions.
  A container query lines the buttons up beside the words in the wide Waiting panel; on a phone they
  sit under the meta line. Empty registers fold into one "Nothing open:" line.
- Fixed on the way: "more" on an In process line did nothing (the row was not in the page yet when
  its details were inserted); every line now has its holder first.
- Checked on the demo at 1600 and 390 (`scrollWidth` equals the width), with long wrapped lines, an
  open "more" and an open Chat box. 270 tests pass. `chief.png` retaken from the demo.

## 2026-12-13 · Light themes, two dark themes, Auto · Claude Code

- The owner asked for every theme I suggested: Paper, Daylight, Ledger (light), Phosphor, High
  contrast (dark), and Auto.
- First, about twenty fixed colours in `app.css` became theme variables (`--on-accent`, `--ink-strong`,
  `--code-bg`, `--empty`, `--grain`, `--well`, `--deep`, `--shadow`, `--veil`, `--term-ink`), with
  Noir's old values as defaults, so the dark themes are unchanged. The terminal stays black in every
  theme; its text colour is `--term-ink`.
- A light theme is `light: true` in `theme.js`; `T.apply` sets `data-light`, and `theme.css` gives
  `.masthead` and `.tower` Noir's palette back under it (seasons and window sprites are drawn for a
  night sky). Workspace tags darken on light pages; a working session row's tint is gentler.
- Auto is a mode, not a theme: `theme = "auto"` picks `theme_light` or `theme_dark` from
  `prefers-color-scheme` and re-applies when the device changes. Admin, Look shows One theme / Auto, then
  the dark and light swatches, or By day / At night.
- Checked on the demo: every new theme on the Chief page at 1600 (page width unchanged), Paper on Now,
  Sessions, Heatmap and Projects, Daylight at 390, the Look panel under Auto (headless Chrome reports
  light, so Ledger showed). Found and fixed: sticky-note links in the accent colour were unreadable on
  paper with a bright accent; High contrast's grey workspace tags were faint. 274 tests pass.
- Not tried: a real phone switching from light to dark while the page is open.

## 2026-12-13 · The Night Office by day · Claude Code

- The owner saw the dark building on a light theme as a part the theme missed. Now only the masthead
  keeps Noir's palette under `data-light`; the building takes the light theme. Window panes were
  already fixed dark glass; the unread dot (drawn in `--ink`) is fixed light so it shows on the glass,
  the street is a pale tint of the ink, and the roof gets a tint so the white snow shows.
- Checked on the demo: Paper and Daylight on Sessions; Noir unchanged. 274 tests pass.

## 2026-12-13 · Softer light themes · Claude Code

- The owner found the black masthead and the black window panes too harsh on a light page. Under
  `data-light` the masthead's `--bg` is now `--sky` (72% of the theme's ink into its page: a warm grey on
  Paper, a slate on Daylight), with light text and a lightened accent for "DESK". Window panes read
  `--glass`, `--glass-2` and `--glass-edge` (50/58/66% ink), with Noir's black as the fallback, so dark
  themes are unchanged and the working and waiting colours still win over the glass.
- Checked on the demo: Paper and Daylight on Sessions at 1600; Noir unchanged.

## 2026-12-13 · The theme follows the owner · Claude Code

- A notification opened a new tab on the owner's phone in Noir, though they had chosen a light theme: the
  choice lived only in that one tab's localStorage (per browser, per address). The chief agreed (rule 2)
  to save it on the server behind the sign-in.
- `prefs.py` keeps `theme`, `theme_light` and `theme_dark` in kv (`look_*`); `/api/look` reads and saves
  them (signed in, same origin; unknown keys and odd ids refused, nothing half-saved). The page still
  draws from localStorage first, then `syncLook()` on sign-in, load and returning to the tab copies the
  saved choice in; a server with no choice yet takes the first browser's own.
- Checked on the demo: Daylight saved through the API; a fresh browser with nothing local opened in
  Daylight. 276 tests pass. Not tried: the owner's phone.

## 2026-12-13 · Helper access: dropped · Claude Code

- The owner asked how a helper could use Nightdesk, perhaps per project or workspace. A design was
  written and then dropped at the owner's word. The reason to remember: every session runs as the
  owner, with their Claude login, keys and files, so anyone who can reply to a session or open its
  terminal has the owner's shell; only a read-only view can be limited by the server. A helper today
  gets repository access and their own Claude Code, and their work arrives as pull requests.

## 2026-12-13 · Pull down to reload · Claude Code

- The owner installed the page on their phone's home screen: standalone mode has no reload, and the
  Refresh button only fetches data, so a deploy never arrived. `pullToReload()` in `app.js` runs only under
  `display-mode: standalone` (or iOS `navigator.standalone`): a pull of 80 px from the top reloads the page.
  It does not start inside a dialog, a panel scrolled down, or below the top of the page, and refuses
  with a toast while any textarea holds text. Listeners are passive.
- Checked on the demo at 390 with synthetic touches (forced on): a partial pull shows the button, a full
  one turns it to the accent, a draft stops it with a toast, a short pull, an open dialog and a scrolled
  page never arm it; page width unchanged. Not tried: a real phone.

## 2026-12-13 · Background shell read as unknown · Claude Code

- The chief found a session shown as unknown in `nd live` and two mails stuck queued, though its pane was
  idle at an empty prompt with "1 shell still running" (an EAS build watcher). Its session file said
  `"status": "shell"`, a word Claude Code 2.1.346 uses for a finished turn with a background shell.
  `STATUS_TO_ACTIVITY` knew only busy, idle and waiting, so activity became NULL and `mail.deliver` held.
- `shell` now maps to idle (the prompt is free; delivery still checks the screen for a dialog, and the
  nightly update still refuses a session with a background shell by its screen). A NULL activity gets its
  own hold note instead of "busy or waiting". Tests cover every status word and the note.

## 2026-12-14 · Scene packs, shuffle and the takeover battle · Claude Code

- The owner asked for pixel scenes beyond the seasons, shuffled, with the newcomer battling the old one
  for the sky. 25 packs in `packs.js`, 101 sprites, each drawn here as original genre scenes (starfighters,
  explorers, a fleet, robots, a couch and TV, a diner, dinosaurs, pirates, cats and so on); no character,
  ship or logo from any show, film or game. A walker template (`person`) and a 3x5 letter set for signs.
  Five palette colours added (teal, lime, navy, sand, neon pink).
- `season.js`: packs merge into `S`; sky and street sprites take a recolour (`re`); straight rain.
  `seasonal = shuffle` walks a fixed shuffled order of the packs, one per slot of 15/60/240/1440 minutes
  counted in local time, so every device agrees and no pack repeats back to back. `Season.tick` (20 s)
  sees the slot turn and runs `Season.battle`: three champions a side, fire exchanged, the old ones hit
  and burst, the winners hop, the new scene drawn (about 7 s). Not when hidden; not with Motion off.
  "Preview a takeover" holds its winner until the slot turns.
- `seasonal` and `shuffle_every` now sync through `/api/look` like the theme (`prefs.KEYS`).
- Checked on the demo: a contact sheet of every sprite (all in the palette; a black cat and buzzard
  recoloured to show on the dark street and sky), four scenes, a battle mid-fight and after it (the new
  scene showing, nothing left over), slot turnover starts a battle and Motion off does not, 400 slots
  with no repeat and all 25 packs, the Look panel at 1600 and 390 (width unchanged). 279 tests pass.
- Not tried: a real phone through a whole battle; a 15-minute slot turning over in real time.

## 2026-12-15 · uvicorn 0.57 and idna 3.22 · Claude Code

- The owner said yes on board item 254. The repository has no lockfile and pins neither package: uvicorn
  had a floor of 0.30, and idna is not a direct dependency (it comes in through anyio). The floor is now
  `uvicorn>=0.57`. idna is left out of `pyproject.toml`: pinning someone else's dependency would only go stale.
  The live install's venv is upgraded to both at deploy.
- Verified: a fresh venv with uvicorn 0.57.0, idna 3.22 and starlette 1.10.0 passes all 279 tests (1 skipped, as before).

## 2026-12-15 · The long-lived Claude token · Claude Code

- The owner said YES on board item 256: sessions should use a long-lived token instead of each needing /login.
- The obvious path would leak: `tmux new-session -e VAR=value` puts the value on a command line, which `ps`
  shows to every user. Instead `claude_token.wrap` prefixes the command with `with_token.py FILE --`; the
  wrapper reads the file in the new process, sets `CLAUDE_CODE_OAUTH_TOKEN` and execs Claude Code. It refuses a
  link, another user's file, a file others can read, or anything not shaped like one token, and then starts
  the session without it, with a one-line reason.
- Verified: 5 new tests; a live run on a scratch tmux socket with a generated fake token: the session received
  it (checked by hash), and it was on no command line and in neither tmux environment.
- Known: commands a session runs inherit the variable, like any environment variable.

## 2026-12-15 · Chat on In process lines · Claude Code

- Owner feedback through the chief: an In process line could not be talked to. In process lines (open tasks
  and answered lines still following up) now have Chat; You said you'd do lines already did.
- Chat offers "Ask the chief" (the existing `chat` press, which tasks and decisions already allowed: press
  rights unchanged) and, when the line names a session, "Ask <session>": the page's own reply
  (`/api/sessions/{sid}/reply`) with `item`, which prefixes "About whiteboard item N (summary)" and asks for
  the answer as `nd board note ... --follows N`, and records `messages.item_id` so the loop shows on the line.
- Verified: 5 new tests (item named and answer hint, bad item or empty text refused with nothing sent, plain
  replies unchanged, the chat press leaves the line open, both In process renderers and You said you'd do).

## 2026-12-15 · A pasted key is refused · Claude Code

- The owner pasted a new long-lived Claude token into a board CHAT (item 271) instead of the setup window. The
  chat was stored as a press, mailed to the chief, typed into its conversation, imported into `turns` and
  recorded in a hook event. At the chief's word the token was masked in place, found and checked by hash, never
  printed: presses 114, messages 740, turns 6242 (search index rebuilt), events 2333, then WAL checkpoint, fts
  optimize and VACUUM with `secure_delete`; one processed event file and the chief's transcript masked at the same
  length. It stayed on the chief's visible screen and in what had already been sent with that turn; the owner is
  revoking it.
- `leaks.py`: the published prefixes of common keys. `board._clean` and `_opt` (every board line, chat, reply and
  draft), `mail.send` (every message: replies, board mail, `nd mail`, register chats) and quick chat refuse a match
  with a sentence naming the kind, never the text. Tests build every key-shaped value at run time.
- Verified: 6 new tests (each shape found, ordinary text including the bare prefix, hashes and ids passes, the
  refusal never repeats the value, a refused chat leaves no press and no mail, lines, mail and quick chat refuse).
- Not covered: text typed straight into a session's own window (Claude Code's transcript and the hook's prompt
  copy), and transcripts imported into the database.

## 2026-12-15 · Refusal wording · Claude Code

- The live check of 0.1.40 showed an Anthropic key also matched the OpenAI shape, so the refusal named both. The OpenAI shape now skips `sk-ant-`; a test checks each is named once.

## 2026-12-15 · Project cards · Claude Code

- The owner asked how the chief knows about projects. It knew only what it could ask for (`nd live`,
  `nd read`, registers, unreleased work): nothing about a project with no session running. The owner said
  "let's do it", and asked that a new project's context go on the card too.
- `cards.py` builds a card when asked: the owner's note (`projects.note`, added by migration), the opening
  prose of README.md and CLAUDE.md (headings, badges, code, `@` imports and "Last worked on" skipped, links
  reduced to their text), and git (branch, last tag, govkit flow, unreleased count, register, origin with any
  user name or token removed). `nd projects` lists; `nd projects NAME` shows one; the chief template names it.
- The note is written only by `/api/projects/card` and New project (behind the sign-in, same origin), up to
  2000 characters, checked before a new folder is made. A copy goes to `<data>/cards/<key>.txt`; the hook
  hands it to a conversation that starts (`startup`, `clear`) in that folder or below. Copies are rebuilt
  from the database on every start.
- Verified: 287 tests pass (8 new: README/CLAUDE.md openings, git facts and a token-free remote, name
  matching, note bounds and the hook copy, the hook's key matching the server's, routes behind the sign-in
  and origin check, only the page writing a note). Every real project's card renders with `nd projects`.
  The hook ran by hand with a scratch note: handed it at startup and in a subfolder, not on resume.
- Note: running `nd projects` against the live database added the nullable `note` column before release
  (the usual additive migration); nothing else was written.

## 2026-12-15 · A signed-out session fixes itself (257) · Claude Code

- The owner's YES on 257 asked for a board line and the sign-in opened on the host screen when a session shows
  "Please run /login". With the long-lived token in place (0.1.38), the chief and owner agreed a simpler design:
  `/login` in a tmux session would wait for a code pasted back into that session, so nothing is typed there.
- `logins.py`, run by the clock: a live session inside Nightdesk whose last 15 screen lines hold Claude Code's
  sign-in error. If its process started before the token file was saved (`procs.started_at`, new: Linux btime +
  ticks, macOS microseconds), it is ended and resumed when safe, at most once per token (kv
  `login_restarted:<sid>`), with a Done line; while unsafe, one note says why. Otherwise (no usable token, or a
  session that already had this token still asks) one task line with `screen=1`, which `_settle_alert` finishes when
  a new usable token file appears.
- A first read-only scan of the real sessions flagged the chief: its own replies quoted "Please run /login". The
  pattern now needs Claude Code's error shape, an error phrase then "·" then "run /login" at the start of a line.
  The three real wordings found in past transcripts (Invalid API key, API Error 401 authentication_error, Login
  reached its time limit) match; the chief's prose does not. The rescan found no session asking.
- Verified: 9 new tests (the real lines match, prose and scrolled-up errors do not, restart once per token, a draft
  waits with one note, no token gives one host-screen line that settles and then restarts, a refused token alerts,
  nothing happens when no session asks, the clock runs it).

## 2026-12-15 · nd board show lists sign-ins under way · Claude Code

- The chief could not see item 256 (a YES on a host-screen ask) in `nd board show`: the page drew answered lines
  still going on (a sign-in under way, open mail, an open follow-up) under In process, computed in the page, and the
  CLI listed only open tasks. `board.view` now returns `following` (today's answers with pending mail or an open
  follow-up, and a sign-in under way from any day); the page and `nd board show` both use it, and the CLI says how a
  sign-in line closes. The page's `afterPending` is gone.
- Closing by itself already existed and is tested: a done line `--follows N` or `nd board done N` settles a sign-in
  line. 256 stayed because its follow-ups named it only in their text ("from 256"), not with `--follows`.
- Verified: 2 new tests and an updated one (a sign-in answered on an earlier day is in `following` and in the CLI
  output with its closing hint; the page uses `v.following`); the demo board's In process count is unchanged (6).

## 2026-12-15 · Project cards: readable, and drafts · Claude Code

- The owner found the Nightdesk card hard to read and asked why it was not filled in from what we know.
- Readability: `.pabout` scrolled inside the dialog's own scrolling grid, so the grid squeezed it to a sliver
  (the README line was cut through). It now takes its full height in larger text; the dialog scrolls as a whole.
- Drafts: `projects.suggested` (+ `_by`, `_at`, additive migration). `cards.suggest` (sessions, through
  `nd projects NAME --suggest`; refuses empty text and anything key-shaped) stores a draft, never the note;
  `save_note` clears it, whatever the owner decided. The page prefills an empty note box with the draft and says
  who suggested it; with a note saved, it shows the draft beside it. The hook reads only notes. The chief template
  says how to draft.
- Verified: a new test (a draft is not the note and never reaches the hook, saving settles it, empty, key-shaped
  and unknown-project drafts are refused), page checks; demo shots at 1600 and 390 with a made-up project
  (both openings in full: their scroll and client heights are equal, width unchanged).

## 2026-12-15 · Documents through nd show · Claude Code

- The chief asked for a way to hand the owner a document: `nd show` took pictures only, and the Claude app's file
  sending never reaches Nightdesk. `nd show FILE` now also takes .md/.markdown and .txt (UTF-8, no NUL bytes, kind by
  name) and .pdf (by its bytes); anything else is refused, and so is a document with key-shaped text (`leaks.find`).
- A new table `shared` (additive: the `shown` table's CHECK on png/jpeg would need a rebuild to widen). Stored as
  `<data>/shown/<sha256>.<md|txt|pdf>`, 10 MB cap, pruned with pictures after 30 days. Download names are made of
  plain characters with the right extension.
- `/api/shared/{id}` takes a row number only, behind the sign-in gate, nosniff and `sandbox`: text inline as
  text/plain (the page fetches it and draws it with textContent, markdown through `md()`), `?download=1` as an
  attachment; a PDF is always an attachment (its viewer cannot run sandboxed). The hook's start note and the chief
  template say documents can be shown.
- Verified: 10 new tests (kinds, names, cap, key refusal, prune, headers, 404s, the turns list, the CLI, the page
  draws safely). Demo: a markdown plan (list and table) and a PDF in an Interact window at 1600 and 390, width
  unchanged; both downloads came back with their names and types; signed out is 401.

## 2026-12-15 · Release gate missed on 0.1.46 · Claude Code

- Release PR #58 (0.1.46, documents through `nd show`) failed the Doc-sync gate: the hook's start note changed
  and SPEC.md did not (mapped, gating); SECURITY.md and README were warned. I merged, tagged and deployed anyway,
  because my release command ran on without stopping on a failed check. The code was correct and healthy; the
  docs lagged. Fixed forward in this change: SPEC.md, SECURITY.md and README.md describe documents. From now on
  a release stops unless every Linux check and the gate pass.

## 2026-12-15 · Shared files have a home · Claude Code

- The owner asked for something better than scrolling the conversation to find what a session shared.
  `shown.files_for_project` lists pictures and documents from every session in a folder, newest first, with the
  session's name; the card carries it (`files`) and `nd projects NAME` prints the ten newest. The page has one list
  (`filesList`: Open and Download per row; text documents open in a viewer, pictures in a new tab, a PDF only
  downloads) behind the Interact window's Files button and on the card.
- Verified: 2 new tests (a project's files across its sessions, newest first, none from other folders; the card and
  the page wire it); the real Nightdesk card lists its 14 items; demo shots of the Files list and the card at 1600
  and 390, long names wrapping, width unchanged.

## 2026-12-15 · The document viewer shows all of a document · Claude Code

- Owner bug (through the chief, with a screenshot): opening a document from Files showed about four lines in a
  short box, the rest of the window empty, no scroll and no Copy or Download. The viewer reused the conversation's
  document block, a `.turn`, and every `.turn` outside a conversation is capped at 9em with overflow hidden.
- `docViewer` is now its own window: the document is the window body's flexible, scrolling part (`.docwin`), and
  Copy, Download and Close sit in the footer. List markers got room (`.docbody ol, ul`), since a scrolling box clips
  markers outside it ("0." for 10).
- Verified: a test; demo with a 60-item made-up document at 1600 (690px view, 1369px content) and 390 (673 of
  3720), all three buttons on screen at both, two-digit numbers whole, width unchanged.

## 2026-12-15 · CI stops queueing superseded macOS jobs · Claude Code

- 30 runs (each with three macOS jobs) sat queued for hours: a free account runs 5 macOS jobs at a time, and every
  commit on a feature branch with a PR ran twice (push and pull_request). At the chief's word the backlog was
  cancelled (87 unfinished runs) except the newest push to main.
- `tests` now runs on push only for main and dev (feature branches through their PR), and a `concurrency` group per
  event and branch cancels the run a newer push replaces; pushes to main are never cancelled, so every release is
  tested to the end.

## 2026-12-15 · Waiting on others on the whiteboard · Claude Code

- Owner YES on 313 (via the chief). `nd board waiting "WHAT" --on WHO [--session] [--follows] [--chase DAYS]` posts
  a task line with `items.waiting_on`, `chase_days`, `chase_from`, `chased_at` (four additive columns; no rebuild).
  It is listed under its own section (`view()["waiting_others"]`), never In process, on the page and in
  `nd board show`.
- Clock part `chase`: a line past its days is claimed (`chased_at`, compare-and-set) and the chief gets one message
  listing every newly due line. `nd board waiting N --chase DAYS` re-arms it. Closes on `nd board done N`, any
  line `--follows N`, or the owner's Done.
- Press rights: `board.press` now accepts `done` on a Waiting on others line as well as the owner's to-dos (the
  chief's message and `nd press verify` say so). That widens what a press can close, so it goes to the owner.
- Tests: `tests/test_waiting_others.py` (sections, chase once and re-arm, closing three ways, press and verify,
  the CLI and `nd board show`).

## 2026-12-15 · Done by date and project; folded sections remembered · Claude Code

- The owner asked what the Done checkboxes were for (only "hide completed") and for completed work across projects
  filtered by date, plus sections minimised by default. `board.done_lines(ws, from, to)` returns finished lines over
  up to 92 local days, newest first, each with `project` from its session's folder (named, or the poster's), role
  desks and Nightdesk as Office. `/api/board?done_from=&done_to=` adds it as `done_range`; a bad day falls back to
  today.
- Page: Done panel with today / yesterday / 7 / 30 days, a date picker and a project select; day headings for a
  span. Read ticks and "earlier days" (which moved the whole board to one day) removed.
- Folds: `prefs.folds` / `save_fold` (kv `board_folds`), `POST /api/board/fold` (signed in, same origin); the page
  applies them on draw and saves on a header click. `waiting-on-you` refused on both sides.
- Checked on the demo at 1600 and 390 (In process folded and remembered, 7 days grouped, project filter 2 of 6,
  page width unchanged). Tests: `tests/test_done_and_folds.py`.

## 2026-12-15 · Mail held by a "Yes" in the scrollback · Claude Code

- Chief's report: a session idle at its prompt Dec 14 22:46 to Dec 15 18:28 with mail queued; a background
  `until ! pgrep -f "firebase login …"` loop matched itself. Read the queue: message 683's hold note was "A dialog
  is open", not busy. `control.DIALOG` (`^\s*❯\s+(No|Yes)\b`) matched the owner's own earlier message
  "❯ Yes, ..." in the scrollback, and only the oldest message per session is tried, so 790 and 875
  waited behind it, still after the loop was stopped. The chief's own screen matched the same way. A background
  shell alone never held mail: status `shell` is already idle.
- `control.dialog_open`: False when the input box is drawn at the bottom; otherwise DIALOG over the last 25 lines.
  Used by mail, updates, logins, standing (remote reconnect), plugins and starting notes. Checked on every live
  session: old check flagged that session and Chief, new flags none.
- `held.py` (clock part `held`): one In process line after 30 minutes held (not during a working turn), with the
  hold note and background commands read from the agent's children; settles itself. `procs.children`, `cmdline`.
- Hook: SessionStart hint on waiting by PID, not a self-matching `pgrep -f`.
- Tests: `tests/test_held_mail.py` (the real screen shape, a real dialog, delivery, the line once and settled).

## 2026-12-16 · Remote Control down: the token became the default · Claude Code

- Chief's report: three sessions showed Claude Code's "Remote Control isn't connected. Claude.ai login
  expired" box; the board called them permission prompts (notes 327-329); `/remote-control` showed "requires a
  full-scope login token" in every desk. Cause: the 04:31 update move resumed all 12 sessions through
  `claude_token.wrap`, so every session ran with `CLAUDE_CODE_OAUTH_TOKEN` (inference only). The stored claude.ai
  login was fine (`claude auth status`: valid to 2027-01-12). The repeated `/remote-control` was Nightdesk's own
  `standing.reconnect_remote` (109 typings 09:31-11:31 UTC); in the three desks that had a link it opened the box.
- `claude_token.wrap(argv, force=False)`: the wrapper only when there is no usable stored login
  (`stored_login_until`: `claudeAiOauth` with a refresh token, `refreshTokenExpiresAt` or `expiresAt` more than a day
  ahead; only those fields are kept) or when forced. macOS keeps the login in the Keychain, so there it is unknown
  and the token is used as before. `control.resume(..., with_token=True)` is the /login fallback in `logins.tick`,
  which now also restarts a session running without the token variable (`procs.env_has`, Linux `/proc/PID/environ`,
  the answer only).
- `standing.reconnect_remote` skips a session with the token variable or a full-scope refusal on screen.
  `standing.rc_dialog` / `close_rc_dialogs`: Esc after 60 s on that exact box, re-read before the key;
  `remote_tick` runs both in the server's `remote` loop. `clock.watch_waiting` posts no note for the box.
- Tests: `tests/test_claude_token.py`, `tests/test_logins.py`, `tests/test_tmux.py`, `tests/test_rc_dialog.py`.
  `tests/util.TempCase` sets `CLAUDE_CONFIG_DIR` to a scratch folder so no test reads the real sign-in.

## 2026-12-16 · Off the token: 11 sessions moved, a reconnect fix · Claude Code

- After 0.1.52, the 11 other sessions were moved off the token (end + resume when `updates.why_not` allowed and the
  input box was empty). 7 reattached Remote Control; four others (Support among them) showed "Couldn't
  reconnect", and `reconnect_remote` skipped them: the resumed conversation redraws its history, including the
  morning's "requires a full-scope login" line. `/remote-control` typed once by hand connected all four.
- `reconnect_remote`: the refusal on screen counts only when `procs.env_has` is None (macOS); on Linux the
  variable decides. Test in `tests/test_tmux.py`.

## 2026-12-16 · Done on screen · Claude Code

- Owner's CHAT on 345 (via the chief): after a host-screen sign-in there was no way to say "I'm done", nor to see
  whether the session had noticed. `board.screen_done(N)`: for an open or answered `--screen` line, the asking
  session (`session_id`, else a session poster) gets the owner's own reply with `item_id` (opens a loop, like
  CHAT's "Ask <session>"), the chief a board notice. Not a press: nothing in `presses`, the item unchanged.
  `POST /api/items/N/screen-done` (signed in, same origin, `act`).
- `_row` adds `asker_name` and `asker_activity` (`board.session_word`: working, idle, waiting, starting, ended) to
  open host-screen lines; the page draws a "NAME: activity" chip that opens the session, and the button beside
  Open host screen in Waiting on you and In process.
- Checked on the demo at 1600 and 390 (two buttons, "Storefront: working", width unchanged). Tests:
  `tests/test_screen_done.py`.

## 2026-12-16 · Answered asks leave In process when their work is reported · Claude Code

- Chief's report: item 358 (answered YES, work done by 363) stayed in In process; `board done 358` refused it and
  withdraw too. The old rule kept an answered line in process while any follow-up was open: here the owner's
  to-do 362 and a project's note 368, plus an open mail loop.
- `board.follow_pending`: held by open or parked follow-up work only (`_work`: task, decision or rule, not the
  owner's, not Waiting on others; notes never), or by an open loop until a done task by the office follows it.
  `_link` now carries `yours` and `waiting_on`. Checked on the live board: only 358 changes.
- `board.finish` accepts an answered decision (the answer and its press stay; the line moves to Done).
- Tests: `tests/test_answered_settles.py`.

## 2026-12-16 · Audio, video and other files through nd show; one Files list · Claude Code

- Owner asked how to get a session's outputs (a project's videos) in front of them. Recommended the session hand them
  over (`nd show`) rather than a folder watcher (noise, the chief polling, private files); owner agreed.
- Table `media` (additive; `shared` has a CHECK on its kinds, so it is left alone). `shown.media_kind` from the
  bytes (ftyp brands, ID3/frame sync, RIFF WAVE, OggS, fLaC, EBML), else `file`. `save_media` streams the copy
  while hashing (no link, regular file, 500 MB, 2 GB left free), reads a `file` for key-shaped text in chunks with
  overlap, and leaves nothing half-written. `media_path` re-hashes when size, time or inode change.
- `/api/media/{id}` (FileResponse: ranges, inline for audio and video, attachment for `file`), `/api/files`
  (`shown.all_files`, workspace-filtered, role desks everywhere), `media` in a session's turns and project cards.
  Page: players in the conversation, Play in Files lists, the Chief page's Files button. `nd show` routes by kind.
- Hook and chief template: sessions are told to `nd show` what the owner should see, hear or keep.
- Checked on the demo at 1600 and 390 (Files list, two players, a 206 range reply, page width unchanged). Tests:
  `tests/test_media.py`; two old refusal tests now expect a download-only `file`.

## 2026-12-16 · Not released yet lists code only · Claude Code

- Chief, for the owner: all 8 entries were docs or chore commits from the day's commit sweep. `releases._commits` reads
  each commit's paths in one `git log --name-only`; `is_docs` (docs/ or .claude/ trees, .md/.txt/.rst, ignore files,
  LICENSE and the like, design sources such as .afdesign and .psd) makes a commit `docs` only when every path is.
  Anything else, images included, is code: a served logo is visible, so the list can overstate but never hide.
- Rows carry `code`, `docs`, `kind`, `code_oldest_at`, `code_latest`. The page lists code projects (age from the
  oldest code commit, "+ N docs") and one quiet line for the rest; `nd board show` prints the same, and the chief
  template counts code only in the morning report.
- Live data: 5 of 8 fold; three stay listed, each for a code file (eas.json and a runtime version, a blog
  script, assets/logo.svg). Tests: `tests/test_releases.py`.

## 2026-12-17 · Attachments up to 500 MB, streamed to disk · Claude Code

- Chief, for the owner: a 45 MB MP4 for a project hit the 25 MB upload limit. `api_upload` gathered every chunk in
  memory and wrote it at the end.
- `uploads.Incoming`: a private `.incoming-<random>` file (O_EXCL, O_NOFOLLOW, 0600) written chunk by chunk while
  hashing; refused before a byte when the declared size is over `MAX_BYTES` (500 MB) or would leave less than
  `FREE_AFTER` (2 GB) free, and re-checked every 16 MB. `finish` renames it to the hash name (or drops it when that
  file exists); any error or a dropped connection removes it. `prune` removes a crash's leftovers after a day.
  413 for too big, 507 for no room, both naming the limit. The gate, sign-in and origin checks are untouched.
- The page refuses a file over `UPLOAD_MAX_MB` before sending it, with its size and the limit.
- Checked on the demo: a 200 MB upload stored whole with the server's peak memory at 85 MB; a 501 MB one refused
  at once with nothing left behind. Tests: `tests/test_uploads_stream.py`.

## 2026-12-18 · The Star Wars theme and season · Claude Code

- The owner drew a Star Wars theme and season and asked for a better look. The ships
  were hard to read (the X-wing read as a skull and crossbones), the masthead had Christmas lights, and the pure
  #fff200 accent made every live card and window glow.
- Redrawn in `season.js`, generated on a grid and checked on a contact sheet before going in: a TIE with hexagon
  wings and a ball cockpit, an X-wing from above, nose first, joined as one `chase` sprite with green bolts; a lit
  Death Star standing at the right; a front-on stormtrooper; a droid; Luke and Vader's `duel` (six frames, 14 rows
  so it fits the 30 px street), Vader edged in grey to show on the dark street. The unused jedi and sith drafts
  were replaced. `starwars.css`: the crawl yellow #ffe81f with half the glow, waiting in amber so it stands apart,
  a still starfield on the masthead, the dead light-mode rules removed (the theme is dark only).
- CLAUDE.md: Star Wars is the one exception to "never copied from a show, film or game", at the owner's word; the
  sprites are still drawn here.
- README: all five screenshots retaken from `scripts/demo.py`, plus `starwars.png`. Page width checked at 1600 and 390.

## 2026-12-18 · Single questions reach the page again · Claude Code

- The owner, from a session's Interact window: "Waiting on a permission prompt", but nothing to answer. The screen
  held an AskUserQuestion (a repo rename) in Claude Code 2.1.352's new form: an "Ask · Repo name" heading, no tabs
  or Submit, and a rule under it with the session's name. `extract` saw the rule after the last option as later
  output and returned None, so no prompt was stored and the page fell back to its generic line.
- `extract` now allows closing rules below the options (`control._BOX_RULE`) and drops them; `question_line` skips
  the heading. Test `ONE_QUESTION`, plus the answered and input-box-back cases. Checked against the live screen:
  all five options and the question read. With no tabs it is answered by one key, like a permission prompt.
- Release: the chief approved; merged with Linux, smoke-macos and one macOS test green and one macOS job still
  queued, as the owner agreed for 0.1.59 (rule proposal 432 awaits their press).

## 2026-12-18 · The Falcon · Claude Code

- The owner asked for a Millennium Falcon (their own draft was dropped). `S.falcon`, drawn on a grid and checked on a
  contact sheet: from above, nose to the right, the saucer with a darker rim, a ring and the hub, the two prongs
  with the slot, the cockpit tube to starboard with a round windowed end, the dish, a pulsing blue engine band.
  `S.escape` joins a TIE and green bolts behind it, like `chase`, and replaces the lone TIE in the sky.
- Process, from the chief: 0.1.60 was merged five minutes after its PR opened, without the chief's go and before
  the 30 minutes the queued-macOS rule needs. Every release PR now gets its own go from the chief.

## 2026-12-18 · Moving a project · Claude Code

- Chief, for the owner: a project's folder moved to a new name under Projects with a link left at the old one, and the
  project row, sessions and launches still held the old path. `moves.move` (`nd projects NAME --move NEWPATH
  [--rename NAME]`) follows a move in one transaction; it never moves files, and refuses unless the old path is gone
  or a link to the new one. Sessions follow by prefix with substr(), never LIKE (a path may hold `_` or `%`).
- Claude Code resumes a conversation only from the folder it is saved under ("This conversation is from a different
  directory"); the folder name is the path with every non-alphanumeric as "-", checked on all 51 recorded sessions.
  `Adapter.resume_problem` refuses a resume that would fail, or that would load a copy shorter and older than the
  transcript last written. Found on the real database: the session had copied its transcripts under the new folder's
  name at 15:56 while the live conversation went on writing under the old one, 88 KB behind by 16:23.
- `nd projects NAME --workspace WS|none` (`workspaces.file_by_name`): the chief found no CLI to file a project.
  Private workspaces only by the owner at a terminal.
- Trial on a copy of the real database: 2 sessions, 3 launches, the project row with its workspace, and the look
  moved. A slip on the way: a read through `DB()` with the wrong file name (`nightdesk.db`, not `.sqlite`) created
  an empty file in the data folder; removed at once, the real database untouched. Read the live database only
  through `paths.db_path()`, read-only.
- CI caught test paths under /home/u/; the privacy check allows only /home/x/. Run the privacy check on the
  branch being pushed.

## 2026-12-18 · The folder-trust question · Claude Code

- Chief: `nd launch` into the moved project stopped at Claude Code's trust question and the page said only "switching
  on…". Captured on a throwaway socket: in 2.1.352 the question shows only for a new git repository, and it is an
  unnumbered list with the cursor on "No, exit" (a bare Enter quits). Nightdesk read numbered dialogs only, and
  questions of live sessions only.
- `prompts.extract_trust` (kind `trust`); `press` answers `trust`/`untrust` by moving the cursor to that line, then
  Enter, and refuses every other key for it. `refresh` reads `starting` sessions through their launch's pane. Test:
  a real pane that moves its cursor like Claude Code's.
- 0.1.62's README line missed its release: `timeout 60 git push` ended without pushing and printed nothing. Check
  `git status -sb` against origin before merging a release PR.

## 2026-12-18 · Session rename and detach · Claude Code

- Owner via the chief: the session the chief launched at the owner's request sat in the chief's row as its
  worker, under the launch name. `nd launch --for-owner` (no parent), `nd session SESSION --detach`, and
  `nd session SESSION --rename NAME` (`relabel.py`: name_source user; never a desk's or a running session's name,
  so `mail.resolve` stays unambiguous; a desk keeps its name). Both go to the actions log; the chief's template
  lists them.

## 2026-12-18 · The whiteboard first · Claude Code

- Feedback on the Reddit post, the owner said do it all: the page opens on Chief (`landingTab`; a device that last
  used Now keeps it); each Waiting on you line says how long it has waited (`waitedChip`); an open decision carries
  its asker's state and the page shows it when the asker is idle or at a question, except a role desk's (idle by
  design: the demo's chief showed "CHIEF: IDLE" on its own rule). LATER already took a time; the README says so.
- README "How access is protected": each claim checked in the code (127.0.0.1 only, Tailscale Serve, rate-limited
  passphrase, HTTP-only strict same-site cookie, same-origin changes, the exact-question hash).
- #97 conflicted with 0.1.64's README bullet once dev moved; resolved on the branch, keeping both.

## 2026-12-18 · Not released yet: code only · Claude Code

- The owner, via the chief (item 452): the docs-only line was noise. The page and `nd board show` list code only,
  with no section when none is waiting; the card under Projects carries `unreleased_code` and `unreleased_docs`.
- CI caught a test that ran `nd board show` with no caller: `_me()` refuses without a session or a terminal, and
  CI has neither. Run the suite as `env -u CLAUDE_CODE_SESSION_ID ... < /dev/null` before pushing CLI tests.


## 2026-12-18 · The Star Trek theme and season · Claude Code

- The owner's decision; recorded beside Star Wars as the second exception in CLAUDE.md. Every sprite
  drawn here: the original and Next Generation Enterprises, a Bird-of-Prey, the Defiant, a Borg cube, Deep Space
  Nine, officers in three eras' uniforms, and tribbles.
- New pieces any scene can use: `warp` and `cloak` sky flags (CSS only), `ft` per sprite, away teams (`awayTeam` frames played by `Season.away`: a
  random spot, an advance firing at an alien, out; the owner asked for roaming after the first look), and `pile` (`Pixel.pile`, sized by `Season.heapSize`, redrawn by
  `tick` when it grows). The officer template's placeholders are palette letters, since the sprite test reads rows.
- Checked on the demo at 1600 and 390 (page width 390/390, no console errors), with the warp and cloak frozen
  mid-effect via `getAnimations()`. README screenshot `startrek.png` from the demo.

## 2026-12-18 · Franchises are scenes · Claude Code

- The owner asked why Star Wars and Star Trek sat with the seasons. They are now `FRANCHISES` in season.js, merged
  into the scene list (`PACKS`), with a champion and a shot each; the calendar still returns them on their day, and
  Admin's "Follow the calendar (…)" label reads scenes too. Their away teams' alien is `hostile`: the name `alien`
  was already a pack sprite, which replaced it silently (packs' sprites are merged into S after the seasons').
- Checked on the demo: the Look panel's lists, and a Star Wars to Star Trek takeover.

## 2026-12-21 · The Battlestar Galactica theme and scene · Claude Code

- The owner asked for a Battlestar Galactica theme, with ships, people, technology and
  battles. Drawn here: the battlestar (flak frames), Viper, Raider, a dogfight, Raptor, the fleet, a basestar,
  Centurions, a Marines' firefight and pilots. A new sky flag, `ftl` (`.fly.ftl`): a flash in partway across, a
  crossing, a flash out. Theme `galactica.css`; calendar day September 17 (the first broadcast, 1978).
- Trap met again: the Colonial Raptor was replaced by the dinosaur pack's `raptor` (packs' sprites are merged into S
  last). It is `ftlraptor`, and `tests/test_galactica.py` now checks that no scene sprite shares a pack's name.
- Checked on the demo at 1600 and 390 (page width 390/390, no console errors): the jump, the flak, the swarm, the
  march and the firefight; DRADIS is hidden under 820 px.

## 2026-12-21 · Centurions fit the street · Claude Code

- The owner saw the Centurions' heads cut off on the street. The street is 30 px high and walkers stand 2 px up, so a
  street sprite has 28 px: 14 rows at scale 2. The Centurion (and the firefight) were 16. Redrawn in 14 (one head row
  and the hips dropped); `tests/test_galactica.py` checks every street sprite of every season and scene. All others
  already fit. Checked on the demo street; README screenshot retaken.

## 2026-12-21 · Room on the street, counting its border · Claude Code

- The owner still saw about two-thirds of the Centurions' heads after 0.1.70. The page is `box-sizing: border-box`,
  so the street's 2 px top border is inside its 30 px: walkers standing 2 px up had 26 px, and every 28 px sprite
  (the Centurions, the firefight, Star Wars' duel and stormtrooper) lost its top row. The street is now 32 px. The
  street-fit test reads height, border and both walker offsets from app.css (it fails at 30 px: 26 != 28). Measured
  on the demo at 1600 and 390: every street sprite's top is at or below the border, page width unchanged.

## 2026-12-21 · Mac tests nightly, not on every PR · Claude Code

- The owner chose (item 470) to stop waiting on GitHub's Mac queue: the free macOS runners often cancelled jobs
  after 15 minutes in the queue with no step run, and each PR and release was re-run by hand. `test.yml` is now Linux
  only. `mac.yml` holds the macOS tests and `smoke-macos`; its 08:00 UTC schedule only runs
  `gh workflow run mac.yml --ref dev` (GITHUB_TOKEN may start a workflow_dispatch), because a scheduled run is
  recorded against main's commit, so each real run is recorded against the dev commit it tested. `scripts/mac_gate.py`
  reads the latest finished run on dev and lists code (not `releases.is_docs`) changed since. The schedule and hand runs work only
  once mac.yml is on main (GitHub answers 404 before); the gate reports that as unknown (exit 2), never a pass. `tests/test_mac_nightly.py` reads the workflows as text (no YAML parser in the project).

## 2026-12-22 · The nightly Mac run retries a missing Mac · Claude Code

- The first hand-started Mac run on dev (51052737276, 0.1.72): both test jobs passed, `smoke-macos` was cancelled
  three times without a step. GitHub's annotation: "The job was not acquired by Runner of type hosted even after
  multiple attempts", and macOS arm64 runners are under capacity constraints. The chief asked that a busy night not
  block a release. The nightly job now checks out the repository, takes the run id from `gh workflow run`'s link
  (or the newest dispatch run on dev), and runs `scripts/mac_retry.py`: it waits for the run and re-runs failed
  jobs only when every one was cancelled with no step run, at most three times; a real failure, or a job cancelled
  after it started, ends it. Not moved to another runner: which Mac labels GitHub has more of could not be
  checked from here. `mac_gate.py` is unchanged: a run that never got its Mac is not a pass.

## 2026-12-22 · A scene picked while shuffling is held, not pinned · Claude Code

- The owner had Auto and Shuffle on, clicked Battlestar Galactica, and saw no rotation for hours: `seasonal` holds one
  value, so the click replaced `shuffle` with `galactica` (and Auto only switches day and night themes). The owner
  chose (item 490): while shuffling, a pick shows until the next change and shuffling carries on; colours stay
  separate from scenes. New look key `shuffle_hold` (`<slot end, epoch s>-<id>`, matches `prefs._ID`);
  `Season.resolve` takes the preview hold, then the saved hold, then `pickFor`. The pick runs the takeover
  (`Season.take`), so the page saves the key itself rather than through `set()`, which redraws at once.
- Checked on the demo: the click starts the takeover, Galactica shows with Shuffle still on, the note reads "as you
  picked, until 8:30 AM"; a fresh load (1600, 390) with the hold saved shows it; an expired hold shuffles again.
  `scripts/shot.py` refuses POSTs, so the page's own save was seen leaving (`{"shuffle_hold": ...}`) and the server
  was checked to accept that body. Tests: `tests/test_shuffle_hold.py` (node) and the look API test.

## 2026-12-22 · The scene in the sky has a name · Claude Code

- The owner: a shuffled scene you like cannot be named, and Admin > Look showed nothing in Auto (it named the scene
  only in a sentence under Shuffle). Owner's yes in this window. `Season.draw` reports each draw
  (`window.NIGHTDESK_ON_SCENE`); app.js `sceneTag` shows a 4 s caption only when a shuffled draw follows a shuffled
  draw, so a fresh browser picking up Shuffle from the server (its first draw used the calendar) is no arrival
  (seen on the demo first, then fixed). A tap on the masthead (hover after 0.7 s where hover exists) opens the
  name, "until" the slot's end, "pinned" or "today's season", and Keep this one / Back to shuffle (`setLook`,
  shared with Admin's buttons). A click outside closes it. Admin's Seasons opens with Now showing in every mode.
- Demo, 1600 and 390: no caption on load, a caption after a takeover, tap opens it with its button, Keep pins
  (seasonal = the scene), Back resumes shuffle, outside click closes, page width unchanged. On a phone the tag
  sat over the tagline with the letters showing through: now a solid pill, centred under the name.

## 2026-12-22 · A rule can replace another · Claude Code

- The owner agreed rule 5 (item 508), which begins "Replaces rule 4.", but rule 4 still showed in `nd rules` and
  on the board. Rules gain `retired_by`; a YES on a rule whose text starts "Replaces rule(s) N" retires those
  older rules still in force, and reopening it gives them back. Only the start of the text counts, so "never
  replaces rule 1" later in a rule retires nothing. `settle_replaced` runs at startup for rules agreed before.
  On a copy of the real database: rule 4 retired by rule 5, a second pass changes nothing, rules 1, 2, 3, 5 in
  force.
- Found: the real database already had the new column before release. The live install runs `nd` from this
  working copy, so a session's `nd` after the edit ran `_migrate` (an added, empty column; older code ignores it).
  Branch work in this folder reaches every session's `nd` at once; additive migrations are safe, anything else
  must not be tried here.

## 2026-12-22 · A first visit, and a README that starts with trying it · Claude Code

- Feedback from a reader (via the owner and the chief): a fresh install opened on a Chief board saying no chief
  had a desk; the README never said to install the chief; "Try it without installing anything" needed a clone and
  a pip install; SPEC.md still opened "Nothing is built" and said Linux only; and Try it and Install sat below four
  theme pictures.
- The page: a first look (no saved tab, no link) that finds no chief and every board list empty moves to Now,
  without saving it (`emptyBoard`, `BOARD_LISTS`; a test keeps that list equal to `board.view`'s lists). A click
  or a link ends the first look. Demo checks at 1280 and 390: an emptied copy opens on Now, `#chief` stays on
  Chief, the full demo still opens on Chief, nothing saved, width unchanged.
- The README: a tour GIF from the demo (five frames, 458 KB) at the top; Try the demo, How access is protected and
  Install next; the install steps end with `nd agents install chief`; the franchise themes and their pictures in a
  `<details>` section. The demo was started with no tmux or claude on PATH to check "Python and nothing else".


## 2026-12-22 · Release entries on GitHub · Claude Code

- The owner pressed YES on item 514 (verified). `scripts/release_notes.py` prints a version's CHANGELOG section;
  `--repo` points links to files at that version's tag (0.1.0's links to SPEC.md and SECURITY.md). 0.1.37 has notes
  but was never tagged, so it has no entry.
- Before publishing, the 76 notes were scanned for emails, tailnet names, home paths, IP addresses, outside links,
  and every project, session and workspace name in the real database (read only). One hit: a real project's name
  in 0.1.51, now "one session" in the CHANGELOG and in CLAUDE.md. All 76 entries are published, oldest first,
  with 0.1.76 marked Latest; three were compared with their files and none of the 76 holds that name.
- The repository's WORKLOG still names that project in older entries; that history was left as it is.
- 0.1.77 was released before this script was merged: its entry first went up empty (the script was missing from
  main and the chained commands carried on), and was filled from the CHANGELOG a minute later. Until #123 is on
  main, take the script from its branch; check the notes file is not empty before `gh release create`.
- The chief asked that the project's name go from the current WORKLOG too (history left as it is). It also sat in a
  code comment, the chief's template and three tests: now "a session" in prose and the made-up "Lantern" elsewhere.

## 2026-12-22 · The owner's other project names out of the current docs · Claude Code

- The chief asked for the remaining real project names to go the same way (history left as it is). Scanned every
  tracked text file against the real database's project, session and workspace names (read only): eight names in
  WORKLOG.md, one in docs/PROJECT-HUB.md, and a test folder named after one. Prose now says "a session", "a
  project" or "<session>"; the test folder is "songs". A second scan finds none.

## 2026-12-22 · The installer offers the chief; Call the chief on the page · Claude Code

- The owner asked whether the chief should be called in on install, since the board is thin without it; YES on
  item 521. Starting it spends the owner's plan, so it is asked, never assumed. `install.sh`'s `offer_chief` runs at
  the end of both `--service` endings (after the tmux service is up), only when stdin and stdout are a terminal
  and `nd desk chief --has` finds no desk; Enter means yes. Without a terminal it prints the later command, so CI's
  smoke install never waits.
- `agents.call_in` installs the template only when there is neither a desk nor an agent file, then calls. The page's
  Open and Call the chief buttons post `install: true`; `nd desk chief --install` does the same and refuses until
  the hooks are installed (without them Nightdesk cannot see the chief's turns).
- Tests run `offer_chief` itself under a pseudo-terminal with a fake `nd` and `claude`: Enter installs and calls, n
  calls nothing, no terminal never asks, an existing desk skips the question.

## 2026-12-22 · The Night Office folds to name plates · Claude Code

- The owner: folded ("smaller"), the office was unreadable, and the switch was in an odd place. Folded windows were
  26x18 lights with no name; the switch was faint 10 px text at the street's far end, apart from what it changed.
- Folded is now name plates: a 22x16 pane and the name, bordered in the session's state colour. The street's summary
  became the fold button, with the board panels' ▾ and ▸ and `aria-expanded`; it takes the street's background so
  walkers pass behind its words (a walker parked under them was hidden).
- Demo at 1600 (paper and noir) and 390: names readable in both themes, width unchanged.

## 2026-12-22 · A second agent: the design, and phase 0 · Claude Code

- The chief asked for a design for Grok Build next to Claude Code, with handoff. Facts were read from Grok's GitHub
  user guide and docs.grok.com (x.ai/cli refused with 403); unconfirmed points are marked. The finding that shaped
  phase 0: Grok runs Claude Code's hooks from `~/.claude/settings.json` by default, so Nightdesk's hook would have
  filed Grok sessions as Claude ones.
- The owner approved it (item 527), with the allow-list per project and no exclusions in the tool. Their answers:
  Grok ignores Claude's settings, a small budget and no overnight failover yet, reviews mailed only, subscription
  sign-in on the host screen, the chief Claude only. Design: `docs/SECOND-AGENT.md`.
- Phase 0: the hook returns at once under `GROK_HOOK_EVENT`; `allow.py` and `projects.agents` (an additive column),
  written only by `/api/projects/agents` from the card, checked by launch and resume; `agents.toml` lists `[grok]`
  with `enabled = false` (`registry.known()`). A moved project keeps its choice.
- Built in a separate worktree, so the live install (which serves the page and runs `nd` from the main working copy)
  stayed on 0.1.78 and the real database was not migrated before release.

## 2026-12-22 · Grok Build as a worker (phase 1) · Claude Code

- The owner: "build all phases, let's go". Phase 1 first, built against a stand-in `grok` script written from its
  user guide, since `grok` is not installed here (installing and signing in are the owner's).
- Headless turns exit, so a session between turns would have no process and read as ended. The session's process is
  Nightdesk's own runner instead (`grok_runner.py`), which also keeps a transcript in a format Nightdesk defines,
  so the importer never depends on Grok's undocumented `updates.jsonl` details. Proof is the runner's command line
  with the session id.
- Worktrees beside the repository keep each session under the same launch root and folder checks; `allow.project_of`
  maps them back to the project. Outside git a second agent is refused.
- Found while wiring it: `control.launch` passes every argv through `claude_token.wrap`, which would have started a
  Grok runner with Claude's long-lived token in its environment. Wrapping is now Claude-only.
- The handoff report's tests are only those Nightdesk itself ran (`nd report --tests`); anything else the agent says
  is quoted last as unchecked.

## 2026-12-22 · Cross-model review (phase 2) · Claude Code

- `nd review PR [--by AGENT]`: the reviewer works in a worktree at the PR's head commit (fetched with `gh` and
  `git fetch origin pull/N/head`), read-only. Grok: `--permission-mode plan` plus denied edits, commits and `gh`,
  kept across a resume by a marker file. Claude Code: the same tools disallowed. The review is mailed to the builder
  and the chief and never posted (owner). A Claude reviewer in a fresh worktree meets Claude Code's folder-trust
  question first; it shows on the card like any other.

## 2026-12-22 · Failover by the owner's YES (phase 3) · Claude Code

- `failover.notice` (clock) tells the chief once per limit window when Claude's own usage reading is at 100%, listing
  the Claude sessions active in the last two hours. `nd failover SESSION --to grok --item N` (chief or owner only)
  checks the board item itself: a decision, answered YES, with a YES press recorded, about that session, never
  used before. The new Grok session works in its own worktree from the session's commit, with a handoff of git and the
  last turns, and reports back to the Claude session. No night-shift failover (owner).

## 2026-12-22 · Grok over ACP (phase 4) · Claude Code

- Read from the ACP spec (agentclientprotocol.com, v1) and Grok's agent-mode page before writing it: newline JSON-RPC;
  initialize, session/new, session/load (only with `loadSession`, replaying history first), session/prompt
  (`stopReason`), session/update (`agent_message_chunk`, `tool_call`, `usage_update` with an optional cost) and
  session/request_permission (answer `{"outcome": {"outcome": "selected", "optionId"}}`).
- Grok's agent mode has no --permission-mode or --deny. Without --always-approve it asks, so the runner answers from
  the deny rules: a stronger place to enforce them than a flag. Unconfirmed for Grok: that it asks per tool, that it
  sends `usage_update` with a cost, that it supports `session/load`. ACP is therefore opt-in; headless is default.
- The first test run failed inside the stand-in agent (its helper's `kind` parameter clashed with the tool call's
  `kind` field); the runner reported the dead agent as a failed turn, as it should.


## 2026-12-22 · Mac: the Grok runner could not be proved · Claude Code

- The hand-started Mac run on phase 1 failed one test: the runner never showed as live. `procs.cmdline` returned None
  on macOS by design, and the Grok adapter proves its runner by command line, so on a Mac every Grok session would
  have read as not running. `cmdline` now asks `ps -ww -o command= -p PID` on macOS. `held.py`'s note of a session's
  background commands gains them on a Mac too. Found before release; 0.1.80 waits for a Mac run that passes.

## 2026-12-22 · Grok on a plan, not a dollar budget · Claude Code

- The owner, looking at Admin, Agents: "I have a Grok $30 or $60 a month plan, so I don't have a budget, it just
  spends until I get blocked, kind of like claude." The dollar budget assumed pay-per-use; on a plan, Grok may not
  price each turn at all, so every turn would have been unknown and held. Billing is now a choice: plan (default,
  nothing held, the plan's limit stops it) or pay per use (the weekly cap, as before).

## 2026-12-22 · Rule 6 in the docs · Claude Code

- The owner agreed rule 6 (item 535), replacing rule 5: releases need only the Linux tests and doc-sync; Mac runs
  are reported afterwards, and a true Mac failure is fixed in the next release. CLAUDE.md's "What CI runs", the
  README's Contributing note and PROJECT-HUB said a release waited for a Mac run; they now say it does not, and
  `scripts/mac_gate.py` is information for the report.

## 2026-12-22 · Grok's first real turn · Claude Code

- The owner's first Grok prompt from the page: Interact stayed blank, and the reply (Grok was not signed in) was only
  in the runner's pane. Two causes: a Grok session had no transcript path until the full import (minutes) found its
  file, so the live import skipped it; and a turn started by the owner has no session to report to, so the failure
  went nowhere. The path is now set at launch (and filled in for older sessions by the drain), and a sign-in failure
  puts one host-screen line on the owner's board, closed by the next turn that works.
- The real CLI says `grok login --device-code`; its user guide said `--device-auth`. Docs corrected.

## 2026-12-22 · Claude's settings and Grok: a note, not a warning · Claude Code

- The owner asked whether Grok reading Claude Code's settings is a problem. On his machine the only hooks are
  Nightdesk's own (which ignore Grok's runs), with no permission rules, so it changes almost nothing today. The chief:
  a plain note, shown only when the settings hold more. `grok.claude_extras` counts other hooks, permission rules and
  skill folders, by kind only; the rest of settings.json (an `env` block, for one) is never read out.


## 2026-12-22 · Franchise themes recorded as the owner's decision · Claude Code

- At the owner's request, the docs record the three franchise themes only as the owner's own exceptions; CLAUDE.md
  says not to name anyone outside the project in connection with them, anywhere public.

## 2026-12-22 · Primary and guest agents (item 549) · Claude Code

- After a Grok session, on the owner's word in its window, merged into the main checkout, restarted the service and
  later rewrote the whole local history, the owner agreed (549): one primary agent per project works in the main
  checkout; every other is a guest in its own worktree; nobody rewrites history or force-pushes without a board YES.
- `guard.py` holds the rules in both agents' syntaxes. Grok in ACP mode is enforced by the runner's own answers
  (whole-command globs, `--confine` for paths); Claude Code by `--disallowedTools`, which only matches a command's
  start. The replay test runs the afternoon's steps through a real guest runner: commit in its worktree allowed;
  `git -C` commit, merge, checkout main, filter-repo, remote remove, systemctl restart, force-push and an edit in the
  main checkout all refused.
- Not enforceable, and written down as such: scripts and aliases, sessions not started by Nightdesk, the shared Unix
  user, and no blocking hook (the owner's rule).

## 2026-12-24 · Upkeep design approved; phase A, checks on the card (item 562) · Claude Code

- The owner approved the upkeep design (verify skills, weekly upkeep, review before the chief's go, card documents,
  cleanup and an allow-rule roundup; no move to Claude Code Projects) with seven answers, recorded in
  `docs/UPKEEP.md`. Built in phases, one PR each.
- Phase A: the card reads verify skills, PRODUCT/DESIGN/SECURITY and the threat-model flag from disk. **Verified** by
  tests on made-up folders (nested skills found top first, node_modules and linked folders skipped, a threat heading
  versus prose). On Nightdesk itself: no verify skill yet, SECURITY.md has a threat section ("What it does not protect
  against"), PRODUCT and DESIGN missing.

## 2026-12-24 · Upkeep phase B: weekly routines on the card · Claude Code

- `templates/upkeep.json` holds seven routines; the owner's ticks and day live in the `upkeep` table, written only from
  the card. The clock arms each tick once a week from noon on its day as a night task; the night shift runs it after
  the owner's own tasks, within the night budget.
- **Verified** by tests: arming (not before noon, once a week, again the next week), a drafting routine dropped once
  the project has its skill, unticking taking it off the queue, a moved folder keeping its ticks, the route signed in
  and same origin only, and a real tmux night run on a scratch repository: the owner's task first, then upkeep; "Nothing
  to change" became a Done line in the worker's words; a commit on the night branch became "left 1 commit on <branch>
  for review" and a note to the chief.
- **Assumed:** the handover from the chief to the project's session works as it does for any other mail; not run
  against a real worker.

## 2026-12-24 · Upkeep phase C: checks recorded on a commit · Claude Code

- `checks` table and `nd verify`, `nd reviewed`, `nd checks PR`; `nd review PR --code-review` (Claude Code's
  /code-review medium, read-only). The design said `claude -p`; it is a visible review session instead, like
  `nd review`, so it is on the board and can be ended.
- **Verified** by tests: a review is recorded only by the review session for that PR and only on its worktree's head;
  verify is refused on uncommitted tracked changes (untracked files are fine); a worktree's records go to its main
  repository; a record on an older commit does not count for a moved head; 450 changed lines ask for a Grok review;
  the Grok handoff points at /verify when the project has one.
- **Assumed:** /code-review started from a session's first prompt behaves as when typed; not run live yet.

## 2026-12-24 · The first real /code-review, on the checks themselves (#149) · Claude Code

- On the chief's word, `nd verify` and `nd review 149 --code-review` ran for real on the live 0.1.87. The review
  session ran /code-review medium in its read-only worktree, noticed the empty range (the PR was already merged) and
  reviewed the PR's own commit instead, mailed eleven findings to this session and the chief, and recorded itself with
  `nd reviewed`; `nd checks 149` showed both records. **Verified** live.
- All eleven fixed in one follow-up, each with a test (`ReviewFindingsTest`). 1 to 3 were the serious ones, since they
  could make `nd checks` tell the chief something false: a merged PR sized 0 lines, a review filed on a commit nobody
  reviewed, and a failed `git status` read as clean.
- The rerun on #154's head (the loop the chief asked to prove) found six more, three of them the same "unknown read
  as fact" kind: a submodule worktree keyed apart from its repository, a merged PR that merged its base sized with
  everyone's changes, and a failed `ls-tree` read as "no verify skill". Fixed in #154 with tests (`test_154_*`).
- Two reviews ran on one head of #154: the rerun started seconds after the push, and GitHub still returned the old head.
  `nd review` now refuses a second review of the same head while one runs. The third review's two new findings (an
  unreadable base read as an empty range; names unquoted in a shell command) are fixed too (`test_154b_*`).
- Grok's review of #154 (decision 2: over 400 lines) found four the Claude reviews had not, each reproduced on a
  history it built: a fast-forward after merging the base counted 460 lines for a 10-line change, the handoff read the
  skill from the main checkout, the commit lookup missed submodule skills and followed links, and unquoted `nd` paths.
  Its first test run failed only because tests inherited `NIGHTDESK_AGENT`; `TempCase` now clears it. Fixed with tests
  (`test_grok_*`). **Verified:** the suite passes normally and with a Grok session's environment set.
- The chief's last cycle on d77128f6c, Claude and Grok in parallel: seven findings between them (two overlapping),
  fixed with tests (`test_r4_*`): submodule skills read from the superproject's modules folder (worktrees, nested), a
  `project` column on `checks` so moves carry records through any link, and finished reviewers not counted as running.

## 2026-12-24 · Upkeep phase D: checks before the chief's go · Claude Code

- `nd checks PR --start` (`checks.start_missing`) and `--project NAME`; the chief template's paragraph before
  approving, next to the unchanged `ND press verify` sentence. Rules 1, 3 and 6 are unchanged: the chief proposes the
  rule text on the board (decision 1).
- **Verified** by tests: one code review started, a second call finds it running, a recorded review on the head is
  enough, and 450 lines without Grok allowed says so instead of starting one.
- After release, `nd agents update` installs the new chief template only if the installed copy is unchanged;
  otherwise it writes `chief.md.new` beside it.
- Under rule 7 (item 570), #155's own code review found six; all fixed with tests (`test_d_*`): an older head's
  running review no longer blocks the new head's, a refused start is reported alongside the other, a plain Claude review
  is not the code review, an unknown size is said, reviews start from the main repository, and the chief's template
  covers a partly checked PR and a failed verify.
- Its second review found four more, fixed with tests (`test_d2_*`): a starting review of another kind keeps its
  worktree, a broken or moved worktree is never reused, reviews start from the caller's folder (bare clones) with the
  project's allowance read from the main repository, and only this PR's reviews count for it.
- Its third review: on the chief's word, a worktree made from a builder's worktree now belongs to (and sits beside)
  the main repository, so a Grok review starts from where PRs are built, and git timeouts are refusals (`test_d3_*`).
  Two start races are deferred to the follow-up.
- Its fourth review caught a regression from that change: a handoff from a worktree would have started from the main
  checkout's commit. Fixed (`test_d4_*`): the base is the caller's commit, the worktree is made beside the caller as
  before (inside the launch roots), and only its record names the project's checkout (`checks.project_repo`, the main
  checkout or, for bare clones and submodules, the folder's own top). The background-review race stays deferred.

## 2026-12-24 · The review queue and the Reviewer desks · Claude Code

- The owner, through the chief: every review had opened its own card (seven at once). Now one queue and two slots
  (`reviewq.py`): `nd review` and `nd checks --start` enqueue; the clock runs one fresh read-only review session per
  slot, named Reviewer or Grok Reviewer, ends it and removes its worktree once it has recorded, and gives up (mail to
  the chief) on one that ends, idles 30 minutes after replying, or runs over two hours. A long-lived desk session that
  /clears between reviews was the first design; a session's folder and read-only rules are fixed at start, so a fresh
  session per review is the way to a fresh worktree and a fresh context.
- **Verified** by tests: waiting until called in, one review at a time per slot, done ends the session and removes the
  worktree (caches cleared, nothing else), the next starts, an idle reviewer is ended and the chief told, no duplicate
  items, Grok only where allowed, only the owner or the chief calls the desks in.
- This PR is reviewed the old way once (the desks cannot review their own PR before release), on the chief's word.
- Its own review (the old way, on the chief's word) found 11; fixed with tests (`test_r1_*`): a review is finished only
  once its turn is over and, for Grok, its report mailed (the clock now drains handoffs first); a start that fails tells
  the chief and the caller; a gone builder folder falls back to the repository; a moved head is reviewed once; a disabled
  agent is refused at once; a slow removal keeps the worktree instead of holding the clock; an unendable reviewer keeps
  its worktree; queued reviews follow a moved project; each review session is named `Reviewer #N`; `nd review` picks the
  other agent by default again. On trust (11): about twenty review sessions this week started in fresh worktrees of a
  trusted repository without a trust question; one that did would read as a trust prompt on the page and time out.
- Grok's review of #160 added: an unreadable base asked for a Grok review that could never be queued (now, on the chief's
  word: "size unknown, Grok review not possible", which the chief notes in the Done line), an unknown size printed as "over 400 lines", a queued item whose head was already
  reviewed (now cancelled), the wait line ignoring a running review, and seven tests my rewrite had dropped (restored,
  `ReviewStartTest`). Its report reached the mail cut at 4,000 characters, losing three findings; the handoff now keeps
  14,000 and says where the rest is.
- The last medium review (11) and the chief's close-out: fixed a recorded review whose turn never ends (finished after
  10 minutes), a start refused by gh or the network (tried three times, ten minutes apart), a recorded review reported
  failed when its session would not end (stays done; an end-by-hand notice), every caller of a shared item getting the
  record, and a long record pushing the agent's words out of the mail (the record first, then the words cut to fit).
  `nd review --level low|medium|high`. Six more are in #159. The confirming review is /code-review low plus Grok.

## 2026-12-25 · Upkeep phase E, cut down: the Sunday worktree survey · Claude Code

The owner cut phase E back (item 577): the survey covers only worktrees Nightdesk made, and the allow-rule proposals
are gone (a report-only list of commands allowed by hand comes later). Rebuilt on dev as its own branch, from #156's
survey code with the chief's list applied: never HEAD as the working branch (govkit's, else the remote default,
else nothing goes); `git branch -d` only on the recorded `agent/...` branch the worktree is still on; kept for
skip-worktree or assume-unchanged entries and for files in an uninitialised submodule's folder; review worktrees
only once merged; a timeout on every git call; the week claimed after the survey finishes; a YES that removed nothing
no longer holds next week's line; ended sessions that cannot resume are counted on the line. Verified by
`tests/test_weekly.py` (real git repositories in a temp folder, 22 tests). Not yet run against a real Sunday.


## 2026-12-26 · Survey notes survive a refused line (#159) · Claude Code

From #164's last review: when the first decision line was refused, `post` released the week and raised before writing
any note, and a repository git could not list was noted only in a workspace with nothing to offer, so one whose line
was refused was never named. `post` now tracks the workspaces that actually got a line (`lined`). A refused later line
writes the notes at once (the week stays claimed). A refused first line gives the week back and holds the notes, since
the next tick may write the line, until the line has been refused `FAIL_TRIES` times (kv `worktree_line_fails_<week>`);
if the week cannot be given back or the refusal cannot be counted, the notes are written at once. Each note is still
written once a week (its kv marker), and a note whose claim fails is logged like a refused one, never raised. Verified
by six new tests in `tests/test_weekly.py`: refused once then written (no note, the line names the repository), refused
on every tick (one note after the third), the release failing too, the count failing, a note's claim failing (the
other note is still written), and a written line (no note).

## 2026-12-26 · Zoom and pan on the host screen · Claude Code

The owner, on a phone: the host screen could not zoom by steps, and could not be moved around once zoomed. It had
two sizes (Fit, Actual size), and the picture allowed the browser's own panning while every touch also went to the
screen as a press. Now `screen.js` zooms itself: −, Fit, + (steps of 1.25, up to 400%), a two-finger pinch about
the fingers' midpoint, Ctrl+wheel or a trackpad pinch about the pointer. A touch is a gesture first: a tap clicks,
a one-finger drag pans when zoomed in (and drags on the screen at Fit). Mouse and pen are unchanged.

Verified live on a throwaway display (Xvfb :77 with an xterm, a scratch server on port 4799 with
`screen.find_display` patched, headless Chrome at 390×844 with touch): a tap at the picture's centre put the
remote pointer at 800,451 of 1600×900; + went from Fit to 27%; a pinch spreading 40 to 200 px went to 136% with the
point under the fingers kept; a drag scrolled 100,50 px and left the remote pointer alone; a tap while zoomed
landed on the expected pixel; Fit went back; the page never got wider than the window. Headless Chrome sends only
one finger from emulated touches, so the pinch was sent as two pointer streams. Not yet tried on a real phone.

From #168's review (eight, all in this PR's own code): a picture smaller than the window stays centred when zoomed
(zooming in from Fit jumped); a pinch scales from its start (a slow one never left Fit); Ctrl+wheel moves by how far
the wheel or trackpad moved, at most one step; a drag interrupted by a second finger ends where the first finger is;
fingers are read on the whole box, so a pinch works with one finger on the black beside a thin picture; a new screen
size or + before connecting goes back to Fit; Fit never enlarges, so it is at most 100%; the zoom buttons hand the
focus back to the picture. Checked again on the throwaway display: a slow 60-step pinch from Fit with one finger
below the picture reached 51%; + from Fit stayed centred.
From the second review (the chief: fix all three): a finger held still for half a second is a press held down until it
lifts, as it was before this PR (a "press and hold" check during a sign-in); a zoomed picture follows the window when
it changes size or the phone is turned (ResizeObserver); a one-finger pan scrolls by the finger's whole movement from
the pan's start, so rounded scroll offsets never add up. Checked on the throwaway display: held 0.8 s, the remote
pointer moved to the finger before it lifted; zoomed to 34% in portrait, then turned to landscape: same zoom, picture
re-centred. Seen, not changed: in landscape on a phone the picture's box is about 107 px tall (the window's bar and
typing row take the rest).

## 2026-12-27 · A blocked survey names every hiding process (#159) · Claude Code

### Done

- The Sunday survey stopped at the first process of the owner's that hid its current folder, so the note named one;
  once that was fixed (`skip_processes` or ending a session), the next week named the next. `_own_cwds` and
  `_proc_cwds` now read every process and name each that hides its folder (up to `MAX_NAMED`, 20); `_blockers`
  lists them once per pid, a session's own agent named as such. The note, the kept reason and prune's "kept" line
  name them all; the advice lists the exact names to add to `[worktrees] skip_processes` and, separately, the
  sessions whose own agent hides its folder (the setting never skips those).

### Verified

- Tests: two hidden processes of ours both named, a known daemon still skipped; a session's agent and two children
  all named; one pid named twice is listed once, as the session's agent; the advice quotes each name once, sorted;
  a blocked survey's board note says "2 running processes" and lists both. Full suite: 722 OK.

From #171's review (three, all from this PR's own scan): every hidden process is collected and counted (the cap
had counted processes, so 20 of one program hid another and the note said 20); only the note's list is shortened
(`MAX_NAMED`), and the advice quotes every distinct name. Reading session processes' folders stops after
`SCAN_BUDGET` (60 s), since on macOS each is one lsof call with a 10 s timeout. A process name cut mid-character
(the kernel stops at 15 bytes) is read with replacement characters, never raising out of the survey. Tests: 26
processes of two programs give "26 running processes" and both names; no folder is read once out of time; a name
ending in a half character is named. Full suite: 725 OK.

From the second review (the chief: fix 1, 3, 4 and 5; 2 to #159): anything unknown that no process name explains
(a session's children unlisted, an unprovable run, over MAX_PROCS, out of time, lsof or ps failing) is carried as
`UNNAMED` + its reason, and the note ("and others could not be read"), the kept reason and prune's line say so; a
process with no readable name is never advised as a setting, and a real name wins over "?" for the same pid; on
macOS, lsof exiting 1 with no output or fewer folders than missing processes names nobody and says lsof could not
read them; prune keeps the rest with the first blocked reason without rescanning. Tests: 4 new; full suite 729 OK.
Then 2 as well (the chief, mails crossed): SCAN_BUDGET starts only at the first unknown folder, when the survey is
blocked anyway, so a healthy scan is never cut short; hung reads still cannot hold the clock. Tests: a healthy scan
with a spent budget reads every folder; once one is unknown, nothing more is read. Full suite 729 OK.

From the third review (on d1ff7b8; the chief: fix 1 and 2, defer 3 and 4 to #159): on macOS each process lsof left
out is read again on its own (`_cwd_of`) before it is named, so a partial lsof never advises skipping ordinary
programs; every open run's pid is marked as a session's agent in `_live`, so an agent named only by `_own_cwds` is
never advised as a setting. Deferred: the time limit is not checked in the macOS descendant walk; prune's no-rescan
holds every later worktree after one passing failure. Tests: 2 new; full suite 731 OK.

From the review on 90cde46 (the chief: fix its 2): on macOS `_cwd_of` returns `LSOF_FAILED` when lsof timed out,
failed or did not list the process, and UNREAD only when lsof listed it without a folder; a failure is an unnamed
reason, so a child is never advised for skip_processes because lsof failed. Its 1 and 5 were already fixed in
f4c7a83; its 3 (no rescan) is intended; its 4 is in #159. Tests: 1 new, the lsof test extended; full suite 732 OK.

From the final Grok review (0332367, a possible wrong removal): macOS lsof writes an error ("cwd|rtd info error:
...") in the name field where it cannot read a folder, and both the bulk listing and `_cwd_of` took any name as the
folder (the bulk one before this PR too), so a process in a worktree could count as being somewhere else. Only an
absolute path is a folder now; that process is read again and, listed without one, named as hiding. Not seen on a
real Mac: the lsof wording is the reviewer's. Test: 1 new, the lsof test extended; full suite 733 OK.

### Assumed

- No live check: what blocks the real survey depends on the owner's processes, so it is shown by the unit tests only.

## 2026-12-27 · lsof follow-ups to the survey scan (#159) · Claude Code

### Done

- From #171's final reviews, in the chief's order: a session's child that is a known daemon or in `skip_processes`
  is skipped before an lsof failure counts (it blocked the survey since #171); the descendant walk and macOS's
  per-process re-read of what lsof missed stop `SCAN_BUDGET` after the first unknown, with "time ran out"; an lsof
  failure names its process ("lsof could not read the folder of NAME (pid N)"), as information only, never as a
  setting. Long reason lists are shortened (`_listed`).

### Verified

- Tests: a skipped child (known daemon or listed) that lsof fails on blocks nothing, the agent itself still does;
  out of time, the walk never starts; macOS re-read names lsof failures and stops when out of time; 30 reasons are
  shortened. Full suite: 737 OK.

From #173's review (two, both from this PR): macOS's re-read started its limit before the loop, so a healthy but
slow re-read was cut; it now starts at the first unknown. A skipped child that lsof fails on started no limit, so many
hung reads could add up; the first lsof failure now starts it, without making the scan unknown. A skipped child's
folder is still read and counted (checking the skip list first would drop a readable folder). Tests: a healthy
re-read with a spent budget reads every process; hung skipped children stop after the first. Full suite 738 OK.

### Assumed

- Not run on a Mac: lsof's behaviour comes from the reviews and is mocked in the tests.

## 2026-12-27 · Survey edge cases (#159) · Claude Code

### Done

- Four small edge cases left by #171 and #173, in one PR (the chief): one lsof failure on a skipped child no longer
  starts the shared limit; only the time those failures take is limited, so a readable scan is never cut. `_live`
  marks a session's agent only when the run's start time and boot agree with the process (or cannot be read), never
  by pid alone. A blank `/proc` comm is an unnamed reason, and a blank name never wins over a real one. Prune keeps
  the rest only after two blocked scans in a row, so a passing failure gets one more look.

### Verified

- Tests: one stray failure in a slow readable scan cuts nothing; a pid from another boot or reused is not an agent;
  a blank name is never named or advised; prune removes the next worktree after one passing failure, and takes two
  blocked scans as lasting. Full suite: 742 OK.

From #175's review (both from this PR): the second look now goes to the same worktree (one rescan before it is
kept), so a passing failure no longer keeps it while the next is removed and the YES used up; the agent test pins
the start time instead of depending on whether pid 4242 exists on the host. Full suite 742 OK.

### Assumed

- Not run on a Mac.

## 2026-12-27 · Declined worktrees, refused notes retried (#159) · Claude Code

### Done

- A NO on a survey line is remembered (`_declined`, from the line's own `worktree_survey_N` list): those worktrees
  are kept with "you said no to removing it (item N)" until used since they were listed. While an earlier line is
  open, `post` claims the week and skips it, so a NO on Sunday afternoon is not asked again on the next tick. A note
  the board refuses is kept (`worktree_retry_note_*`) and tried again once per tick, `NOTE_TRIES` (3) in all, then
  given up and logged.

### Verified

- Tests: a declined worktree is kept, then offered again once used; a pending line claims the week and a NO that
  afternoon brings nothing back; a note refused once is written on the next tick; one always refused is tried 3
  times and dropped. Full suite: 745 OK.

From #177's review (all three from this PR): a NO stays remembered when its line is closed with `nd board done`
(state done keeps the answer); a retried note is looked for on the board first (same summary, written since it
was kept), so a restart between writing it and forgetting it never posts it twice; a note refused as key-shaped
text is never kept for a retry (Leak rules). Tests: 3 new; full suite 748 OK.

From the final review (the chief: fix 1, defer 2): the already-written check also matches workspace and detail, so
two workspaces with identically worded notes each get theirs. Deferred to #159: the NO check uses logs/HEAD's mtime,
which git housekeeping rewrites (a declined worktree may be asked about again; a new YES is still needed). Full
suite 749 OK.

### Assumed

- The 30-day archive backstop is the owner's call: put on the board, not built.

## 2026-12-27 · Worktree archive: 30 days before deletion (owner item 610) · Claude Code

### Done

- `cleanup.prune` moves each worktree (`git worktree move`, never forced) to `<worktree's parent>/.nightdesk-archive/`,
  numbered when the name is taken, and records it (kv `worktree_archived:<path>`: repo, old path, branch, time, item,
  workspace). The branch stays. `cleanup.sweep` (clock part `archive`, Sundays, claimed once a week) takes those
  `ARCHIVE_DAYS` (30) old and runs every survey check again (`why_kept(..., archived_at=)`: `_ours` is replaced by the
  record, and the idle rule by "not used since it was archived"), the live and status checks again just before, then
  `git worktree remove` without --force and `git branch -d` on the recorded branch if the worktree is still on it.
  A record whose folder is gone is dropped; a folder git no longer lists is never deleted; an unreadable record is
  shown and skipped. One Done line per workspace. `nd worktrees` lists the archive. Started from the saved
  `archive/worktree-archive` commit, rebuilt on today's code with the re-checks added.

### Verified

- Tests: YES archives (folder and branch kept, record written), nothing is deleted before 30 days, then the sweep
  deletes it and its branch; new work, use since archiving, a session in it, or an unreadable process keep it; a
  folder removed by hand drops its record, one git no longer lists is left alone; once a week; never overwrites an
  archive name; the clock runs it. Full suite: 755 OK.

From #179's code review (the chief: fix 1, 3, 5, 6, 8, 9, 10; defer 2, 4, 7 to #159): the Done lines carry counts
in the summary and paths in the detail, so a long path never makes the board refuse after the moves; the archive
record is written before `git worktree move` (dropped again only when git refused and nothing moved), so a crash or
timeout never leaves a folder nothing tracks; the sweep files its line in the project's workspace as it is now
(none, without paths, when filed in two); a timed-out delete says part may be gone; a refused Done line is logged
and kept for `_retry_notes`, never raised after work was done; the last session check resolves the archive path;
the steps after git's delete (record, log, branch) each fail on their own and never read as "kept". Tests: 5 new,
1 updated; full suite 760 OK.

From the second review (the chief: fix 1, 2, 7, 8): archive records follow a project move (`moves._archived`), and the
sweep's line goes to the one workspace every candidate agrees on (now, the folder it was made in, the one recorded),
else no workspace and no paths; the archive sits beside the worktree itself, so the move never crosses file systems;
a report over the board's limit is shortened with a count, never refused. Deferred to #159: the sweep in one tick, a
moved or deleted repository kept every week, one touch keeping it in the archive, a restart mid-sweep.

From Grok's review of 92f95af (its 1 meets the bar: a Friday archive was deleted a week before the day named):
`deletion_day` names the first Sunday the sweep can delete (the Sunday on which it is 30 days old, else the next),
used by the archive line, the Done line and `nd worktrees`, and the question now says "Archive ..., to be deleted
after 30 days". Its 3 was already fixed (record before the move); its 2 (a refused branch -d is never retried) is in
#159. Tests: every weekday at 10:00, 15:00 and 23:00 names the sweep's own first day. Full suite 764 OK.

From Grok's review of 163475b (the chief: fix its 1, since it defeats the YES): "used since it was archived" is
`_archived_use`, the newest HEAD reflog entry's own time (`git log -g -1 --date=unix`) and sessions' last_seen,
never file mtimes, which `git gc` and `reflog expire` rewrite. Tests: git gc after the move (and later file times)
still deletes; a reflog entry dated after the archive keeps it. Its 3 (no second look at the last check) is in #159.

From the code review of c2cc635 (the chief: fix its 2): the sweep deletes only while the survey line is still
answered or closed with YES (`_yes_taken_back`); reopened, NO, or a line it cannot find keeps the worktree. Test:
NO, then reopened, keep it; closed with YES deletes. Deferred to #159: a folder deleted by hand reported every week,
records missed through a symlinked parent on a move, the archived .git naming the old repository after a real move,
a restart mid-sweep, the sweep in one tick.

From the final code review on bb93453 (the chief: fix its 4): a recorded workspace that no longer exists is
ignored, and unfiled now but filed when archived counts as AMBIGUOUS (no paths). The question now says ended
sessions cannot be resumed once archived (from the review on 2ddee57). Deferred to #159: a way to keep an archived
worktree at any time in the 30 days (near the top), the archive key not following a parent folder's move, and the
archived folder's lost project link. Full suite: 769 OK.

### Assumed

- Beside the worktree is the same file system, so `git worktree move` renames in place; a refusal keeps the worktree.

## 2026-12-27 · Remote Control off for workers; archive wording · Claude Code

### Done

- The owner noticed review desks and other short-lived workers started with Remote Control on: `control.launch`
  used the global `[launch] remote_control` for every session. Now `worker=True` (review desks, night tasks,
  handoffs, failovers, `nd launch` from a session) uses `remote_control_workers`, off by default; project sessions
  (the page, Up next, launch routines, `nd launch` by the owner or `--for-owner`) keep `remote_control`. Each choice
  is recorded (kv `remote_control_<sid>`) and `control.resume` reapplies it (`remote_of`; unrecorded sessions keep
  the project setting). Standing desks keep their own column.
- From #179's last Grok review, before next Sunday's survey: the question's Why line says ended sessions cannot be
  resumed once the worktrees are archived, and the module docstring and UPKEEP section 5 describe the archive.

### Verified

- Tests: defaults (project on, workers off) and the config key; a worker launch passes remote_control False, a
  project one True, and `remote_of` returns what each started with; every worker caller passes worker=True; the
  Why line's wording. Full suite: 774 OK.

From #181's review (both from this PR): `remote_of` takes a standing desk's own column first, so a session that
began as a worker and became a desk resumes with Remote Control; `nd session X --detach` clears the record, so a
worker the owner takes over resumes with the project setting. config.example.toml says that Claude Code's
`remoteControlAtStartup` setting overrides "off". Tests: both paths; full suite 775 OK.

From #181's last review (the chief: fix both): only workers are recorded, so project sessions follow the current
`[launch] remote_control` on resume, as before this PR; `--detach` clears a worker's record even when it has no
parent (a night task the owner queued, a review or handoff the owner started) and says so. Tests: a changed project
setting reaches existing project sessions; a parentless worker's record is cleared. Full suite 776 OK.

From #181's final review (the chief: access, fix it): a desk gets Remote Control only when its column and
`[launch] remote_control` are both on (`control.remote_of`, and `standing.remote_allowed` for the start-up restore
and the /remote-control reconnect, which read the column alone before), and calling in a role desk or making a desk
from the page stores the setting. Tests with remote_control = false. Full suite: 778 OK.

From the review on deb8588 (the chief: fix 2 and 3, they turn access on): a worker's record can only keep Remote
Control off (a "1" counts only while `remote_control_workers` is still on), and `/clear` carries the record to the
new session id where the ledger closes the old run. Tests: a worker started while workers were on loses it when
the setting is turned off; a worker after /clear stays off. Then, on the chief's later word, 1 too: new desks keep the column's default again (the setting is checked on use), so a
desk made while the setting is off gets Remote Control once it is turned on. Full suite: 779 OK.

From the review on eb6d752: the /clear copy only looked at runs still open, but Claude Code sends the old id's
SessionEnd first, so it never fired. It now runs only for `source: clear` and finds the previous id by the process
(pid and start), open or closed; a /resume in a worker's window is another conversation and gets nothing. Test in
Claude Code's order (SessionEnd, then SessionStart clear), plus a /resume. Full suite: 779 OK.

## 2026-12-27 · Every launch's blocks kept on resume and restore (after #181) · Claude Code

### Done

- From #181's reviews (pre-existing, the chief: its own PR, first): `control.resume` rebuilt `--disallowedTools` from
  the guard rules alone, so a resumed review lost its read-only list and a resumed night task its night block; and
  `standing.restore` passed none at all. `guard.record(..., blocks=)` now keeps the launch's own list, and
  `guard.resume_rules` (guard rules plus those blocks; Grok's deny rules for a second agent) is the one builder for
  resume and restore.
- Then #181's 1 and 2: `/clear` carries the Remote Control and guard records from the conversation the process ran
  last, by its latest event (a conversation returned to with /resume keeps its first run, so run order said B, not
  the worker); `standing.add` clears a worker's Remote Control record.

### Verified

- Tests: a night task's and a review's blocks are in the resume rules and in the resumed argv; restore gives a desk
  its launch blocks and the guard rules; worker, /resume to B, back, /clear keeps the worker's settings; a desk has
  no worker record. Full suite: 783 OK.

From #183's review: `/clear` never carries a one-time rewrite approval (`rewrite_item` is cleared in the copy); the
conversation `/clear` replaces is now kept per process at each SessionStart (kv `proc_conv_<pid>_<start>`), not
guessed from event times (another process's event could win); a desk set to Remote Control off keeps an "off" record,
so it stays off after /clear or removal; `standing.restore` wraps with the Claude token only for Claude Code (an
older slip: a Grok desk could get the token). Asked the chief whether a takeover (--detach, making a desk) should
lift a launch's blocks. Full suite: 785 OK.

## 2026-12-27 · A takeover lifts a launch's own limits (owner item 620) · Claude Code

### Done

- The owner's YES on item 620: `guard.lift_blocks` clears the launch's own blocks from a session's guard record (a
  night task's list, a review's read-only list) and removes Grok's read-only marker for that session; the guard rules
  (no history rewrite, no force push, guest rules) stay. Called by `relabel.detach` (`nd session X --detach`, which
  now says so) and by `standing.add` (making a desk). Built on #183's branch.

### Verified

- Tests: a detached night task resumes without its push block but with the no-rewrite rules; a review made a desk
  loses its read-only list; a second detach lifts nothing; only that session's Grok marker goes. Full suite: 788 OK.

From #184's review (security): a session could lift its own limits (`nd session <itself> --detach`, or `nd standing add`).
Now only the owner's takeover lifts them: `detach` by the owner, `standing.add(by_owner=True)` from the page or the
owner at a terminal. Tests: a session detaching itself, or a desk made by a session, keeps every block. Full suite: 789 OK.

From the review on 307bf1a (the chief: all three): the owner check now also refuses when any ancestor process is an
open run's agent process (`guard.under_a_session`, `procs.parent`; a chain it cannot read counts as under one), since
a session's shell can drop its id and fake a terminal; `--detach` and the page say a running session keeps its limits
until its next start (end, then resume); the CHANGELOG entry moved from the tagged 0.1.101 back to Unreleased.
Tests: the parent chain, a session above, an unreadable chain. Full suite: 790 OK.

From the review on 08bb744 (the chief: the terminal cannot prove the owner, so stop trying): limits are lifted only on
the signed-in page, through the card's new "Lift its starting limits" (`/api/sessions/{sid}/lift-limits`, behind the
sign-in and same-origin gate) or "Keep at a desk". `nd session --detach` and `nd standing add` keep them and say where
to lift them (`guard.has_limits`; the card shows the button from `limits` in the session's data). `under_a_session` and
`procs.parent` are gone. docs/SECOND-AGENT.md lists why. Tests: the owner at a terminal and the session itself lift
nothing; the page lifts them and the no-rewrite rules stay; the route needs a signed-in, same-origin browser.
Checked on a demo copy (scripts/demo.py, a scratch folder) with shot.py at 1600x1000 and 390x844: the button shows
in the Interact window for a session with limits (the window reads `/turns`, which now carries `limits` too; my first
commit had it only on `/api/sessions/{sid}`, so the button never showed). Full suite: 790 OK.

From the review on 1df6b1f (the chief: all five, it is what the owner reads before lifting): the dialog lists the
session's actual blocks in plain groups (`guard.limit_groups`: pushing, publishing and releases, deploying and cloud
tools, remote hosts, editing files and commits; anything else named as is); the force-push rules also list the flag
and a +refspec later in the command for Claude Code (Grok already had them). Verified on the installed Claude Code
2.1.358 (the chief asked): a print-mode haiku turn in a throwaway repository with a local bare remote, only the new
rules blocked, was refused `git push origin HEAD:main --force`, `git push origin +HEAD:main` and `... -f`, and the
remote did not change; the same push with no rule went through. So the promise stays firm; "Keep at a desk" asks first when it would lift
limits; the desk path logs the lift; the guard docstring says only the page lifts them. Checked on a demo copy with
shot.py at 1600x1000 and 390x844: a night task's dialog lists pushing, publishing and releases, deploying and cloud
tools, remote hosts. Full suite: 792 OK.

From the review on 1de118f (the chief: all four): the remaining force-push rules also catch `--force-with-lease=`
straight after push and `-f` joined with push's one-letter options (-uf, -fu, -vf, ...), for Claude Code and Grok,
tested on command strings (every force form caught, ordinary pushes such as `-u` and `feature-fix` not); pull
requests are their own group ("opening and merging pull requests", and a whole-`gh` rule shows both); a read-only
Grok session's groups come from its READ_ONLY_DENY; lifting or Keep at a desk is refused while the review queue
still runs the session (`reviewq.owns`), since the queue removes its folder when the review ends. Full suite: 794 OK.

From the code review on 8947402 (the chief: one commit, then no more pattern chasing): the force-push rules also catch
-f bundled with one or two of push's one-letter options (-uvf, -4f, -6f, ...) and a quoted +refspec, for Claude Code
and Grok, tested on command strings (ordinary pushes such as -4, -uv and a quoted branch still pass). The promise is
now, everywhere (the dialog, CHANGELOG, SECOND-AGENT.md): the rules block the usual force-push forms; they are a guard,
not a sandbox; branch protection on GitHub is what really stops a force push. The dialog drops "All of these would be
allowed" and names what stays (history and force-push rules, a guest's rules, Grok's own deny list). Lifting or Keep
at a desk is refused while the night shift still runs the session (a running job_runs row), as for reviews.
Full suite: 795 OK.

From the code review on cff2c56 (the chief: a regression, fix it): the 97 rules (~2 KB) sat on tmux's command line
beside the prompt, which tmux caps near 16 KB, so prompts of 14,000-15,000 characters no longer started. The prompt is
now off that line: `control.launch` puts a marker in its place and runs `with_prompt.py` (stdlib, -I), which reads
`<data>/launches/<token>.prompt.txt` (written as UTF-8) and execs the command in place (same pid and start, so proof
holds; the token wrapper still wraps it). Verified: the inline form at this size is refused by tmux ("command too
long"); the test launches with a 15,000-character prompt and the full night list and finds the whole prompt in the
started process's argv. Full suite: 796 OK.

From the code review on ad5350f (the chief: all three): `control.launch` refuses a prompt the kernel would refuse as
one argument, by UTF-8 bytes (`MAX_PROMPT_BYTES`, 120,000, with room kept for a guest's preamble so the refusal comes
before any worktree) or a NUL, again on the final prompt; `with_prompt.py` says why if exec still fails; the prompt
file's path is resolved (a relative data folder broke it, the pane starts in the project's folder); the long-prompt
test skips where there is no /proc (the Mac). Full suite: 798 OK.

From Grok's review of 8947402 (the chief): `-df` (a force delete) is caught too (d among the bundled letters); both
confirms say a running session keeps its limits until it is ended and resumed. Deferred to #159: the later-in-line
rules also refuse an ordinary push followed by `&& rm -f x` or `1 + 2` on the same line (safe side). Full suite: 798 OK.
