# Security

Nightdesk can type into your Claude Code sessions, start new ones, end them, and open a
terminal in the browser. Whoever can sign in to the page can do what those sessions can do on
your machine. Treat access to it like SSH access.

## How it is meant to be run

- It listens on 127.0.0.1 only, and refuses any other address.
- Reach it from other devices through a private network you control, such as
  `tailscale serve`. **Never expose it to the public internet**, not even behind a password.
- Only host names you allow reach it: localhost, IP addresses, and `*.ts.net` by default (set
  `[server] allowed_hosts` for others). This stops DNS rebinding.
- Sign-in is a passphrase (stored as a scrypt hash in `~/.config/nightdesk/`, owner-only) and a
  session cookie. Guesses are rate limited, one at a time. Requests that change anything must come
  from the page's own origin, and the terminal WebSocket checks the cookie and the origin.
- The Claude Code hooks use only the Python standard library, never talk to the server, and
  cannot block a session.
- Stored Claude credentials are never read or written. Usage figures come from Claude Code's
  own status line.
- Sessions cannot press whiteboard buttons for you: only the signed-in page records a press, and
  the chief is told to verify each one with `nd press verify`.
- Answering a session's question from the page sends only keys from a fixed list, and only while its screen still
  shows the exact question you saw. "Trust this folder?" is answered only by its two buttons, which move to the
  chosen line before Enter; trusting a folder lets Claude Code run its settings and hooks.
- Night work runs with push, deploy and cloud commands blocked (a guard, not a sandbox).
- Notifications carry a summary and a link, never a session's content. Mark a workspace private
  and they carry only its name. Web push is sent only to the browsers' push services.
- The web push key lives in `~/.local/share/nightdesk/push/`, readable only by you.
- The host screen (off until you turn it on in Admin) shows the desktop the agents' browser runs
  on, with mouse and keyboard, to anyone signed in. It is the same level of access as the
  terminal. It runs x11vnc only while a viewer is open, with no TCP port (a unix socket in an
  owner-only folder; Nightdesk stops it if it ever finds a listening port), no clipboard sharing,
  and the same cookie and origin checks as the terminal. Signing out, or turning it off, closes it.

- The health monitor's outbox (`~/.local/share/nightdesk/monitor/outbox/`) is mailed only to the
  Support desk, framed as a script's findings. Anything running as your user can write there, as it
  can type into your sessions anyway; Nightdesk refuses the folder if anyone else can write it.
- Pictures a session shows you (`nd show`) are PNG or JPEG only, checked by their bytes, and
  served only to the signed-in page, by row number, with their exact type and `nosniff`. Documents
  (`nd show` of .md, .txt or .pdf) are served the same way: text as `text/plain` and drawn by the
  page as text, a PDF only as a download, and one with anything key-shaped in it is refused. Files
  you attach are never served back; they are written to disk as they arrive (up to 500 MB, keeping 2 GB of the
  disk free), behind the same sign-in and same-origin checks. Audio, video and other files (`nd show`, table `media`, up to 500 MB) are
  copied in by the hash of their bytes, served by row number from `/api/media/{id}` after their hash is checked
  again (once per file change), with `nosniff` and a `default-src 'none'; sandbox` policy. Audio and video play
  inline; anything else is only ever an attachment, and is refused if anything key-shaped is in it.

Which agent sees a project's code is your choice, per project. Claude Code is always allowed; any other agent CLI
(Grok Build, once Nightdesk runs it) works in a project only after you allow it on that project's card, which says
that the project's code, and anything its sessions read there, goes to that agent's maker. Only the signed-in page
writes that setting (`/api/projects/agents`, same origin); no command or mail can. Nightdesk excludes no project by
itself: keeping sensitive data out of a project you share with a second vendor is up to you. Grok Build also runs
Claude Code's hooks by default; Nightdesk's hook ignores those runs (`GROK_HOOK_EVENT`), so they never appear as
Claude sessions. A Grok session runs only in an allowed project, on its own branch in its own git worktree, with the
permission mode and deny rules in config.toml (`[grok]`; by default it may not push, merge, release or change
remotes). On a plan it runs until the plan's own limit stops it; paying per use, within a weekly dollar cap only
you set. Nightdesk never reads Grok's credentials (`~/.grok/auth.json`) and
never signs it in; nothing is typed into its screen. Admin, Agents counts what Grok would pick up from Claude Code's settings (other
hooks, permission rules, skill folders) by kind only; nothing else in that file is read out or shown. Mail and handoff reports from it are framed as coming from that
session, never from you.

Each project has one primary agent (Claude Code unless you choose another on its card); every other agent there is a
guest, confined by rule to its own worktree and branch: no merges, resets, remote changes or service restarts. No
agent may rewrite history or force-push unless you approve it on the board. These rules are enforced through the
agents' own permission controls for sessions Nightdesk starts; docs/SECOND-AGENT.md lists plainly what they cannot
stop (commands hidden in scripts, sessions started elsewhere, anything your Unix user can do).

## What it does not protect against

- **Your sessions from each other, beyond the `nd` rules.** Every session runs as your Unix
  user, and the `nd` command reads and writes Nightdesk's database directly. Nightdesk's rules
  for sessions (no pressing your whiteboard buttons, no flipping NIGHT or AFK, night work only
  in its own folder, mail always labelled with its sender) hold for a session that uses `nd` as
  given. A session with a general shell can do whatever your user can, including editing the
  database. Workspaces group work; they do not isolate it.
- Anything a session itself is allowed to do. Nightdesk launches sessions with the permission
  mode you use; it does not sandbox them.
- Another user or process on the same machine with access to your account.
- A compromised device that is already signed in.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private vulnerability
reporting on this repository (Security, Report a vulnerability). Say what you found, how to
reproduce it, and what it lets someone do.
