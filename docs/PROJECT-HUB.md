# Nightdesk — Project Hub

last checked 2026-12-10

> The single source of truth for architecture decisions, current state, and session-to-session context. `/govkit-session status` reads this file. Keep it current — a stale hub poisons the next session's context.
>
> Nightdesk keeps three older records alongside this hub, and they stay authoritative for their part:
> [`SPEC.md`](../SPEC.md) is the design, [`WORKLOG.md`](../WORKLOG.md) records what was verified and how,
> and [`CHANGELOG.md`](../CHANGELOG.md) lists releases. This hub summarises and links; it does not copy them.

## Current Status

- **Stage:** live. v0.1.0 public at github.com/Xafloc/nightdesk; used daily on one machine.
- **Health:** tests 156 passing (`unittest`), privacy check clean, CI (`test.yml`, Python 3.11 and 3.13) green on main.
- **Now:** govkit adopted (branch flow `dev` → `main`, trackers, doc-sync, release gate). Opt-in modules being set up.

## Key Decisions Log

> Record every architectural/product decision as `DEC-NNN` (next sequential number). Format: **Date · Decision · Why · Status**. Earlier decisions, made with the owner before govkit, are in SPEC.md section 17 ("Settled with the owner").

### DEC-001: Adopt govkit for repo governance
2026-12-10 · Initialise govkit (0.24.0) tailored to a Python repo: `dev` working branch, `main` protected by the pre-push hook, trackers, doc-sync mapped to our docs, the release gate running the Python tests and the privacy check through a dev-only `package.json`. Versioning skipped (the version lives in `pyproject.toml`). · The repo is public; changes should reach `main` through reviewed pull requests. · Accepted.

### DEC-002: Commit messages carry Co-Authored-By only
2026-12-10 · No `Claude-Session:` links in commit messages; they were stripped from history before publishing. · The link text would be public. · Accepted.

## Session Handoff

> One entry per working session (most recent first): what shipped, test/build state, and the next step. Keeps continuity across sessions.

### Session 1 — 2026-12-10 — Phases 1 to 7, release, and govkit
- Shipped: all seven phases of SPEC.md section 13; security review fixes; v0.1.0 published; questions and auto-mode blocks surface on the page; the Plugins window; govkit initialised. Details in WORKLOG.md.
- State: 156 tests pass; CI green on main; `dev` created and carries the govkit setup.
- Next: open the first `dev` → `main` pull request (it also carries two local commits not yet on GitHub); `npm i -D tsx` so the release gate runs; finish the opt-in modules.
