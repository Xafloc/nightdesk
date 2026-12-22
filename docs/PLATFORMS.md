# Platforms

Nightdesk runs on **Linux**, **macOS** (0.1.27), and **Windows through WSL2** (which is Linux). On
native Windows, `nd` and `install.sh` stop with a sentence saying so and what to do instead;
`nd doctor` still answers everywhere. The check lives in `nightdesk/platforms.py`.

The page itself works in any browser on any device.

## What differs by platform

| Part | Linux | macOS | Native Windows |
|---|---|---|---|
| Process proof (`procs.py`, the hook) | `/proc/<pid>/stat` start time, `/proc/sys/kernel/random/boot_id` | `sysctl kern.proc.pid` start time, `kern.bootsessionuuid`; Claude Code's `procStart` is `ps` text, matched to the second | use WSL2 |
| Sessions (`tmuxctl.py`, `term.py`) | tmux, a pty | tmux and pty work | none: use WSL2 |
| Boot service (`packaging/`) | systemd user units | launchd agents (`packaging/macos/`) | systemd inside WSL2 |
| Host screen (`screen.py`) | x11vnc on the X display | off (Linux only) | none |
| Claude Code version (`updates.py`) | `/proc/<pid>/exe` | `proc_pidpath` | WSL2 |

How the Mac version is tested: every test runs on GitHub's macOS machines (free for public
repositories) once a night on dev and by hand (`mac.yml`), not on every pull request, and the `smoke-macos` job installs for real, restarts through launchd with a session
running, and starts a real Claude Code session (with a dummy key: it never answers) to check that
Nightdesk proves its process.

Anything Nightdesk cannot prove on a platform is shown as unknown, never guessed. A process whose
identity cannot be proven is never ended.

## The plan

1. **The platform layer** (0.1.26). One module answers "can Nightdesk run here?", `nd` and the
   installer refuse other systems in plain words, `nd doctor` lists what this machine provides.
   Linux behaviour unchanged.
2. **Windows through WSL2.** A README section and an installer path that checks systemd is on in
   WSL2 (`/etc/wsl.conf`). Tried on a real WSL2 install before it is called supported.
3. **macOS** (0.1.27). Process proof from `sysctl` behind the same three functions in `procs.py`
   (start time, boot id, executable), launchd agents instead of systemd, the host screen off. It
   touches the proof that guards End, so it went to the owner, not the merge rule.
4. **CI on all three.** Linux and macOS done (0.1.27). Windows: the refusal only, until step 2.

## Why not Docker instead

Considered on 2026-12-12 and set aside by the owner. A container is Linux, so it would avoid the
macOS port, but the sessions would have to run inside it too: Nightdesk must own the processes it
proves and ends. The agents would then use the container's tools rather than the Mac's (no Xcode),
see only mounted folders (slower on a Mac), have no desktop for sign-ins, and could not adopt a
session started in a Mac terminal. Native support keeps Nightdesk managing the work people already
do on their own machine. A container may still come later as an optional "agent box".
