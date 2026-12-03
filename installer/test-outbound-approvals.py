#!/usr/bin/env python3
"""Offline unit and integration tests for outbound command approvals.

Tests cover:
- Policy parity between system/etc/codex/requirements.toml and bin/dotfiles/.claude/settings.json
- Direct command prefix matching (positive mutating vs negative read-only/excluded commands)
- Claude Code settings migration (--outbound-approvals, idempotency, :* equivalent rules, dry-run,
  malformed refusal, symlink refusal, backup preservation)
- Codex policy installer (install-codex-policy.sh: fresh install, directory creation, identical no-op,
  differing conflict diff, symlink refusal, nonregular refusal)
"""

import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

import tomllib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CODEX_POLICY_FILE = os.path.join(REPO_ROOT, "system", "etc", "codex", "requirements.toml")
CLAUDE_SETTINGS_FILE = os.path.join(REPO_ROOT, "bin", "dotfiles", ".claude", "settings.json")
MIGRATE_SCRIPT = os.path.join(REPO_ROOT, "installer", "migrate-claude-settings.py")
INSTALLER_SCRIPT = os.path.join(REPO_ROOT, "installer", "install-codex-policy.sh")


def run_cmd(args, cwd=None, input_text=None, env=None, check=False) -> subprocess.CompletedProcess:
    full_env = os.environ.copy()
    full_env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        full_env.update(env)
    res = subprocess.run(
        args,
        cwd=cwd,
        input=input_text,
        text=True,
        capture_output=True,
        env=full_env,
    )
    if check and res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, args, output=res.stdout, stderr=res.stderr)
    return res


def extract_codex_prefixes(policy_path: str):
    with open(policy_path, "rb") as f:
        data = tomllib.load(f)

    rules = data.get("rules", {}).get("prefix_rules", [])
    prefixes = set()
    for r in rules:
        if r.get("decision") != "prompt-user":
            continue
        token_lists = []
        for item in r.get("pattern", []):
            if "token" in item:
                token_lists.append([item["token"]])
            elif "any_of" in item:
                token_lists.append(item["any_of"])
            else:
                raise ValueError(f"Unknown pattern item: {item}")
        for combo in itertools.product(*token_lists):
            prefixes.add(tuple(combo))
    return prefixes


