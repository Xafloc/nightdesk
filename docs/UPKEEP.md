# Verify, upkeep and review: a design for Nightdesk

Status: **approved by the owner (item 562, 2026-12-24)**, with the answers recorded under *Decisions* at the end.
Built in phases, one pull request each (see *Phases*). It was asked for by the owner through the chief, after a public
thread on how one Claude Code author works today. The thread's own points used here are:
1. give Claude a way to check its work, with a `verify` skill;
2. run weekly maintenance routines;
3. use auto mode and teach it from its blocks;
4. keep product, design and security documents in the repo;
5. review every change automatically;
6. work in desktop-app Projects and in the cloud.

Every project name below is made up. The repository is public.

## What Nightdesk already has to build on

- **Night shift** (`clock.night_shift`): one queued task at a time while NIGHT is on, gated by `_budget_ok`, which
  uses the real weekly-limit reading and the owner's per-night budget. A task runs on a `night/<date>-<slug>` branch
  with `NIGHT_BLOCK` disallowed tools and push only where the workspace allows it. Each task is a row in `jobs`
  (`kind='night'`), with each run in `job_runs`.
- **Project cards** (`cards.card`) are built when they are read, never stored, from README, CLAUDE.md, git and govkit.
- **Second agent:** `review.start` (`nd review PR`) runs a read-only review in a worktree at the PR head, and
  `handoff.drain` mails a report built from git.
- **The merge rules** (`nd rules`: 1, 3 and 6) let the chief approve on green CI, inside the stated exclusions.

Each part below reuses these pieces. None of them adds a new kind of process.

## 1. A verify skill per project

**What it is.** A `verify` skill is the project's own end-to-end check. It is written for an agent, not for CI: start
the service, click through the page with Chrome, run the simulator, and say what was seen.
- It lives in `.claude/skills/verify/SKILL.md`.
- A folder inside the project (`packages/api/.claude/skills/verify/`) can hold its own.
- Claude Code finds them (see section 6, *Facts*).

**On the card.** `cards.card` gains a `verify` entry, read from disk when the card is read:
- `none`, `found` (with the path of each skill found, nearest first), or `draft waiting` (see below);
- the last time it ran and whether it passed, from `verify_runs`.

Verify runs are rows in the `checks` table, written only by `nd verify`, described below.

**Drafting a missing one.** A missing skill appears as an upkeep choice (section 2) called *Draft a verify skill*.
1. When the owner ticks it, the night shift runs one task in that folder. The task reads the README, the scripts and
   CI, and writes the draft to `.claude/skills/verify/SKILL.md` on its night branch. It does not try the draft.
2. In the morning, the project's own session is mailed: "a draft verify skill is on branch X; run it once, fix it,
   and merge it if it works."
3. The draft is adopted only through that session's normal branch and PR flow, never by the night worker.

This keeps the same rule the card note follows: a worker may draft, and the project decides.

**Who uses it.**
- **Grok handoff** (`handoff.drain`). Today the report lists the tests that Nightdesk ran.
  - When the project has a verify skill, the receiver's instruction changes from "rerun the tests" to "run
    /verify, then reply".
  - The report says plainly whether verify ran. Nightdesk does not run the skill itself, because a skill is
    instructions for an agent, not a command.
- **The chief's release approvals.** The chief's template, and `nd rules`' wording under rules 1, 3 and 6, gain one
  condition: "and, where the project has a verify skill, the PR names a verify run on its head commit that passed".
  - The session records that run with `nd verify pass|fail "what it saw"`, which writes one `checks` row against the
    commit its folder is on, and refuses a folder with uncommitted changes.
  - `nd press verify`-style checking lets the chief confirm that the recorded sha is the PR head.
  - The wording of a rule is changed only by the owner on the board (decision 1).

**Cost.** Each verify run is an agent turn on the owner's plan. It is scoped to the change, so it costs a few minutes
of a session, not a night.

## 2. Weekly upkeep routines, chosen on the card

**The choices.** These are fixed in `templates/upkeep.json`, so the repository holds the wording and the owner holds
the ticks:

