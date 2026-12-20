"""Static checks for the follow-up features in the Command Center UI."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_DIR = REPO_ROOT / "offgrid" / "web" / "control"
INDEX = CONTROL_DIR / "index.html"
CSS = CONTROL_DIR / "control.css"
SCRIPT = CONTROL_DIR / "control.js"


class ControlUiFollowupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index = INDEX.read_text(encoding="utf-8")
        self.css = CSS.read_text(encoding="utf-8")
        names = re.findall(r'<script src="\./([^"]+\.js)" defer></script>', self.index)
        self.assertTrue(names)
        self.script = "\n".join((CONTROL_DIR / name).read_text(encoding="utf-8") for name in names)

    def test_html_ids_are_unique(self) -> None:
        ids = re.findall(r'\bid="([^"]+)"', self.index)
        seen = set()
        duplicates = []
        for ident in ids:
            if ident in seen and ident not in duplicates:
                duplicates.append(ident)
            seen.add(ident)
        self.assertEqual(duplicates, [], "duplicate HTML ids: " + ", ".join(duplicates))

    def test_new_pages_and_controls_exist(self) -> None:
        markers = (
            'data-view="field"',
            'data-view-panel="field"',
            'data-goto="field"',
            'id="overview-fit"',
            'id="overview-guard"',
            'id="learn-project-template"',
            'id="learn-project-name"',
            'id="learn-project-clear"',
            'id="learn-review-list"',
            'id="lesson-field-task-steps"',
            'id="lesson-field-task-safety"',
            'id="lesson-sources"',
            'id="field-power-banner"',
            'id="field-speech-status"',
            'id="field-card-title"',
            'id="field-card-text"',
            'id="field-read-aloud"',
            'id="field-stop-audio"',
            'id="field-command-input"',
            'id="field-guides"',
            'id="library-manual-pdf-note"',
            'id="library-manuals"',
            'id="library-manual-results"',
            'id="coding-workbench-task"',
            'id="coding-workbench-target"',
            'id="coding-workbench-hint"',
            'id="coding-workbench-pending"',
            'id="coding-workbench-undo"',
            'id="coding-workbench-history"',
            'id="coding-workbench-undo-btn"',
            'id="coding-workbench-check-mode"',
            'id="security-run-safety-eval"',
            'id="security-action-log"',
            'id="drone-preflight-battery"',
            'id="drone-preflight-gps"',
            'id="drone-preflight-altitude"',
            'id="drone-preflight-distance"',
            'id="drone-preflight-link"',
            'id="drone-preflight-home"',
            'id="system-fit-detail"',
            'id="model-guard-detail"',
            'id="model-proof-model-key"',
            'id="model-proof-run"',
            'id="model-proof-result"',
            'id="peer-mode"',
            'id="peer-name"',
            'id="peer-status"',
            'id="field-pack-path"',
            'id="field-pack-preview-btn"',
            'id="field-pack-preview-result"',
            'id="field-pack-result"',
            'id="backup-path"',
            'id="backup-overwrite"',
            'id="backup-replace"',
            'id="backup-create"',
            'id="backup-inspect"',
            'id="backup-preview"',
            'id="backup-result"',
            'id="field-freshness"',
            'id="field-kit-panel"',
            'id="field-kit-build"',
            'id="field-kit-backup-path"',
            'id="field-kit-backup-passphrase"',
            'id="field-kit-result"',
            'id="model-health-check"',
            'id="model-health-repair"',
            'id="model-health-result"',
            'id="backup-schedule-enabled"',
            'id="backup-schedule-folder"',
            'id="backup-schedule-interval"',
            'id="backup-schedule-keep"',
            'id="backup-schedule-save"',
            'id="backup-schedule-run"',
            'id="backup-schedule-list"',
            'id="system-support-bundle"',
            'id="lock-panel"',
            'id="lock-form"',
            'id="lock-password"',
            'id="lock-confirm"',
            'id="lock-current"',
            'id="lock-idle"',
            'id="lock-on-close"',
            'id="lock-enable"',
            'id="lock-now"',
            'id="lock-disable"',
            'id="lock-history"',
            'id="lock-overlay"',
            'id="lock-overlay-meta"',
            'id="lock-unlock-form"',
            'id="lock-unlock-password"',
            'id="field-preset-select"',
            'id="field-preset-name"',
            'id="field-preset-use"',
            'id="field-preset-save"',
            'id="field-preset-delete"',
            'id="field-preset-summary"',
            'id="field-preset-note"',
            'id="field-preset-error"',
            'id="field-packet-download"',
            'id="field-packet-download-markdown"',
            'id="field-packet-download-text"',
            'id="field-review-panel"',
            'id="field-review-date"',
            'id="field-review-save"',
            'id="field-review-note"',
            'id="field-review-error"',
        )
        for marker in markers:
            with self.subTest(marker=marker):
                self.assertIn(marker, self.index)

    def test_all_new_endpoints_are_called(self) -> None:
        endpoints = (
            "/api/model/proof",
            "/api/model/peers",
            "/api/model/peer-settings",
            "/api/system/field-pack/preview",
            "/api/system/field-pack/install",
            "/api/learning/project",
            "/api/security/actions/apply",
            "/api/security/actions/undo",
            "/api/security/safety-eval",
            "/api/security/autofix",
            "/api/drones/telemetry/read",
            "/api/library/import",
            "/api/library/manuals/search",
            "/api/library/manuals/read",
            "/api/library/manuals/remove",
            "/api/coding/workbench/propose",
            "/api/coding/workbench/hint",
            "/api/coding/workbench/apply",
            "/api/coding/workbench/reject",
            "/api/coding/workbench/undo",
            "/api/coding/workbench/check",
            "/api/backup/create",
            "/api/backup/inspect",
            "/api/backup/preview",
            "/api/backup/restore",
            "/api/field-mode",
            "/api/field-mode/speech",
            "/api/field-mode/voice",
            "/api/field-mode/kit",
            "/api/field-mode/presets",
            "/api/field-mode/presets/save",
            "/api/field-mode/presets/delete",
            "/api/model/chat/stream",
            "/api/model/health",
            "/api/model/repair",
            "/api/backup/schedule",
            "/api/backup/schedule/run",
            "/api/lock/status",
            "/api/lock/setup",
            "/api/lock/unlock",
            "/api/lock/lock",
            "/api/lock/disable",
            "/api/support/bundle",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.script)

    def test_search_and_field_packet_presets_are_wired(self) -> None:
        for marker in (
            "loadFieldPresets",
            "saveFieldPreset",
            "useFieldPreset",
            "deleteFieldPreset",
            "applyFieldPresetSelection",
            "data.public_only",
            "search-locked-note",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)

    def test_learning_supports_projects_teach_back_tasks_and_sources(self) -> None:
        for marker in (
            "renderProjectBlock",
            "renderLessonExtras",
            "teach-back-rubric",
            "Explain the main idea",
            "lesson-field-task",
            "project_templates",
            "review_schedule",
            "weak_points",
            "field_task",
            "sources",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        self.assertIn("teach_back", self.script)
        self.assertGreaterEqual(self.script.count("/api/learning/project"), 1)

    def test_field_mode_uses_local_speech_and_cleanup(self) -> None:
        for text in (
            "Offline emergency help",
            "Field mode",
            "Field checklists",
            "Saved guides",
            "Read aloud",
            "Stop audio",
            "first aid, water, fire or power",
            'id="field-voice-label"',
            'aria-labelledby="field-voice-label"',
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.index)
        self.assertIn('<p id="field-voice-status"', self.index)
        self.assertNotIn('id="field-voice"', self.index)
        self.assertIn("field-voice-status", self.script)
        self.assertNotIn('byId("field-voice")', self.script)
        self.assertNotIn("fieldVoice", self.script)
        for marker in (
            "requestFieldSpeech",
            "playFieldAudio",
            "playFieldAudioSegments",
            "fieldStopAudio",
            "URL.createObjectURL",
            "URL.revokeObjectURL",
            "new Audio(",
            "window.atob",
            "field-mode/voice",
            "field-mode/speech",
            "heavy_jobs_paused",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        for forbidden in (
            "webkitSpeechRecognition",
            "SpeechRecognition",
            "speechSynthesis",
            "SpeechSynthesisUtterance",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.script)
                self.assertNotIn(forbidden, self.index)

    def test_workbench_actions_require_confirmation(self) -> None:
        for marker in (
            "proposeWorkbenchChange",
            "applyWorkbenchProposal",
            "rejectWorkbenchProposal",
            "undoWorkbench",
            "hintWorkbench",
            "runWorkbenchCheck",
            "Apply change",
            "Hint only",
            "Undo last change",
            "Run tests",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        self.assertIn("confirm: true", self.script)
        self.assertIn("window.confirm(", self.script)

    def test_security_actions_and_drone_telemetry_are_safe(self) -> None:
        for marker in (
            "revoke_paired_device",
            "stale_ids",
            "tighten_permissions",
            "redact_workspace_secrets",
            "Redact secrets",
            "private undo copy of the original file text",
            "verify_runtime",
            "Start AI fix",
            "security-ai-fix",
            "securityHasIssues",
            "Guided security actions",
            "Revoke all paired devices",
            "Run safety checks",
            "Read live telemetry (read-only)",
            "No arm, takeoff or upload command was sent",
            "preflight_inputs",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script + "\n" + self.index)

    def test_system_sections_and_password_field(self) -> None:
        for marker in (
            "Prove model works",
            "Allow one verified download",
            "USB field pack",
            "Local-network model",
            "Backup and move",
            "Restore backup",
            "Preview restore",
            "Create backup",
            "Inspect backup",
            "Model health and repair",
            "Backup reminder and rotation",
            "Export masked support bundle",
            "Private notes and chat lock",
            "There is no password recovery",
            "One-click Field kit",
            "Prepare field kit",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.index)
        self.assertIn("Save answer as note", self.script)
        for marker in (
            "runModelProof",
            "previewFieldPack",
            "installFieldPack",
            "savePeerSettings",
            "createBackup",
            "inspectBackup",
            "previewBackupRestore",
            "restoreBackup",
            "applyFitCardToSystem",
            "renderPeers",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        self.assertRegex(self.index, r'id="backup-passphrase"[^>]*type="password"')
        self.assertIn('autocomplete="new-password"', self.index)
        # The page must never persist the backup password in browser storage.
        for storage in ("localStorage", "sessionStorage", "indexedDB"):
            with self.subTest(storage=storage):
                self.assertNotIn(storage, self.script)

    def test_field_cards_show_full_text_and_preflight_uses_read_only_values(self) -> None:
        for marker in (
            "fieldCardText",
            "field-checklist-steps",
            "Read steps",
            "openFieldChecklist",
            "fieldChecklistId",
            "fieldSequence",
            "field-checklist-item",
            "checklist_id: key",
            "readPreflightTelemetryInputs",
            "body.telemetry = telemetry",
            "showMissionResult({ ...data, preflight })",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        self.assertIn("The next Preflight check uses them", self.index)
        self.assertIn("Next and previous move through the emergency cards and then the field checklists.", self.index)
        # Opening a card must show its text without starting local speech.
        self.assertIn("openFieldCard(id, false)", self.script)

    def test_typed_field_commands_run_through_cards_and_checklists(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        root = Path(__file__).resolve().parent.parent
        result = subprocess.run(
            [
                node,
                str(root / "tests" / "control_field_commands.mjs"),
                str(root / "offgrid" / "web" / "control"),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=root,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CONTROL_FIELD_COMMANDS_OK", result.stdout)

    def test_new_styles_are_present_and_responsive(self) -> None:
        for selector in (
            ".field-card-grid",
            ".field-card-button",
            ".field-card-text",
            ".field-checklist-item[aria-current=\"true\"]",
            ".field-task-box",
            ".sources-box",
            ".project-box",
            ".teach-back-rubric",
            ".telemetry-inputs",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)
        self.assertIn(".field-card-grid { grid-template-columns: 1fr; }", self.css)
        self.assertIn("@media (max-width: 820px)", self.css)
        self.assertIn("prefers-reduced-motion", self.css)

    def test_followup_controls_search_and_reports_are_wired(self) -> None:
        html_markers = (
            'id="global-search-form"',
            'id="global-search-input"',
            'id="global-search-results"',
            'id="global-search-close"',
            'id="chat-threads-panel"',
            'id="chat-thread-list"',
            'id="chat-thread-new"',
            'id="chat-thread-rename"',
            'id="chat-thread-delete"',
            'id="chat-thread-export"',
            'id="home-resume-card"',
            'id="home-resume-title"',
            'id="home-resume-detail"',
            'id="home-resume-btn"',
            'id="learn-progress-panel"',
            'id="learn-progress-list"',
            'id="learn-practice-panel"',
            'id="learn-practice-topic"',
            'id="learn-practice-game"',
            'id="learn-practice-length"',
            'id="learn-practice-start"',
            'id="learn-practice-note"',
            'id="learn-cancel-start"',
            'id="learn-offline-start"',
            'id="learn-start-status"',
            'id="learn-custom-topics-panel"',
            'id="learn-custom-topics"',
            'id="field-audio-rate"',
            'id="field-voice-status"',
            'id="field-large-text"',
            'id="field-print"',
            'id="field-print-options"',
            'id="field-print-area"',
            'id="hub-guard-filter"',
            'id="security-export-report"',
            'id="overview-backup-warning"',
            'id="overview-backup-warning-text"',
            'id="overview-backup-open"',
            'id="security-ai-fix-history-wrap"',
            'id="security-ai-fix-history"',
            'id="security-ai-fix-history-clear"',
            'id="drones-export-report"',
            'id="drone-telemetry-age"',
            'id="library-notes"',
            'id="library-note-filter"',
            'id="library-note-tags"',
            'id="library-note-related"',
            'id="library-note-cancel"',
            'id="library-manual-batch-form"',
            'id="library-manual-batch-paths"',
            'id="library-manual-batch-note"',
            'id="library-manual-batch-error"',
            'id="coding-file-list"',
            'id="coding-file-new"',
            'id="coding-file-rename"',
            'id="coding-file-delete"',
            'id="coding-workbench-export"',
            'id="model-housekeeping"',
            'id="model-download-note"',
            'id="backup-reminder"',
        )
        for marker in html_markers:
            with self.subTest(html=marker):
                self.assertIn(marker, self.index)
        script_markers = (
            "viewFromHash",
            "syncHash",
            "renderChatThreads",
            "newChatThread",
            "renameChatThread",
            "deleteChatThread",
            "exportChatMarkdown",
            "renderResumeCard",
            "resumeActiveLesson",
            "runGlobalSearch",
            "renderSearchResults",
            "renderTopicProgress",
            "clearWeakSpot",
            "postponeReview",
            "populatePracticeControls",
            "startPracticeDrill",
            "lessonStartController",
            "editCustomTopic",
            "toggleCustomTopic",
            "deleteCustomTopic",
            "renderFieldPrintOptions",
            "printSelectedField",
            "applyFieldAudioSettings",
            "renderLibraryNotes",
            "openLibraryNoteForEdit",
            "deleteLibraryNote",
            "renderNoteRelated",
            "import-batch",
            "renderHubGuardEvents",
            "openCodingFile",
            "createCodingFile",
            "renameCodingFile",
            "deleteCodingFile",
            "renderProposalDiff",
            "exportWorkbenchSummary",
            "exportDroneReport",
            "telemetryAgeLabel",
            "exportSecurityReport",
            "renderModelHousekeeping",
            "removeModel",
            "renderBackupReminder",
            "renderBackupSchedule",
            "renderSecurityFixHistory",
            "discardSecurityUndo",
            "clearSecurityFixHistory",
            "verifyScheduledBackup",
            "overview-backup-warning",
            "overview-backup-open",
            "/api/security/autofix/history/clear",
            "/api/security/actions/discard",
            "Past AI security fix runs",
            "Discard this undo copy",
            "verification_warning",
            "verify_after_days",
            "saveBackupSchedule",
            "runScheduledBackup",
            "renderModelHealth",
            "repairModelHealth",
            "exportSupportBundle",
            "buildFieldKit",
            "renderFieldKitResult",
            "renderChatSources",
            "openChatSource",
            "saveChatAnswerAsNote",
            "refreshLockStatus",
            "renderLockStatus",
            "lockHistoryText",
            "showLockOverlay",
            "lockOnPageHide",
            "updateFieldPresetSummary",
            "setFieldPacketDownloadButtons",
            "downloadFieldPacket",
            "markFieldReview",
            "/api/field-mode/review",
            'reason: "page_close"',
        )
        for marker in script_markers:
            with self.subTest(script=marker):
                self.assertIn(marker, self.script)
        for endpoint in (
            "/api/chat/threads",
            "/api/chat/threads/new",
            "/api/chat/threads/select",
            "/api/chat/threads/rename",
            "/api/chat/threads/delete",
            "/api/search",
            "/api/learning/weak-spot/clear",
            "/api/learning/review/postpone",
            "/api/learning/topic/update",
            "/api/learning/topic/archive",
            "/api/learning/topic/delete",
            "/api/library/notes/update",
            "/api/library/notes/delete",
            "/api/library/manuals/import-batch",
            "/api/coding/rename",
            "/api/coding/delete",
            "/api/model/remove",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.script)
        for selector in (
            ".global-search",
            ".search-results",
            ".search-result-button",
            ".chat-thread-button",
            ".resume-box",
            ".progress-item",
            ".weak-chip",
            ".field-toolbar",
            ".field-large-text",
            ".print-area",
            ".file-list",
            ".diff-box",
            ".diff-add",
            ".diff-del",
            ".chat-sources",
            ".source-link",
            ".chat-message.streaming",
            "@media print",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)
        for forbidden in ("localStorage", "sessionStorage", "indexedDB", "speechSynthesis", "SpeechRecognition"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.script)
                self.assertNotIn(forbidden, self.index)

    def test_script_syntax_and_unsafe_patterns(self) -> None:
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            with self.subTest(unsafe=unsafe):
                self.assertNotIn(unsafe, self.script)
        self.assertNotIn("http://", self.script)
        self.assertNotIn("https://", self.script)
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "control.js"
            target.write_text(self.script, encoding="utf-8")
            result = subprocess.run(
                [node, "--check", str(target)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