def extract_claude_outbound_rules(settings_path: str):
    with open(settings_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    ask_rules = data.get("permissions", {}).get("ask", [])
    outbound = set()
    for rule in ask_rules:
        if not (isinstance(rule, str) and rule.startswith("Bash(")):
            continue
        m = re.match(r"^Bash\((.+)\s+\*\)$", rule)
        if m:
            tokens = tuple(m.group(1).split())
            outbound.add(tokens)
    return outbound


class TestPolicyParity(unittest.TestCase):
    def test_codex_claude_policy_parity(self):
        """Verify 100% parity between Codex prefix_rules and Claude permissions.ask."""
        codex_prefixes = extract_codex_prefixes(CODEX_POLICY_FILE)
        claude_prefixes = extract_claude_outbound_rules(CLAUDE_SETTINGS_FILE)

        self.assertGreater(len(codex_prefixes), 0)
        self.assertEqual(
            codex_prefixes,
            claude_prefixes,
            f"Policy mismatch:\nIn Codex only: {codex_prefixes - claude_prefixes}\nIn Claude only: {claude_prefixes - codex_prefixes}",
        )

    def test_minimum_required_commands_present(self):
        """Ensure all command families from the brief are present in the policies."""
        codex_prefixes = extract_codex_prefixes(CODEX_POLICY_FILE)

        # Git
        self.assertIn(("git", "push"), codex_prefixes)
        self.assertIn(("git", "lfs", "push"), codex_prefixes)
        self.assertIn(("git", "send-email"), codex_prefixes)

        # SSH and transfer
        for tool in ["ssh", "ssh.exe", "scp", "scp.exe", "sftp", "sftp.exe", "ssh-copy-id", "rsync"]:
            self.assertIn((tool,), codex_prefixes)

        # gh api
        self.assertIn(("gh", "api"), codex_prefixes)

        # gh pr
        for sub in [
            "create", "new", "edit", "comment", "review", "merge",
            "ready", "update-branch", "revert", "close", "reopen", "lock", "unlock"
        ]:
            self.assertIn(("gh", "pr", sub), codex_prefixes)

        # gh issue
        for sub in [
            "create", "new", "edit", "comment", "close", "reopen",
            "delete", "develop", "lock", "unlock", "pin", "unpin", "transfer"
        ]:
            self.assertIn(("gh", "issue", sub), codex_prefixes)
        for art_sub in ["create", "new", "delete", "edit"]:
            self.assertIn(("gh", "issue", "artifact", art_sub), codex_prefixes)

        # gh repo
        for sub in ["create", "new", "edit", "fork", "delete", "archive", "unarchive", "rename", "sync"]:
            self.assertIn(("gh", "repo", sub), codex_prefixes)
        self.assertIn(("gh", "repo", "deploy-key", "add"), codex_prefixes)
        self.assertIn(("gh", "repo", "deploy-key", "delete"), codex_prefixes)
        self.assertIn(("gh", "repo", "autolink", "create"), codex_prefixes)
        self.assertIn(("gh", "repo", "autolink", "new"), codex_prefixes)
        self.assertIn(("gh", "repo", "autolink", "delete"), codex_prefixes)

        # gh release
        for sub in ["create", "new", "edit", "delete", "upload", "delete-asset"]:
            self.assertIn(("gh", "release", sub), codex_prefixes)

        # gh workflow & run & cache
        for sub in ["run", "enable", "disable"]:
            self.assertIn(("gh", "workflow", sub), codex_prefixes)
        for sub in ["rerun", "cancel", "delete"]:
            self.assertIn(("gh", "run", sub), codex_prefixes)
        self.assertIn(("gh", "cache", "delete"), codex_prefixes)

        # gh label, secret, variable, gist
        for sub in ["create", "edit", "delete", "clone"]:
            self.assertIn(("gh", "label", sub), codex_prefixes)
        for sub in ["set", "delete", "remove"]:
            self.assertIn(("gh", "secret", sub), codex_prefixes)
            self.assertIn(("gh", "variable", sub), codex_prefixes)
        for sub in ["create", "new", "edit", "delete"]:
            self.assertIn(("gh", "gist", sub), codex_prefixes)

        # gh project & discussion & keys
        for sub in [
            "create", "copy", "edit", "close", "delete", "link", "unlink",
            "field-create", "field-delete", "item-add", "item-archive",
            "item-create", "item-delete", "item-edit"
        ]:
            self.assertIn(("gh", "project", sub), codex_prefixes)
        for sub in ["create", "edit", "comment"]:
            self.assertIn(("gh", "discussion", sub), codex_prefixes)
        self.assertIn(("gh", "ssh-key", "add"), codex_prefixes)
        self.assertIn(("gh", "ssh-key", "delete"), codex_prefixes)
        self.assertIn(("gh", "gpg-key", "add"), codex_prefixes)
        self.assertIn(("gh", "gpg-key", "delete"), codex_prefixes)


class TestPrefixMatchingSemantics(unittest.TestCase):
    def setUp(self):
        self.prefixes = extract_codex_prefixes(CODEX_POLICY_FILE)

    def matches(self, cmd_tokens):
        for prefix in self.prefixes:
            if len(cmd_tokens) >= len(prefix) and cmd_tokens[: len(prefix)] == list(prefix):
                return True
        return False

    def test_positive_commands_match(self):
        """Mutating outbound commands must match policy prefixes."""
        positives = [
            ["git", "push", "origin", "main"],
            ["git", "push", "-h"],
            ["git", "lfs", "push", "--all", "origin"],
            ["git", "send-email", "--to=dev@example.com", "0001.patch"],
            ["ssh", "user@host.example"],
            ["ssh", "-V"],
            ["ssh.exe", "user@host.example"],
            ["scp", "file.txt", "user@host.example:"],
            ["scp.exe", "file.txt", "user@host.example:"],
            ["sftp", "user@host.example"],
            ["sftp.exe", "user@host.example"],
            ["ssh-copy-id", "user@host.example"],
            ["rsync", "-avz", "src/", "dest/"],
            ["gh", "api", "repos/owner/repo"],
            ["gh", "api", "graphql", "-f", "query=..."],
            ["gh", "pr", "create", "--title", "test"],
            ["gh", "pr", "new"],
            ["gh", "pr", "edit", "123", "--title", "updated"],
            ["gh", "pr", "comment", "123", "--body", "lgtm"],
            ["gh", "pr", "review", "123", "--approve"],
            ["gh", "pr", "merge", "123", "--squash"],
            ["gh", "pr", "ready", "123"],
            ["gh", "pr", "update-branch", "123"],
            ["gh", "pr", "revert", "123"],
            ["gh", "pr", "close", "123"],
            ["gh", "pr", "reopen", "123"],
            ["gh", "pr", "lock", "123"],
            ["gh", "pr", "unlock", "123"],
            ["gh", "issue", "create", "--title", "bug"],
            ["gh", "issue", "artifact", "create", "10"],
            ["gh", "repo", "create", "my-repo"],
            ["gh", "repo", "deploy-key", "add", "key.pub"],
            ["gh", "repo", "autolink", "create", "--key", "TICKET"],
            ["gh", "release", "create", "v1.0.0"],
            ["gh", "workflow", "run", "deploy.yml"],
            ["gh", "run", "rerun", "9999"],
            ["gh", "cache", "delete", "--all"],
            ["gh", "label", "create", "bug"],
            ["gh", "secret", "set", "MY_TOKEN"],
            ["gh", "variable", "set", "MY_VAR"],
            ["gh", "gist", "create", "file.txt"],
            ["gh", "project", "create", "--title", "Board"],
            ["gh", "discussion", "create", "--title", "Q&A"],
            ["gh", "ssh-key", "add", "id_ed25519.pub"],
            ["gh", "gpg-key", "add", "key.asc"],
        ]
        for cmd in positives:
            self.assertTrue(self.matches(cmd), f"Command should match policy: {' '.join(cmd)}")

    def test_negative_commands_do_not_match(self):
        """Read-only and excluded commands must not match policy prefixes."""
        negatives = [
            ["git", "status"],
            ["git", "diff", "HEAD~1"],
            ["git", "log", "-n", "5"],
            ["git", "branch", "-a"],
            ["git", "fetch", "origin"],
            ["git", "checkout", "-b", "feature"],
            ["git", "clone", "https://github.com/owner/repo.git"],
            ["gh", "pr", "list"],
            ["gh", "pr", "view", "123"],
            ["gh", "pr", "status"],
            ["gh", "pr", "diff", "123"],
            ["gh", "issue", "list"],
            ["gh", "issue", "view", "123"],
            ["gh", "issue", "status"],
            ["gh", "repo", "clone", "owner/repo"],
            ["gh", "repo", "list"],
            ["gh", "repo", "view"],
            ["gh", "release", "view", "v1.0.0"],
            ["gh", "release", "download", "v1.0.0"],
            ["gh", "workflow", "list"],
            ["gh", "workflow", "view", "deploy.yml"],
            ["gh", "run", "list"],
            ["gh", "run", "view", "9999"],
            ["gh", "cache", "list"],
            ["gh", "label", "list"],
            ["gh", "secret", "list"],
            ["gh", "variable", "list"],
            ["gh", "gist", "list"],
            ["gh", "gist", "view", "123"],
            ["gh", "project", "list"],
            ["gh", "project", "view", "1"],
            ["gh", "discussion", "list"],
            ["gh", "ssh-key", "list"],
            ["gh", "gpg-key", "list"],
            ["curl", "https://example.com"],
            ["wget", "https://example.com"],
            ["make", "test"],
            ["zsh", "-n", "script.sh"],
            # Boundary limit: flags before command bypass direct prefix matching
            ["git", "-C", "/tmp", "push"],
            ["git", "--git-dir=.git", "push"],
        ]
        for cmd in negatives:
            self.assertFalse(self.matches(cmd), f"Command should NOT match policy: {' '.join(cmd)}")


class TestClaudeSettingsMigration(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="claude-outbound-test-")
        self.settings_file = os.path.join(self.temp_dir, "settings.json")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_migration_appends_rules_and_creates_backup(self):
        """Fresh migration adds outbound rules, creates pre-outbound backup, preserves fields."""
        old_settings = {
            "permissions": {
                "allow": ["Bash(git status:*)"],
                "ask": [
                    "Edit(**/.claude/settings.json)",
                    "Edit(**/.claude/settings.local.json)",
                ],
                "deny": ["Bash(git push --force:*)"],
            },
            "model": "opus[1m]",
            "theme": "dark",
        }
        with open(self.settings_file, "w") as f:
            json.dump(old_settings, f, indent=2)

        os.chmod(self.settings_file, 0o664)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertEqual(res.returncode, 0, f"Migration failed: {res.stderr}")
        self.assertIn("outbound approval rule(s) added", res.stdout)

        # Check backup created with pre-outbound tag and mode 0664
        backups = [f for f in os.listdir(self.temp_dir) if "pre-outbound" in f]
        self.assertEqual(len(backups), 1)
        backup_path = os.path.join(self.temp_dir, backups[0])
        self.assertEqual(stat.S_IMODE(os.stat(backup_path).st_mode), 0o664)

        # Check migrated content
        with open(self.settings_file, "r") as f:
            migrated = json.load(f)

        self.assertEqual(migrated["model"], "opus[1m]")
        self.assertEqual(migrated["theme"], "dark")
        self.assertEqual(migrated["permissions"]["allow"], ["Bash(git status:*)"])
        self.assertEqual(migrated["permissions"]["deny"], ["Bash(git push --force:*)"])

        # Preserved existing ask order
        self.assertEqual(migrated["permissions"]["ask"][0], "Edit(**/.claude/settings.json)")
        self.assertEqual(migrated["permissions"]["ask"][1], "Edit(**/.claude/settings.local.json)")

        # Outbound rules appended
        self.assertIn("Bash(git push *)", migrated["permissions"]["ask"])
        self.assertIn("Bash(gh pr create *)", migrated["permissions"]["ask"])
        self.assertIn("Bash(ssh *)", migrated["permissions"]["ask"])
        self.assertEqual(stat.S_IMODE(os.stat(self.settings_file).st_mode), 0o664)

    def test_migration_idempotent(self):
        """When rules are already present, no changes made and no backup created."""
        with open(CLAUDE_SETTINGS_FILE, "r") as f:
            template = json.load(f)

        with open(self.settings_file, "w") as f:
            json.dump(template, f, indent=2)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertEqual(res.returncode, 0)
        self.assertIn("already present", res.stdout)
        self.assertIn("No changes made", res.stdout)

        backups = [f for f in os.listdir(self.temp_dir) if "pre-outbound" in f]
        self.assertEqual(len(backups), 0)

    def test_existing_equivalent_colon_star_alias_rule(self):
        """An existing equivalent :* rule satisfies the requirement without duplicate addition."""
        with open(CLAUDE_SETTINGS_FILE, "r") as f:
            template = json.load(f)

        template_outbound = [
            r for r in template.get("permissions", {}).get("ask", [])
            if isinstance(r, str) and r.startswith("Bash(")
        ]
        # Replace "Bash(git push *)" with alias "Bash(git push:*)"
        custom_ask = []
        for r in template_outbound:
            if r == "Bash(git push *)":
                custom_ask.append("Bash(git push:*)")
            else:
                custom_ask.append(r)

        settings = {"permissions": {"ask": custom_ask}}
        with open(self.settings_file, "w") as f:
            json.dump(settings, f, indent=2)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertEqual(res.returncode, 0)
        self.assertIn("already present", res.stdout)
        self.assertIn("No changes made", res.stdout)

        with open(self.settings_file, "r") as f:
            data = json.load(f)
        self.assertIn("Bash(git push:*)", data["permissions"]["ask"])
        self.assertNotIn("Bash(git push *)", data["permissions"]["ask"])

    def test_exact_match_does_not_replace_prefix_rule(self):
        with open(self.settings_file, "w") as f:
            json.dump({"permissions": {"ask": ["Bash(git push)"]}}, f)

        result = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT, "--settings-file", self.settings_file,
            "--outbound-approvals",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(self.settings_file, "r") as f:
            rules = json.load(f)["permissions"]["ask"]
        self.assertEqual(rules[0], "Bash(git push)")
        self.assertIn("Bash(git push *)", rules)

    def test_dry_run_does_no_writes(self):
        """--dry-run reports changes without writing files or backups."""
        initial_content = '{\n  "permissions": {\n    "ask": []\n  }\n}\n'
        with open(self.settings_file, "w") as f:
            f.write(initial_content)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
            "--dry-run",
        ])
        self.assertEqual(res.returncode, 0)
        self.assertIn("Dry run:", res.stdout)
        self.assertIn("would be appended", res.stdout)

        with open(self.settings_file, "r") as f:
            self.assertEqual(f.read(), initial_content)

        backups = [f for f in os.listdir(self.temp_dir) if "pre-outbound" in f]
        self.assertEqual(len(backups), 0)

    def test_symlink_target_refusal(self):
        """Refuses to migrate a symlinked settings file."""
        real_target = os.path.join(self.temp_dir, "real_settings.json")
        with open(real_target, "w") as f:
            f.write("{}")
        os.symlink(real_target, self.settings_file)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("symlink", res.stderr)

    def test_malformed_settings_refusal(self):
        """Refuses malformed permissions or ask without making changes."""
        # Non-dict permissions
        bad_settings = {"permissions": "invalid"}
        with open(self.settings_file, "w") as f:
            json.dump(bad_settings, f)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not a JSON object", res.stderr)

        # Non-list ask
        bad_ask = {"permissions": {"ask": "invalid"}}
        with open(self.settings_file, "w") as f:
            json.dump(bad_ask, f)

        res = run_cmd([
            "python3", "-B", MIGRATE_SCRIPT,
            "--settings-file", self.settings_file,
            "--template-file", CLAUDE_SETTINGS_FILE,
            "--outbound-approvals",
        ])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not a JSON list", res.stderr)