| Id | Asks the worker to | Ends as |
|---|---|---|
| `dead-code` | find and remove unreferenced code, with the tests still passing | PR |
| `flaky-tests` | run the suite several times, then fix or quarantine the flaky tests, with reasons | PR |
| `docs-current` | compare docs to code (govkit doc-sync where present) and fix drift | PR |
| `ci-speed` | measure the CI steps and propose or make the safe speedups | PR, or a Done line with the numbers |
| `bundle-size` | measure the shipped bundle and shrink it without changing behaviour | PR, or a Done line |
| `verify-draft` | section 1 | branch, then mail to the project's session |

**On the card.** A row of checkboxes with a weekday chosen per project. They are saved by a new `upkeep.save`, called
only from the page, as with `allow.save`, so no session can sign a project up for work.

**Running.**
- Each tick becomes one `jobs` row: `kind='night'`, `sched='night'`, a new `upkeep` column holding the id, and
  `system='upkeep:<folder>:<id>'` so that it is unique.
- `night_shift` already runs one task at a time within the night budget. The change is that upkeep rows re-arm
  weekly instead of disabling themselves after one run.
- The order is the owner's queued tasks first, then upkeep, oldest last-run first. A night that runs out of budget
  simply leaves the rest for the next night. This is "within usage" by the same reading the night shift already
  trusts. When there is no reading, nothing runs.

**Results.**
- **Nothing worth changing:** one Done line, such as "Upkeep, a project: no dead code found (12 files scanned)".
- **A change:** the worker leaves a night branch. In the morning the project's session opens the PR to its working
  branch. The usual rules apply: rule 3 lets the chief approve the merge into the working branch on green CI, and the
  release to the release branch is still the project's normal flow. No upkeep worker merges, pushes to a default
  branch, or deploys.
- Projects in a workspace that the merge rules exclude get the PR, and the decision stays with the owner.

**Cost.** One night task per tick per week. With five projects × two routines, that is ten night tasks a week,
inside the night budget the owner already sets.

## 3. Automatic code review before the chief's go

**What runs.** On every PR that the chief would approve under rules 1, 3 or 6, one review runs before the chief is
asked (rule 9, owner item 765): by an agent other than the one that wrote it, Grok for Claude Code's work and Claude
Code's `/code-review medium` for Grok's, unless the project's card names the reviewer (`projects.reviewer`).

**Where it runs: in a session, not in CI.**
- **Local reviews.** Claude Code's `/code-review` and Grok's review each run in a read-only session of their own and
  count against the owner's plan for that agent.
  `claude -p` runs it non-interactively and prints the findings.
- **CI (claude-code-action).** It would need either API tokens plus Actions minutes, or the owner's long-lived token
  stored as a GitHub secret. That puts the token outside the machine, which our token rules forbid.
- **Managed Code Review.** It is Team/Enterprise only, billed separately, and not available under HIPAA or zero data
  retention.

