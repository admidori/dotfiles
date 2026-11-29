#!/usr/bin/env python3
"""Verify Antigravity preflight routing, TLS interception, and error reporting."""

import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_PROXY_TLS_PATH = REPO_ROOT / "sandbox" / "kits" / "check_proxy_tls.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


check_proxy_tls = load_module("check_proxy_tls", CHECK_PROXY_TLS_PATH)


class TestPreflightCLI(unittest.TestCase):
    @patch("check_proxy_tls.check_endpoint_issuer")
    def test_default_checks_antigravity_oauth(self, mock_issuer):
        mock_issuer.return_value = (True, "commonName=Docker Sandboxes Proxy CA")

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            exit_code = check_proxy_tls.main([])

        self.assertEqual(exit_code, 0)
        mock_issuer.assert_called_once_with("oauth2.googleapis.com", 443)
        self.assertIn("proxy_tls_intercepted: True", buf.getvalue())

    @patch("check_proxy_tls.check_endpoint_issuer")
    def test_failure_exit_when_unintercepted(self, mock_issuer):
        mock_issuer.return_value = (False, "commonName=Commercial CA")

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            exit_code = check_proxy_tls.main([])

        self.assertEqual(exit_code, 1)
        output = buf.getvalue()
        self.assertIn("proxy_tls_intercepted: False", output)
        self.assertIn("STOP: Proxy interception check failed.", output)

    @patch("check_proxy_tls.check_endpoint_issuer")
    def test_unknown_argument_rejected_before_network(self, mock_issuer):
        with patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                check_proxy_tls.main(["--unknown"])

        self.assertEqual(cm.exception.code, 2)
        mock_issuer.assert_not_called()


class TestTLSProxyVerification(unittest.TestCase):
    """Test certificate issuer verification, proxy validation, and error safety."""

    @patch("http.client.HTTPSConnection")
    @patch("urllib.parse.urlsplit")
    def test_proxy_ca_valid(self, mock_urlsplit, mock_conn_cls):
        mock_urlsplit.return_value = MagicMock(
            scheme="http",
            hostname="127.0.0.1",
            port=8080,
            username=None,
            password=None,
        )
        mock_conn = MagicMock()
        mock_sock = MagicMock()
        mock_sock.getpeercert.return_value = {
            "issuer": ((("commonName", "Docker Sandboxes Proxy CA"),),)
        }
        mock_conn.sock = mock_sock
        mock_conn_cls.return_value = mock_conn

        ok, msg = check_proxy_tls.check_endpoint_issuer("oauth2.googleapis.com")
        self.assertTrue(ok)
        self.assertIn("commonName=Docker Sandboxes Proxy CA", msg)

    @patch("http.client.HTTPSConnection")
    @patch("urllib.parse.urlsplit")
    def test_proxy_ca_mismatch(self, mock_urlsplit, mock_conn_cls):
        mock_urlsplit.return_value = MagicMock(
            scheme="http",
            hostname="127.0.0.1",
            port=8080,
            username=None,
            password=None,
        )
        mock_conn = MagicMock()
        mock_sock = MagicMock()
        mock_sock.getpeercert.return_value = {
            "issuer": ((("commonName", "Commercial CA"),),)
        }
        mock_conn.sock = mock_sock
        mock_conn_cls.return_value = mock_conn

        ok, msg = check_proxy_tls.check_endpoint_issuer("oauth2.googleapis.com")
        self.assertFalse(ok)
        self.assertIn("commonName=Commercial CA", msg)

    @patch("http.client.HTTPSConnection")
    def test_credential_bearing_proxy_rejected(self, mock_conn_cls):
        for userinfo in ("fixture-user", ":fixture-value"):
            with self.subTest(userinfo=userinfo):
                proxy_url = f"http://{userinfo}@127.0.0.1:8080"
                with patch.dict("os.environ", {"HTTPS_PROXY": proxy_url}):
                    ok, msg = check_proxy_tls.check_endpoint_issuer("oauth2.googleapis.com")

                self.assertFalse(ok)
                self.assertEqual(msg, "supported proxy configured: False")
        mock_conn_cls.assert_not_called()

    @patch("urllib.parse.urlsplit")
    def test_unsupported_proxy_scheme_rejected(self, mock_urlsplit):
        mock_urlsplit.return_value = MagicMock(
            scheme="socks5",
            hostname="127.0.0.1",
            port=1080,
            username=None,
            password=None,
        )
        ok, msg = check_proxy_tls.check_endpoint_issuer("oauth2.googleapis.com")
        self.assertFalse(ok)
        self.assertEqual(msg, "supported proxy configured: False")

    @patch("http.client.HTTPSConnection")
    @patch("urllib.parse.urlsplit")
    def test_connection_error_secret_free(self, mock_urlsplit, mock_conn_cls):
        mock_urlsplit.return_value = MagicMock(
            scheme="http",
            hostname="127.0.0.1",
            port=8080,
            username=None,
            password=None,
        )
        mock_conn = MagicMock()
        mock_conn.connect.side_effect = TimeoutError("detailed secret token in url")
        mock_conn_cls.return_value = mock_conn

        ok, msg = check_proxy_tls.check_endpoint_issuer("oauth2.googleapis.com")
        self.assertFalse(ok)
        self.assertEqual(msg, "connection failed (TimeoutError)")
        self.assertNotIn("secret", msg)


if __name__ == "__main__":
    unittest.main()
