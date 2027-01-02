# A second coding agent: Grok Build next to Claude Code

Status: **approved by the owner (item 527, 2026-12-22)**, with the allow-list per project instead of per workspace.
All four phases are built (section 8). None has run against the real `grok` yet; the owner installs it. Nothing has been installed or signed in to.

**Goal.** The owner can send a prompt to a Grok Build session. When it finishes, the Claude sessions that need to know get a report of what was done, and the same works the other way.

## What Grok Build is (checked against its own docs, 2026-12-22)

Sources: the user guide in `github.com/xai-org/grok-build` (`crates/codegen/xai-grok-pager/docs/user-guide/`), and `docs.grok.com/build`, where `docs.x.ai/build` redirects. `x.ai/cli` refused the request (403) and was not read.

| Fact | Source |
|---|---|
| A CLI, `grok`, with prebuilt binaries for Linux, macOS and Windows; installed by a curl script. | README, 01-getting-started |
| Sign-in is browser OAuth, or `grok login --device-code` (the real CLI's word; its guide said `--device-auth`). `XAI_API_KEY` also works. The token is stored in `~/.grok/auth.json` (mode 0600). | 02-authentication |
| Interactive: `grok` opens a full-screen TUI. `grok --resume <id>`, `grok -c` and `-s <uuid>` let *us* choose the session id. | 17-sessions |
| Headless: `grok -p "…"` with `--output-format plain/json/streaming-json`, `--max-turns`, `--cwd`, `-m`, `--resume`, `-s`, `--permission-mode`, and `--allow/--deny` rules (`Bash(git *)`). Exit codes 0/1/130/143. JSON output includes usage and `total_cost_usd`, when the server reports it. | 14-headless-mode |
| Agent mode: `grok agent stdio` speaks ACP (JSON-RPC 2.0 over stdio): `initialize`, `session/new`, `session/load`, `session/prompt`, `session/update`. Also a WebSocket `serve` with a secret. | 15-agent-mode |
| Hooks: `~/.grok/hooks/*.json`, project `.grok/hooks/` (needs trust), or `[[hooks.<Event>]]` in `~/.grok/config.toml`. Events: SessionStart/End, UserPromptSubmit, Pre/PostToolUse, Stop, StopFailure, StopCancelled, Notification, Subagent*, Pre/PostCompact. JSON on stdin (camelCase); reserved environment variables `GROK_HOOK_EVENT`, `GROK_SESSION_ID`, `GROK_WORKSPACE_ROOT`, `CLAUDE_PROJECT_DIR`. Hooks fail open. | 10-hooks |
| Busy or idle: the docs say "a complete busy and idle indicator takes five registrations" (UserPromptSubmit; Stop, StopFailure and StopCancelled; Notification `idle_prompt` about a minute later). There is **no status, lock or pid file**. | 10-hooks, 17-sessions |
| Stop hook input: `lastAssistantMessage` (up to 32 KB), `reason`, `backgroundTasks`. No transcript path. | 10-hooks |
| Transcripts: `~/.grok/sessions/<encoded-cwd>/<id>/updates.jsonl` (the authoritative log), `chat_history.jsonl`, `summary.json`. `GROK_HOME` moves `~/.grok`. `grok usage <id>` prints JSON totals. | 17-sessions |
| **It reads Claude Code's files:** CLAUDE.md, `~/.claude/skills`, `~/.claude/settings.json` permission rules, and **Claude Code's hooks, by default** (`[compat.claude]`, every setting on unless turned off). | 01, 05, 10, 22 |
| Updates: `grok update`, `[cli] auto_update`, `--no-auto-update`, `GROK_DISABLE_AUTOUPDATER=1`. Its doctor offers to change `~/.tmux.conf` but never reloads tmux. | 05, 14, 21 |
| Plans: part of the X subscription, with a weekly usage pool (Free/Plus/Premium/Super/Ultra; Teams, Enterprise). Usage shows at grok.com/dashboard. | docs.grok.com pricing |

**Not confirmed** (each marked *unconfirmed* where it is used below):
- whether it is labelled beta (no label found);
- the install URL, because two pages give different ones;
- whether the Plus plan allows the CLI with `XAI_API_KEY` (its pricing row says no "own API keys");
- the TUI overview page on docs.grok.com (not read).

## 1. An adapter, and what assumes Claude Code today

Adding a CLI is already designed for: one table in `agents.toml` (`[grok]`, `enabled = false` until phase 1), one module `nightdesk/adapters/grok.py`, one hook install.

**Starting a session.** Nightdesk picks the session id (`-s <uuid>`), so the id is known before the process starts. Claude Code gives no such option, which is why the hook exists today.
- Each turn runs as `grok -p --output-format json -s <id> --cwd <worktree> --permission-mode <mode>`, plus the allow/deny rules, inside tmux on the `nightdesk` socket.
- The process is proved the usual way: `(pid, start time, boot id)` of the pane we launched (`launches`).
- Sessions get `GROK_DISABLE_AUTOUPDATER=1` (updates are a routine, see section 7).

**Working or idle.** A session works while its headless turn's process lives, and is idle once that process exits with code 0. It is waiting while a turn ended on a permission refusal. The hooks (UserPromptSubmit, Stop*, PreToolUse) give the Night Office its working light and "doing". The process stays the proof; a hook is a hint, as SessionEnd is for Claude.

**Reading turns.** `adapter.scan()` reads `updates.jsonl` incrementally, by offset, the way the importer reads Claude's jsonl. Token figures come from the vendor's own usage fields, counted once per message, and unknown stays unknown. The format is undocumented in detail (*unconfirmed*), so the scanner reads defensively and the import version gets bumped when it learns more.

**Typing a message in.** Mail and the owner's replies to a Grok session are queued, as they are for a busy Claude session. Each is delivered as the next headless turn (`--resume <id>`) once the session is idle. No screen is ever typed into, so there are no dialogs to guard against.
- **Phase 4:** a long-lived session over ACP (`grok agent stdio`, `session/prompt`), with the TUI opened read-only from the terminal button (`grok --resume`).

**Signing in.** `grok login`, done by the owner on the host screen (browser) or with `--device-code`, follows the same flow as Claude's sign-in on the host screen today. Nightdesk never reads `~/.grok/auth.json`. An API key, if the owner wants one, goes in `<config>/grok-key` (mode 600). It is set by the owner and read inside the session's own process, as `claude-token` is today.

**What assumes Claude Code today**, and what each part needs:

| Part | Today | Needs |
|---|---|---|
| The hook (`hooks/nightdesk_hook.py`) | `session_id = uuid5("claude:<id>")`, Claude's payload | **A guard first (phase 0).** Grok runs Claude's hooks by default, so Nightdesk's hook would fire in Grok sessions and file them as Claude ones. The hook checks `GROK_HOOK_EVENT` (always set by Grok) and files the event as `grok:<id>`, or drops it until phase 1. Separately, a `~/.grok/hooks/nightdesk.json` registers the events above. |
| Liveness | `~/.claude/sessions/<pid>.json` statuses | Process plus hooks, as above. |
| Importer, counting | Claude jsonl, sub-agent files | `scan()` per adapter; Grok's `subagents/` folder. |
| Context and usage bars | Claude's status line (5 h / 7 d) | Grok reports cost per turn, not a percentage of its weekly pool. Show spend against the budget (section 6), and the pool as unknown. |
| Prompts, dialogs, input box | Claude's TUI drawings, auto mode blocks, the trust question | None in phases 1–3: headless runs have no dialog. A refused tool ends the turn, and the report says so. |
| Mail delivery | Typed into an idle Claude pane | Queued, delivered as the next turn. |
| The clock: autopilot, night shift, checkpoints | `claude` argv, `--disallowedTools` | Night work per adapter, with deny rules (`--deny 'Bash(git push*)'`). No checkpoints: Grok compacts itself (Pre/PostCompact hooks). |
| Updates, logins, token, plugins, quick chat, news | `claude` only | Updates generalised in section 7. The rest stays Claude-only. |
| Agent templates, the chief | Claude agent files | The chief stays a Claude desk. Grok gets no desks in phases 1–3. |

## 2. Handoff

**One tree per agent.** A Grok session never shares a working tree with a Claude session.
- Nightdesk creates a worktree for each task: `git worktree add <repo>/../<repo>.agents/<agent>-<slug> -b agent/<agent>/<slug> <base>`.
- It is only ever created inside a launch root (the same rule as project folders), and removed after merge or on the owner's word.
- The worktree is part of the session's record, so `prove()`, End and the Files list all work.

**The report is built by Nightdesk, not written by the agent.** When a session reports a task done, or a headless turn exits 0 with commits on its branch, Nightdesk mails a `handoff` message to the sessions that need to know:
- the session that asked (its open loop);
- the project's desk;
- any session subscribed to the branch.

It holds:
- the branch, base and commit range, with `git diff --stat` and the diff (or a link to the PR), computed by Nightdesk from git;
- the tests run: command, exit code and the last lines of output, from the agent's `nd report --tests "CMD"` (Nightdesk runs the command itself and records the result, so it is not the agent's word);
- open questions and anything refused: from the agent's report, marked as the agent's words.

