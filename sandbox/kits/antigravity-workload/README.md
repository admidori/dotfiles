# Antigravity Workload Kit (`sandbox/kits/antigravity-workload`)

Neutral Docker Sandbox workload for Antigravity (`agy`) execution based on `docker.io/sbx/shell-docker-image:latest`.

## Specification

- **Descriptor:** `antigravity-workload.yaml` (schema v3, `kind: workload`)
- **Base image:** `docker.io/sbx/shell-docker-image:latest`
- **Capabilities:**
  - `com.docker.sandbox/sbx@1`
- **Installed system utilities:** `python3`, `jq`, `util-linux` (`flock`, `setsid`), `coreutils` (`timeout`).
- **User & Workdir:** User `agent` (UID 1000), `WORKDIR /home/agent/workspace`.
- **Accidental host guard:** Root-owned `0644 /etc/agent-harness/docker-sandbox`.
- **Entrypoint:** `agy --dangerously-skip-permissions --settings '{"enableTerminalSandbox":false}'`

## Composition with `antigravity-mixin`

> [!IMPORTANT]
> The standalone workload image provides the base container OS, system tools, user environment, and entrypoint, but does **not** vendor or install `agy` itself.
>
> It must be composed with `sandbox/kits/antigravity-mixin`, which installs the official Antigravity CLI, provisions full-access settings, and configures proxy OAuth sentinels (`service: antigravity`) and network policy.

### Creating a Sandbox

For the first launch or when the kit requests new OAuth domains, follow the
[host approval steps](../../README.md#approve-the-kit-on-the-host) before
creating a detached task.

For task-scoped sandboxes, `sandbox/task.py create` automates provisioning, clone seeding, base commit resolution, branch initialization, and lifecycle tracking (see [`sandbox/task.md`](../../task.md)):

```bash
python3 sandbox/task.py create \
  --record /path/to/task.json \
  --task-id task-01 \
  --name dotfiles-agy-task-01 \
  --repo "$HOME/dotfiles" \
  --base HEAD \
  --branch task/feature-01 \
  --workload ./sandbox/kits/antigravity-workload \
  --mixin ./sandbox/kits/antigravity-mixin
```

#### Manual creation

Run the native `sbx` command in an interactive host terminal from the root of
the dotfiles checkout. Use an unused sandbox name and a normal Git checkout
with a `.git` directory as the workspace.

```bash
sbx create --name dotfiles-agy --cpus 2 --memory 4g --skills off --clone \
  --kit ./sandbox/kits/antigravity-mixin ./sandbox/kits/antigravity-workload "$HOME/dotfiles"
```

### Preflight TLS Check

After manual creation, start the sandbox without opening an agent session.
Run both checks in its private clone before starting Antigravity.

```bash
sbx run -d --name dotfiles-agy &&
  sbx exec dotfiles-agy python3 sandbox/kits/check_proxy_tls.py &&
  sbx exec dotfiles-agy python3 sandbox/kits/validate_credentials.py
```

Continue only if both checks pass.
