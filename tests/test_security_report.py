"""Security report matches code behavior and includes self-checks and caveats."""

import unittest

from offgrid import security_report
from offgrid.config import Config


class SecurityReportTests(unittest.TestCase):
    def test_all_code_self_checks_pass_and_report_is_honest(self):
        report = security_report.build_report(Config(), ".")
        self.assertEqual(report["mismatches"], [])
        checks = {item["id"]: item for item in report["self_checks"]}
        self.assertEqual(set(checks), {"loopback_rule", "encrypted_backup", "field_pack_signature"})
        self.assertTrue(all(item["ok"] for item in checks.values()))
        text = "\n".join(security_report.format_report(report))
        self.assertIn("What is encrypted", text)
        self.assertIn("What stays local", text)
        self.assertIn("What can leave this machine", text)
        self.assertIn("How to verify it yourself", text)
        self.assertIn("not encrypted", text.lower())
        self.assertIn("Field packs are signed with Ed25519, not encrypted", text)
        self.assertIn("No telemetry", text)
        self.assertIn("no TLS", text)
        self.assertIn("independent security audit", text)
        self.assertIn("Full-disk encryption is an operating-system task", text)
        self.assertIn("Telemetry (what it means)", text)

    def test_remote_endpoint_is_reported_as_remote(self):
        config = Config(endpoint="http://203.0.113.5:8080/v1", allow_remote=True)
        report = security_report.build_report(config, ".")
        self.assertFalse(report["current_settings"]["endpoint_local"])
        self.assertTrue(report["current_settings"]["remote_endpoint_configured"])
        self.assertTrue(report["current_settings"]["allow_remote"])
        text = "\n".join(security_report.format_report(report))
        self.assertIn("Prompts can leave this machine", text)

    def test_remote_endpoint_without_allow_remote_is_reported_as_refused(self):
        config = Config(endpoint="http://203.0.113.5:8080/v1")
        report = security_report.build_report(config, ".")
        self.assertTrue(report["current_settings"]["remote_endpoint_configured"])
        self.assertFalse(report["current_settings"]["allow_remote"])
        text = "\n".join(security_report.format_report(report))
        self.assertIn("refuses non-localhost", text)

    def test_report_does_not_claim_telemetry_or_cloud_dependency(self):
        report = security_report.build_report(Config(), ".")
        combined = " ".join(
            report["what_stays_local"] + report["what_is_encrypted"]
        ).lower()
        self.assertNotIn("we collect", combined)
        self.assertNotIn("phone home", combined)
        self.assertIn("no account", combined)


if __name__ == "__main__":
    unittest.main()