**The receiver reruns the tests.** The mail's framing says: check out the branch in your own tree, run these commands, and report what you got. The receiver's result is mailed back, closing the loop. A summary is never treated as a pass. The reverse direction (Claude to Grok) uses the same message and the same rule.

## 3. Cross-model review

`nd review PR --by grok` (or `--by claude`) starts the reviewer in its own worktree at the PR's head commit.
- It runs with a read-only permission mode (`plan`, with Edit, Write and push denied) and the same rerun-the-tests rule.
- The review goes to the builder by mail and to the chief. It is never posted to GitHub (owner).
- The builder answers each point. Where the two models disagree, the chief puts one line on the owner's board.
- Default pairing: the agent that did not build reviews.
- Cost (owner item 801): a Grok review is diff-only by default, one reply with no tools (the diff and the call sites of
  what it changes are in the prompt; a re-review carries only the commits after the last Grok review). `nd review PR
  --deep` is the full review, step-limited by the per-review cap. A weekly budget (default $10, from Monday 00:00 UTC; owner item 812) and a per-review cap
  (default $1), set in Admin, Agents, hand a review to Claude Code's /code-review when they are reached. Costs are
  Grok's own (`~/.grok/sessions/*/*/usage.json`), read by `nightdesk/grokcost.py`.
  The flags, checked with live calls on Grok Build 1.0.70 (2027-01-01, each exit 0): `--tools ""` (no tools),
  `--max-turns N`, `--no-subagents`, `--disable-web-search`, `--prompt-file PATH` (in place of `-p`, for a prompt over
  100 KB) and `--reasoning-effort`, all on headless `grok -p`. ACP (`grok agent stdio`) has no step limit, so a review
  always runs headless.

