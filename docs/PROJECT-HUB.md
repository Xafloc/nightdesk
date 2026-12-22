# Nightdesk — Project Hub

last checked 2026-12-22

> The single source of truth for architecture decisions, current state, and session-to-session context. `/govkit-session status` reads this file. Keep it current — a stale hub poisons the next session's context.
>
> Nightdesk keeps three older records alongside this hub, and they stay authoritative for their part:
> [`SPEC.md`](../SPEC.md) is the design, [`WORKLOG.md`](../WORKLOG.md) records what was verified and how,
> and [`CHANGELOG.md`](../CHANGELOG.md) lists releases. This hub summarises and links; it does not copy them.

## Current Status

- **Stage:** live. v0.1.54 released and deployed (Done on screen); 0.1.55 (answered asks leave In process) in review. Public at github.com/Xafloc/nightdesk; used daily on one machine.
- **Health:** tests 368 passing (`unittest`), privacy check clean, CI (`test.yml`, Linux, Python 3.11 and 3.13) and doc-sync on every PR; the macOS jobs (`mac.yml`) nightly on dev and by hand.
- **Now:** small owner requests as they come (themes, scene packs, dependency updates). Every platform: Linux and macOS done (macOS proven by the nightly `smoke-macos` CI job); WSL2 waits for someone with a real Windows PC. Plan in `docs/PLATFORMS.md`.

## Key Decisions Log

> Record every architectural/product decision as `DEC-NNN` (next sequential number). Format: **Date · Decision · Why · Status**. Earlier decisions, made with the owner before govkit, are in SPEC.md section 17 ("Settled with the owner").

### DEC-001: Adopt govkit for repo governance
2026-12-10 · Initialise govkit (0.24.0) tailored to a Python repo: `dev` working branch, `main` protected by the pre-push hook, trackers, doc-sync mapped to our docs, the release gate running the Python tests and the privacy check through a dev-only `package.json`. Versioning skipped (the version lives in `pyproject.toml`). · The repo is public; changes should reach `main` through reviewed pull requests. · Accepted.

### DEC-002: Commit messages carry Co-Authored-By only
2026-12-10 · No `Claude-Session:` links in commit messages; they were stripped from history before publishing. · The link text would be public. · Accepted.

### DEC-003: The chief approves routine Nightdesk merges
2026-12-11 · The owner delegated merge-and-deploy approval to the chief for routine changes: CI green, Nightdesk only, and not sign-in/cookies/security headers/press rights, the host screen, or data-rebuilding migrations; those still go to the owner. Agreed as a whiteboard rule (item 80) so the chief can verify it with `nd rules`. Every such release is posted as a Done line. · Why: approving routine merges was taking the owner's time. · Status: active; the owner agreed rule 1 (item 80) on 2026-12-11.

### DEC-004: Native support on every platform, not a Docker image
2026-12-12 · Nightdesk will run natively on Linux, Windows through WSL2 and macOS (plan: `docs/PLATFORMS.md`). Docker was considered and set aside: the sessions would have to live in the container, losing the Mac's own tools and folders, sign-ins on a desktop, and adopting sessions started outside. · The owner wants Nightdesk to manage the work people already do on their machine. · Accepted; a container may come later as an optional agent box.

## Session Handoff

> One entry per working session (most recent first): what shipped, test/build state, and the next step. Keeps continuity across sessions.

### Session 6 — 2026-12-21 — 0.1.59 to 0.1.83
- Shipped (0.1.60–0.1.67): single-question dialogs, the Falcon, `nd projects --move`, the folder-trust question, session rename and detach, the whiteboard first, Not released yet code only, the Star Trek theme and September 8 season (Skydance's permission, the second exception to the never-copied rule), the franchises as scenes (0.1.68), and the Battlestar Galactica theme and September 17 scene (0.1.69, NBC's permission, the third exception), and room on the street for 14-row sprites (0.1.70-0.1.71: the street is 32 px, its border counted).
- Shipped (0.1.59): the Star Wars theme and May 4 season (the owner's draft, redrawn: TIE chasing an X-wing, Death Star, stormtrooper, droid, Luke and Vader's duel), with Lucasfilm's permission recorded as the one exception to the never-copied rule; README screenshots retaken from the demo. Port 8443 kept on the tailnet beside 443 (owner's YES on 406).
- Shipped (0.1.72): the Mac tests nightly on dev and by hand, not on every PR (owner, item 470); `scripts/mac_gate.py` reports what the last Mac run has not covered (since rule 6, item 535, releases do not wait for Mac runs). The nightly run retries jobs GitHub never gave a Mac (0.1.73, `scripts/mac_retry.py`). A scene picked while shuffling shows until the next change, and shuffling carries on (0.1.74, item 490); the scene's name on the sky, Keep this one, and Now showing in Admin (0.1.75). A rule can replace another (0.1.76: rule 5 retires rule 4). A first visit opens on Now until there is a chief, and the README leads with the demo and the install (0.1.77, a reader's feedback). Every version has a GitHub Release entry (0.1.78, item 514). The installer offers the chief, and an empty Chief tab has Call the chief (0.1.79, item 521). A second agent is designed (`docs/SECOND-AGENT.md`, item 527); phase 0 (the hook guard and a per-project agent allow-list) is in 0.1.79; phase 1, Grok as a worker with handoff reports and a weekly budget, in 0.1.80.
- State: 530 tests pass.
- Next: the weekly autonomy retro; WSL2 still needs a real Windows PC.

