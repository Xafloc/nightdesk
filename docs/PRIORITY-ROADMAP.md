# Nightdesk — Priority Roadmap

last checked 2026-12-12

> What to work on next, and why. Start each session by reading this + `gh issue list`. This file captures the WHY and ORDER; GitHub Issues capture the WHAT and STATUS.

## Current Priority Tiers

> Sequence work by risk / value / readiness. Add issue numbers as you create them.

- **Tier 1 — now (risk/deadline-driven):**
  - Watch the real chief through a full day of autopilot wakes and open-loop messages (0.1.2): does it use `--item`, `--follows` and `--fyi`, and do loop alerts stay useful rather than noisy?
  - Owner action (register #1): protect `main` and the `v*` tags; set merge commits only. Done 2026-12-11 (rulesets).
- **Tier 2 — next (high-value, start-ready):**
  - **Weekly autonomy retro** (owner agreed 2026-12-11; build after rules 2 and wider 1 have run a week, ~2026-12-18). Nightdesk gathers the week for free: each question that reached the owner by project and kind (sign-in, merge, setup, production data, people), how long it waited, how often the recommendation was taken unchanged, repeated asks, what the rules handled. One gated chief wake a week (Monday morning) with that summary; the chief proposes at most three rule changes (adds or removals) as `rule` lines for the owner's YES. Nothing changes without a press.
  - Night shift and morning report against the real chief (tested with stand-ins only).
  - A history of the weekly usage reading, so past weeks show their allowance (SPEC section 16 lists what is out of scope).
  - **Every platform** (owner YES, item 178, 2026-12-12). Step 1, the platform layer and a plain refusal on other systems, is 0.1.26. Then Windows through WSL2 (tried on a real install), macOS (process proof from `sysctl`, launchd; goes to the owner because it touches the proof behind End), CI on all three. Plan: `docs/PLATFORMS.md`.
- **Tier 3 — later:**
  - A separate live install (its own checkout pinned to a release tag) so unreleased `dev` code never reaches the running Nightdesk. The owner chose to keep running from the working copy until most features are done; whiteboard item 57.
  - Adapters for other agent CLIs (the registry and boundary exist; only Claude Code is implemented).
  - A reporter for sessions on other machines.

## Revision History

| Date | Session | Changes |
|------|---------|---------|
| 2026-12-10 | 1 | Roadmap scaffolded by govkit and filled from WORKLOG.md's open items. |
| 2026-12-11 | 2 | Weekly autonomy retro added to Tier 2; branch protection marked done. |
| 2026-12-12 | 3 | Every platform added to Tier 2 (item 178); step 1 in 0.1.26. |