So the review runs here: `review.start` gains a `claude` mode. (Since rule 9 this is the review for Grok's work, or
any project whose card names Claude Code; Claude Code's own work is reviewed by Grok through the same path.)
1. It makes a worktree at the PR head (`worktrees.create(..., prefix="review")`).
2. It starts a visible, read-only review session there (`nd review PR --code-review`, with `READ_ONLY_DISALLOWED`) that
   runs /code-review medium. That is the same as `nd review` today, so it shows on the board and can be ended. A
   `claude -p` run would not be.
   - It records its result with `nd reviewed PR --findings N "summary"` against its worktree's head.
   - `nd checks PR` shows the chief what is recorded on the PR's current head commit.
3. It mails the findings to the PR's session and the chief (`handoff.recipients`). They are never posted to GitHub,
   as with `nd review` today.

**The gate.**
- The chief's template adds one condition (worded for rule 9 since owner item 765): before approving, it runs
  `ND checks PR --project NAME`, which must show the review rule 9 names (by an agent other than the author, or the
  project's choice) recorded on the PR's head, and a sensitive change's second review too. `nd checks` shows each
  review and its finding count, not whether the findings were answered: the session that built the PR answers every
  finding before it asks for the go.
- The session that opened the PR answers the findings. The chief checks the sha, the same way as the verify run in
  section 1.
- Rules 1, 3 and 6 themselves change only by the owner's word on the board.

**A second review, for sensitive changes only.** Whatever the size, a change to sign-in, security, permissions or data
migrations also gets a second review (`nd checks PR --start --sensitive`): by a third agent where one exists, else
Claude Code. The chief waits for both. They disagree in the open: both reports go to the session, which answers each
finding. (Until rule 9, a size threshold of 400 changed lines asked for a Grok review too; that is gone.)

**Cost.**
- A medium review of a typical Nightdesk PR is one background subagent's turn, of minutes, on the owner's plan.
- Grok reviews use the Grok plan's own pool. In plan mode they hold nothing, as now.
- No API or Actions spend.
- The run waits for a usage reading below 90% weekly. Otherwise the PR waits, and the chief is told why.

**Projects in excluded workspaces.** The review still runs: it is read-only and never leaves the machine. The merge
still goes to the owner.

## 4. Product, design and security documents on the card

`cards.about` already reads README and CLAUDE.md. It would also read `docs/PRODUCT.md`, `docs/DESIGN.md` and
`docs/SECURITY.md`, falling back to the same names at the root. The card shows each one's opening, as it does now, and
shows a missing one as missing, not as empty.

**A missing threat model.** The card flags it when either of these holds:
- SECURITY.md is missing;
- SECURITY.md has no section whose heading names threats ("Threat model", "Threats", "What this does not protect
  against").

The flag is one line on the card. It is never on the board: it is information, not a decision. An upkeep choice,
`security-doc`, can draft one on a night branch for the project's session to check (section 1's pattern).

**Not done:** the card never rates a threat model as good or bad. It says only whether one is there.

## 5. Weekly worktree cleanup and an auto-mode roundup

### Worktree cleanup

Nightdesk never removes a worktree by itself (Agent rules), and this design keeps that rule. A weekly clock part,
`cleanup.post`, lists cleanup candidates and posts one board line when there are any. As built (owner, item 577), it
looks only at worktrees Nightdesk made itself (its `worktrees` table), never the owner's own. A candidate matches
every condition below:
- no live session is in it (by its recorded folder or its process's current one; when that cannot be read,
  nothing is offered), and no desk, launch or night
  routine, weekly upkeep tick or unstarted Up next card points into it;
- it is clean: nothing uncommitted, untracked or ignored (Python's caches excepted; git removes them with the worktree), no file git is told to overlook (skip-worktree,
  assume-unchanged), nothing inside the folder of a submodule that is not initialised, and no checked-out submodule
  (git will not remove one without --force);
- its commit is already in its project's working branch. The working branch is govkit's (`branches.working`), else the
  remote's default branch; never whatever HEAD is. With neither, nothing goes;
- it has not been used for 7 days, by git or by a session seen there (2 for a review worktree, which goes only once the pull request's head is merged).

There is one board line per workspace, filed in it, so a private workspace's worktrees are never listed beside
another's; a repository whose folders are filed in two workspaces gets no line. The board line reads: "Archive 4 old worktrees Nightdesk made, to be deleted after 30 days (clean, merged, unused
for a week)?" with the list. It says how many ended sessions worked in those folders: Claude Code resumes a
conversation only from its own folder, so they cannot be resumed once the worktrees are archived, on YES (unless one
is moved back). On the owner's YES, with the press verified, `nd worktrees prune --item N` checks
each listed path again and moves it to an archive folder beside it (`.nightdesk-archive`, with `git
worktree move`, so its files, refs and history stay). A Sunday 30 days later checks it all again, as the survey does,
and also that nothing was used or added there since; only then does it run `git worktree remove`. Neither step ever
uses `--force`, and a worktree git refuses, or any check keeps, stays and is named on the Done line (owner, item 610:
any way git holds work only inside a worktree gets a 30-day backstop).
- A worktree with work in it is never offered. It is listed under "Kept" with its reason instead.
- A branch is deleted only when it is the `agent/...` branch Nightdesk created with that worktree and the worktree is
  still on it, and only with `git branch -d` (merged only), when the archived worktree is deleted. The board has no ticks, so the one YES covers that, and
  the line says which. Review branches stay.
- Every git call has a time limit. The week is claimed only once the survey has finished (a repository git cannot list
  is retried for 3 ticks, then named on the line while the rest are listed, or on a note of its own when its workspace's
  line was not written (nothing to offer, or a later line was refused; a refused first line gives the week back and the
  notes wait for the next tick, written once it has been refused 3 times); a process whose folder cannot be read, still there after 3 ticks, is named on a note with
  the setting that skips it), and given back if the board line cannot be written, so a failed survey runs again on the next
  tick. The YES is used up only once something was archived; a run that archived nothing still lets
  next week's line be posted.

### Auto-mode roundup

**Not built as designed.** The owner dropped the proposals (item 577): a list of programs that run other code is
never complete, and Nightdesk will not suggest allow rules. A later, report-only list of the commands the owner
allowed by hand is planned instead. The design below is kept as the record.

**Where the blocks come from.** Claude Code keeps recent blocks in `/permissions`, "Recently blocked". Its docs show
no log file or hook that records denials (*unconfirmed*), so a roundup cannot read Claude Code for them. Nightdesk
already reads both block screens (`prompts.extract_blocked`, kinds `blocked` and `approve`), but keeps only the current
prompt per session.

**What changes.**
- A new table, `blocks`, stores each block seen once: session, project, the blocked command shortened, the time, and
  whether the owner allowed it from the page.
- The command text passes `leaks.refuse_secrets`. A key-shaped command is stored as "(withheld: looked like a key)".
- This is the only new data this design adds that holds command text. It is kept for 30 days.

**The roundup.**
1. Once a week (`sched='daily'`, one day), a free clock part groups the blocks by a normalised pattern: the program
   and its first argument, so `npm run build` and `npm run test` both fall under `Bash(npm run *)`.
2. Patterns blocked 3 or more times, and allowed by the owner each time, become proposed rules.
3. The proposals are one board ask per project: "Add these allow rules to a project's `.claude/settings.json`? (1)
   `Bash(npm run *)`, blocked 9 times, allowed 9; (2) …".
4. On YES, the project's own session is mailed the exact lines to add, through its normal branch and PR. Nightdesk
   never edits a settings file.
   - It never proposes a rule that matches anything in our deny lists or `guard.py`'s rewrite rules.
   - It never proposes a bare `Bash(*)`.
   - User-wide rules (`~/.claude/settings.json`) are only listed for the owner to add by hand.

The thread notes that auto mode learns from `/permissions` approvals. This roundup only adds what auto mode cannot do
alone: a reviewed, written-down rule in the repository.

## 6. Should projects also be Claude Code Projects?

### Facts

Checked against code.claude.com on 2026-12-24: claude-projects, desktop, claude-code-on-the-web, cloud-environments,
hipaa-setup, skills, code-review, permission-modes and routines.
- **Projects** are a public beta on Pro and above. Each thread in a Project is its own session. "Each one is a cloud
  session unless you let Claude run it on your computer."
- **Running a thread locally.** A thread runs locally through Remote Control (`claude remote-control`, with
  `--spawn worktree` giving each thread its own worktree). A local thread uses this machine's hooks and permissions,
  and pauses when the machine sleeps.
- **Cloud threads** run in an Anthropic-managed VM. The repo arrives by GitHub clone, or by a bundle upload under
  100 MB that carries full history and uncommitted tracked changes. They read CLAUDE.md, but **not**
  `.claude/settings.json` hooks, permission rules, env or `.mcp.json`. Network access is limited by default.
- **Resuming.** `--resume` lists only this machine's history. `--teleport` is one-way, cloud to terminal, and makes a
  separate copy.
- **HIPAA (Enterprise, with a BAA).** The HIPAA configuration turns cloud sessions, cloud routines and Remote Control
  **off** until an org owner enables them. Code Review, ultrareview and teleport are unavailable. Zero-data-retention
  orgs cannot use cloud sessions at all. The cloud retention period was not found (*unconfirmed*).
- **Cloud routines** draw on plan usage, as Nightdesk's night shift does.

### What Nightdesk would gain

- **Big tasks fanned out to subagents,** with the Project collecting the work. Nightdesk does this by hand today, with
  the chief, workers and mail.
- **Work while the VM is down,** for cloud threads.
- **One place in the desktop and mobile apps** to watch a big task.

### What Nightdesk would lose, for cloud threads

- **Seeing them.** No hook fires. There is no `~/.claude/sessions/<pid>.json` and no transcript on this disk, so no
  ledger entry, no Night Office window, no usage reading and no import.
- **Control.** No tmux pane, so no proof of a process, no end, no reply typing, no prompt answering from the board,
  no mail and no loops. The board would be blind to them.
- **Our rules.** No hooks and no `.claude/settings.json` permission rules, so no Nightdesk card note at startup, no
  `guard.py` rules and no night `--disallowedTools`.
  - Cloud threads have their own sandbox instead. It is a different control, not ours.
- **Local-only projects.** Projects that are not on GitHub, and their uncommitted work, would have to be uploaded.

**Local threads (Remote Control) keep most of this.** They are Claude Code processes on this machine, with its hooks
and settings, so Nightdesk would see them if they ran inside its tmux. Whether a Project's local thread can be started
inside a Nightdesk tmux pane, and so proved and controlled, is *unconfirmed*. It is the one thing to test before any
adoption.

### Patient data and client code

- **Projects with patient data: no cloud threads.** Without the Enterprise HIPAA configuration and BAA, PHI must not
  go to cloud sessions at all. With it, the cloud stays off unless an org owner turns it on. These projects stay as
  they are: local sessions under Nightdesk. The rule 3 exclusions already treat them this way.
- **Client code, without PHI.** Cloud is technically possible. Whether it is allowed is a contract question: where
  the client lets its code be processed and stored. It is the owner's call per client, not a default.
- **The owner's own projects.** These are the good fit.

### Recommendation

**Do not convert projects wholesale.** Nightdesk's value is that every session is visible, provable and answerable
from one board, and cloud threads are outside all three.

What to do instead:
1. Keep on-disk projects as they are.
2. Try **one** Claude Code Project on **one** of the owner's own, non-client, GitHub-hosted projects, with **local
   threads only** (Remote Control, `--spawn worktree`), for a week.
3. Test whether Nightdesk sees and controls those threads. If it does, a Project becomes one more launcher, like
   New session.
4. Leave cloud threads for personal side projects the owner is happy to leave unwatched. Nightdesk shows nothing about
   them (decision 6).

## Phases

| Phase | What | Size |
|---|---|---|
| A | Card: verify, PRODUCT, DESIGN and SECURITY presence, and the threat-model flag (sections 1 and 4, read only) | small |
| B | Upkeep choices on the card, and weekly night jobs (section 2), with `verify-draft` and `security-doc` among them | medium |
| C | `nd verify`, `nd reviewed`, `nd checks` (the `checks` table), and Claude's /code-review mode in `review.start`, mailed to the session and the chief (sections 1 and 3) | medium |
| D | The chief's template conditions (verify run plus review on the head sha; a Grok review over the threshold, replaced by rule 9 in 0.1.108), after the owner agrees the rule text on the board | small |
| E | Worktree survey and prune-on-YES (section 5); the allow-rule roundup was dropped (item 577) | medium |
| F | Only if the owner asks (decision 7): a one-project trial of a Claude Code Project with local threads. | owner |

Built so far: **A** (0.1.85), **B** (0.1.86), **C** (0.1.87), **D** (0.1.89: template and `nd checks --start`; the rule text
waits for the owner on the board), **E** (0.1.91: the worktree survey only).

Each phase ships on its own release through the usual rules. A and B touch nothing excluded by rule 1. D changes the
approval rules themselves, so it needs the owner's YES on the board, not the chief's.

## Decisions (owner, item 562)

1. A passing verify run and a code review on the PR head will gate the chief's release approvals. The chief proposes
   the rule text on the board once phases C and D are built; until the owner agrees it, the rules are unchanged.
2. The second review runs above 400 changed lines: Grok by default, or the agent `[roles] review2` names. Replaced by
   rule 9 (owner item 765): one review by an agent other than the author, set per project, and a second only for
   sign-in, security, permissions or data migrations, whatever the size.
3. No upkeep routine is ticked by default.
4. The worktree survey and the block roundup run on Sunday night.
5. Shortened blocked commands are kept for 30 days.
6. Nightdesk stays silent about cloud threads: it shows nothing it cannot see.
7. No conversion to Claude Code Projects. Phase F runs only if the owner asks for it.