class TestCodexPolicyInstaller(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="codex-policy-test-")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_fresh_install_creates_directory_and_file(self):
        """Fresh install creates absent directory and writes 0644 policy file."""
        dest = os.path.join(self.temp_dir, "subdir", "requirements.toml")
        res = run_cmd([INSTALLER_SCRIPT, dest])
        self.assertEqual(res.returncode, 0, f"Installer failed: {res.stderr}")
        self.assertIn("Successfully installed", res.stdout)
        self.assertTrue(os.path.isfile(dest))

        # Check permissions
        mode = stat.S_IMODE(os.stat(dest).st_mode)
        self.assertEqual(mode, 0o644)

        # Check content matches source
        with open(CODEX_POLICY_FILE, "rb") as f1, open(dest, "rb") as f2:
            self.assertEqual(f1.read(), f2.read())

    def test_preexisting_identical_file_is_noop(self):
        """Pre-existing identical policy succeeds as no-op without rewriting."""
        dest = os.path.join(self.temp_dir, "requirements.toml")
        shutil.copy2(CODEX_POLICY_FILE, dest)

        orig_stat = os.stat(dest)
        res = run_cmd([INSTALLER_SCRIPT, dest])
        self.assertEqual(res.returncode, 0)
        self.assertIn("already exists with identical policy content", res.stdout)

        new_stat = os.stat(dest)
        self.assertEqual(orig_stat.st_mtime_ns, new_stat.st_mtime_ns)

    def test_preexisting_differing_file_fails_with_diff(self):
        """Pre-existing differing policy displays diff and fails without overwriting."""
        dest = os.path.join(self.temp_dir, "requirements.toml")
        differing_content = '[rules]\nprefix_rules = []\n'
        with open(dest, "w") as f:
            f.write(differing_content)

        res = run_cmd([INSTALLER_SCRIPT, dest])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("already exists with differing configuration", res.stderr)
        self.assertIn("-prefix_rules = []", res.stderr)

        # Target unchanged
        with open(dest, "r") as f:
            self.assertEqual(f.read(), differing_content)

    def test_refuses_symlink_destination_and_directory(self):
        """Rejects symlink destination path and symlink directory."""
        # 1. Symlink destination
        real_file = os.path.join(self.temp_dir, "real.toml")
        with open(real_file, "w") as f:
            f.write("")
        sym_dest = os.path.join(self.temp_dir, "sym_dest.toml")
        os.symlink(real_file, sym_dest)

        res1 = run_cmd([INSTALLER_SCRIPT, sym_dest])
        self.assertNotEqual(res1.returncode, 0)
        self.assertIn("symlink", res1.stderr)

        # 2. Symlink directory
        real_dir = os.path.join(self.temp_dir, "real_dir")
        os.makedirs(real_dir)
        sym_dir = os.path.join(self.temp_dir, "sym_dir")
        os.symlink(real_dir, sym_dir)
        dest_in_sym_dir = os.path.join(sym_dir, "requirements.toml")

        res2 = run_cmd([INSTALLER_SCRIPT, dest_in_sym_dir])
        self.assertNotEqual(res2.returncode, 0)
        self.assertIn("destination directory is a symlink", res2.stderr)

    def test_refuses_nonregular_destination(self):
        """Rejects destination if it exists as a directory."""
        dest_as_dir = os.path.join(self.temp_dir, "requirements.toml")
        os.makedirs(dest_as_dir)

        res = run_cmd([INSTALLER_SCRIPT, dest_as_dir])
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not a regular file", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
