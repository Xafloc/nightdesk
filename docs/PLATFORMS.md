# Platforms

Nightdesk runs on **Linux**, including **Windows through WSL2** (which is Linux). On macOS and on
native Windows, `nd` and `install.sh` stop with a sentence saying so and what to do instead;
`nd doctor` still answers everywhere. The check lives in `nightdesk/platforms.py`.

The page itself works in any browser on any device. Only the machine that runs the sessions has
to be Linux.

## What is Linux-specific today

| Part | Uses | On macOS | On native Windows |
|---|---|---|---|
| Process proof (`procs.py`, the hook) | `/proc/<pid>/stat` start time, `/proc/sys/kernel/random/boot_id` | `sysctl kern.proc.pid` start time, `kern.boottime` | none needed: use WSL2 |
| Sessions (`tmuxctl.py`, `term.py`) | tmux, a pty | tmux and pty work | none: use WSL2 |
| Boot service (`packaging/`) | systemd user units | a launchd agent | systemd inside WSL2 |
| Host screen (`screen.py`) | x11vnc on the X display | macOS Screen Sharing or none | none |
| Claude Code version (`updates.py`) | `/proc/<pid>/exe` | `proc_pidpath` | WSL2 |

Anything Nightdesk cannot prove on a platform is shown as unknown, never guessed. A process whose
identity cannot be proven is never ended.

## The plan

1. **The platform layer** (0.1.26). One module answers "can Nightdesk run here?", `nd` and the
   installer refuse other systems in plain words, `nd doctor` lists what this machine provides.
   Linux behaviour unchanged.
2. **Windows through WSL2.** A README section and an installer path that checks systemd is on in
   WSL2 (`/etc/wsl.conf`). Tried on a real WSL2 install before it is called supported.
3. **macOS.** Process proof from `sysctl` behind the same three functions in `procs.py` (start
   time, boot id, executable), a launchd agent instead of systemd, the host screen off. This
   touches the proof that guards End, so it goes to the owner, not the merge rule.
4. **CI on all three.** The tests on `ubuntu-latest`, `macos-latest`, and Windows (WSL2 tests
   where Actions allows, otherwise the refusal only).

## Why not Docker instead

Considered on 2026-12-12 and set aside by the owner. A container is Linux, so it would avoid the
macOS port, but the sessions would have to run inside it too: Nightdesk must own the processes it
proves and ends. The agents would then use the container's tools rather than the Mac's (no Xcode),
see only mounted folders (slower on a Mac), have no desktop for sign-ins, and could not adopt a
session started in a Mac terminal. Native support keeps Nightdesk managing the work people already
do on their own machine. A container may still come later as an optional "agent box".
