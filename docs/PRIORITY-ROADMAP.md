# Nightdesk — Priority Roadmap

last checked 2026-12-30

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
  - **Every platform** (owner YES, item 178, 2026-12-12). Linux and macOS are done; macOS is proven nightly on dev (and by hand before a Mac-specific release) by the `smoke-macos` CI job. Windows through WSL2 is next and must be tried on a real install, which needs someone with a Windows PC. Plan: `docs/PLATFORMS.md`.
- **Tier 3 — later:**
  - A separate live install (its own checkout pinned to a release tag) so unreleased `dev` code never reaches the running Nightdesk. The owner chose to keep running from the working copy until most features are done; whiteboard item 57.
  - Adapters for other agent CLIs: Grok Build is built, all phases (`docs/SECOND-AGENT.md`, owner item 527).
  - **Model tiers and roles** (#187, owner item 647): Light, Normal, Hard and Premium per provider, picked at launch
    and switched on a live chat (PRs #189, #190); review settings and a per-project override follow.
  - **On hold: a Gemini adapter** (#188, parked by the owner, item 673). Google refuses Gemini CLI's Google sign-in for
    personal accounts ("no longer supported for Gemini Code Assist for individuals"). Routes if revived: an AI Studio
    API key, or a Google Cloud project with Vertex AI.
  - A reporter for sessions on other machines.

## Revision History

| Date | Session | Changes |
|------|---------|---------|
| 2026-12-10 | 1 | Roadmap scaffolded by govkit and filled from WORKLOG.md's open items. |
| 2026-12-11 | 2 | Weekly autonomy retro added to Tier 2; branch protection marked done. |
| 2026-12-12 | 3 | Every platform added to Tier 2 (item 178); step 1 in 0.1.26. |
| 2026-12-15 | 4 | Every platform: macOS done, WSL2 waits for a real Windows PC. |
| 2026-12-16 | 5 | Checked against 0.1.39-0.1.55: tiers unchanged (owner requests shipped as they came). |
| 2026-12-18 | 6 | Checked against 0.1.56-0.1.59: tiers unchanged (owner requests shipped as they came). |
| 2026-12-21 | 6 | Checked against 0.1.60-0.1.71: tiers unchanged (owner requests shipped as they came). |
| 2026-12-22 | 6 | Checked against 0.1.72-0.1.77: tiers unchanged (a reader's feedback on the first visit and the README shipped in 0.1.77). |
| 2026-12-22 | 6 | Checked against 0.1.78-0.1.79: tiers unchanged (the chief offered at install, item 521). |
| 2026-12-22 | 6 | A second agent designed (item 527); phase 0 built. Tiers unchanged. |
| 2026-12-22 | 6 | Grok phase 1 built (0.1.80). Tiers unchanged. |
| 2026-12-30 | 7 | Grok's phases all built; model tiers (#187) in progress; the Gemini adapter (#188) on hold (item 673). |
