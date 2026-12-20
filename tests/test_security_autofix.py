"""Tests for the local AI security fix runner."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from offgrid import audit
from offgrid.models import Completion
from offgrid.security_actions import SecurityActions
from offgrid.security_autofix import SecurityAutofix, SecurityAutofixError


class FakeProvider:
    def __init__(self, reply: str = "not json") -> None:
        self.reply = reply
        self.calls: List[Any] = []

    def chat(self, messages: Any, **kwargs: Any) -> Completion:
        self.calls.append(list(messages))
        return Completion(text=self.reply)


class FakeSecurity:
    def __init__(self, *, issue: bool = True, fail_on_review: int = 0) -> None:
        self.issue = issue
        self.cleaned = False
        self.reviews = 0
        self.fail_on_review = fail_on_review

    def review(self, run_network: bool = False) -> Dict[str, Any]:
        self.reviews += 1
        if self.fail_on_review and self.reviews == self.fail_on_review:
            raise RuntimeError("local scan socket failed")
        if self.issue and not self.cleaned:
            return {
                "overall": "warn",
                "summary": "permission warning",
                "counts": {"pass": 1, "warn": 1, "fail": 0, "skip": 0},
                "checks": [
                    {
                        "id": "private_permissions",
                        "title": "Private permissions",
                        "status": "warn",
                        "detail": "state.json is readable by other users",
                        "hint": "tighten permissions",
                    },
                    {
                        "id": "local_models",
                        "title": "Local models",
                        "status": "pass",
                        "detail": "model files present",
                    },
                ],
                "findings": [
                    {
                        "severity": "high",
                        "check": "workspace_audit",
                        "path": "notes.txt",
                        "line": 1,
                        "message": "possible api_key value in notes.txt",
                        "remediation": "remove the key and rotate it",
                    }
                ],
                "findings_total": 1,
            }
        return {
            "overall": "ok",
            "summary": "all checks passed",
            "counts": {"pass": 3, "warn": 0, "fail": 0, "skip": 0},
            "checks": [
                {
                    "id": "private_permissions",
                    "title": "Private permissions",
                    "status": "pass",
                    "detail": "owner only",
                },
                {
                    "id": "local_models",
                    "title": "Local models",
                    "status": "pass",
                    "detail": "model files present",
                },
            ],
            "findings": [],
            "findings_total": 0,
        }

    def events(self, limit: int = 20) -> List[Dict[str, Any]]:
        return [{"id": "evt-1", "acknowledged": False}]


class FakeActions:
    def __init__(self, security: FakeSecurity) -> None:
        self.security = security
        self.applied: List[Any] = []

    def preview(self) -> Dict[str, Any]:
        return {
            "actions": [
                {"id": "tighten_permissions", "available": True, "apply_supported": True},
                {
                    "id": "revoke_paired_device",
                    "available": True,
                    "apply_supported": True,
                    "stale_ids": ["dev-1", "dev-2"],
                },
                {"id": "verify_runtime", "available": True, "apply_supported": True},
            ]
        }

    def apply(
        self,
        action_id: str,
        confirm: bool = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self.applied.append((action_id, confirm, options))
        if action_id == "tighten_permissions":
            self.security.cleaned = True
            return {
                "ok": True,
                "detail": "private modes set to 0600",
                "undoable": True,
                "undo_id": "undo-perm",
            }
        if action_id == "revoke_paired_device":
            return {
                "ok": True,
                "detail": "revoked 2 stale device(s)",
                "undoable": True,
                "undo_id": "undo-hub",
            }
        return {"ok": True, "detail": "runtime and model hashes match"}


class SecurityAutofixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="offgrid-autofix-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.security = FakeSecurity()
        self.actions = FakeActions(self.security)

    def _runner(self, provider: Optional[FakeProvider] = None, **kwargs: Any) -> SecurityAutofix:
        factory = (lambda: provider) if provider is not None else None
        return SecurityAutofix(
            self.root,
            self.security,
            self.actions,
            provider_factory=factory,
            clock=lambda: 1_800_000_000.0,
            **kwargs,
        )

    def test_ai_plan_applies_only_confirmed_safe_actions(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten the loose private files first.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": ["Rotate the exposed test key."],
                }
            )
        )
        report = self._runner(provider).run(
            confirm=True, confirmed_actions=["tighten_permissions"]
        )
        self.assertTrue(report["ai_used"])
        self.assertEqual(report["status"], "fixed")
        self.assertEqual(
            [item[0] for item in self.actions.applied],
            ["tighten_permissions"],
        )
        self.assertTrue(self.actions.applied[0][1])
        self.assertIn("undo-perm", report["undo_ids"])
        self.assertTrue(report["stored"])
        saved = self._runner().last_report()
        self.assertEqual(saved["id"], report["id"])
        self.assertEqual(saved["summary"], "Tighten the loose private files first.")
        self.assertIn("Rotate the exposed test key.", saved["manual_steps"])

    def test_ai_selected_stale_revoke_uses_stale_only_option(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Revoke old device sessions.",
                    "actions": ["revoke_stale_devices"],
                    "manual_steps": [],
                }
            )
        )
        report = self._runner(provider).run(
            confirm=True, confirmed_actions=["revoke_stale_devices"]
        )
        self.assertTrue(report["ai_used"])
        self.assertEqual(
            self.actions.applied,
            [("revoke_paired_device", True, {"stale": True})],
        )
        self.assertEqual(report["status"], "partial")
        self.assertIn("undo-hub", report["undo_ids"])

    def test_empty_ai_plan_still_runs_confirmed_safe_actions(self) -> None:
        provider = FakeProvider(
            json.dumps({"summary": "Review the issues.", "actions": [], "manual_steps": ["Check logs."]})
        )
        report = self._runner(provider).run(confirm=True)
        self.assertTrue(report["ai_used"])
        self.assertEqual(
            [item[0] for item in self.actions.applied],
            ["tighten_permissions", "revoke_paired_device", "verify_runtime"],
        )
        self.assertEqual(report["status"], "fixed")

    def test_confirmed_action_filter_and_unknown_action_rejection(self) -> None:
        runner = self._runner()
        with self.assertRaises(SecurityAutofixError):
            runner.run(confirm=True, confirmed_actions=["run_shell"])
        with self.assertRaises(SecurityAutofixError):
            runner.run(confirm=True, confirmed_actions="tighten_permissions")
        self.assertEqual(self.actions.applied, [])
        with self.assertRaises(SecurityAutofixError):
            runner.run(confirm=True, confirmed_actions=[1])  # type: ignore[list-item]
        report = runner.run(confirm=True, confirmed_actions=["verify_runtime"])
        self.assertEqual(
            [item[0] for item in self.actions.applied], ["verify_runtime"]
        )
        self.assertIn("Read-only verification ran without AI", report["ai_note"])
        self.assertEqual(report["status"], "manual")

    def test_overlapping_run_is_rejected(self) -> None:
        runner = self._runner()
        self.assertTrue(runner._run_lock.acquire(blocking=False))
        try:
            with self.assertRaises(SecurityAutofixError) as ctx:
                runner.run(confirm=True)
            self.assertIn("already active", str(ctx.exception))
        finally:
            runner._run_lock.release()

    def test_action_failure_is_reported_and_stops_no_other_actions(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten permissions.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": [],
                }
            )
        )

        def fail_apply(action_id: str, confirm: bool = False, options: Any = None) -> Dict[str, Any]:
            self.actions.applied.append((action_id, confirm, options))
            raise RuntimeError("mode change denied")

        self.actions.apply = fail_apply  # type: ignore[assignment]
        report = self._runner(provider).run(
            confirm=True, confirmed_actions=["tighten_permissions"]
        )
        self.assertFalse(report["steps"][0]["ok"])
        self.assertIn("mode change denied", report["steps"][0]["detail"])
        self.assertEqual(report["status"], "manual")
        self.assertIn("could not apply a safe fix", report["message"])
        self.assertFalse(report["recheck_failed"])

    def test_recheck_failure_is_reported_as_stale(self) -> None:
        security = FakeSecurity(fail_on_review=2)
        actions = FakeActions(security)
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten permissions.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": [],
                }
            )
        )
        runner = SecurityAutofix(
            self.root,
            security,
            actions,
            provider_factory=lambda: provider,
            clock=lambda: 1_800_000_000.0,
        )
        report = runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        self.assertTrue(report["recheck_failed"])
        self.assertIn("local scan socket failed", report["recheck_note"])
        self.assertIn("recheck did not run", report["message"])
        self.assertEqual(report["status"], "partial")
        saved = runner.last_report()
        self.assertTrue(saved["recheck_failed"])

    def test_read_only_verification_failure_is_not_called_a_fix_failure(self) -> None:
        self.actions.preview = lambda: {
            "actions": [{"id": "verify_runtime", "available": True, "apply_supported": True}]
        }

        def verify_fail(action_id: str, confirm: bool = False, options: Any = None) -> Dict[str, Any]:
            self.actions.applied.append((action_id, confirm, options))
            return {"ok": False, "detail": "model hash mismatch"}

        self.actions.apply = verify_fail  # type: ignore[assignment]
        self.security.cleaned = False
        report = self._runner().run(confirm=True)
        self.assertEqual(report["steps"][0]["action"], "verify_runtime")
        self.assertFalse(report["steps"][0]["ok"])
        self.assertTrue(report["steps"][0]["read_only"])
        self.assertIn("Read-only runtime verification did not pass", report["message"])
        self.assertNotIn("could not apply a safe fix", report["message"])

    def test_real_security_actions_apply_and_undo_through_autofix(self) -> None:
        for relative in (".offgrid/command-center", ".offgrid/studio-tls"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / ".offgrid/command-center/profile.json").write_text(
            '{"ok": true}\n', encoding="utf-8"
        )
        (self.root / ".offgrid/studio-tls/studio.key").write_text(
            "private key placeholder", encoding="utf-8"
        )
        modes = {
            self.root / ".offgrid": 0o755,
            self.root / ".offgrid/command-center": 0o755,
            self.root / ".offgrid/studio-tls": 0o755,
            self.root / ".offgrid/command-center/profile.json": 0o644,
            self.root / ".offgrid/studio-tls/studio.key": 0o640,
        }

        class PermissionSecurity:
            def review(self, run_network: bool = False) -> Dict[str, Any]:
                loose = any(mode & 0o077 for mode in modes.values())
                status = "warn" if loose else "pass"
                return {
                    "overall": "warn" if loose else "ok",
                    "counts": {"pass": 0 if loose else 2, "warn": 1 if loose else 0, "fail": 0, "skip": 0},
                    "checks": [
                        {
                            "id": "private_permissions",
                            "title": "Private permissions",
                            "status": status,
                            "detail": "loose modes" if loose else "owner only",
                            "hint": "tighten permissions",
                        },
                        {
                            "id": "local_models",
                            "title": "Local models",
                            "status": "pass",
                            "detail": "model files present",
                        },
                    ],
                    "findings": [],
                    "findings_total": 0,
                }

            def events(self, limit: int = 20) -> List[Dict[str, Any]]:
                return []

        actions = SecurityActions(
            self.root,
            clock=lambda: 1_800_000_000.0,
            os_name="posix",
            mode_reader=modes.__getitem__,
            mode_writer=modes.__setitem__,
        )
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten the loose private files.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": [],
                }
            )
        )
        runner = SecurityAutofix(
            self.root,
            PermissionSecurity(),
            actions,
            provider_factory=lambda: provider,
            clock=lambda: 1_800_000_000.0,
        )
        report = runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        self.assertEqual(report["status"], "fixed")
        self.assertEqual(modes[self.root / ".offgrid/studio-tls/studio.key"], 0o600)
        self.assertEqual(modes[self.root / ".offgrid/command-center/profile.json"], 0o600)
        self.assertEqual(len(report["undo_ids"]), 1)
        self.assertTrue(actions.audit_log())
        undone = actions.undo(report["undo_ids"][0], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(modes[self.root / ".offgrid/studio-tls/studio.key"], 0o640)
        self.assertEqual(modes[self.root / ".offgrid/command-center/profile.json"], 0o644)

    def test_workspace_secret_redaction_through_autofix_and_undo(self) -> None:
        notes = self.root / "notes.txt"
        original = 'api_key = "supersecretvalue123"\n'
        notes.write_text(original, encoding="utf-8")
        test_root = self.root

        class WorkspaceSecurity:
            def review(self, run_network: bool = False) -> Dict[str, Any]:
                findings = [
                    item
                    for item in audit.review_workspace(test_root)
                    if item.check == "secret"
                ]
                failed = bool(findings)
                rows = [
                    {
                        "severity": item.severity,
                        "check": item.check,
                        "message": item.message,
                        "path": item.path,
                        "line": item.line,
                        "remediation": item.remediation,
                    }
                    for item in findings
                ]
                return {
                    "overall": "fail" if failed else "ok",
                    "counts": {"pass": 1, "warn": 0, "fail": 1 if failed else 0, "skip": 0},
                    "checks": [
                        {
                            "id": "workspace_audit",
                            "title": "Workspace secret scan",
                            "status": "fail" if failed else "pass",
                            "detail": "secret finding" if failed else "clean",
                        }
                    ],
                    "findings": rows,
                    "findings_total": len(rows),
                }

            def events(self, limit: int = 20) -> List[Dict[str, Any]]:
                return []

        actions = SecurityActions(self.root, clock=lambda: 1_800_000_000.0)
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Redact the exposed workspace key.",
                    "actions": ["redact_workspace_secrets"],
                    "manual_steps": ["Rotate the exposed key."],
                }
            )
        )
        runner = SecurityAutofix(
            self.root,
            WorkspaceSecurity(),
            actions,
            provider_factory=lambda: provider,
            clock=lambda: 1_800_000_000.0,
        )
        report = runner.run(
            confirm=True, confirmed_actions=["redact_workspace_secrets"]
        )
        self.assertEqual(report["status"], "fixed")
        self.assertTrue(report["ai_used"])
        self.assertEqual(report["steps"][0]["action"], "redact_workspace_secrets")
        self.assertTrue(report["steps"][0]["ok"])
        redacted = notes.read_text(encoding="utf-8")
        self.assertNotIn("supersecretvalue123", redacted)
        self.assertIn("REDACTED", redacted)
        self.assertEqual(len(report["undo_ids"]), 1)
        self.assertTrue(
            any("environment variables" in step for step in report["manual_steps"])
        )
        self.assertNotIn("supersecretvalue123", json.dumps(report))
        undone = actions.undo(report["undo_ids"][0], confirm=True)
        self.assertTrue(undone["ok"])
        self.assertEqual(notes.read_text(encoding="utf-8"), original)

    def test_invalid_ai_plan_falls_back_to_all_safe_actions(self) -> None:
        provider = FakeProvider("not valid json with token=supersecretvalue123")
        report = self._runner(provider).run(confirm=True)
        self.assertFalse(report["ai_used"])
        self.assertIn("not usable", report["ai_note"])
        self.assertNotIn("supersecretvalue123", json.dumps(report))
        self.assertEqual(
            [item[0] for item in self.actions.applied],
            ["tighten_permissions", "revoke_paired_device", "verify_runtime"],
        )
        self.assertEqual(report["status"], "fixed")
        self.assertTrue(any(step["read_only"] for step in report["steps"]))

    def test_rejects_actions_outside_the_allowlist(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Run a shell command",
                    "actions": ["run_shell"],
                    "manual_steps": [],
                }
            )
        )
        report = self._runner(provider).run(confirm=True)
        self.assertFalse(report["ai_used"])
        self.assertNotIn("run_shell", [item[0] for item in self.actions.applied])
        self.assertIn("not usable", report["ai_note"])

    def test_no_model_still_runs_safe_fixes_with_a_clear_note(self) -> None:
        report = self._runner().run(confirm=True)
        self.assertFalse(report["ai_used"])
        self.assertIn("not configured", report["ai_note"])
        self.assertIn("Safe fixes ran without AI", report["ai_note"])
        self.assertTrue(self.actions.applied)
        self.assertEqual(report["status"], "fixed")

    def test_clean_review_does_not_start_the_model(self) -> None:
        self.security.issue = False
        provider = FakeProvider("should not be called")
        report = self._runner(provider).run(confirm=True)
        self.assertEqual(report["status"], "clean")
        self.assertEqual(provider.calls, [])
        self.assertEqual(self.actions.applied, [])

    def test_confirm_is_required_and_manual_findings_stay_visible(self) -> None:
        with self.assertRaises(SecurityAutofixError):
            self._runner().run(confirm=False)
        self.actions.preview = lambda: {"actions": []}
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Only manual steps remain.",
                    "actions": [],
                    "manual_steps": ["Remove notes.txt and rotate the key."],
                }
            )
        )
        # The fake security review still reports a finding after the AI run.
        self.security.issue = True
        report = self._runner(provider).run(confirm=True)
        self.assertEqual(report["status"], "manual")
        self.assertTrue(report["ai_used"])
        self.assertEqual(report["steps"], [])
        self.assertIn("Remove notes.txt and rotate the key.", report["manual_steps"])
        self.assertTrue(report["remaining_issues"])

    def test_history_keeps_bounded_summaries_and_ignores_bad_data(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten and list steps.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": ["Check the logs."],
                }
            )
        )
        runner = self._runner(provider)
        first = runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        second = runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        self.assertEqual(second["status"], "clean")
        runs = runner.history()
        self.assertEqual([run["id"] for run in runs], [second["id"], first["id"]])
        self.assertEqual(runs[1]["steps"][0]["action"], "tighten_permissions")
        self.assertEqual(runs[1]["steps"][0]["undo_id"], "undo-perm")
        self.assertEqual(runs[1]["undo_ids"], ["undo-perm"])
        self.assertEqual(runs[0]["status"], "clean")
        for _ in range(12):
            runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        bounded = runner.history(50)
        self.assertEqual(len(bounded), 10)
        self.assertEqual(bounded[0]["id"], runner.last_report()["id"])
        self.assertNotIn("supersecretvalue123", json.dumps(bounded))
        history_path = self.root / ".offgrid" / "command-center" / "security-autofix-history.json"
        self.assertTrue(history_path.is_file())
        payload = json.loads(history_path.read_text(encoding="utf-8"))
        payload["runs"] = [{"id": ""}, "bad"] + payload["runs"]
        history_path.write_text(json.dumps(payload), encoding="utf-8")
        repaired = runner.history(2)
        self.assertEqual(len(repaired), 2)
        self.assertEqual(
            [run["id"] for run in repaired], [bounded[0]["id"], bounded[1]["id"]]
        )
        history_path.write_text("not json", encoding="utf-8")
        self.assertEqual(runner.history(), [])

    def test_clear_history_keeps_latest_report(self) -> None:
        provider = FakeProvider(
            json.dumps(
                {
                    "summary": "Tighten and list steps.",
                    "actions": ["tighten_permissions"],
                    "manual_steps": ["Check the logs."],
                }
            )
        )
        runner = self._runner(provider)
        runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        second = runner.run(confirm=True, confirmed_actions=["tighten_permissions"])
        self.assertEqual(len(runner.history()), 2)
        result = runner.clear_history()
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("cleared"), 2)
        self.assertIn("latest fix report was kept", str(result.get("detail", "")))
        self.assertEqual(runner.history(), [])
        report = runner.last_report()
        self.assertEqual(report.get("id"), second.get("id"))
        history_path = (
            self.root / ".offgrid" / "command-center" / "security-autofix-history.json"
        )
        payload = json.loads(history_path.read_text(encoding="utf-8"))
        self.assertEqual(payload.get("runs"), [])
        again = runner.clear_history()
        self.assertEqual(again.get("cleared"), 0)

    def test_failed_report_save_does_not_add_history(self) -> None:
        import offgrid.security_autofix as autofix_module

        runner = self._runner()
        real_write = autofix_module.write_private_json

        def flaky_write(root, path, payload, **kwargs):
            if Path(path).name == "security-autofix.json":
                raise SecurityAutofixError("simulated report write failure")
            return real_write(root, path, payload, **kwargs)

        with mock.patch.object(
            autofix_module, "write_private_json", side_effect=flaky_write
        ):
            report = runner.run(confirm=True)
        self.assertFalse(report["stored"])
        self.assertIn("simulated report write failure", report.get("storage_note", ""))
        self.assertEqual(runner.history(), [])
        state_dir = self.root / ".offgrid" / "command-center"
        self.assertFalse((state_dir / "security-autofix.json").exists())
        self.assertFalse((state_dir / "security-autofix-history.json").exists())

    def test_on_provider_records_source(self) -> None:
        seen: List[Any] = []
        provider = FakeProvider(
            json.dumps({"summary": "ok", "actions": [], "manual_steps": []})
        )
        self._runner(provider, on_provider=seen.append).run(confirm=True)
        self.assertEqual(seen, [provider])


if __name__ == "__main__":
    unittest.main()
