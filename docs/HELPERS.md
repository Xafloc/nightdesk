# Helpers: letting someone else in (design, not built)

Status: proposal, 2026-12-13. Nothing here is built. Building any of it changes sign-in, so it is the
owner's decision (it is outside the chief's merge rule).

## The question

Nightdesk has one person in it: the owner. A solo developer may one day bring in a helper: a
contractor, a reviewer, a client watching their own project. How do they use the system without being
handed all of it?

## The fact that shapes everything

Every session runs as the owner's operating-system user, with the owner's Claude Code login, GitHub
token, SSH keys and files. Anyone who can type into a session, or open its terminal, can ask it for
any of those. So a page that shows a helper "only the Homelab workspace" and lets them reply there
limits mistakes, not intent. Real limits must come from the operating system or from the server
refusing to send data, never from the page hiding a button.

The Claude subscription is also one person's. A helper who drives sessions brings their own Claude
login.

## Three levels

| Level | A helper can | What makes it safe | Cost |
|---|---|---|---|
| 1. Viewer | Read, for the workspaces granted: the session list, transcripts (`nd read` equivalents), the Night Office, the Now page and the board lines filed there. Nothing else. | The server filters every read by workspace; the helper's sign-in can call no write endpoint at all. | Moderate |
| 2. Operator | Level 1, plus reply to sessions and answer their prompts in those workspaces. | Trust only. It is the owner's shell by another route. | Small after level 1 |
| 3. Own desk | Run sessions of their own, as a separate OS user (or container) with their own Claude login, seeing only the project folders shared with them. The owner sees those sessions on the board. | The operating system: file permissions, a separate home, separate credentials. | Large |

Always the owner's alone, at every level: pressing YES, Done or LATER on the whiteboard
(`board.press`), merge approvals, the chief and every role desk, the host screen, the in-page
terminal, Admin (settings, updates, plugins, notifications, quiet hours), launching and ending, and
anything in the decision registers. A helper's YES on "merge and deploy" would undo the approval
model.

## Who someone is: Tailscale, not Google or X

The page is already reached only through Tailscale (`tailscale serve`). Tailscale can share one
machine with another person's Tailscale account, and `tailscale serve` adds identity headers
(`Tailscale-User-Login`, `Tailscale-User-Name`) to each request from a signed-in tailnet user. So:

- No OAuth app, no client secret, no third party seeing each sign-in.
- Nightdesk keeps a short list in its database: login -> level -> workspaces. The owner edits it in
  Admin. Anyone not on the list gets the passphrase screen, as today.
- The owner keeps the passphrase (and may later skip it for their own Tailscale login).

To verify when building: that the headers are present for a user the machine is shared with (not
only for members of the owner's tailnet), and absent for tagged devices.

**Trap: trust the headers only from `tailscale serve`.** Nightdesk listens on 127.0.0.1:4747, and
any local process can connect there and invent a `Tailscale-User-Login` header. Today every local
process is the owner's anyway, so this costs nothing. At level 3 a helper's OS user is local too, so
before level 3 the server must listen on a Unix socket only the owner and `tailscaled` can open (or
`tailscale serve` must be the only way in), and the headers must be ignored on any other path.

## What the build would change

- `auth.py`: a second kind of session cookie, carrying the helper's login and level; the owner's
  stays as it is.
- `server.gate`: a helper's request is allowed only on a fixed list of read endpoints (an allowlist,
  not a denylist, so a new endpoint is closed to helpers until it is added on purpose), and the
  WebSockets (`ws_term`, the host screen) refuse every helper.
- `queries.ws_clause()` already filters every session list by workspace; a helper's request is
  forced to their granted workspaces, and role desks (`OFFICE_SQL`, which match every workspace) are
  left out for them.
- Board, mail, Now: lines carry a workspace only some of the time. A helper sees only lines filed to
  their workspaces; anything unfiled is the owner's.
- The actions log records who did what.
- Tests: every write endpoint refused for a helper (generated from the route list, so a new one
  cannot be missed), reads filtered, WebSockets refused, forged headers ignored off the serve path.

## Recommendation

1. Now: build nothing. A helper who joins soon gets GitHub access to the repository and runs Claude
   Code on their own machine. Their work arrives as pull requests, which the board already handles.
2. First build, when the owner wants it: level 1 (viewer, per workspace, Tailscale identity). It is
   genuinely safe, useful on its own (show a client their project), and level 2 and 3 build on it.
3. Level 2 only for someone the owner would hand their laptop to. Level 3 only when someone needs to
   run sessions here, and then designed properly with the socket change above.

## Open questions for the owner

- Who is the likely first helper: someone who watches and reviews (level 1), or someone who drives
  sessions (level 3)?
- Should a client viewer see transcripts, or only the board and the Night Office for their project?
  Transcripts may hold anything the sessions read.
