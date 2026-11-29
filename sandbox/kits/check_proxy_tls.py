#!/usr/bin/env python3
"""Check Docker Sandbox proxy TLS interception for Antigravity OAuth.

Use HTTP CONNECT through HTTPS_PROXY and verify the certificate for
oauth2.googleapis.com. Print the issuer and interception status, then exit
with 0 on a match or 1 on failure.
"""

import argparse
import http.client
import os
import ssl
import sys
import urllib.parse

ANTIGRAVITY_ENDPOINT = ("oauth2.googleapis.com", 443)
EXPECTED_PROXY_CA_CN = "Docker Sandboxes Proxy CA"


def check_endpoint_issuer(host: str, port: int = 443, timeout: float = 5.0) -> tuple[bool, str]:
    """Connect to host:port, extract TLS peer certificate issuer, and verify proxy CA."""
    ctx = ssl.create_default_context()
    try:
        proxy = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy", ""))
        if proxy.scheme != "http" or not proxy.hostname or proxy.username or proxy.password:
            return False, "supported proxy configured: False"
        conn = http.client.HTTPSConnection(proxy.hostname, proxy.port or 80,
                                           context=ctx, timeout=timeout)
        conn.set_tunnel(host, port)
        try:
            conn.connect()
            issuer_dict = {key: val for rdn in conn.sock.getpeercert().get("issuer", ())
                           for key, val in rdn}
            issuer_repr = ", ".join(f"{k}={v}" for k, v in issuer_dict.items())
            return issuer_dict.get("commonName") == EXPECTED_PROXY_CA_CN, issuer_repr
        finally:
            conn.close()
    except Exception as exc:
        return False, f"connection failed ({exc.__class__.__name__})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check proxy TLS interception for Antigravity OAuth."
    )
    parser.parse_args(argv)

    host, port = ANTIGRAVITY_ENDPOINT
    intercepted, issuer = check_endpoint_issuer(host, port)
    print(f"{host} issuer: {issuer}")
    print(f"proxy_tls_intercepted: {intercepted}")

    if not intercepted:
        print("STOP: Proxy interception check failed. Do NOT proceed with OAuth login.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
