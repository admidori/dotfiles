"""Regression tests for the Antigravity sentinel validator."""

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

validator_path = Path(__file__).with_name("kits") / "validate_credentials.py"
spec = importlib.util.spec_from_file_location("validate_credentials", validator_path)
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class TestAntigravitySentinelValidation(unittest.TestCase):
    def setUp(self):
        temporary_home = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_home.cleanup)
        self.home = Path(temporary_home.name)
        self.default_token = self.home / ".gemini/antigravity-cli/antigravity-oauth-token"
        self.default_token.parent.mkdir(parents=True)
        self.token_data = {
            "auth_method": "consumer",
            "token": {
                "access_token": "agy-oauth-access-proxy-managed",
                "refresh_token": "agy-oauth-refresh-proxy-managed",
                "token_type": "Bearer",
            },
        }

    def assert_validation(self, expected, *args):
        stdout = io.StringIO()
        with patch.object(validator.Path, "home", return_value=self.home), redirect_stdout(stdout):
            result = validator.main(list(args))
        self.assertEqual(result, 0 if expected else 1)
        self.assertEqual(
            stdout.getvalue().splitlines(),
            [f"antigravity_token_sentinel: {expected}", f"all_sentinels_valid: {expected}"],
        )

    def test_default_path_with_only_antigravity_credentials(self):
        self.default_token.write_text(json.dumps(self.token_data), encoding="utf-8")
        self.assert_validation(True)

    def test_explicit_token_path_overrides_missing_default(self):
        custom_token = self.home / "custom-token"
        custom_token.write_text(json.dumps(self.token_data), encoding="utf-8")
        self.assert_validation(True, "--antigravity-token", str(custom_token))

    def test_missing_file(self):
        self.assert_validation(False)

    def test_malformed_file(self):
        malformed_documents = (b"{", b"\xff", b"[]", b'{"auth_method": "consumer", "token": []}')
        for malformed in malformed_documents:
            with self.subTest(malformed=malformed):
                self.default_token.write_bytes(malformed)
                self.assert_validation(False)

    def test_rejects_each_mismatched_field_without_printing_its_value(self):
        for field in ("auth_method", "access_token", "refresh_token", "token_type"):
            with self.subTest(field=field):
                data = deepcopy(self.token_data)
                fields = data if field == "auth_method" else data["token"]
                fields[field] = "unexpected-value"
                self.default_token.write_text(json.dumps(data), encoding="utf-8")
                self.assert_validation(False)


if __name__ == "__main__":
    unittest.main()