### Session 5 — 2026-12-15 to 2026-12-17 — 0.1.39 to 0.1.58
- Shipped: CHAT on In process lines, the leak guard, project cards and their drafts, the /login fallback, documents and Files in `nd show`, Waiting on others, Done by date and project with folded sections, mail no longer held by a "Yes" in the scrollback (0.1.51), the Claude token as the fallback only so Remote Control works (0.1.52, 0.1.53), Done on screen (0.1.54), answered asks leaving In process (0.1.55), audio, video and any file through `nd show` (0.1.56), Not released yet listing code only (0.1.57), and attachments up to 500 MB streamed to disk (0.1.58). Details in WORKLOG.md and CHANGELOG.md.
- Decided, at the owner's word: the 0.1.49 history stays as it is (item 335); test data uses made-up names only.
- State: 389 tests pass; v0.1.57 tagged and deployed; every session on the stored sign-in.
- Next: the weekly autonomy retro around 2026-12-18; WSL2 still needs a real Windows PC.

### Session 4 — 2026-12-13 to 2026-12-15 — 0.1.27 to 0.1.38
- Shipped: macOS support, light themes with a grey masthead and window glass, the theme saved on the server, pull to reload in the installed app, the `shell` status read as idle, 25 original scene packs with shuffle and a takeover battle, and uvicorn 0.57 / idna 3.22 (0.1.37), and the long-lived Claude token (0.1.38). Details in WORKLOG.md and CHANGELOG.md.
- Decided against, at the owner's word: OAuth sign-in, and helper or team access (security cost too high for now).
- State: 279 tests pass; v0.1.36 tagged and deployed.
- Next: the owner's token sign-in, the /login fallback, CHAT on In process lines, then project cards; WSL2 needs a real Windows PC; the weekly autonomy retro around 2026-12-18.

### Session 3 — 2026-12-12 — 0.1.3 to 0.1.26
- Shipped: the whiteboard as panels, `nd show`, host-screen lines that settle, role-desk looks, the health monitor outbox, and the platform layer (0.1.26, in review). Details in WORKLOG.md and CHANGELOG.md.
- State: 260 tests pass; v0.1.25 tagged and deployed.
- Next: merge 0.1.26; step 2 of docs/PLATFORMS.md (WSL2) needs a real WSL2 install to try; the weekly autonomy retro around 2026-12-18.

### Session 2 — 2026-12-11 — Registers, open loops, 0.1.1 and 0.1.2
- Shipped: decision registers on the Chief page (0.1.1, PR #3); open loops (0.1.2, PR #4): mail from the chief and the owner's replies are watched until answered, the chief is told when a session finishes, stops or goes quiet, answered items show what happened next and follow-ups link back. Details in WORKLOG.md.
- State: 171 tests pass; CI green; v0.1.2 tagged on main and deployed; installed chief agent updated (old copy in the data folder's backups).
- Then: the host screen (0.1.3, on `dev`, PR to main awaiting the owner's yes): x11vnc per viewer on a unix socket, an RFB client in the page, Splashtop and the VM console untouched.
- Next: merge 0.1.3 and turn the host screen on in Admin; sign in for a mobile-app session through it; watch the chief through a day of loop alerts; owner to protect `main` and `v*` tags; `npm i -D tsx` so the release gate runs.

### Session 1 — 2026-12-10 — Phases 1 to 7, release, and govkit
- Shipped: all seven phases of SPEC.md section 13; security review fixes; v0.1.0 published; questions and auto-mode blocks surface on the page; the Plugins window; govkit initialised. Details in WORKLOG.md.
- State: 156 tests pass; CI green on main; `dev` created and carries the govkit setup.
- Next: open the first `dev` → `main` pull request (it also carries two local commits not yet on GitHub); `npm i -D tsx` so the release gate runs; finish the opt-in modules.
