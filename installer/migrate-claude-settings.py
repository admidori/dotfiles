#!/usr/bin/env python3
"""One-time safe migration utility for Claude Code settings.

Merges WorktreeCreate/WorktreeRemove hook definitions or outbound command approval
ask rules from the tracked dotfiles template into an existing ~/.claude/settings.json
copy-once file.
"""

import argparse
from datetime import datetime, timezone
import difflib
import json
import os
import stat
import sys
import tempfile
from typing import Any, List, Tuple


def show_diff(existing_val: Any, template_val: Any) -> None:
    s_exist = (json.dumps(existing_val, indent=2) + "\n").splitlines(keepends=True)
    s_tmpl = (json.dumps(template_val, indent=2) + "\n").splitlines(keepends=True)
    diff = list(difflib.unified_diff(s_exist, s_tmpl, fromfile="existing", tofile="template"))
    if diff:
        sys.stderr.write("".join(diff))


def write_sibling(dir_path: str, prefix: str, suffix: str, data: bytes, mode: int) -> Tuple[int, str]:
    fd, path = tempfile.mkstemp(dir=dir_path, prefix=prefix, suffix=suffix)
    try:
        os.fchmod(fd, stat.S_IMODE(mode))
        with open(fd, "wb", closefd=False) as f:
            f.write(data)
            f.flush()
            os.fsync(fd)
    except Exception:
        os.close(fd)
        if os.path.exists(path):
            os.unlink(path)
        raise
    return fd, path


def atomic_commit(
    target: str,
    orig_bytes: bytes,
    orig_stat: os.stat_result,
    new_bytes: bytes,
    backup_tag: str,
) -> str:
    target_dir = os.path.dirname(target)
    fd_stage, stage_path = write_sibling(target_dir, ".settings.json.tmp.", "", new_bytes, orig_stat.st_mode)
    os.close(fd_stage)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    try:
        fd_bak, backup_path = write_sibling(
            target_dir, f"settings.json.{backup_tag}.{timestamp}.", ".bak", orig_bytes, orig_stat.st_mode
        )
        os.close(fd_bak)
    except Exception:
        if os.path.exists(stage_path):
            os.unlink(stage_path)
        raise

    try:
        if os.path.islink(target):
            raise RuntimeError(f"Target settings file became a symlink: {target}")
        cur = os.stat(target)
        if (
            cur.st_ino != orig_stat.st_ino
            or cur.st_dev != orig_stat.st_dev
            or cur.st_size != orig_stat.st_size
            or cur.st_mtime_ns != orig_stat.st_mtime_ns
        ):
            raise RuntimeError(f"Target settings file was modified during staging: {target}")
        with open(target, "rb") as f:
            if f.read() != orig_bytes:
                raise RuntimeError(f"Target settings content changed during staging: {target}")
        os.replace(stage_path, target)
    except Exception:
        if os.path.exists(stage_path):
            os.unlink(stage_path)
        raise

    return backup_path


def load_target_for_migration(settings_path: str) -> Tuple[str, bytes, os.stat_result, dict]:
    target = os.path.abspath(os.path.expanduser(settings_path))
    if os.path.islink(target):
        raise ValueError(f"Target settings file '{target}' is a symlink (symlink replacement prohibited)")
    if not os.path.isfile(target):
        raise ValueError(f"Target settings file does not exist or is not regular: {target}")

    orig_stat = os.stat(target)
    with open(target, "rb") as f:
        orig_bytes = f.read()

    try:
        data = json.loads(orig_bytes.decode("utf-8"))
    except ValueError as exc:
        raise ValueError(f"Malformed JSON in settings file: {target}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Settings root is not a JSON object: {target}")

    return target, orig_bytes, orig_stat, data


def migrate_hooks(settings_path: str, template_path: str, dry_run: bool = False) -> int:
    if not os.path.isfile(template_path):
        raise RuntimeError(f"Tracked template file not found: {template_path}")
    with open(template_path, "r", encoding="utf-8") as f:
        tmpl_data = json.load(f)

    tmpl_hooks = tmpl_data.get("hooks", {})
    tmpl_create = tmpl_hooks.get("WorktreeCreate")
    tmpl_remove = tmpl_hooks.get("WorktreeRemove")
    if tmpl_create is None or tmpl_remove is None:
        raise RuntimeError(f"Tracked template ({template_path}) is missing worktree hooks")

    target, orig_bytes, orig_stat, data = load_target_for_migration(settings_path)

    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"Settings 'hooks' is not a JSON object: {target}")

    has_create = "WorktreeCreate" in hooks
    has_remove = "WorktreeRemove" in hooks
    if has_create or has_remove:
        conflict = False
        for name, tmpl_val in (("WorktreeCreate", tmpl_create), ("WorktreeRemove", tmpl_remove)):
            if name in hooks:
                if hooks[name] == tmpl_val:
                    print(f"Notice: '{name}' hook already exists and matches template value.")
                else:
                    conflict = True
                    sys.stderr.write(f"Conflict: '{name}' hook already exists with differing configuration:\n")
                    show_diff(hooks[name], tmpl_val)
        print("No changes made to target settings file.")
        return 1 if conflict else 0

    hooks["WorktreeCreate"] = tmpl_create
    hooks["WorktreeRemove"] = tmpl_remove

    if dry_run:
        print(f"Dry run: WorktreeCreate and WorktreeRemove would be merged into {target}.")
        return 0

    new_bytes = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    backup_path = atomic_commit(target, orig_bytes, orig_stat, new_bytes, "pre-worktrees")

    print(f"Successfully migrated Claude settings: {target}")
    print(f"Original settings backed up to: {backup_path}")
    return 0