## 4. Failover when the Claude plan hits its limit

- **Night shift (not yet; the owner said no overnight failover for now).** A queued job may say `failover: grok`. When Claude's reading says the weekly or 5-hour limit is reached (a known reading only; unknown never triggers it), the clock may run that job on Grok instead, if all of these hold:
  - the project allows Grok;
  - Grok's budget has room;
  - the job's deny rules apply.

  The morning report says which jobs moved.
- **Stuck day work.** A Claude session stopped at its usage limit is never moved by itself. The chief asks on the board: "Continue <task> on Grok until Claude resets?" On YES, Nightdesk builds the handoff from git plus the session's last turns, and Grok continues on its own branch. When Claude resets, the report goes back to the Claude session, which reruns the tests.

## 5. Which agents each project allows (built in phase 0)

- **The setting.** Each project has its own list of allowed agents, kept in `projects.agents` (a JSON list; `nightdesk/allow.py`). Claude Code is always allowed, and every other agent starts off.
- **Who sets it.** Only the owner, from the project's card on the page (signed in, same origin): `server.api_project_agents` is the one writer, and no CLI or mail path exists (a test checks). Sub-folders follow their project, and a moved project keeps its choice (`moves.PROJECT_FIELDS`).
- **The warning.** Each box on the card always shows what allowing it means: the project's code, and anything its sessions read in that folder, goes to the agent's maker (xAI for Grok Build).
- **No exclusions in the tool.** Nightdesk hardcodes none, by name or by kind of project. Whether a project can go to a second vendor is the owner's call: someone with a sensitive project can allow Grok and keep sensitive data out of that folder.
- **Where it is checked.** Launch and resume check it today (`control.launch`, `control.resume`), refusing with "<agent> is not allowed in this project". Handoff, review and failover will check it too as they arrive.
- **Ready or not.** An agent listed in `agents.toml` but not yet run by Nightdesk (Grok, until phase 1) can be allowed ahead of time; the card says that sessions aren't started yet.

## 6. Trust

