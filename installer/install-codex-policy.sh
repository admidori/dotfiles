#!/usr/bin/env bash
# Install the managed Codex policy on Linux.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_policy="$repo_root/system/etc/codex/requirements.toml"
destination=/etc/codex/requirements.toml
owner=0
group=0
privileged=()

if (( $# > 1 )) || { (( $# == 1 )) && [[ $1 != /* ]]; }; then
  echo "Usage: $0 [absolute-path-for-unprivileged-test]" >&2
  exit 2
fi
if (( $# == 1 )); then
  destination=$1
  owner=$EUID
  group="$(id -g)"
elif (( EUID != 0 )); then
  privileged=(sudo)
fi

policy_dir="$(dirname -- "$destination")"
if [[ -L $policy_dir ]]; then
  echo "ERROR: destination directory is a symlink: $policy_dir" >&2
  exit 1
fi
if [[ -d $policy_dir && ! -x $policy_dir ]]; then
  echo "ERROR: cannot inspect $policy_dir. Review the existing policy as an administrator." >&2
  exit 1
fi
if [[ -L $destination ]]; then
  echo "ERROR: destination path is a symlink: $destination" >&2
  exit 1
fi
if [[ -e $destination ]]; then
  if [[ ! -f $destination ]]; then
    echo "ERROR: destination is not a regular file: $destination" >&2
    exit 1
  fi
  if cmp -s -- "$source_policy" "$destination"; then
    echo "Notice: $destination already exists with identical policy content."
    exit 0
  fi
  echo "ERROR: $destination already exists with differing configuration." >&2
  diff -u -- "$destination" "$source_policy" >&2 || true
  exit 1
fi

if [[ ! -d $policy_dir ]]; then
  "${privileged[@]}" mkdir -m 0755 -- "$policy_dir"
fi
directory_metadata="$(stat -c '%u:%a' -- "$policy_dir")"
directory_owner="${directory_metadata%:*}"
directory_mode="${directory_metadata#*:}"
# The last two octal digits must omit group and other write permission.
if [[ $directory_owner != "$owner" || $directory_mode == *[2367]? || $directory_mode == *[2367] ]]; then
  echo "ERROR: unsafe owner or write permissions on $policy_dir" >&2
  exit 1
fi

# A same-directory hard link publishes the complete file without replacing a
# policy created by another process.
staged="$("${privileged[@]}" mktemp -- "$policy_dir/.requirements.toml.XXXXXX")"
trap '"${privileged[@]}" rm -f -- "$staged"' EXIT
"${privileged[@]}" install -o "$owner" -g "$group" -m 0644 -- "$source_policy" "$staged"
"${privileged[@]}" ln -T -- "$staged" "$destination"
echo "Successfully installed Codex outbound policy: $destination"
