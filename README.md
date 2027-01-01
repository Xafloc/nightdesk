# Nightdesk

A self-hosted home for your Claude Code agents.

Nightdesk runs on one always-on Linux machine or Mac. Every Claude Code session lives there inside
tmux, so it survives closed browser tabs, sleeping laptops and restarts. You open the web page
from whatever you are holding (a desktop browser or your phone) to see every session, past and
live, and to find the one where the work happened.

![A tour of the demo: the whiteboard, Now, a conversation and the Night Office](docs/screenshots/tour.gif)

**Status: early, 0.1.x** (each release is in [CHANGELOG.md](CHANGELOG.md)). All seven phases in [SPEC.md](SPEC.md)
work and are used daily on one machine. Expect rough edges; read [SECURITY.md](SECURITY.md) before you install it.

## Try the demo (about a minute)

```sh
git clone https://github.com/Xafloc/nightdesk && cd nightdesk
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python scripts/demo.py /tmp/nightdesk-demo     # http://127.0.0.1:4790, passphrase nightdesk-demo
```

It needs Python 3.11+ and nothing else: no tmux, no Claude Code, no service. The demo is filled with made-up
sessions. It does not read your Claude Code data or touch your sessions.

## How access is protected

Nightdesk can answer your sessions' permission prompts, so it is built to be reached only by you:
- It listens on this machine only (127.0.0.1) and refuses any other address.
- From your phone or laptop you reach it over a private network. The setup below uses Tailscale Serve, so it is
  HTTPS and only devices on your own tailnet can reach it. It is never meant to face the public internet.
- You sign in with a passphrase: guesses are rate limited, and the session cookie is HTTP-only and same-site.
- Anything that changes something (answering a prompt, typing into a session) is accepted only from the page's own
  origin, and only while the screen still shows the exact question you saw.

Details, and what is not protected, are in [SECURITY.md](SECURITY.md).

## Install

Requirements: Linux or macOS, Python 3.11+, tmux (`brew install tmux` on a Mac), and Claude Code.
On Windows, use WSL2 (`wsl --install`) and install everything inside it. `./install.sh --service`
uses systemd on Linux and launchd on macOS. The host screen is Linux only. Details:
[docs/PLATFORMS.md](docs/PLATFORMS.md).

```sh
git clone https://github.com/Xafloc/nightdesk && cd nightdesk
./install.sh
```

The installer creates a virtual environment, runs the tests, and prints the next steps. It does
not change your Claude Code settings or start anything without asking. The steps it leaves to
you:

```sh
.venv/bin/nd passwd            # set the passphrase for the page
.venv/bin/nd hooks install     # shows the exact change to settings.json, then asks
./install.sh --service         # start at boot (systemd on Linux, launchd on macOS), then offers the chief
.venv/bin/nd doctor            # check everything
```

The chief of staff keeps your whiteboard: it brings you decisions to answer YES or NO and follows up on your
sessions. It runs as a Claude Code session on your plan, so `./install.sh --service` asks before calling it in
(Enter means yes). To add it later: `.venv/bin/nd desk chief --install`, or **Call the chief** on the page's Chief tab.

Then open `http://127.0.0.1:4747` on the machine itself. Until there is a chief, or something on the whiteboard,
the page opens on Now. Settings are optional; see [config.example.toml](config.example.toml).

### Reaching it from other devices

Nightdesk refuses to listen on anything but this machine, because it can type into your
sessions. Put a private network in front of it. With Tailscale:

```sh
tailscale serve --bg --https=8443 http://127.0.0.1:4747
```

It is then at `https://<machine>.<tailnet>.ts.net:8443` for devices on your tailnet only. Do not
expose it to the public internet.

On a Mac, the Tailscale app's `tailscale` command may need turning on first (in the app's
settings). The host screen is Linux only; to finish a sign-in on a Mac from elsewhere, turn on
Screen Sharing (System Settings → General → Sharing) and connect over your tailnet.

### Notifications on an iPhone

Web push needs the https address. In Safari, open the page, tap Share, then Add to Home
Screen. Open Nightdesk from the Home Screen icon, then Admin, Notifications, "Turn on for this
device", and "Send a test".

### Removing it

```sh
.venv/bin/nd hooks uninstall
systemctl --user disable --now nightdesk
systemctl --user disable --now nightdesk-tmux    # this ends the sessions running in it
```