- **Mail from any agent is not the owner,** Grok or Claude. Mail is framed with the sending agent's name, and a Grok session's `nd` identifies it like any session. Only `board.press` from the page records an answer, and `nd press verify` still governs.
- **Grok's board lines and handoffs carry its name.** `leaks.refuse_secrets` runs on all of them.
- **Signing in is the owner's job, done on the host screen.** API keys go in only by the owner, into a 600 file Nightdesk never shows, logs or copies.
- **How the agent is paid for (owner, 2026-12-22).** On a subscription plan (the default), it runs until the plan's own limit stops it, like Claude Code. Paying per use, a weekly spend ceiling per agent, set by the owner. Nightdesk adds up `total_cost_usd` and `grok usage`, and stops starting new Grok turns at the ceiling, with one board line. Cost the server did not report counts as unknown, not zero, and holds new work.
- **Grok ignores Claude's settings (owner).** By default Grok reads `~/.claude/settings.json` permission rules, Claude's hooks and skills. Nightdesk's Grok sessions must not: they run with their own `--permission-mode` and deny list, and with `[compat.claude]` off. Grok's environment variables for it are one per kind (its config reference: `GROK_CLAUDE_HOOKS_ENABLED`, `..._SKILLS_`, `..._RULES_`, `..._AGENTS_`, `..._MCPS_`); since owner item 770 a review's runner sets `GROK_CLAUDE_HOOKS_ENABLED=false`, and other sessions follow the owner's `~/.grok/config.toml`, a file Nightdesk never edits. Phase 0's hook guard already keeps Grok's runs of Claude's hooks out of Nightdesk's records.

## 7. Keeping up with a fast-moving CLI

- **A contract test in CI** (Linux, nightly), using recorded samples: hook payloads, `updates.jsonl` lines and `--output-format json` results, written here with made-up content. Then `grok --version` and `grok -p --help` on an installed binary, with no sign-in, checking that every flag the adapter uses still exists.
- **An update routine**, generalised from `updates.py`: once a night, `grok update`, but only when no Grok turn is running. Sessions then pick it up on their next turn, since headless turns restart anyway. The routine posts one Done line with the old and new version.
- **A smoke turn on the host after an update:** one headless turn on the smallest model in a scratch folder, with `--max-turns 1`, counted against the budget. A failure pins the old version and puts a line on the board.
- **Watch the docs:** the adapter records the user-guide commit it was checked against. A weekly routine diffs those pages and mails Support when they change.

## 8. Phases

0. **Guard, plus the allow-list (built).** `hooks/nightdesk_hook.py` returns at once when `GROK_HOOK_EVENT` is set, so Grok's runs of Claude's hooks file nothing. The per-project allow-list (section 5) is on every project's card, off by default. `agents.toml` knows `[grok]` (`enabled = false`; `registry.known()`), so the card can offer it before Nightdesk runs it.
1. **Grok as a worker (built, 0.1.80).** As built: the runner `grok_runner.py` is the session's process (headless
   turns have none between them), with its own transcript format; the budget is required before any turn; the
   report goes to the asker, the parent and the project's desks.
   - Starting: the owner starts a Grok session in an allowed project, from New session (agent: Grok). It gets its own worktree, and each prompt is a headless turn.
   - Seeing it: its turns appear in Sessions and its window lights in the Night Office.
   - Reporting: when it finishes, the handoff mail reaches the right Claude sessions, which rerun the tests.
   - The other way: `nd handoff --to grok "…"` sends Claude's work to Grok.
2. **Cross-model review** (`nd review`; built, 0.1.80). A new Claude worktree is a new folder, so Claude Code
   asks to trust it first; the question shows on the session's card.
3. **Failover** (built, 0.1.80): stuck work by board question only (`nd failover`), and a once-per-window notice to
   the chief. The night shift is left out until the owner says otherwise.
4. **Long-lived Grok sessions over ACP** (built, 0.1.80; opt-in, `[grok] mode = "acp"`). Typing in from the page and
   the terminal in the page already worked in phase 1 (inbox, runner pane). Found in the ACP spec and Grok's agent
   page: agent mode takes no permission flags, so the runner answers Grok's permission requests itself; whether
   Grok reports cost (`usage_update`) and supports `session/load` is *unconfirmed* and handled both ways.

