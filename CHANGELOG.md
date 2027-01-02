# Changelog

## Unreleased

- **Grok reviews have a weekly budget.** It was monthly; it is now $10 a week by default, counted from Monday 00:00
  UTC, to match Grok's weekly allowance. Admin, Agents shows this week's spend against it, and past it reviews go to
  Claude Code's reviewer as before.

## 0.1.119

- **One review result per reviewer.** When a reviewer records twice on the same commit (a first pass, then its finished
  review), `nd checks` shows only its latest result and says an earlier one was left out. Reviewers are told to record
  once, only after their review has finished, and never from a result that does not match their commit.

## 0.1.118

- **Every review starts in a folder of its own.** A review's copy of the code used to reuse the same folder name for
  each review of a pull request, and once a reviewer there recorded the previous review's result as its own, a false
  "no findings". Each review now gets a folder no review has used before.

## 0.1.117

- **A Grok review's report is one message again.** A long reply is cut there, with a line saying the whole reply is in
  the review's window, so a long review can never flood the mail. A re-review of a pull request too big for one
  diff-only review reads only the new commits, and its report says to run `nd review PR --deep` to cover the rest.

## 0.1.116

- **Grok reviews: nothing paid twice, nothing cut.** A full review that runs out of steps goes straight to Claude Code's
  reviewer instead of being tried again at the same limit. A long review reaches you whole, in several messages. A
  diff-only review no longer cancels a full one you asked for, a head already reviewed is never handed to Claude Code
  for the budget, and a re-review after a cut-short diff reads the whole pull request.

## 0.1.115

- **Grok reviews cost far less, and never run past a budget.** A Grok review now reads only the change: one reply with
  the diff and the code that calls what it changes pasted in, no tools. A second review of the same pull request covers
  only the new commits. `nd review PR --deep` still runs a full review, stopped at what the per-review cap buys. A
  monthly budget ($40) and a per-review cap ($1), set in Admin, Agents, hand a review to Claude Code's reviewer when
  reached. Grok's usage card now shows what Grok really spent, read from Grok's own records.

## 0.1.114

- **A project's card is easier to read.** It has three parts: your note, with its own Save note button; Settings,
  which save the moment you pick them, with the model first; and what Nightdesk reads from the folder, with the
  files' own text folded away. The footer has one Done button, and closing with an unsaved note asks whether to save
  it or discard it. Clearer names: Admin's choice, Exact model…, Main agent, The other agent, Always Claude Code.

## 0.1.113

- **Models are picked from lists, never typed.** A project's card and Admin, Models offer each agent's models by name
  in a dropdown, and only the effort levels that model takes. Grok's models and efforts now come from Grok's own list,
  and the effort picked is passed to Grok (before, it was dropped). The card says in one line each what Its roles,
  Default, the tiers and Model… mean, and each tier's chip shows the models it runs.

## 0.1.112

- **A session waiting for your OK in its own window is under Waiting on you.** A session stopped at a permission
  check or question shows there, naming the session and the step, with Open its window; a session can post one itself
  (`nd board ask ... --session-own-window`). The line leaves when the session moves on. Sessions are told to post one.
  It replaces the away-mode note "X is waiting on a permission prompt".

## 0.1.111

- **The terminal scrolls with a finger on a phone.** On iOS a drag in the Terminal window did nothing, since the
  terminal ignores touch while tmux takes the mouse; a one-finger drag now scrolls tmux's history as a wheel would.

## 0.1.110

- **A stopped review keeps everyone who asked.** When a review of the new commit is already queued, the stopped
  review's callers join it and are told; the Second Reviewer's recovery command now carries `--sensitive`.
- **A desk whose move to its role's new model was refused is tried again** at the next Models save.

## 0.1.109

- **Faster reviews** (your YES on item 770): a review of a commit the PR has since replaced is stopped, at once when
  the new commit's review is queued and otherwise within two minutes of the push. Grok's reviews read the change and
  the direct callers of what it changes, leave the full test suite to CI (at most the tests for the files it touches),
  and no longer run Claude Code's hooks (govkit's session-close and tracker prompts) in their review copy.

## 0.1.108

- **Reviews follow rule 9** (your YES on item 765): a pull request gets one review, by an agent other than the one
  that wrote it (Claude Code's work by Grok, Grok's by Claude Code), whatever its size. A project's card can name who
  reviews instead. A second review is only for changes to sign-in, security, permissions or data migrations
  (`nd checks PR --sensitive`). `nd checks` reports against this, and says when only the author's own agent could
  review. The second-reviewer settings in Admin, Models are gone.
- **The chief's and support desks follow their role reliably.** A desk you set with its own Tier button (Default
  too) keeps that; any other desk follows its role through every Models save, including a change to a tier with the
  same model, or to a model for another agent. A desk on Default is no longer restarted for a model it never ran on.
- **A session on a model of its own says "custom" on its card**, as its Interact window does.
- **The Model… pickers open on the agent that runs the work:** Claude Code for night tasks, New session's agent for
  sessions and workers (they follow it when it changes, unless a model is typed).

## 0.1.107

- **A model of its own, beside the tiers** (owner: "select the model and the tier"): every role in Admin, Models and
  every project's card offers Model… next to Default and the tiers: an agent, one of its models and an effort level.
  It applies to that agent only; the others keep their own. A model or effort the agent does not list is refused
  when saved. `config.toml` takes the same form, `agent:model effort` (`chief = "claude:opus max"`).
- **The support desk has its own row** in Admin, Models, beside the chief's. Saving a new choice for either moves
  the running desk to it once its turn is over (ended and resumed on the same conversation, as its Tier button does);
  Default keeps the model it is on, and a desk you moved with its own Tier button keeps that. A project's change
  still applies to new sessions only.

## 0.1.106

- **A multiple-choice question answered from the board no longer repeats or sticks.** When the session's cursor was
  on "Type something else", the board showed the first question once per tab and would not submit. It now steps out
  of that field before changing tab, and a form it cannot read one question at a time says so instead.

## 0.1.105