Your data stays in `~/.local/share/nightdesk` and `~/.config/nightdesk` until you delete them.

## The idea

Attention is the bottleneck, not compute. With several agents running, the cost is hopping
between terminals, reading scrollback, and losing questions that scrolled away. Nightdesk is
built in layers to cut that down:

1. **Record.** A complete, searchable record of every session, with what is live right now.
2. **Control.** Launch, resume and end sessions; a real terminal in the page; a clean
   conversation view with a reply box for the phone.
3. **Insight.** Usage limits as the vendor reports them, context bars, projects, activity.
4. **Office.** Named agents with desks, and a message bus between sessions.
5. **Chief.** A chief-of-staff agent that keeps one list, "Waiting on you", where each line is
   a decision with YES, NO, LATER and CHAT.
6. **Clock.** Routines, queued overnight work under a budget, and a morning report.
7. **Delight.** Themes, celebrations, phone notifications, a morning news brief, and a quick
   chat. Fun is a requirement.

The rule every feature is judged by: *do not give the person a new place to look; take away
something they have to type.*

## How it works

```
Claude Code session ──hooks──▶ one small file per event in an inbox folder
                                      │
                 nightdesk server ◀───┘   drains the inbox into SQLite,
                 (127.0.0.1 only)         polls which sessions are really alive,
                        │                 imports transcripts from disk
                        ▼
                 one web page, reached over your private network
```

The agents report to the board; the board does not scrape the agents. The hooks use only the
Python standard library, never talk to the server, and cannot block a session even when
Nightdesk is down.

## What you get

