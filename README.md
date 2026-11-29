# admidori/dotfiles  
## Basic installation  
```
sh -c "$(curl -fsSL https://raw.githubusercontent.com/admidori/dotfiles/master/installer/installer.sh)"
```

## Manual installation  
```
git clone https://github.com/admidori/dotfiles.git
cd dotfiles
make install
```  

## Requirements software
- bash
- GNU make
- git
- curl

## AI Sandbox Environments
Task-scoped Docker Sandbox (v3) kits and lifecycle management for isolated AI development and sequential delegation live under [`sandbox/`](sandbox/). See [`sandbox/README.md`](sandbox/README.md) for architecture and workflows, [`sandbox/task.md`](sandbox/task.md) for sandbox lifecycle CLI, and [`sandbox/submit.md`](sandbox/submit.md) for submission and multi-task PR assembly CLI.

## Running the tests
The installer can be exercised on a clean Debian system without touching your
machine, using Docker:
```
make test
```
This builds the image from `Dockerfile` and runs `installer/test.sh`, which
performs a full `make install` and verifies the symlinks and oh-my-zsh setup.

## WSL keyring unlock with 1Password
After linking the dotfiles, run `keyring-unlock` in your WSL zsh session before
using tools that need the login keyring. The Windows 1Password app must have
CLI integration enabled. The configured field
`op://Credentials/WSL Keyring/password` must contain the existing GNOME login
keyring password, not a newly generated password.

The command reads the field only when the keyring is locked, so Windows Hello
may request approval. It uses the existing daemon's control socket; it does
not launch or replace a keyring daemon, create a keyring, or print/store the
password. D-Bus may start its registered Secret Service provider on demand.
Run it as your normal WSL user, without sudo.

This is a host-side command. Do not copy the password or the host control
socket into an AI sandbox. 1Password locking does not re-lock an already
unlocked GNOME keyring. OAuth tokens remain in the GNOME keyring.

The helper requires Python 3, busctl, GNOME Keyring, and the Windows CLI.
The control protocol is GNOME-specific, rather than the portable Secret
Service API. The control socket must be owned by the user, and the connecting
peer process must either match the Secret Service daemon PID directly or match
the user systemd manager when systemd socket activation is in use (requiring
active `gnome-keyring-daemon.socket` and `.service` units, matching socket
listen path, service triggers, and service main PID). Missing keyrings,
mismatched daemon/socket ownership, denied passwords, and timeouts cause
failure instead of a plaintext fallback.
The command and its optional reference/executable overrides can also be used
directly:

```sh
/usr/bin/python3 -I ~/.keyring/unlock.py --help
python3 -I installer/test-keyring-unlock.py
```

## Outbound command approvals

Codex CLI and Claude Code can ask for human approval in Auto mode before running
direct Git pushes, GitHub write commands, SSH connections, and file transfers.
The [Codex policy](system/etc/codex/requirements.toml) lists the covered prefixes.
Every `gh api` call, SSH or transfer invocation, and local `rsync` matches.
Read commands such as `gh pr view` and downloads with `curl` or `wget` fall
outside this policy.

### Codex CLI on Linux and WSL

Run this from the dotfiles checkout to install the managed policy.

```sh
make install-codex-policy
```

The target uses sudo to place a root-owned copy at
`/etc/codex/requirements.toml` with mode `0644`. An identical file needs no
update. For a different readable file, the command shows a diff and stops.
Review and merge the rules into an existing policy with `sudoedit`. A new interactive
`codex --approve-for-me` session loads the installed policy.

### Claude Code

New installs seed the rules from the settings template. For an existing
`~/.claude/settings.json`, preview and then apply the additive migration.

```sh
python3 installer/migrate-claude-settings.py --outbound-approvals --dry-run
python3 installer/migrate-claude-settings.py --outbound-approvals
```

The migration adds missing entries to `permissions.ask` and saves an original
copy as `settings.json.pre-outbound.*.bak` alongside the settings file. Reruns
with all rules present leave the file alone. Existing deny rules take priority.

### Check the prompts

In a new Auto session, ask the agent to run `git push -h`,
`gh pr create --help`, or `ssh -V` to see whether it requests approval.
These commands print help or version information locally. Use `git status` as
a read-only control. The rules match direct command prefixes. Use the target
worktree as the working directory for `git push`. A spelling such as
`git -C <dir> push`, a shell alias, or a wrapper can fall outside the match.
GitHub connectors use their own permissions.

# License
MIT (c) 2024–2026 [@admidori](https://github.com/admidori)  
And Thanks to all giants. I'm just standing on their shoulders.  
