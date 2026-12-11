# Security

Nightdesk can type into your Claude Code sessions, start new ones, end them, and open a
terminal in the browser. Whoever can sign in to the page can do what those sessions can do on
your machine. Treat access to it like SSH access.

## How it is meant to be run

- It listens on 127.0.0.1 only, and refuses any other address.
- Reach it from other devices through a private network you control, such as
  `tailscale serve`. **Never expose it to the public internet**, not even behind a password.
- Sign-in is a passphrase (stored as a scrypt hash in `~/.config/nightdesk/`, owner-only) and a
  session cookie. Failed attempts are rate limited. Requests that change anything must come
  from the page's own origin, and the terminal WebSocket checks the cookie and the origin.
- The Claude Code hooks use only the Python standard library, never talk to the server, and
  cannot block a session.
- Stored Claude credentials are never read or written. Usage figures come from Claude Code's
  own status line.
- Sessions cannot press whiteboard buttons for you: only the signed-in page records a press, and
  the chief is told to verify each one with `nd press verify`.
- Night work runs with push, deploy and cloud commands blocked (a guard, not a sandbox).
- Notifications carry a summary and a link, never a session's content. Mark a workspace private
  and they carry only its name. Web push is sent only to the browsers' push services.
- The web push key lives in `~/.local/share/nightdesk/push/`, readable only by you.

## What it does not protect against

- Anything a session itself is allowed to do. Nightdesk launches sessions with the permission
  mode you use; it does not sandbox them.
- Another user or process on the same machine with access to your account.
- A compromised device that is already signed in.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private vulnerability
reporting on this repository (Security, Report a vulnerability). Say what you found, how to
reproduce it, and what it lets someone do.