| | |
|---|---|
| ![The chief's whiteboard](docs/screenshots/chief.png) | ![The Now tab](docs/screenshots/now.png) |
| ![A year of prompts](docs/screenshots/heatmap.png) | ![Phone](docs/screenshots/phone.png) |

- **Every session, past and live,** with context bars and usage limits as Claude Code reports
  them. Nothing is estimated; unknown is shown as unknown.
- **Search on every tab,** scoped to it: conversations on Now and Sessions, the whole
  whiteboard history on Chief, the days you typed those words on Heatmap, settings on Admin.
- **Sessions that survive.** They run in tmux; a boot service brings the standing ones back,
  each on its own conversation, after a reboot.
- **A terminal in the page,** and on a phone a plain conversation view with a reply box.
  Replies are typed only into an idle session, never into a permission prompt. Anything pasted
  (including mail between sessions) is marked as pasted, so it never reads as something you typed.
  A session can show you a picture (`nd show shot.png`) or hand you a document (`nd show plan.md`,
  `.txt` or `.pdf`): it appears in that conversation, with Copy and Download for documents, and is
  listed under the conversation's Files button and on the project's card. Audio and video
  (`nd show take.m4a`, `trailer.mp4`) play in the page; any other file (up to 500 MB) is a download.
  The Chief page's **Files** button lists everything every session has shared.
- **Questions come to you.** When a session stops at a permission prompt or a multiple-choice
  question, the question appears on its card and in its conversation view with a button per
  option, and your phone is told if it stays unanswered for 20 seconds. Auto mode's "Blocked"
  messages are answered from the card too. A question a session asks only in its own window, left
  unanswered for three minutes, is passed to the chief for your whiteboard.
- **The host screen.** When something only you can do happens in the browser the agents drive
  (a store sign-in, a two-factor code), open that desktop in the page and do it from your phone.
  Off until you turn it on; needs `x11vnc`; runs only while open, on no network port.
- **The Night Office.** Every running session is a lit window across the top of the page,
  glowing while it works with what it is doing right now, amber when it needs you, dark when
  idle. Starting a session switches a light on; the browser tab counts them too. Each project
  has its own 8-bit character (28 to choose from, picked at random; the pencil changes it).
- **Claude Code kept up to date.** One update a night, and sessions moved onto it without losing
  their conversation (optional, in Admin).
- **Not released yet.** The Chief page lists every project with finished code its release branch
  doesn't have yet, and how long it has waited. Docs-only changes are left off; each project's card shows them.
- **Seasons.** 8-bit scenes for the time of year, from Santa's sleigh to Halloween bats, or Shuffle through them
  all. Tap the sky to see which scene it is and keep the one you like. Star Wars, Star Trek and Battlestar Galactica
  themes too (pictures below).
- **A second agent, Grok Build** (optional): in projects whose card allows it, a Grok session works on its own branch
  in its own git worktree, on your Grok plan (or a weekly dollar cap if you pay per use). When it finishes, the session that asked gets a report
  Nightdesk builds from git, with the tests it ran, and reruns them before trusting it. You install and sign in to
  `grok` yourself. Design: [docs/SECOND-AGENT.md](docs/SECOND-AGENT.md).
- **An office.** Named agents with desks, grouped by workspace, and a message bus between
  sessions (`nd mail`).
- **Projects that move.** Move or rename a project's folder, then `nd projects NAME --move NEWPATH` and its note,
  workspace, sessions and history follow. `--workspace WS` files it from the command line.
- **Sessions you can rename.** `nd session SESSION --rename NAME` gives a session a clearer name, and `--detach` turns
  a worker the chief started into an ordinary session of its project.
- **The whiteboard first.** The page opens on it (on Now until there is a chief or a line on it), because the question is "what needs me right now". Each
  decision says how long it has waited, oldest first, and one whose session has stopped (idle, or at a question)
  says so. LATER brings an item back by itself in an hour, tomorrow morning or in a week.
- **A chief of staff** that keeps the whiteboard: Waiting on you (YES, NO, LATER, CHAT), You said
  you'd do (your own to-dos, with DONE), Waiting on others (who, since when, "chase?" after a few days), In
  process, Done (today, or any span of days, filtered by project), sticky notes. Fold any section you don't need;
  it stays folded on every device. Follow-ups name the
  line they follow. Presses are recorded by the page; the chief must verify them, so a session
  cannot forge your answer.
- **Nothing gets lost.** Mail that expects an answer is an open loop until the session answers;
  if it finishes, stops, or goes quiet instead, the chief is told.
- **Decision registers.** For projects using govkit, the open decisions and owner actions in each
  repository's register issue, with CHAT, Decide and Done. The project's own session records the
  answer on GitHub; Nightdesk only reads it.
- **A clock.** Routines with health, a night shift for queued work under a budget (no pushes,
  no deploys), a morning report, checkpoints that hand off and compact a full session, and an
  autopilot that wakes the chief only when something changed.
- **Notifications** to your phone (web push, installable as a Home Screen app) or ntfy, with
  quiet hours. Private workspaces show only their name.
- **A morning brief:** a weekday TL;DR of news on topics you choose, as a sticky note.
- **Plugins** from a session's window: suggested ones (govkit, for repo governance), what is
  installed with on/off, and a search of the marketplaces' catalogs. Claude Code does the
  installing; a new plugin loads into an idle session with one click.
- **Quick chat** with a small model and no tools, for questions that should not cost the
  chief's context. Themes, motion settings, and a celebration at inbox zero.

<details>
<summary><b>Seasons and themes</b>: Christmas, Star Wars, Star Trek, Battlestar Galactica, with pictures</summary>

![Christmas in the Night Office](docs/screenshots/seasons.png)

- **A Star Wars theme and season**: a TIE chasing an X-wing, the Death Star,
  and Luke and Vader dueling in front of the office every May 4.

  ![May the Fourth in the Night Office](docs/screenshots/starwars.png)

- **A Star Trek theme and season**: the original Enterprise trading torpedoes and
  phasers with a Bird-of-Prey, another decloaking, the Next Generation Enterprise going to warp, Deep Space Nine,
  away teams from three eras beaming in somewhere new, advancing with phasers firing at aliens, tribbles that multiply through the day, the starship panels'
  colours, and red alert for anything waiting on you. Every September 8, or any day in Admin, Look.

  ![September 8 in the Night Office](docs/screenshots/startrek.png)

- **A Battlestar Galactica theme and season**: the battlestar jumping in under a flak
  barrage and jumping away, a Viper on a Raider's tail, Raiders swarming, a Raptor jumping, the ragtag fleet, a
  basestar over the name, Centurions marching with their red eyes sweeping, pilots off to the hangar deck, Marines
  holding a corridor, a DRADIS sweep, and action stations for anything waiting on you. Every September 17, or any
  day in Admin, Look.

  ![September 17 in the Night Office](docs/screenshots/galactica.png)

</details>

## Where things live

| What | Where |
|---|---|
| Code | this repository |
| Settings and the passphrase hash | `~/.config/nightdesk/` |
| Database, inbox, logs, backups | `~/.local/share/nightdesk/` |

Nothing personal is stored in the repository.

## Commands

| Command | What it does |
|---|---|
| `nd serve` | run the server |
| `nd passwd` | set the passphrase and sign out every browser |
| `nd hooks install`, `uninstall`, `status` | manage the Claude Code hooks |
| `nd standing add`, `rm`, `list`, `up` | sessions brought back after a reboot |
| `nd adopt <name>` | move a session running elsewhere into Nightdesk's tmux |
| `nd workspace list`, `add`, `assign` | group project folders into workspaces |
| `nd live`, `nd read <name>` | what is running; the last turns of a session |
| `nd mail send --to <name> [--item N] [--fyi] "..."`, `nd mail log` | message a session (about board item N; `--fyi`: no answer expected); read the log |
| `nd launch --name N --cwd DIR "prompt"` | start a session (from inside one: a worker) |
| `nd agents list`, `nd agents install chief` | named agents from the templates |
| `nd handoff --to grok "TASK"`, `nd report --tests "CMD"`, `nd review PR [--by grok [--deep] \| --code-review]`, `nd reviewers [on\|off]`, `nd verify pass\|fail "SAW"`, `nd reviewed PR --findings N "…"`, `nd checks PR [--start] [--sensitive] [--project NAME]`, `nd worktrees [prune --item N]`, `nd failover SESSION --to grok --item N` | a second agent: hand it a task (its report comes back), run tests so the report can show them, queue a review of a PR for the Reviewer desk (Claude's /code-review) or the Grok Reviewer desk (read-only, mailed; diff-only unless --deep, within the monthly budget and per-review cap in Admin, Agents), and call those desks in; record a verify run or a review on a commit, see what is recorded on a PR's head against rule 9 (one review by an agent other than its author; a second only for sign-in, security, permissions or data migrations, `--sensitive`), or start the reviews it lacks; list old worktrees Nightdesk made and, after the owner's YES, remove them; after the owner's YES on item N, continue a session stuck at Claude's limit |
| `nd launch ... --allow-rewrite N` | a session that may rewrite history or force-push, only on the owner's YES on board item N |
| `nd desk chief`, `nd desk chief --install` | call a named agent to its desk; `--install` adds the chief from its template first |
| `nd screen env` | the host screen's display, so a sign-in a session starts opens where you can watch it |
| `nd board show`, `nd board ask "..." --recommend ... --why ... [--follows N] [--screen] [--yours]`, `nd board todo\|note\|done "..."`, `nd board waiting "..." --on WHO [--chase DAYS]` | read and write the whiteboard (from a project session, `ask` names that session) |
| `nd press verify N` | the board's record of what the owner pressed on item N |
| `nd night add --cwd DIR "task"`, `nd night report` | queue work for tonight; read what ran |
| `nd switch night auto\|on\|off`, `nd switch afk\|autopilot on\|off` | the NIGHT, AFK and autopilot switches |
| `nd rules` | the triage rules you have agreed |
| `nd sessions --q WORDS` | find sessions |
| `nd env capture` | save this shell's PATH for the services |
| `nd routines` | routines and their health |
| `nd status` | list live sessions in the terminal |
| `nd import` | import transcripts now |
| `nd doctor` | check the installation |

## Credit

Nightdesk is inspired by the "NUMA board" built by the creator of
[Ai Field Notes](https://cafe655.com/ai-field-notes/ai-session-manager-builder), and by the
build guide he published for it. That guide records what works and what goes wrong when you
manage many agent sessions, and Nightdesk owes its core principle to it. The code, names and
documentation here are written from scratch, for a different shape: a server you reach from a
browser, with sessions in tmux.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The design is in [SPEC.md](SPEC.md), the runbook for
working on it (including with Claude Code) in [CLAUDE.md](CLAUDE.md), and what has been proven,
and how, in [WORKLOG.md](WORKLOG.md).

Pull requests run the Linux tests and the doc check. The macOS tests and a real install on a Mac (`smoke-macos`)
run once a night on `dev` and by hand (`gh workflow run mac.yml --ref BRANCH`); a change to install, launch or
anything Mac-specific gets them by hand too. Releases do not wait for them: a Mac failure is fixed in the next release.

## Licence

MIT. See [LICENSE](LICENSE).

The bundled fonts in `web/static/fonts/` are Barlow Condensed, JetBrains Mono and Caveat, each under the
SIL Open Font License 1.1. The terminal in `web/static/vendor/xterm/` is xterm.js, under the MIT
licence. Their licence texts sit beside the files.
