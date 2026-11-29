#!/usr/bin/env python3
"""Validate Antigravity OAuth sentinels and print only boolean status flags."""

import argparse
import json
import sys
from pathlib import Path


AGY_ACCESS_SENTINEL = "agy-oauth-access-proxy-managed"
AGY_REFRESH_SENTINEL = "agy-oauth-refresh-proxy-managed"


def validate_antigravity_token(token_path: Path) -> bool:
    """Validate Antigravity credential file matches proxy sentinels."""
    try:
        if not token_path.is_file():
            return False
        with token_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False

        if data.get("auth_method") != "consumer":
            return False

        token = data.get("token", {})
        if not isinstance(token, dict):
            return False

        if token.get("access_token") != AGY_ACCESS_SENTINEL:
            return False
        if token.get("refresh_token") != AGY_REFRESH_SENTINEL:
            return False
        if token.get("token_type") != "Bearer":
            return False

        return True
    except (OSError, ValueError, RecursionError):
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--antigravity-token",
        type=Path,
        help="Antigravity OAuth token path (default: ~/.gemini/antigravity-cli/antigravity-oauth-token)",
    )
    args = parser.parse_args(argv)
    token_path = args.antigravity_token
    if token_path is None:
        token_path = Path.home() / ".gemini/antigravity-cli/antigravity-oauth-token"

    valid = validate_antigravity_token(token_path)
    print(f"antigravity_token_sentinel: {valid}")
    print(f"all_sentinels_valid: {valid}")
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