**What the owner must do:**
- install `grok` on the host (the URL, from the docs, is *unconfirmed*);
- sign in on the host screen, and choose the plan;
- allow Grok on the projects they choose, on each project's card;
- say how Grok is paid for in Admin, Agents: on a plan (default) nothing else is needed; paying per use, set a weekly cap.

**The owner's answers (item 527):**
1. **Allowed where:** per project, the owner's choice on the card. Default Claude only; no exclusions in the tool.
2. **Claude's settings:** Grok sessions ignore them.
3. **Budget:** no overnight failover yet. The owner pays by plan, so Grok runs until the plan's limit stops it (2026-12-22); a dollar cap is for pay per use.
4. **Reviews:** mailed only, never posted to GitHub.
5. **Sign-in:** the subscription sign-in, on the host screen.
6. **The chief:** stays Claude only.

## Primary and guests (owner, item 549; replaces the Grok-only guard)

Each project has a **primary agent**, Claude Code unless the owner chooses another on the project's card (only the
page sets it; `allow.set_primary`, `projects.primary_agent`; it must be an agent the project allows). The primary
works in the project's own folder. **Every other agent is a guest**: Nightdesk starts it on a new branch in its own
worktree, and it hands back a branch plus a report. A guest may commit on its branch; it may not merge, rebase,
reset, switch to main or dev, aim git at another folder (`-C`, `--git-dir`, `--work-tree`), change remotes or
worktrees, or restart services (`systemctl`, `launchctl`).

**For every agent, primary included:** no history rewrites (`filter-repo`, `filter-branch`, `reflog expire`, BFG) and no
force-pushes, unless the owner approved one for that session on the board: `nd launch --allow-rewrite N` (the chief or
the owner at a terminal; item N a decision answered YES with a press, used once).

**Enforced where Nightdesk holds the controls** (rules in `guard.py`, recorded per session and reapplied on resume):
- Grok, ACP mode (the owner's setting): the runner answers every permission request itself, from the rules, matched
  against the whole command (`cd elsewhere && git merge` is caught), and refuses a guest's edits outside its worktree
  (`--confine`). `tests/test_guard.py` replays the afternoon of 2026-12-22 step by step through a real runner.
- Grok, headless: the same rules as `--deny` on each turn, matched by Grok itself.
- Claude Code: the rules as `--disallowedTools` on every session Nightdesk starts or resumes.
- GitHub: `main` and the `v*` tags are protected by rulesets, so a force-push there is refused by GitHub itself.

**What this cannot stop**, plainly:
- A command run some other way than its own text: a script, an alias, a Makefile target, `sh -c`, a program that
  calls git. The rules read the command, not what it does.
- Claude Code's disallowed rules match the start of a command, so `cd elsewhere && git merge` gets past them. The
  force-push rules also list the flag and a `+refspec` later in a `git push` (`*` inside the rule), `--force-with-lease=`
  `-f` joined with one or two of push's other one-letter options (`-uf`, `-uvf`, `-4f`, ...), and a quoted `+refspec`.
  Checked on Claude Code 2.1.358 against a local bare repository: `--force` later, `+HEAD:main`, `-f`,
  `--force-with-lease=main` and `-uf` were refused, and the same push with no rule went through. They block the usual
  force-push forms; they are a guard, not a sandbox. These get past them: a longer bundle of short flags, `-o` joined
  with `-f` (`-of`), `git push --mirror` (which force-updates and deletes remote refs), `git -c key=value push --force`,
  and a command run some other way (above); branch protection on GitHub is what really stops a force push. They also
  refuse `--force-if-includes` on its own, which needs no blocking (#159). Claude
  Code's absolute-path form for refusing edits in the main checkout is unconfirmed.
- Headless Grok: whether Grok's `--deny` matches a leading `*` is unconfirmed, and a guest's edits outside its worktree
  are refused only in ACP mode.
- A session Nightdesk did not start (Claude Code or Grok in the owner's own terminal) has none of these rules.
- Every agent runs as the owner's Unix user. A shell can do whatever that user can; real confinement needs a sandbox
  or a separate user, which this does not build.
- "The owner at a terminal" is only an environment without a session id and a terminal on stderr, which a session's
  shell can fake. So nothing at a terminal lifts a session's starting limits (a night task's, a review's read-only
  list): only the signed-in page does (owner, item 620).
- Nightdesk's hook never blocks a tool call (the owner's rule: hooks never block or break a session), so there is no
  hook-level backstop for Claude Code.