- **Default says what it is** (your YES on item 715): beside each Default chip (New session, Admin, Models, a
  project's card), the model and effort the agent starts on with no flag, read from its own settings: Claude Code's
  model (ANTHROPIC_MODEL, else on a project's card that project's own settings, else your user setting; an alias such
  as "opus" named as the newest in Claude Code's list; an env entry in settings.json that sets the model is said
  as such) and its effort if set, else Claude Code's own; Grok's own
  default as its server sends it (Grok 4.7, high). Quick chat and the brief show the model they really use with no
  tier (Haiku, Sonnet), and the chief and the first reviewer Claude Code's. Anything that cannot be read says so.
- **Claude Code's own default model can be set in Admin, Models** (your YES on item 725). It changes the `model`
  line in `~/.claude/settings.json`, so it is Claude Code's default outside Nightdesk too, and the page says so.
  Only that line changes, only to a model Claude Code lists or one of its aliases (opus follows its newest Opus);
  the file is backed up first (only the latest copy is kept), and Undo puts it back.
  Running sessions keep their model until they restart.

## 0.1.104

- **Models in Admin** (your YES, #187): the tier tables, the tier each kind of work uses, the default agent for New
  session and the second reviewer, set on the page and applied at once to sessions started from then on; config.toml
  gives the starting values, and "Use config.toml's" goes back to them. A **project's card** can set the tier its new
  sessions, workers and night tasks start on (a tier picked when starting still wins; the chief and the reviewers
  keep their own). New session, Queue and Timer start on Auto: the project's tier, else the role's; Default is a
  pick of its own (no flag). Only what differs from config.toml is saved. The morning brief's Model gains "Its tier".
  A sub-folder uses the nearest tier set at or above it; a project inside another can have its own, and picking it
  never changes the projects around it. Up next cards and timed starts saved earlier with nothing
  picked stay on Default (no flag), as they were saved.
  A saved setting that stops working (its agent's table taken out of config.toml) is left out on its own, said
  in Admin, Models and on each session it would have applied to, and kept until you drop it. Up next and timed cards
  say the tier they start on. While config.toml's tier settings cannot be read, Admin, Models says so and offers
  no Save and no "Use config.toml's", so nothing saved before is dropped. On Auto or Default, a model or effort
  picked when starting is used on its own; only Light to Premium keep the half not picked, and the page says so.
- **Grok's usage card** (your YES on item 698) shows Grok's own tokens and cost over the last 5 hours and 7 days,
  added up from what each turn reported. There is no percent bar: Grok reports no plan limit, and the card says so
  (see grok.com). A turn that reported no figure is counted as unknown, never as zero.
- **Who gives the second review** (#187, your YES on items 647 and 692): `[roles] review2` names the agent (Grok by
  default, or Claude Code), and `[reviews] other_than_author = true` picks one other than the agent that built the
  pull request. `nd checks` reads these instead of always asking for Grok. The review queue's table was rebuilt to
  allow a Claude Code second review, every row kept.
- The night shift's note no longer says a task could not start after it has started, or after you removed it; it
  is read as it stands. A weekly upkeep task armed again shows under Lined up, not with last week's result (and
  with no Remove, since Nightdesk keeps those; untick it on the project's card to take it off). A start that crashes shows its error and
  waits ten minutes, as a refused one does.

## 0.1.103

- **Model tiers** (#187, your YES on item 647). Four tiers, Light, Normal, Hard and Premium, each a model and an effort
  level per provider, one line each in config.toml (`[tiers.claude]`: Light = Haiku, Normal = Sonnet medium, Hard =
  Opus high, Premium = Opus max). Pick one when starting a session (New session, or `nd launch --tier`); a model or
  effort you also pick replaces only that half. The card shows the tier it started on. A tier applies when a session
  starts: a resume, a restore or a /clear passes no model or effort, so Claude Code keeps the model the conversation
  was on, and a /model or /effort you use inside a chat is Claude Code's to keep (a restart may return the effort to
  Claude Code's default if it does not save it). A Grok session gets its model again on resume, since Grok keeps none.
  `nd tiers` lists what is in force.
- **Roles** pick a tier: night tasks start on Normal, quick chat and the morning brief on Light; the chief (when its
  desk is first made), `nd launch` from a terminal, workers and the reviewers stay on "default", which adds no flag,
  as before. A model you chose yourself always wins: the brief's model picked in Admin, a night task queued with its
  own model or effort. Default means no flag everywhere on the page (Launch, Queue, Timer). A night task that cannot
  start is never set aside: it stays under Lined up with the reason and Remove, and tries again ten minutes later,
  behind the others; the night's note says why. The second reviewer is Grok for now. A line Nightdesk cannot use
  keeps the defaults and says why, and a model or effort Claude Code does not list is named in `nd tiers` and New
  session. Nightdesk reads the tiers when it starts: restart it after a change.
- **Switch a chat's tier** from its Interact window (Tier). Nightdesk never types Claude Code's /model or /effort, which
  would also save them as your default for every new session: it ends the chat and resumes the same conversation on the
  new model once its turn is over and nothing is typed in its box (as a Claude Code update does), or at its next start
  if it is stopped. It is never ended unless it can be resumed, and a move that fails says why on the Tier button.
  Default keeps the model a chat is on (it adds no flag). A review or night task the queue or the night shift still
  runs keeps its role's tier.

## 0.1.102

- A session started with a long first prompt starts again: the prompt is read from a file instead of going on
  tmux's command line, which is capped near 16 KB and now also carries the longer force-push rules.
- **You can lift a session's starting limits on the page** (your YES on item 620). A night task or a review session
  started with limits (no pushing; read-only) shows "Lift its starting limits" in its Interact window, and "Keep at
  a desk" lifts them too. A running session keeps them until its next start (end it, then resume it). The dialog lists
  what they stop, in plain groups (pushing, opening and merging pull requests, publishing and releases, every GitHub
  command, deploying and cloud tools, remote hosts, editing), and what stays: the rules against history rewrites and the usual force-push forms (now also
  `--force` or `+branch` later in a `git push`, `--force-with-lease=`, and `-uf`-style flags), a guest agent's rules, and
  Grok's own deny list. These rules are a guard, not a sandbox: branch protection on GitHub is what really stops a force
  push. A review the review queue, or a night task the night shift, still runs cannot be taken over until it is done. From a terminal (`nd session X --detach`, `nd standing add`) the limits stay, since
  a terminal cannot prove it is you; the command says where to lift them.

## 0.1.101

- **A session keeps its blocked tools when it comes back.** A resumed review desk stays read-only, and a resumed night
  task keeps its blocks (no pushing or merging), as when they started. Standing desks restored at start-up now get
  the same no-history-rewrite rules as any other session. `/clear` keeps a session's blocks too.
- A worker that runs `/clear` after switching conversations keeps Remote Control off; a session made a desk loses
  its worker setting.

## 0.1.100

- **Remote Control only where it is useful.** Project and standing sessions start with Remote Control on, as
  before; short-lived workers (review desks, night tasks, sessions another session starts) start with it off. Set
  `[launch] remote_control_workers = true` to turn it on for them. A resumed session keeps what it started with.
- The Sunday survey's question now says ended sessions cannot be resumed once the worktrees are archived.

## 0.1.99

- **Old worktrees go to an archive for 30 days.** On your YES to the Sunday survey, each worktree is moved into a
  hidden `.nightdesk-archive` folder beside it, with its files and git history. A Sunday 30 days later
  checks it all again (nothing new in it, nothing using it, not used since) and only then deletes it. Anything missed
  can be recovered for a month. `nd worktrees` lists what is in the archive and when it goes.

## 0.1.98

- **The Sunday survey remembers a NO.** Worktrees you declined are not offered again until they are used. While an
  earlier survey line is still open, that week is skipped, so answering it on Sunday afternoon does not bring the
  question straight back. A survey note the board refuses is tried again on the next ticks (three tries in all).

## 0.1.97

- **Sunday survey edge cases.** One lsof failure on a skipped process no longer cuts an otherwise readable scan
  (only a minute of such failures does); a session's agent is recognised by its start time and boot, never by its
  process number alone; a process with a blank name is never named or advised; and removing old worktrees gives a
  passing failure one more look before keeping the rest.

## 0.1.96

- **macOS: the Sunday survey's process scan is steadier.** A process you listed in `skip_processes` (or a known
  daemon) no longer blocks the survey when lsof fails on it; a process lsof cannot read is named in the note, as
  information only; and reading folders stops after a minute once the survey is blocked anyway.

## 0.1.95

- **A blocked Sunday survey names every process that hides its folder**, not only the first, with the exact names
  to add to `[worktrees] skip_processes`, so they can all be fixed in one go rather than one a week.

## 0.1.94

- **Zoom and pan on the host screen.** − and + zoom in steps, and Fit goes back to the whole screen. On a phone,
  pinch to zoom; when zoomed in, drag with one finger to move around, and tap to click. On a computer,
  Ctrl+wheel or a trackpad pinch zooms around the pointer.

## 0.1.93

- **A blocked survey's notes survive a refused line.** If the board refuses one of the weekly worktree lines after
  another was written, the notes about what held the survey back are still written, and a repository git could not read is
  named in a note whenever its workspace's line did not get written.

## 0.1.92

- **The Sunday survey says when it could not run.** If one of your processes hides its current folder, the survey
  keeps everything. It now leaves a note on the board naming that process and the `[worktrees] skip_processes`
  setting, instead of passing the week in silence. A repository git could not read is named in its own workspace's
  note. The skip list now also applies to processes started inside a session.

## 0.1.91

- **Sunday tidying, on your word.** Once a week a board line lists old worktrees Nightdesk made itself that are
  clean, merged and unused for a week. Your own worktrees are never looked at. A worktree is kept if anything in it
  could be lost: uncommitted, untracked or ignored files (an `.env`), files git is told to overlook, or files in a
  submodule folder. The line says when ended sessions worked there, since they cannot be resumed once the folder is
  gone. On your YES the chief removes exactly those (never forced), each checked again first, and deletes only the
  branches Nightdesk itself created for them.

## 0.1.90

- **One card per reviewer.** Reviews no longer open a card each. `nd review` and `nd checks PR --start` add the review
  to a queue for one of two desks: Reviewer (Claude Code's /code-review) and Grok Reviewer (where Grok is allowed).
  Each desk works through its queue one review at a time, in a fresh read-only session in a fresh worktree, so one
  review never colours the next. Once a review is recorded and mailed, Nightdesk ends that session and removes its
  worktree. A review that stalls is ended and the chief told. The desks start only once called in with
  `nd reviewers on`, which costs your plan. A PR whose size is unknown now counts as needing the Grok review too,
  and one whose change cannot be read at all is said to be
  unreviewable rather than blocking the chief. A long review now reaches the mail whole.

## 0.1.89

- **Reviews before the chief's go.** `nd checks PR --start` starts what a pull request's head still lacks: a Claude
  Code code review, and a Grok review too above 400 changed lines when Grok is allowed in the project. Nothing
  already recorded or running is started again. The chief's instructions now say to run `nd checks` before approving
  a merge under a rule and to say what was recorded. The checks are information until you agree a rule that requires
  them; the chief will propose its wording on your board.

## 0.1.88

- **Checks that cannot tell the chief something false.** The first real code review of 0.1.87's checks found eleven
  problems, and all are fixed:
  - A merged pull request is now reviewed and sized on its own change; it used to read as 0 lines and skip the Grok
    review.
  - A review is recorded only on the commit that was reviewed.
  - A verify run is refused when git cannot say whether the folder is clean.
  - A PR's verify skill is read from the PR itself.
  - Records follow a moved project, and a worktree's folder shows its repository's runs.
  - A handoff names the exact commit to verify and the full path to `nd`, and review reports no longer ask everyone
    to run /verify.
  - A submodule gets its own records.
  - A review the owner asks for is mailed to the chief.
- **A second review found six more, now fixed:**
  - Every worktree of a submodule or bare clone shares one record.
  - A merged PR that had its base merged in is sized on its own change only.
  - A head whose files cannot be read says the verify skill is unknown, not missing.
  - Records survive a move under a linked folder.
  - A skill under a non-ASCII folder is found.
  - Reviews are mailed by session id, to the chief found by its role.
- **And from a third review:**
  - A PR whose base cannot be read has an unknown size, and `nd review` refuses it; it no longer reads as 0 lines.
  - Commands in a review prompt are shell-quoted.
  - `nd review` will not start a second review of the same head commit while one is running.
  - A release PR whose head is a merge commit is sized on everything it brings, and a reviewer that has recorded
    its review no longer blocks a new one.
- **And from Grok's review** (the cross-model check, on the same PR):
  - A branch that merged its base in and then landed by fast-forward is sized on its own change only.
  - A handoff asks for /verify only when the handed-over commit has a verify skill.
  - Skill lookup on a commit matches the card's: into submodules, never through links.
  - Every `nd` command in a prompt is quoted.
  - The tests no longer fail when run from inside a Grok turn.
- **And from the last round, Claude and Grok on the same head:**
  - Verify skills in submodules are found from a worktree that never checked them out, nested ones too; an
    uninitialised submodule adds nothing rather than making the answer unknown.
  - Each record keeps its project folder, so a move carries it whatever links the old place went through.
  - A reviewer whose turn is over no longer blocks a new review, and the refusal names the running review and who
    gets its mail.

## 0.1.87

- **Verify runs and reviews, recorded on the commit.** A session that runs a project's verify skill records the
  result with `nd verify pass|fail "what it saw"`. It counts only for a committed state, so a folder with uncommitted
  changes is refused. `nd review PR --code-review` has Claude Code run /code-review on a pull request in a read-only
  worktree; the review is mailed to the builder and the chief, and recorded with `nd reviewed`. `nd checks PR` shows
  what is recorded on the pull request's current head, and asks for a Grok review too above 400 changed lines. The
  project card shows its last verify run. A Grok handoff now asks the receiver to run /verify when the project has
  one.

## 0.1.86

- **Weekly upkeep, chosen per project.** A project's card offers weekly routines: remove dead code, fix flaky tests,
  keep docs up to date, speed up CI, reduce bundle size, and, where the project lacks one, draft a verify skill or a
  threat model. Nothing is ticked until you tick it. Each runs overnight on the day you choose, after your own night
  tasks and within the night budget. It ends as a Done line, or a night branch the chief hands to the project's session
  for a pull request through the usual rules.

## 0.1.85

- **What a project has for checking itself, on its card.** A project's card now shows its verify skills
  (`.claude/skills/verify/SKILL.md`, at the top or in a folder below), the opening of its `PRODUCT.md`, `DESIGN.md`
  and `SECURITY.md` (in `docs/` or at the top), which of those are missing, and a plain flag when there is no threat
  model. `nd projects NAME` shows the same. The first part of the upkeep design (`docs/UPKEEP.md`).

## 0.1.84

- **A primary agent per project, and guests.** Each project's card chooses its primary agent (Claude Code unless you
  choose otherwise); it works in the project's own folder. Any other agent there is a guest on its own branch in its
  own worktree, and may not merge, reset, rewrite history, change remotes or restart services. It hands back a branch
  and a report.
- **No history rewrites or force-pushes** by any agent unless you approve it on the board.
- Enforced through each agent's own permission controls; the design doc lists plainly what they cannot stop.

## 0.1.83

- **A calmer note about Claude's settings.** Admin, Agents no longer warns in amber that Grok reads Claude Code's
  settings. A plain note appears only when those settings hold something beyond Nightdesk's own hook (other hooks,
  permission rules, skills), and says which kinds, never their contents.

## 0.1.82

- **Grok's replies show in its window at once.** A Grok session's turns, errors included, now appear in Interact
  within seconds; before, they waited for the next full import and the window looked blank.
- **"Not signed in" reaches you.** When a Grok turn fails because Grok is not signed in, one line on your board says
  to run `grok login` on the host screen, with the host-screen button; it closes itself once a turn works.

## 0.1.81

- **Grok on your plan, like Claude.** Admin, Agents now asks how you pay for Grok. On a plan (the default), it runs
  until the plan's own usage limit stops it, as Claude Code does: no budget to set, nothing held. Paying per use
  (an API key) keeps the weekly dollar cap. Costs Grok reports are still shown, for information.

## 0.1.80

- **Grok Build as a second agent (phase 1).** In a project whose card allows it, New session offers Grok Build. Each
  session works on its own branch in its own git worktree beside the project, never in a shared folder. Prompts and
  replies from the page or from other sessions reach it as its next turn; nothing is typed into its screen.
- **Handoff reports.** When a Grok turn finishes, the session that asked (and the project's desks) get a report built
  by Nightdesk from git: the branch, the diff, what is uncommitted, and the tests Nightdesk ran for it (`nd report
  --tests`), with Grok's own words last and marked unchecked. A Claude session can hand a task over with
  `nd handoff --to grok "..."` and gets the report back.
- **A weekly budget.** Admin, Agents sets Grok's weekly ceiling (it does not run without one) and shows this week's
  spend. A turn whose cost Grok did not report holds new work until you look.
- **Cross-model review.** `nd review PR` has the other agent review a pull request (a Claude session's goes to Grok,
  a Grok session's to Claude), read-only in its own worktree at the PR's head. The review is mailed to the builder
  and the chief, never posted to GitHub.
- **Failover, only on your YES.** When Claude Code's own reading says its limit is reached, the chief is told once,
  with the sessions that were working. A stuck session's task moves to Grok only after your YES on the board
  (`nd failover SESSION --to grok --item N`), in its own worktree, and its report goes back to the Claude session.
  Nothing moves by itself, and nothing moves overnight.
- **A long-lived Grok session over ACP (optional).** With `mode = "acp"` under `[grok]` in config.toml, a Grok
  session is one `grok agent stdio` the whole time: replies stream into its pane, the Night Office shows what it is
  doing, and a resumed session reloads its conversation when Grok can. Grok asks before each tool and Nightdesk
  answers from your deny rules (once, never "always"); a review refuses every edit. Grok may not report its cost
  this way, and an unknown cost holds new work, so headless stays the default.
- You install `grok` and sign in yourself, on the host screen; Nightdesk never does either.

## 0.1.79

- **The installer offers the chief.** `./install.sh --service` ends by asking whether to install the chief of staff
  and call it to its desk (Enter means yes). It runs as a Claude Code session on your plan, so it is never started
  without that answer. It asks only at a terminal and only while there is no chief. Later: `nd desk chief --install`.
- **Call the chief from the page.** With no chief, the Chief tab says what the chief does and has a **Call the
  chief** button: it installs the chief agent if it is missing (an existing file is never replaced) and calls it in.
  No more detour through Admin.
- **The Night Office folds to name plates.** Folded, each session is one line with a small lit window and its
  name, coloured by state, not a row of unlabelled lights. The building's summary line ("▾ 2 working · 1 waiting on
  you") is the fold switch now, like a board panel's title, and the walkers pass behind its words.
- **Which agents may work in a project.** Each project's card has an Agents section: Claude Code always, and any
  other agent only if you allow it there, with a plain warning that the project's code goes to that agent's maker.
  Off by default; only the page can change it. Grok Build is listed ahead of time; Nightdesk does not run it yet
  (the plan is in `docs/SECOND-AGENT.md`).
- **Grok Build's runs of Claude Code's hooks are ignored.** Grok runs Claude's hooks by default; Nightdesk's hook now
  drops those, so a Grok session never shows up as a Claude one.
- Docs: the owner's project names are gone from the current WORKLOG and PROJECT-HUB.

## 0.1.78

- **Release entries on GitHub.** Every version tag now has a Release entry with its notes from this file, and each
  release adds one (`scripts/release_notes.py`). Links to files point at that version's tag.

## 0.1.77

- **A first visit opens on Now.** With no chief and nothing on the whiteboard, the page opens on Now instead of an
  empty Chief board. It isn't remembered: once there is a chief or a line on the board, Chief is the landing again.
  A link to a tab still wins.
- **The README starts with the demo and the install.** A short tour of the demo at the top; "Try the demo" (it
  needs Python and nothing else) and Install come right after it, and the theme pictures are folded into a section
  further down. The install steps end with `nd agents install chief`. SPEC.md says it is built, and that it runs on
  Linux or a Mac. (Thanks to a reader's feedback.)

## 0.1.76

- **A rule can replace another.** When the owner agrees a rule whose text begins "Replaces rule N.", rule N is
  retired, and `nd rules` shows it as one short line ("retired by rule 5"). Taking the new rule back brings the old
  one back. Rule 5 (item 508) retires rule 4 on the next start.

## 0.1.75

- **The scene in the sky has a name.** When Shuffle brings a new scene, its name shows under the sky for a few
  seconds (not with Motion off). Tap the sky (or hover on a computer) for the name and how long it stays, with
  **Keep this one** to pin it or **Back to shuffle**. Admin > Look starts its Seasons with a Now showing line in
  every mode.

## 0.1.74

- **Picking a scene while Shuffle is on no longer turns Shuffle off** (the owner's choice). The scene takes the sky
  at once and stays until the next change; then shuffling carries on. Every device shows the pick (`shuffle_hold`,
  saved with the look). With Shuffle off, picking a scene still pins it, and Admin now says so and how to rotate again.

## 0.1.73

- **The nightly Mac run retries jobs GitHub never gave a Mac.** GitHub's macOS runners are often short: a job waits
  15 minutes, is cancelled without running a step, and the run reads as failed. The nightly job now waits for the
  run and re-runs only such jobs, up to three times (`scripts/mac_retry.py`); a real failure is never retried. Run it
  on a hand-started run too: `python3 scripts/mac_retry.py RUN_ID`.

## 0.1.72

- **The Mac tests run once a night, not on every pull request** (the owner's choice). Pull requests run the Linux
  tests and the doc check; the macOS tests and the real install on a Mac (`smoke-macos`) run at 08:00 UTC on `dev`
  and by hand (`gh workflow run mac.yml --ref BRANCH`). Pull requests no longer wait on GitHub's Mac queue.
  `scripts/mac_gate.py` says whether a release qualifies: the latest Mac run on dev passed, with no code changed since.

## 0.1.71

- **The street has room for its tallest walkers.** The street's 2 px top border sits inside its 30 px height, so a
  sprite had 26 px, not 28: the Centurions (and Star Wars' duel and stormtrooper) still lost the top of their heads.
  The street is now 32 px high, and the test reads the height, the border and where walkers stand from the CSS.

## 0.1.70

- **Battlestar Galactica: the Centurions' heads are no longer cut off.** The Centurion was 16 rows high (32 px), and
  the street has room for 28; it is redrawn in 14 rows, and the firefight with it. A test now checks every street
  sprite in every scene fits.

## 0.1.69

- **A Battlestar Galactica theme and scene**, drawn here pixel by pixel. In the sky: the
  battlestar jumps in with a flash, crosses under its flak barrage and jumps away; a Viper chases a Raider with
  tracers, Raiders swarm with their eyes sweeping, Vipers patrol, a Raptor jumps, and the ragtag fleet crawls along
  the top. A basestar hangs over the name. On the street: Centurions march in step with their red eyes sweeping,
  pilots in flight suits head for the hangar deck, and Colonial Marines hold a corridor against a Centurion.
- **The theme**: gunmetal and the plot table's amber, DRADIS green, clipped corners on the masthead, a DRADIS sweep
  beside the name on a wide screen, and action stations: a session waiting on you pulses red. Its day is September
  17; it is listed under Scenes and joins Shuffle (a Viper is its champion).

## 0.1.68

- **Star Wars and Star Trek are scenes, not seasons.** Admin, Look lists holidays and times of year under Show one
  now, and the two franchises under Scenes with the packs. They join Shuffle (the X-wing and the Enterprise fight for
  the sky) and still appear by the calendar on May 4 and September 8.

## 0.1.67

- **A Star Trek theme and season**, drawn here pixel by pixel. In the sky: the original
  Enterprise and a Bird-of-Prey trading torpedoes and phasers, a second Bird-of-Prey that decloaks and cloaks again,
  the Next Generation Enterprise going to warp with the stars streaking, the Defiant, and a slow Borg cube. Deep
  Space Nine hangs over the name. On the street: away teams from the original series, The Next Generation and Deep
  Space Nine beam in somewhere new each time, advance with phasers out firing at an alien, and beam out; and a heap of tribbles grows from one at midnight to twelve by ten at night.
- **The theme**: the starship panels' orange, lavender and peach on black, a corner bar across the top of the
  masthead, a starfield, and red alert: a session waiting on you pulses red. Its day is September 8.

## 0.1.66

- **Not released yet lists code only.** The docs-only line ("N projects have only docs changes waiting") is gone
  from the whiteboard and `nd board show`, and the section is left out when no code is waiting. Code lines are
  unchanged. Each project's card under Projects says what is waiting: "2 unreleased, docs only" or
  "3 unreleased (1 code, 2 docs)".

## 0.1.65

From feedback on the Reddit post:
- **The page opens on the whiteboard**, because the question is "what needs me right now". A device you last used
  on Now opens there instead; a link to a tab still opens that tab.
- **Each decision says how long it has waited** ("waiting 2h"), oldest first, in the waiting colour after an hour.
  One whose session is idle or stopped at a question shows that session's state: your answer may be what holds it up.
- **README: how access is protected**, near the top, and LATER's times (in an hour, tomorrow morning, in a week).

## 0.1.64

- **Rename a session, or detach a worker.** `nd session SESSION --rename NAME` changes the name Nightdesk shows (never
  to a desk's or a running session's name, so mail by name cannot go astray). `--detach` makes one of the chief's
  workers an ordinary session, filed with its project.
- **Sessions you asked for are yours.** `nd launch --for-owner` starts a session for the owner with no parent, so it
  is not listed as the chief's worker.

## 0.1.63

- **"Trust this folder?" reaches the page.** A new session in a folder Claude Code has not seen (a fresh git
  repository, for one) stops at that question before it starts. The page used to say only "switching on…"; the card,
  its window and the Night Office now show the question with **Yes, I trust this folder** and **No, exit**. Yes
  moves to its line before confirming, so a stray Enter can never quit the session.
- README: moving a project (missed 0.1.62).

## 0.1.62

- **Move or rename a project.** `nd projects NAME --move NEWPATH` follows a folder you have already moved (the old
  path gone or a link to the new one): the project's note, name, workspace and draft, its sessions, desks, launches,
  Up next cards, routines and window all follow, in one step. If a project row already exists at the new folder, the
  two are merged; two different notes or names are refused. `--rename NAME` gives it a new name. Nightdesk never
  moves files.
- **File a project from the command line.** `nd projects NAME --workspace WS` (or `none`), the same as the page.
  Only you, at a terminal, can file a project into or out of a private workspace.
- **Resume says why it can't.** Claude Code resumes a conversation only from the folder it was saved under. Resume now
  refuses in plain words when that would fail, or would load an older copy and lose the newest turns.

## 0.1.61

- **The Millennium Falcon joins the Star Wars season.** Seen from above with its engines pulsing blue, it crosses the
  sky with a TIE fighter on its tail, above the TIE chasing the X-wing.

## 0.1.60

- **Questions show up on the page again.** Claude Code 2.1.352 draws a single question with a line under it, and
  Nightdesk read that line as the conversation moving on: the page said "Waiting on a permission prompt" with
  nothing to answer. The question and its options are back, with buttons.

## 0.1.59

- **A Star Wars theme.** Deep-space black with the opening crawl's yellow and a starfield over the name. Pick it in
  Admin, Look.
- **A Star Wars season, every May 4.** A TIE fighter chases an X-wing across the sky, the Death Star hangs at the
  right, a stormtrooper and a droid walk the street, and Luke and Vader duel in front of the office. It can also be
  picked in Admin, Look, any day.
- **Fresh README screenshots,** taken from the demo.

## 0.1.58

- **Attach files up to 500 MB.** The Interact window's upload limit goes from 25 MB to 500 MB, the same as `nd
  show`, so a phone video fits. The file goes straight to disk as it arrives instead of into memory, Nightdesk still
  keeps 2 GB of the disk free, and attachments are still deleted after 30 days unused.
- **Clear errors.** A file that is too big is refused before it is sent: "clip.mp4 is 612.0 MB, over the 500 MB
  upload limit." A full disk says so too.

## 0.1.57

- **Not released yet lists code only.** Each change is sorted by the files it touches: docs, notes, ignore files,
  agent skills and design sources are not code. Projects with only those waiting fold into one quiet line ("5
  projects have only docs changes waiting"); projects with code are listed as before, with how long their code has
  waited and a "+ N docs" note.
- **The chief's morning report counts code only.** `nd board show` now prints the same list, so "waiting more
  than a day" means code.

## 0.1.56

- **Sessions can hand you audio, video and any other file.** `nd show` now takes songs and videos (m4a, mp3, wav,
  ogg, flac, mp4, mov, webm), which play right in the session's window, and any other file (a zip, an export) as a
  download, up to 500 MB. Files with a key in them are still refused.
- **One Files list for the whole office.** A **Files** button on the Chief page lists everything every session has
  shared, newest first, with the session and project, to play, open or download.
- **Sessions are told to use it.** The start-of-session note now says: when you produce something the owner should
  see, hear or keep, `nd show` it.

## 0.1.55

- **Finished asks leave In process.** An ask you said YES to stayed in In process while anything followed it,
  even your own to-do or a note, after the work was done. Now it leaves once a session reports the work done and no
  other work on it is open. Your to-do stays in You said you'd do.
- **The chief can close an answered ask.** `nd board done N` now works on an ask you've answered, moving it to
  Done. Your answer is kept.

## 0.1.54

- **Done on screen.** A line that needs you on the host screen now has a **Done on screen** button (in Waiting on
  you and In process). It tells the session that asked that you have finished there, so it checks and carries on,
  and lets the chief know. The line itself stays until the session reports back.
- **See it pick the step up.** Those lines show the asking session and what it is doing now ("Storefront:
  working"), so you can tell whether it noticed.

## 0.1.53

- **Sessions moved off the token reconnect Remote Control by themselves.** A resumed conversation shows its old
  "requires a full-scope login" line again, and 0.1.52 took that as a reason not to retry. On Linux Nightdesk now
  goes by whether the session actually runs on the token; the screen decides only on macOS.

## 0.1.52

- **Remote Control works again.** Sessions started with the long-lived Claude token (0.1.38) could not use Remote
  Control: Claude Code allows it only on a full claude.ai sign-in. Sessions now start on your stored sign-in while
  it is good, and use the token only as the fallback: when there is no stored sign-in, it is about to lapse, or a
  session asks for /login. Nightdesk reads only the sign-in's expiry date, never its contents.
- **No more `/remote-control` every ten minutes.** Nightdesk no longer types it into a session running on the
  token, which only got an error or opened a dialog.
- **The "Remote Control isn't connected" box closes itself.** After a minute on screen Nightdesk presses Esc on it
  (that exact box only; Esc changes nothing). It is no longer called "waiting on a permission prompt" on the board.

## 0.1.51

- **Mail no longer sticks behind your own "Yes".** A message you sent that began with Yes or No ("Yes, and ...") stayed on the session's screen and looked like a dialog, so every later message to that session was held
  (one session for nearly 20 hours, the chief too). Nightdesk now counts a dialog only at the bottom of the screen with no
  input box drawn. The same check guards Claude Code updates, sign-in restarts and plugin reloads.
- **Held mail is no longer silent.** When a running session's mail has waited 30 minutes (and it is not in the
  middle of a turn), one In process line says why and names any background command it is still running, with how
  long. It finishes itself when the mail goes in.
- **Sessions are told how to wait safely.** The start-of-session hint says to wait on a process ID, not on
  `pgrep -f "text"` in a loop, which matches itself and never ends.

## 0.1.50

- **Done, by date and project.** "Done today" is now **Done**: today by default, or Yesterday, Last 7 days, Last
  30 days or any day you pick, grouped by day. Each line shows its project, and a project filter narrows the
  list. The read checkboxes are gone: they only fed "hide completed".
- **Fold the sections you don't need.** Click a section's header to fold it to one line with its count. It stays
  folded on every tab and device. Waiting on you is never folded, so a decision can't hide.

## 0.1.49

- **Waiting on others.** A new whiteboard section, after You said you'd do, for what the work needs from someone
  outside the office: who, what and since when. The chief or a session posts it with `nd board waiting "WHAT" --on
  WHO [--session NAME] [--follows N] [--chase DAYS]`. After its chase days (3 unless set) it is marked "chase?" and
  the chief is told once, so it can ask you whether to nudge; `nd board waiting N --chase DAYS` starts the clock
  again. It closes with `nd board done N`, a follow-up line, or your Done; Chat asks the session or the chief.
  `nd board show` lists the same lines.

## 0.1.48

- **Opening a document from Files shows all of it.** It used to stop after a few lines with no way to scroll and no
  Copy or Download. It now fills its window and scrolls inside it, and Copy, Download and Close stay at the bottom.
  Numbered lists past 9 no longer lose their first digit.

## 0.1.47

- **Shared files have a home.** The Interact window has a **Files** button (with a count) listing every picture and
  document that session showed you, newest first, each with Open and Download. A project's Card lists the same
  for all its sessions under "Shared by its sessions", so a document is easy to find after the session has ended.

## 0.1.46

- **Sessions can hand you documents.** `nd show FILE` now takes .md, .txt and .pdf as well as pictures. The
  document appears in that session's Interact window: text is readable right there (markdown formatted) with
  Copy and Download; a PDF is offered as a download. Same sign-in, 10 MB cap and 30-day keeping as pictures, and a
  document with anything key-shaped in it is refused.

## 0.1.45

- **Project cards are easier to read.** The README and CLAUDE.md openings show in full instead of in a squeezed
  strip, in larger, brighter text.
- **Cards can come pre-filled.** The chief or a project's session can draft your note
  (`nd projects NAME --suggest "..."`). The card shows the draft in the note box, saying who suggested it; it is
  not your note until you press Save note, and the hook never hands a draft to a session. With a note already
  saved, a draft shows beside it with Use this suggestion.

## 0.1.44

- **`nd board show` lists a sign-in under way** under In process, as the page does, with how it closes
  (`nd board done N`, or a done line `--follows N`). The page and `nd board show` now take In process from one
  place, and a sign-in answered on an earlier day no longer drops off the page while it is still open.

## 0.1.43

- **A signed-out session fixes itself.** When a session's screen shows Claude Code's sign-in error ("Invalid
  API key · Please run /login", "Login reached its time limit · Please run /login" and the like) and it was
  started before your token file was saved, Nightdesk ends and resumes it, conversation kept, so it comes back
  with the token. It waits until that is safe (no question or dialog, no background command, nothing typed in
  its input box) and says so on the board meanwhile; each session is restarted at most once per token.
- If the token itself is missing or refused, one line with Open host screen asks you to make a new one. It closes
  itself when a new token is saved, and the stuck sessions are then restarted. Nothing is ever typed into a
  sign-in prompt, and no sign-in code passes through Nightdesk.

## 0.1.42

- **Project cards.** Each project tile has a Card: a few lines on what the project is. You write the note
  (New project now asks "What is it?", and any card can be edited); Nightdesk adds the opening of the
  project's README.md and CLAUDE.md, its branch, last tag, release flow and decision register, read fresh
  each time. The chief reads cards with `nd projects` and `nd projects NAME`, so it knows a project even
  when no session is running there.
- **New sessions get your note.** A conversation that starts in a project's folder is handed your note
  as its first context, so a brand-new project knows what it is for before it has a CLAUDE.md.
- Only you write the note, from the signed-in page; sessions and the chief can read it, never change it.

## 0.1.41

- A refused Anthropic key is no longer also called an OpenAI key.

## 0.1.40

- **A pasted key is refused.** Board chats and lines, your replies to sessions, all mail and quick chat now
  refuse text that looks like a secret (Anthropic, OpenAI, GitHub, AWS, Slack, Google and Stripe keys, and
  private-key blocks). Nothing is sent or saved, and the message says what it looked like and to revoke it if
  it was real. The word "sk-ant-" on its own, hashes and ids still go through.

## 0.1.39

- **Chat on In process lines.** Every line under In process (and You said you'd do) has Chat. Ask the
  chief, or, when the line names a session, ask that session directly: the question says which line it is
  about, and the session answers on your whiteboard.

## 0.1.38

- **One sign-in for every session.** Put the long-lived token from `claude setup-token` in
  `~/.config/nightdesk/claude-token` (mode 600) and every session Nightdesk starts or resumes uses it, so a
  session no longer stops at /login. Nightdesk only reads the file. The token is read inside each session's
  own process, so it never appears in a process list or in tmux. `nd doctor` says whether the file is usable.
  Without the file, nothing changes.

## 0.1.37

- **Dependency updates.** The web server, uvicorn, moves to 0.57 (the minimum is now 0.57), and idna, which
  it uses through anyio, to 3.22. Nothing you see changes.

## 0.1.36

- **25 scene packs.** Pixel scenes to show instead of the season, all drawn for Nightdesk: Space Opera,
  Star Explorers, Fleet in Exile, Alien Invasion, Mission Control, Robots, Couch Night, City Sitcom,
  Saturday Morning, Laugh Track, Arcade, Dungeon Crawl, Neon City, Pixel Racer, Deep Sea, Jurassic Dawn,
  Wild West, Pirate Cove, Haunted Manor, Medieval Faire, Cat Office, Coffee Shop, Synthwave, Kaiju and
  Pixel Garden. Pick one in Admin, Look, Scenes.
- **Shuffle scenes.** A new scene every 15 minutes, hour, 4 hours or day, the same on every device. When
  the time comes, the next scene attacks: its champions fly in, trade fire with the old scene's, shoot
  them down and take the sky. "Preview a takeover" shows one now. With Motion off the scene simply changes.
- The seasons setting now follows you to every device, like the theme.

## 0.1.35

- **A session with a background shell counts as idle.** Claude Code 2.1.346 reports a finished turn with a
  background command still running (an EAS build watcher, say) as `shell`. Nightdesk did not know the word,
  showed the session as unknown and held its mail. It is now idle, so mail is typed in. A state Nightdesk
  does not know still holds mail, and the note now says that instead of "busy".

## 0.1.34

- **Pull down to reload in the installed app.** Installed on a phone's home screen, the page has no
  browser reload; pulling down from the top now reloads it, so a new release arrives too. It never starts
  inside a dialog or a scrolled panel, and refuses while you are typing something.

## 0.1.33

- **Your theme follows you.** The theme you pick (or Auto with its day and night picks) is saved on the
  server, so a new tab, another browser or a phone opened from a notification starts with it. Each
  browser keeps a copy so the page never flashes dark first. Motion and seasons are still per browser.

## 0.1.32

- **Softer light themes.** In Paper, Daylight and Ledger the masthead is a dusk grey mixed from the
  theme's own colours instead of black, and the Night Office windows are grey glass instead of black
  boxes. A working window still glows and a waiting one is still amber. Dark themes are unchanged.

## 0.1.31

- **The Night Office follows a light theme.** In Paper, Daylight and Ledger the building is drawn by day:
  a light front, a pale street and a roof for the snow. Its windows stay dark glass, so the lit ones
  still glow. Only the masthead's sky stays dark.

## 0.1.30

- **Light themes.** Paper (warm white, the orange accent; the Chief page is a real whiteboard),
  Daylight (cool white, deep blue) and Ledger (cream, dark green). The masthead's sky and the Night
  Office building stay dark in them, framed in the page, so the seasons and the lit windows still read.
- **Two more dark themes.** Phosphor (a green-screen terminal) and High contrast (pure black, white
  text, a yellow accent, thicker outlines and a strong focus ring).
- **Auto.** Admin, Look, Theme: Auto follows your device's light or dark setting, with a day theme and a
  night theme you choose, and switches the moment the device does. Kept per browser, like the rest.
- The page's remaining fixed colours (shadows, the whiteboard's texture, code blocks, text on accent
  buttons) now come from the theme, so the dark themes look the same as before.

## 0.1.29

- **Tidier rows on the Chief page.** Every panel's lines share one layout: the number in its own
  column, the words with a clean hanging indent, one quiet line under them for the project, history
  ("follows 32 · you said yes") and "more", and the buttons always in the same place on the right.
  Rows are divided by a faint line. History reads as text instead of loud boxed chips, the Done today
  filters are quiet text toggles, and registers with nothing open share one closing line. On a phone
  the buttons sit under each line.

## 0.1.28

- **Sprint is now called Now.** The first tab shows what is running (In process) and what comes next:
  **Up next** holds the cards you queued and timed launches, and **Pick up again** lists stopped
  sessions you can resume. In New session, the button that files a session for later is **Queue**.
  Old `#sprint` links still work.
- README: running on a Mac with Tailscale, and Mac Screen Sharing for sign-ins from elsewhere. The
  screenshots are retaken from the demo, which now has two queued cards.

## 0.1.27

- **Nightdesk runs on a Mac.** It reads which process is which from the macOS kernel, matches Claude
  Code's sessions the way Claude Code itself names them, and `./install.sh --service` installs two
  launchd agents (the tmux server that holds the sessions, and the server), so it starts when you log
  in. Restarting the server keeps every session running. Install tmux with `brew install tmux`. The
  host screen stays Linux only.
- **Tested on real Macs.** Every test now also runs on GitHub's macOS machines, plus a smoke test that
  installs Nightdesk, restarts it through launchd, and proves a real Claude Code session.

## 0.1.26

- **A clear answer on other systems.** Nightdesk runs on Linux, and on Windows through WSL2. On macOS
  or native Windows, `nd` and `./install.sh` now stop with a sentence saying why and what to do,
  instead of failing somewhere later. `nd doctor` works everywhere and lists what the machine gives
  Nightdesk (process proof, boot service, host screen). On WSL2 without systemd, `install.sh --service`
  says how to turn it on. Nothing changes on Linux. The plan for macOS and the rest:
  `docs/PLATFORMS.md`.

## 0.1.25

- **The health monitor can reach Support.** A timer writes short `*.txt` findings into
  `~/.local/share/nightdesk/monitor/outbox/`; Nightdesk mails them to the Support desk as one message
  from "the health monitor", marked as a script's findings, not the owner. Support only, plain files
  only, 4 KB each, 5 at a time; read files move to `done/`.

## 0.1.24

- **Each role desk has its own window.** Support and the chief work in the same folder, so they
  shared one animation. A role desk's look now belongs to its role: the chief keeps the one it had,
  and Support gets its own (the pencil changes each separately).

## 0.1.23

- **A host-screen line no longer sticks under In process.** When the line that follows it is done (the
  work behind it finished, or `nd board done "..." --follows N`), the host-screen line moves to Done too.
  A follow-up that was answered or finished never brings it back as "signing in"; only one that was
  withdrawn does.

## 0.1.22

- **Sessions can show you a picture.** `nd show FILE --caption "..."` puts a PNG or JPEG in the session's
  Interact conversation, among its turns; click it to open it full size. Checked by its bytes, 10 MB at
  most, stored once by its hash for 30 days, and served only to the signed-in page. Every session is
  told about it when it starts.

## 0.1.21

- The whiteboard's headers speak the page's own type: condensed capitals like the tabs, a square mono
  count, and a small square that lights in the accent colour while the panel has lines. Empty text,
  Inbox zero and register names left the handwriting font too; sticky notes are unchanged.

## 0.1.20

- The whiteboard's panels stack in two columns, each directly under the one above it, so a short panel
  no longer leaves an empty gap beside a tall one. A long line starts beside its bullet instead of on
  the row below it.

## 0.1.19

- The whiteboard is a grid of framed panels. Waiting on you spans the top and glows while it has lines; In
  process, You said you'd do, Not released yet, the registers and Done sit two by two. Each panel keeps
  its header and scrolls inside; the frame and corner brackets come from the theme's accent. On a phone
  it is one column with Waiting on you first.

## 0.1.18

- **The chief belongs to the whole office.** It shows under every workspace (sessions, the Night
  Office, desks) and no longer counts as Unassigned, so it never needs filing.

## 0.1.17

- Pasted text (and Nightdesk mail, which arrives as a paste) no longer shows Claude Code's raw
  `<pasted_content id="…">` tags. Interact draws it as a block marked PASTED, set apart from what you
  typed; `nd read`, session titles and search show `[pasted]`. The stored text is unchanged.
- **CHAT on register rows.** Each row under "In your projects' registers" now has CHAT beside
  Decide or Done: ask about it or ask for a change. It goes to the project's session, which answers
  on your whiteboard and updates the register row if the item changes.

## 0.1.16

- **Search on every tab**, scoped to it: Chief searches the whole whiteboard (every day and
  state, notes, briefs and your CHAT texts); Heatmap shows only the days of prompts with those
  words; Admin shows only the settings that mention them. No greyed-out box anywhere.

## 0.1.15

- The night's Claude Code moves go on the board as one Done line: who was moved to which version,
  conversations kept, and anyone still on the old version with the reason.

## 0.1.14

- **Claude Code updates, once a night** (Admin, Claude Code updates; off until turned on). One
  `claude update` at night instead of every session trying at once ("Auto-update failed"), and
  sessions left on an older version are moved to the new one by ending and resuming them, so
  their conversation is kept: only idle ones with no question, background command or mail
  waiting. Nothing moves when nothing is newer.

## 0.1.13

- **Not released yet**, on the Chief page: every project whose working branch has changes its
  release branch lacks (as `govkit.json` names them), how many, and how long the oldest has
  waited, read from each project's own git. Nothing is fetched or changed; sync merges don't count.

## 0.1.12

- **Questions don't hide in a session's window.** Every session is told at start to put what it
  needs from you on the whiteboard (`nd board ask`, which now names the asking session). If one
  ends its turn asking you something and you have not answered within 3 minutes, and nothing is on
  the board for it, the chief is told once and puts it there. Pending merges of Nightdesk itself
  go on the board too.

## 0.1.11

- **The other auto-mode block.** "Blocked by auto mode · /permissions to review" offers no
  allow-once key, so it went unseen and nobody knew where to approve. It now shows on the
  session's card with the blocked command and **Approve it and retry**, which sends your approval
  into the session's conversation as your own message; the session retries.

## 0.1.10

- **The sign-in button can't be missed.** A sign-in under way is listed first under In process,
  boxed, with a full-size Open host screen button right after its words (it used to be the last
  and smallest thing on a long row of chips). The page itself is now always revalidated, so a
  deploy shows at once. Ticks and badges stay on the same row as long lines.

## 0.1.9

- **Sign-ins in the right order.** A host-screen question's YES now means "start it": the line
  stays under In process with its Open host screen button while the session opens the sign-in
  on the host's display (`nd screen env`), so you watch it appear and finish it there. It leaves
  only when the session reports back and closes it, not at the first reply.

## 0.1.8

- **Fix:** auto mode's "Blocked … ctrl+x o to allow once" was missed when the blocked command
  was long (a script, a heredoc): the session read as idle and its card offered nothing. It is now
  found up to 80 lines down, shown shortened, and its window in the Night Office turns amber.
- The chief closes a waiting line in the same turn when the owner's CHAT settles it, and points
  to the session's card when the owner must allow a blocked command.

## 0.1.7

- **A character for every project.** 28 original 8-bit animations for the Night Office's
  windows (a cat on the keys, a wizard, a robot, a hamster wheel, a rocket, a night owl and more).
  A project gets one at random, from the least used, the first time it is seen; the pencil on a
  window opens a picker showing them all running, with Surprise me.

## 0.1.6

- **The Night Office.** Every running session is a lit window in a building across the top of
  every tab. Working windows glow and flicker at the session's own pace, with what it is doing
  underneath ("running the tests", "editing app.js"); a window waiting on you pulses amber with a
  "?"; idle ones go dark, with a dot until you read the reply. A new session switches its light
  on, with a spark from the + button; workers sit on the floor above; ended ones go dark. The
  browser tab's title and icon show the count. "smaller" shrinks it to a strip of lights.
- **Seasons, in 8-bit.** Every day has one: Christmas (Santa's sleigh and reindeer, a tree,
  presents, a string of lights, snow on the roof), New Year and Fourth of July fireworks, winter,
  Valentine's, St Patrick's, spring, summer, autumn, Halloween and Thanksgiving, in the sky and on
  the street in front of the building. Admin, Look: follow the calendar, pick one, or off.
- **You said you'd do.** Work that is yours (submit from your own Mac, make a call) has its own
  section under Waiting on you, with a Done button that tells the chief. A YES on a line the chief
  marked `--yours` lands there; `nd board todo` puts one there directly. In process now means a
  session is working on it, never you.
- **Fix:** a sticky note with a long link pushed the whiteboard wider than the window, so the
  page scrolled sideways and cut off its left edge. Long words now wrap inside notes.

## 0.1.5

- **Every board line shows its number**, so "follows 41" and the chief's "item 41" can be found.
  A follow-up's chip says what became of the earlier line ("follows 41 · replaced", "· you said
  YES"), and opens its words in place when that line is no longer on the board.
- In process lines can carry the Open host screen button too (`nd board doing ... --screen`).

## 0.1.4

- **Fix:** a line asking for the host screen kept its Open host screen button only until YES, so
  pressing YES first hid it. It now stays under In process until the session reports back. The
  chief has the session put the sign-in page in front before asking.

## 0.1.3

- **The host screen.** Sign-ins and two-factor codes in the browser the agents drive can be done
  from the page: Admin, Host screen, then Screen on the Chief page or Open host screen on a line
  the chief marked `--screen`. It shows the desktop that browser is on, with mouse, keyboard and
  a text box for phones. Off by default; needs `x11vnc`; runs only while open, listens on no
  network port, shares no clipboard, and leaves other remote desktops (Splashtop, RDP, a VM
  console) as they are.
- The chief asks for a sign-in with `--screen` and says it is on the host's screen; it no longer
  asks again in the same words after a failed one.

## 0.1.2

- **Nothing you start is lost in a session.** Mail from the chief to a session, and anything you
  write to a session from the page, is watched until it comes back. If the session finishes
  without answering, stops at a question, stops running or stays busy for 90 minutes, the chief
  is told at once. An answered YES stays under In process, showing who has it and whether they
  answered, until it comes back; a follow-up line is linked to the line it follows.
  `nd mail send --item N` / `--fyi`, `nd board ask --follows N`.
- `nightdesk.__version__` now matches the release.

## 0.1.1

- **Fix:** `nd night add --cwd DIR "task"` (and other commands with free text after an option)
  works on Python 3.11 and early 3.13 releases; their argparse left the text unparsed.
- **Questions reach you:** a session's permission prompt, multiple-choice question or auto-mode
  block shows on its card and conversation view, with a notification if it waits; multi-part
  questions are answered as a form.
- **Plugins** from a session's window, showing whether each is set up in the project; govkit
  suggested.
- **Decision registers:** each project's govkit decision register on GitHub is shown on the Chief
  page; decide or mark done there, and the project's session records it. `nd registers`.
- govkit adopted for this repository: `dev` → `main` by pull request, trackers, doc-sync, the
  release gate, the evidence pack. The privacy check no longer trips on CI's account name.

## 0.1.0 (first public release)

All seven phases of [SPEC.md](SPEC.md):

1. **Record.** Hooks, the session ledger, transcript import, liveness, search; sessions in
   tmux, restored after a reboot.
2. **Control.** Launch, resume, end with proof of the process; in-page terminal; phone
   conversation view with reply; adopting sessions started elsewhere.
3. **Insight.** Usage limits and context as Claude Code reports them, projects, a heat map,
   deep search, weekly token counts.
4. **Office.** Workspaces, named agents and desks, a message bus between sessions, workers.
5. **Chief.** The whiteboard: Waiting on you, In process, Done, sticky notes, parked items,
   verified presses, triage rules.
6. **Clock.** Routines with health, the night shift under a budget, the morning report,
   autopilot, NIGHT and AFK, checkpoints.
7. **Delight.** Web push and ntfy with quiet hours and private workspaces, the morning news
   brief, quick chat, themes, motion and seasonal touches, a celebration at inbox zero.

Plus `scripts/demo.py`, a demo copy with made-up data, and the fixes from a security review
before release (see [SECURITY.md](SECURITY.md) and WORKLOG).
