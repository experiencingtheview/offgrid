"""Tests for the optional Studio hub HTTPS certificate helper."""

from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import stat
import subprocess
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from unittest import mock

from offgrid import studio_tls
from offgrid.http_servers import OffGridHTTPServer
from offgrid.studio_tls import (
    CERTIFICATE_WARNING_GUIDANCE,
    HTTPS_GUIDANCE,
    SECURE_CONTEXT_FEATURES,
    StudioTlsError,
    ensure_studio_certificate,
    fingerprint_file,
    fingerprint_hex,
    fingerprint_pem,
    format_url_host,
    server_ssl_context,
    wrap_socket,
)

OPENSSL = shutil.which("openssl")


def _openssl_text(certificate: Path) -> str:
    completed = subprocess.run(
        [OPENSSL, "x509", "-in", str(certificate), "-noout", "-text"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=True,
    )
    return completed.stdout


def _handshake(certificate: studio_tls.TLSCertificate, maximum: ssl.TLSVersion) -> bool:
    server_context = server_ssl_context(certificate)
    client_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client_context.check_hostname = False
    client_context.verify_mode = ssl.CERT_NONE
    client_context.minimum_version = maximum
    client_context.maximum_version = maximum
    server_sock, client_sock = socket.socketpair()
    server_sock.settimeout(5)
    client_sock.settimeout(5)
    errors = []

    def serve() -> None:
        try:
            with server_context.wrap_socket(server_sock, server_side=True) as tls:
                tls.recv(1)
        except Exception as exc:  # noqa: BLE001 - the client assertion is the test
            errors.append(exc)
        finally:
            try:
                server_sock.close()
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    ok = False
    try:
        with client_context.wrap_socket(client_sock, server_hostname="localhost") as tls:
            tls.sendall(b"x")
        ok = True
    except (ssl.SSLError, OSError):
        ok = False
    finally:
        try:
            client_sock.close()
        except OSError:
            pass
    thread.join(5)
    return ok


@unittest.skipUnless(OPENSSL, "openssl is needed to create local TLS certificates")
class StudioTlsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="offgrid-studio-tls-")
        self.root = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_creates_private_certificate_and_metadata(self) -> None:
        cert = ensure_studio_certificate(self.root, "192.168.1.50")
        self.assertFalse(cert.reused)
        self.assertEqual(cert.address, "192.168.1.50")
        self.assertEqual(cert.url_host, "192.168.1.50")
        self.assertEqual(cert.scheme, "https")
        self.assertEqual(cert.url_scheme, "https")
        self.assertTrue(cert.certificate.is_file())
        self.assertTrue(cert.key.is_file())
        self.assertEqual(cert.certificate.parent.name, "studio-tls")
        self.assertEqual(cert.certificate.parent.parent.name, ".offgrid")
        self.assertIn("IP:192.168.1.50", cert.sans)
        self.assertIn("DNS:localhost", cert.sans)
        self.assertIn("IP:127.0.0.1", cert.sans)
        self.assertIn("IP:::1", cert.sans)

        meta = json.loads((cert.certificate.parent / "studio.json").read_text("utf-8"))
        self.assertEqual(meta["version"], 1)
        self.assertEqual(meta["address"], "192.168.1.50")
        self.assertEqual(meta["fingerprint"], cert.fingerprint)
        self.assertEqual(meta["days"], studio_tls.CERT_DAYS)
        self.assertNotIn("PRIVATE KEY", json.dumps(meta))
        self.assertNotIn("token", json.dumps(meta).lower())
        self.assertNotIn(cert.key.read_text("utf-8"), json.dumps(meta))

        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(cert.certificate.parent.stat().st_mode), 0o700)
            for path in (
                cert.certificate,
                cert.key,
                cert.certificate.parent / "studio.json",
            ):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_fingerprint_matches_openssl_and_pem_helpers(self) -> None:
        cert = ensure_studio_certificate(self.root, "127.0.0.1")
        pem = cert.certificate.read_bytes()
        self.assertEqual(fingerprint_pem(pem), cert.fingerprint)
        self.assertEqual(fingerprint_file(cert.certificate), cert.fingerprint)
        self.assertEqual(len(fingerprint_hex(pem)), 64)
        self.assertEqual(fingerprint_hex(pem), cert.fingerprint.replace(":", "").lower())
        completed = subprocess.run(
            [
                OPENSSL,
                "x509",
                "-in",
                str(cert.certificate),
                "-noout",
                "-fingerprint",
                "-sha256",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        expected = completed.stdout.strip().split("=", 1)[1].strip().upper()
        self.assertEqual(cert.fingerprint, expected)

    def test_reuses_valid_certificate_for_same_address_and_sans(self) -> None:
        first = ensure_studio_certificate(self.root, "192.168.1.50", ["studio.lan"])
        mtime = first.certificate.stat().st_mtime_ns
        second = ensure_studio_certificate(self.root, "192.168.1.50", ["studio.lan"])
        self.assertTrue(second.reused)
        self.assertEqual(second.fingerprint, first.fingerprint)
        self.assertEqual(second.created, first.created)
        self.assertEqual(second.certificate, first.certificate)
        self.assertEqual(second.key, first.key)
        self.assertEqual(second.certificate.stat().st_mtime_ns, mtime)

    def test_regenerates_when_address_or_extra_hosts_change(self) -> None:
        first = ensure_studio_certificate(self.root, "192.168.1.50")
        changed_address = ensure_studio_certificate(self.root, "192.168.1.51")
        self.assertFalse(changed_address.reused)
        self.assertNotEqual(changed_address.fingerprint, first.fingerprint)
        self.assertEqual(changed_address.address, "192.168.1.51")
        text = _openssl_text(changed_address.certificate)
        self.assertIn("IP Address:192.168.1.51", text)
        self.assertNotIn("IP Address:192.168.1.50", text)

        changed_hosts = ensure_studio_certificate(
            self.root, "192.168.1.51", ["studio.lan"]
        )
        self.assertFalse(changed_hosts.reused)
        self.assertNotEqual(changed_hosts.fingerprint, changed_address.fingerprint)
        self.assertIn("DNS:studio.lan", _openssl_text(changed_hosts.certificate))

    def test_extra_hosts_and_ipv6_are_in_certificate_sans(self) -> None:
        cert = ensure_studio_certificate(
            self.root,
            "10.0.0.5",
            ["studio.lan", "10.0.0.7", "::1", "Studio.LAN"],
        )
        self.assertIn("DNS:studio.lan", cert.sans)
        self.assertIn("IP:10.0.0.7", cert.sans)
        self.assertEqual(cert.sans.count("DNS:studio.lan"), 1)
        self.assertEqual(cert.sans.count("IP:::1"), 1)
        text = _openssl_text(cert.certificate)
        self.assertIn("DNS:studio.lan", text)
        self.assertIn("IP Address:10.0.0.7", text)
        self.assertIn("IP Address:10.0.0.5", text)
        self.assertIn("IP Address:0:0:0:0:0:0:0:1", text)
        self.assertIn("CA:FALSE", text)
        self.assertIn("TLS Web Server Authentication", text)
        self.assertIn("Digital Signature", text)
        self.assertIn("Key Encipherment", text)

    def test_ssl_context_is_hardened_and_handles_tls_versions(self) -> None:
        cert = ensure_studio_certificate(self.root, "127.0.0.1")
        context = server_ssl_context(cert)
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        if hasattr(ssl, "OP_NO_COMPRESSION"):
            self.assertTrue(context.options & ssl.OP_NO_COMPRESSION)
        if hasattr(ssl, "OP_NO_RENEGOTIATION"):
            self.assertTrue(context.options & ssl.OP_NO_RENEGOTIATION)
        self.assertTrue(_handshake(cert, ssl.TLSVersion.TLSv1_2))
        try:
            old = ssl.TLSVersion.TLSv1_1
        except AttributeError:
            old = None
        if old is not None:
            try:
                rejected = not _handshake(cert, old)
            except ValueError:
                # Newer OpenSSL builds refuse to configure TLS 1.1 at all.
                rejected = True
            self.assertTrue(rejected)

    def test_wrap_socket_marks_server_https(self) -> None:
        cert = ensure_studio_certificate(self.root, "127.0.0.1")
        httpd = OffGridHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
        try:
            wrapped = wrap_socket(httpd, cert)
            self.assertIs(wrapped, httpd)
            self.assertEqual(httpd.url_scheme, "https")
            self.assertIsInstance(httpd.socket, ssl.SSLSocket)
        finally:
            httpd.server_close()

    def test_rejects_public_address_and_bad_extra_host(self) -> None:
        with self.assertRaises(StudioTlsError):
            ensure_studio_certificate(self.root, "8.8.8.8")
        with self.assertRaises(StudioTlsError):
            ensure_studio_certificate(self.root, "0.0.0.0")
        with self.assertRaises(StudioTlsError):
            ensure_studio_certificate(self.root, "192.168.1.50", ["bad host!"])
        with self.assertRaises(StudioTlsError):
            ensure_studio_certificate(self.root, "not-an-address")

    def test_missing_openssl_has_actionable_error(self) -> None:
        with mock.patch.object(studio_tls.shutil, "which", return_value=None):
            with self.assertRaises(StudioTlsError) as caught:
                ensure_studio_certificate(self.root, "192.168.1.50")
        self.assertIn("openssl", str(caught.exception).lower())

    def test_rejects_symlink_tls_directory(self) -> None:
        offgrid_dir = self.root / ".offgrid"
        offgrid_dir.mkdir()
        target = self.root / "elsewhere"
        target.mkdir()
        link = offgrid_dir / "studio-tls"
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks are not available: {exc}")
        with self.assertRaises(StudioTlsError) as caught:
            ensure_studio_certificate(self.root, "192.168.1.50")
        self.assertIn("symbolic link", str(caught.exception).lower())

    def test_rejects_symlink_tls_file(self) -> None:
        cert = ensure_studio_certificate(self.root, "192.168.1.50")
        other = self.root / "other.key"
        other.write_text("not a key", encoding="utf-8")
        cert.key.unlink()
        try:
            os.symlink(other, cert.key)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks are not available: {exc}")
        with self.assertRaises(StudioTlsError) as caught:
            ensure_studio_certificate(self.root, "192.168.1.50")
        self.assertIn("symbolic link", str(caught.exception).lower())

    def test_guidance_and_url_host_helpers(self) -> None:
        self.assertIn("fingerprint", CERTIFICATE_WARNING_GUIDANCE.lower())
        self.assertIn("microphone", HTTPS_GUIDANCE.lower())
        self.assertIn("microphone", SECURE_CONTEXT_FEATURES)
        self.assertEqual(format_url_host("::1"), "[::1]")
        self.assertEqual(format_url_host("192.168.1.50"), "192.168.1.50")


if __name__ == "__main__":
    unittest.main()