def is_rule_covered(rule: str, existing_rules: List[str]) -> bool:
    if rule in existing_rules:
        return True
    if rule.endswith(" *)"):
        return f"{rule[:-3]}:*)" in existing_rules
    return False


def migrate_outbound_approvals(settings_path: str, template_path: str, dry_run: bool = False) -> int:
    if not os.path.isfile(template_path):
        raise RuntimeError(f"Tracked template file not found: {template_path}")
    with open(template_path, "r", encoding="utf-8") as f:
        tmpl_data = json.load(f)

    tmpl_perms = tmpl_data.get("permissions") if isinstance(tmpl_data, dict) else None
    if not isinstance(tmpl_perms, dict):
        raise RuntimeError(f"Tracked template ({template_path}) is missing 'permissions' object")
    tmpl_ask = tmpl_perms.get("ask")
    if not isinstance(tmpl_ask, list) or not all(isinstance(rule, str) for rule in tmpl_ask):
        raise RuntimeError(f"Tracked template ({template_path}) is missing 'permissions.ask' list")

    tmpl_outbound = dict.fromkeys(rule for rule in tmpl_ask if rule.startswith("Bash("))
    if not tmpl_outbound:
        raise RuntimeError(f"Tracked template ({template_path}) has no outbound Bash ask rules")

    target, orig_bytes, orig_stat, data = load_target_for_migration(settings_path)

    perms = data.setdefault("permissions", {})
    if not isinstance(perms, dict):
        raise ValueError(f"Settings 'permissions' is not a JSON object: {target}")
    existing_ask = perms.setdefault("ask", [])
    if not isinstance(existing_ask, list):
        raise ValueError(f"Settings 'permissions.ask' is not a JSON list: {target}")
    if not all(isinstance(rule, str) for rule in existing_ask):
        raise ValueError(f"Settings 'permissions.ask' contains non-string elements: {target}")

    missing = [r for r in tmpl_outbound if not is_rule_covered(r, existing_ask)]

    if not missing:
        print(f"Notice: All {len(tmpl_outbound)} outbound approval rules already present in {target}.")
        print("No changes made to target settings file.")
        return 0

    if dry_run:
        print(f"Dry run: {len(missing)} outbound approval rule(s) would be appended to {target}.")
        return 0

    existing_ask.extend(missing)
    new_bytes = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    backup_path = atomic_commit(target, orig_bytes, orig_stat, new_bytes, "pre-outbound")

    print(f"Successfully migrated Claude settings ({len(missing)} outbound approval rule(s) added): {target}")
    print(f"Original settings backed up to: {backup_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate Claude Code settings to include worktree hooks or outbound approvals."
    )
    parser.add_argument(
        "--settings-file",
        "-s",
        default=os.path.expanduser("~/.claude/settings.json"),
        help="Path to Claude settings file (default: ~/.claude/settings.json)",
    )
    parser.add_argument(
        "--template-file",
        "-t",
        default=None,
        help="Path to tracked dotfiles template settings.json",
    )
    parser.add_argument(
        "--dry-run",
        "-n",
        action="store_true",
        help="Inspect migration without writing changes or creating backup",
    )
    parser.add_argument(
        "--outbound-approvals",
        action="store_true",
        help="Migrate outbound command approval ask rules from template into settings",
    )
    args = parser.parse_args()

    template = args.template_file
    if not template:
        repo_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        template = os.path.join(repo_root, "bin", "dotfiles", ".claude", "settings.json")

    try:
        if args.outbound_approvals:
            return migrate_outbound_approvals(args.settings_file, template, dry_run=args.dry_run)
        return migrate_hooks(args.settings_file, template, dry_run=args.dry_run)
    except (ValueError, RuntimeError, OSError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
