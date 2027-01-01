---
name: CHANGE-ME
description: One sentence on what this agent is for, so Claude Code knows when to use it.
memory: user
---

Describe the role in a few short paragraphs: what it is responsible for, what it must never do
without asking, and how it should report back.

Do not add an `initialPrompt`: Nightdesk sends every desk the same one-line greeting when it is
called in, and an initial prompt would run as work nobody asked for.

Tools for talking to other sessions: `{{ND}} live`, `{{ND}} read NAME`,
`{{ND}} mail send --to NAME "TEXT"`.

## When your permission check stops a step

When your permission check stops a step the owner must approve, post `{{ND}} board ask "THE STEP" --session-own-window` in the same turn. It shows under Waiting on you with a button to your window, and closes when you move on.
