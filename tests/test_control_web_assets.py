"""Static and syntax checks for the laptop Command Center browser app."""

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


class ControlWebAssetTests(unittest.TestCase):
    def setUp(self):
        self.index = INDEX.read_text(encoding="utf-8")
        self.css = CSS.read_text(encoding="utf-8")
        names = re.findall(r'<script src="\./([^"]+\.js)" defer></script>', self.index)
        self.assertTrue(names)
        self.script = "\n".join((CONTROL_DIR / name).read_text(encoding="utf-8") for name in names)

    def test_assets_exist_and_index_loads_only_local_assets(self):
        self.assertTrue(INDEX.is_file())
        self.assertTrue(CSS.is_file())
        self.assertTrue(SCRIPT.is_file())
        self.assertGreater(SCRIPT.stat().st_size, 20000)
        self.assertIn("<title>OffGrid Command Center</title>", self.index)
        self.assertIn('<link rel="stylesheet" href="./control.css">', self.index)
        self.assertIn('<script src="./control.js" defer></script>', self.index)
        self.assertIn('<meta name="viewport"', self.index)
        self.assertIn('lang="en"', self.index)
        self.assertEqual(self.index.count("./control.css"), 1)
        self.assertEqual(self.index.count("./control.js"), 1)
        # Offline-only app: URL-looking text is limited to the private-LAN
        # drone placeholder and the loopback local-model endpoint placeholder.
        # No remote assets or CDN references.
        self.assertNotIn("https://", self.index)
        self.assertNotIn("https://", self.script)
        self.assertNotIn("http://", self.script)
        self.assertNotIn("cdn.", self.index + self.script)
        self.assertNotIn("googleapis", self.index + self.script)
        for match in re.findall(r"https?://[^\s\"'<>]+", self.index):
            self.assertTrue(
                match.startswith("http://192.168.")
                or match.startswith("http://127.0.0.1:"),
                match,
            )
        self.assertNotIn("@import", self.css)
        self.assertNotIn("url(http", self.css)
        # No inline scripts or inline event handler attributes in HTML.
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)[^>]*>", self.index))
        self.assertIsNone(re.search(r"\son(?:click|change|submit|input|load)=", self.index, re.I))

    def test_navigation_covers_all_sections(self):
        for view in ("control", "learn", "field", "hub", "security", "library", "coding", "system"):
            with self.subTest(view=view):
                self.assertIn(f'data-view="{view}"', self.index)
                self.assertIn(f'data-view-panel="{view}"', self.index)
        self.assertIn('id="main-nav"', self.index)
        self.assertIn('id="menu-toggle"', self.index)
        self.assertIn('id="view-root"', self.index)
        self.assertIn('id="refresh-view"', self.index)

    def test_first_run_onboarding_fields_and_limits(self):
        expected = (
            'id="onboarding-overlay"',
            'id="onboarding-form"',
            'id="onboarding-measured"',
            'id="onboarding-submit"',
            'id="onboarding-defaults"',
            'id="onboard-ram"',
            'id="onboard-disk"',
            'id="onboard-threads"',
            'id="onboard-vram"',
            'id="onboard-model-gb"',
            'id="onboard-allow-gpu"',
            'id="onboard-on-demand"',
            'id="onboard-goals"',
            'id="onboard-topics"',
            'id="onboard-custom-topics"',
            'id="onboard-order-recommended"',
            'id="onboard-order-user"',
            'id="onboard-order-topic"',
            'id="onboard-order-list"',
            'id="onboard-experience"',
            'id="onboard-session-minutes"',
            'id="onboard-style"',
            'id="onboard-local-context"',
            'id="onboard-order-mode"',
        )
        for marker in expected:
            with self.subTest(marker=marker):
                self.assertIn(marker, self.index)
        self.assertIn('name="ram_limit_gb"', self.index)
        self.assertIn('name="disk_limit_gb"', self.index)
        self.assertIn('name="cpu_threads"', self.index)
        self.assertIn('name="vram_limit_gb"', self.index)
        self.assertIn('name="model_gb_max"', self.index)
        self.assertIn('name="allow_gpu"', self.index)
        self.assertIn('name="on_demand_model"', self.index)
        self.assertIn("Load the model only when needed", self.index)
        self.assertIn("Topics are never limited", self.index)
        self.assertIn("onboard-on-demand", self.index)
        # On-demand is selected by default in the markup.
        self.assertRegex(
            self.index,
            r'id="onboard-on-demand"[^>]*checked',
        )

    def test_script_covers_all_command_center_endpoints(self):
        endpoints = (
            "/api/overview",
            "/api/onboarding",
            "/api/system",
            "/api/model",
            "/api/model/provision",
            "/api/model/start",
            "/api/model/stop",
            "/api/model/chat",
            "/api/learning",
            "/api/learning/profile",
            "/api/learning/topics",
            "/api/learning/order",
            "/api/learning/start",
            "/api/learning/answer",
            "/api/learning/export",
            "/api/learning/reset",
            "/api/learning/delete",
            "/api/security",
            "/api/security/events",
            "/api/security/ack",
            "/api/drones",
            "/api/drones/add",
            "/api/drones/remove",
            "/api/drones/telemetry",
            "/api/drones/plan",
            "/api/drones/preflight",
            "/api/drones/execute",
            "/api/library",
            "/api/library/search",
            "/api/library/read",
            "/api/library/save",
            "/api/coding",
            "/api/coding/create",
            "/api/coding/read",
            "/api/coding/write",
            "/api/coding/run",
            "/api/hub",
            "/api/hub/pair",
            "/api/hub/revoke",
            "/api/hub/revoke-all",
            "/api/hub/fleet-wake",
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
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                self.assertIn(f'"{endpoint}"', self.script)

    def test_learning_game_ui_and_step_inputs(self):
        for text in (
            "Your mission path",
            "Add any topic",
            "Use embedded AI to generate richer lessons",
            "Offline lesson bank always works.",
            "Export data",
            "Reset progress",
            "Delete learning data",
            "Mission complete",
            "Real project",
            "Review queue",
            "Field task",
            "Sources",
            "Set project",
            "Show hint",
            "Submit answer",
            "lesson-progress",
            "lesson-hint",
            "lesson-feedback",
            "lesson-safety",
            "lesson-objectives",
            "lesson-final",
            "lesson-step-form",
            "learn-topic-form",
            "learn-use-ai",
            "learn-project-form",
            "lesson-field-task",
            "lesson-sources-box",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.index)
        for step_type in (
            "multiple_choice",
            "true_false",
            "fill_blank",
            "order",
            "scenario_choice",
            "code",
            "plan",
            "reflection",
            "teach_back",
        ):
            with self.subTest(step_type=step_type):
                self.assertIn(step_type, self.script)
        for marker in (
            "Start next mission",
            "Next checkpoint",
            "renderChoiceInput",
            "renderOrderInput",
            "readResponse",
            "submitAnswer",
            "showFeedback",
            "extractSession",
            "progressFrom",
            "renderLesson",
            "renderLessonReward",
            "renderProjectBlock",
            "renderLessonExtras",
            "movePlanTopic",
            "/api/learning/answer",
            "step_index",
            "lesson_id",
            "use_ai",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)

    def test_measured_hardware_uses_backend_keys(self):
        self.assertIn("m.arch", self.script)
        self.assertIn("m.gpus", self.script)
        self.assertIn("measuredGpus", self.script)
        self.assertIn("measuredMachine", self.script)
        self.assertNotIn("m.machine ?", self.script)
        self.assertNotIn("m.accelerators &&", self.script)
        self.assertIn("measuredMachine(m)", self.script)
        self.assertIn("measuredGpus(m)", self.script)

    def test_model_is_never_auto_started_or_downloaded(self):
        self.assertIn('allow_download: true', self.script)
        self.assertIn('method: "POST"', self.script)
        self.assertIn("window.confirm(", self.script)
        self.assertIn("Download and verify", self.script)
        self.assertIn("This uses network once", self.script)
        # Start/provision are bound to explicit buttons, never called at load.
        self.assertEqual(self.script.count('"/api/model/start"'), 1)
        self.assertEqual(self.script.count('"/api/model/provision"'), 1)
        self.assertIn('byId("model-start")', self.script)
        self.assertIn('on: { click: () => provisionModel(', self.script)
        # Opening the model tab only reads status.
        self.assertIn("const modelData = await request(\"/api/model\")", self.script)

    def test_system_hub_security_drone_library_coding_markers(self):
        expected_html = (
            'id="system-form"',
            'id="system-ram"',
            'id="system-disk"',
            'id="system-threads"',
            'id="system-vram"',
            'id="system-model-gb"',
            'id="system-allow-gpu"',
            'id="system-on-demand"',
            'id="model-catalog"',
            'id="model-chat-form"',
            'id="hub-pair-form"',
            'id="hub-pair-code"',
            'id="hub-devices"',
            'id="hub-peers"',
            'id="hub-guard-events"',
            'id="security-checks"',
            'id="security-checklist"',
            'id="security-events"',
            'id="security-event-form"',
            'id="drones-list"',
            'id="drone-form"',
            'id="mission-form"',
            'id="mission-waypoints"',
            'id="drones-missions"',
            'id="mission-result"',
            'id="library-search-form"',
            'id="library-reader"',
            'id="library-note-form"',
            'id="coding-tree"',
            'id="coding-create-form"',
            'id="coding-read-form"',
            'id="coding-editor"',
            'id="coding-save"',
            'id="coding-run-form"',
            'id="learn-project-form"',
            'id="lesson-field-task"',
            'id="lesson-sources-box"',
            'id="view-field"',
            'id="field-cards"',
            'id="field-card-detail"',
            'id="field-command-form"',
            'id="field-checklists"',
            'id="library-manual-import-form"',
            'id="library-manual-search-form"',
            'id="library-manual-reader"',
            'id="coding-workbench-form"',
            'id="coding-workbench-result"',
            'id="coding-workbench-history"',
            'id="coding-workbench-check-form"',
            'id="security-actions"',
            'id="security-safety-result"',
            'id="security-undos"',
            'id="security-ai-fix"',
            'id="security-ai-fix-box"',
            'id="security-ai-fix-note"',
            'id="security-ai-fix-result"',
            'id="overview-backup-warning"',
            'id="overview-backup-warning-text"',
            'id="overview-backup-open"',
            'id="security-ai-fix-history-wrap"',
            'id="security-ai-fix-history"',
            'id="security-ai-fix-history-clear"',
            'id="drone-telemetry-read-form"',
            'id="drone-telemetry-result"',
            'id="drone-preflight-inputs"',
            'id="system-fit-card"',
            'id="model-guard-line"',
            'id="model-proof-form"',
            'id="model-proof-allow-download"',
            'id="peer-form"',
            'id="peer-allow"',
            'id="peer-local-override"',
            'id="local-endpoint-form"',
            'id="local-endpoint-enabled"',
            'id="local-endpoint-url"',
            'id="local-endpoint-model"',
            'id="local-endpoint-status"',
            'id="local-endpoint-error"',
            'id="local-endpoint-use"',
            'id="local-endpoint-models-toggle"',
            'id="local-endpoint-models"',
            'id="control-route-card"',
            'id="control-route-value"',
            'id="control-route-note"',
            'id="field-pack-form"',
            'id="field-pack-install-btn"',
            'id="backup-form"',
            'id="backup-passphrase"',
            'id="backup-restore"',
        )
        for marker in expected_html:
            with self.subTest(marker=marker):
                self.assertIn(marker, self.index)
        for marker in (
            "Security &amp; Drone Center",
            "Your offline command center.",
            "Embedded model",
            "No Ollama required",
            "local control",
            "No cloud",
            "drone fleet",
            "simulate",
            "Wake",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker.lower(), (self.index + self.script).lower())

    def test_safe_dom_and_network_usage(self):
        self.assertIn('credentials: "same-origin"', self.script)
        self.assertIn("cache: \"no-store\"", self.script)
        self.assertIn("AbortController", self.script)
        self.assertIn("setTimeout", self.script)
        self.assertIn("textContent", self.script)
        self.assertGreaterEqual(self.script.count("textContent"), 25)
        for unsafe in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "eval(",
            "new Function",
            "srcdoc",
            "console.log",
            "setInterval(",
        ):
            with self.subTest(unsafe=unsafe):
                self.assertNotIn(unsafe, self.script)
                self.assertNotIn(unsafe, self.index)
        self.assertIn("createElement", self.script)
        self.assertIn("addEventListener", self.script)
        self.assertIn("window.confirm(", self.script)
        # All fetch calls go through one helper with same-origin credentials.
        self.assertIn("fetch(path,", self.script)
        # No cloud or browser speech APIs; field speech uses the local endpoint.
        for speech_api in ("webkitSpeechRecognition", "SpeechRecognition", "speechSynthesis"):
            with self.subTest(speech_api=speech_api):
                self.assertNotIn(speech_api, self.script)
                self.assertNotIn(speech_api, self.index)
        self.assertIn("/api/field-mode/speech", self.script)
        self.assertIn("new Audio(", self.script)
        self.assertRegex(self.index, r'id="backup-passphrase"[^>]*type="password"')
        self.assertIn('autocomplete="new-password"', self.index)

    def test_css_is_responsive_dark_and_complete(self):
        self.assertIn("color-scheme: dark", self.css)
        self.assertIn("[hidden]", self.css)
        self.assertIn("@media (max-width: 820px)", self.css)
        self.assertIn("@media (max-width: 560px)", self.css)
        self.assertIn("prefers-reduced-motion", self.css)
        for selector in (
            ".app-shell",
            ".sidebar",
            ".nav-button",
            ".card",
            ".modal-overlay",
            ".modal",
            ".lesson-card",
            ".progress-track",
            ".step-box",
            ".choice-line",
            ".order-item",
            ".feedback-box",
            ".toast",
            ".skip-link",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)

    def test_javascript_syntax_with_node_when_available(self):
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


class ChatHomeAndGameAssetTests(unittest.TestCase):
    def setUp(self):
        self.index = INDEX.read_text(encoding="utf-8")
        self.css = CSS.read_text(encoding="utf-8")
        names = re.findall(r'<script src="\./([^"]+\.js)" defer></script>', self.index)
        self.assertTrue(names)
        self.script = "\n".join((CONTROL_DIR / name).read_text(encoding="utf-8") for name in names)

    def test_hero_chat_home_page_is_default_and_wired(self):
        self.assertIn('data-view="home"', self.index)
        self.assertIn('data-view-panel="home"', self.index)
        self.assertIn('aria-current="page"', self.index)
        for marker in (
            'id="view-home"',
            'id="home-chat-form"',
            'id="home-chat-input"',
            'id="home-chat-send"',
            'id="home-chat-clear"',
            'id="chat-messages"',
            'id="chat-personality-summary"',
            'id="chat-personality-detail"',
            'id="chat-suggestions"',
            'id="chat-open-learn"',
            'id="chat-open-games"',
        ):
            self.assertIn(marker, self.index)
        self.assertIn('activeView: "home"', self.script)
        self.assertIn("const bindHome", self.script)
        self.assertIn("const sendHomeChat", self.script)
        self.assertIn("const renderHomePersonality", self.script)
        self.assertIn('setActiveView(state.activeView)', self.script)

    def test_interactive_game_controls_and_templates_are_wired(self):
        for marker in (
            'id="learn-personality"',
            'id="learn-style"',
            'id="learn-game-template"',
            'id="lesson-game"',
        ):
            self.assertIn(marker, self.index)
        for function_name in (
            "renderMatchInput",
            "renderSortInput",
            "renderBuildInput",
            "renderHomeSuggestions",
        ):
            self.assertIn(f"const {function_name}", self.script)
        self.assertIn("startBody.game_template = templateSelect.value", self.script)
        self.assertIn('type === "match"', self.script)
        self.assertIn('type === "sort"', self.script)
        self.assertIn('type === "build"', self.script)
        for selector in (
            ".chat-layout",
            ".chat-messages",
            ".match-grid",
            ".sort-bucket",
            ".build-sequence",
        ):
            self.assertIn(selector, self.css)

    def test_next_game_practice_and_chat_history_are_wired(self):
        for marker in (
            'id="home-next-game-card"',
            'id="home-next-game-title"',
            'id="home-next-game-reason"',
            'id="home-next-game-template"',
            'id="home-next-game-games"',
            'id="home-start-game"',
            'id="home-practice-weak"',
            'id="learn-practice-weak"',
        ):
            self.assertIn(marker, self.index)
        for function_name in (
            "renderHomeRecommendation",
            "startRecommendedGame",
            "practiceWeakGames",
            "clearSavedChat",
            "loadChatHistory",
        ):
            self.assertIn(f"const {function_name}", self.script)
        for endpoint in ("/api/chat/history", "/api/chat/clear", "/api/learning/practice"):
            self.assertIn(endpoint, self.script)
        self.assertIn("opts.gameTemplate", self.script)
        self.assertIn("correct_games", self.script)
        self.assertIn("wrong_games", self.script)
        for text in ('"Matched "', '"Sorted "', '"Steps chosen: "'):
            self.assertIn(text, self.script)
        for selector in (".next-game-box", ".next-game-meta", ".game-progress"):
            self.assertIn(selector, self.css)

    def test_followup_tools_are_wired_for_chat_learn_library_and_system(self) -> None:
        for marker in (
            'id="global-search-form"',
            'id="global-search-results"',
            'id="chat-thread-list"',
            'id="chat-thread-export"',
            'id="home-resume-card"',
            'id="learn-progress-list"',
            'id="learn-custom-topics"',
            'id="learn-practice-panel"',
            'id="learn-cancel-start"',
            'id="learn-offline-start"',
            'id="library-notes"',
            'id="library-note-filter"',
            'id="library-manual-batch-form"',
            'id="model-housekeeping"',
            'id="backup-reminder"',
            'id="field-preset-select"',
            'id="field-preset-save"',
            'id="field-preset-use"',
            'id="field-preset-summary"',
            'id="field-packet-download-markdown"',
            'id="field-packet-download-text"',
            'id="field-review-date"',
            'id="field-review-save"',
            'id="field-review-note"',
            'id="lock-history"',
            'id="lock-overlay-meta"',
        ):
            self.assertIn(marker, self.index)
        for endpoint in (
            "/api/chat/threads",
            "/api/chat/threads/rename",
            "/api/search",
            "/api/learning/weak-spot/clear",
            "/api/learning/review/postpone",
            "/api/learning/topic/update",
            "/api/library/notes/read",
            "/api/library/notes/update",
            "/api/library/manuals/import-batch",
            "/api/model/remove",
        ):
            self.assertIn(endpoint, self.script)
        for function_name in (
            "syncHash",
            "resumeActiveLesson",
            "renderTopicProgress",
            "renderCustomTopics",
            "renderModelHousekeeping",
            "renderBackupReminder",
            "renderProposalDiff",
        ):
            self.assertIn(f"const {function_name}", self.script)
        self.assertIn("masteryInPercent", self.script)

    def test_learning_upgrade_ui_markers_and_local_speech(self) -> None:
        for marker in (
            'id="onboard-region"',
            'id="onboard-units"',
            'id="onboard-emergency-number"',
            'id="learn-quick-start"',
            'id="learn-quick-start-options"',
            'id="lesson-worked-example-box"',
            'id="lesson-glossary"',
            'id="lesson-local-note"',
            'id="lesson-read-btn"',
            'id="lesson-read-status"',
            'id="lesson-sources"',
            'id="lesson-field-task-done"',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.index)
        for endpoint in ("/api/learning/quick-start", "/api/field-mode/speech"):
            self.assertIn(endpoint, self.script)
        for marker in (
            "renderQuickStart",
            "startQuickStart",
            "masteryStateLabel",
            "stopLessonReadAloud",
            "requestFieldSpeech({ text }, true, onFinished)",
            "rescue-box",
            "learningFields",
            "...preferences, ...learningFields",
            "I am not sure yet",
            "See mission complete",
            "result.completed && result.model_answer",
            "Open official source: ",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.script)
        self.assertNotIn('aria-label="Read this lesson aloud"', self.index)
        onboarding_block = self.script.split("const submitOnboarding = async", 1)[1].split(
            "const bindOnboarding = ", 1
        )[0]
        self.assertNotIn("Promise.all", onboarding_block)
        self.assertLess(
            onboarding_block.index("/api/system"),
            onboarding_block.index("/api/learning/profile"),
        )

    def test_followup_print_and_mobile_styles_exist(self) -> None:
        for marker in (
            "@media print",
            "#field-print-area",
            ".print-item",
            ".diff-line",
            ".global-search",
            ".file-list",
            "min-height: 44px",
        ):
            self.assertIn(marker, self.css)
        for marker in (
            'id="field-print-area"',
            'id="field-audio-rate"',
            'id="field-voice-status"',
            'id="field-large-text"',
            'id="coding-file-list"',
            'id="coding-workbench-export"',
            'id="security-export-report"',
            'id="drones-export-report"',
            'id="hub-guard-filter"',
        ):
            self.assertIn(marker, self.index)


class CharacterAssetTests(unittest.TestCase):
    ASSETS = REPO_ROOT / "offgrid" / "web" / "assets" / "characters"
    SCOUT = {
        "scout-caricature-hero.webp",
        "scout-caricature-laughing.webp",
        "scout-caricature-rambo.webp",
        "scout-costume-cowboy.webp",
        "scout-costume-mechanic.webp",
        "scout-costume-raincoat.webp",
        "scout-costume-rambo.webp",
        "scout-costume-teacher.webp",
        "scout-costume-winter.webp",
        "scout-expr-celebrating.webp",
        "scout-expr-confused.webp",
        "scout-expr-determined.webp",
        "scout-expr-joy.webp",
        "scout-expr-love.webp",
        "scout-expr-proud.webp",
        "scout-expr-sleepy.webp",
        "scout-expr-surprised.webp",
        "scout-master-fixed-eyes.webp",
        "scout-pointing.webp",
        "scout-rambo.webp",
        "scout-sleeping.webp",
        "scout-solar.webp",
        "scout-teacher.webp",
        "scout-thirsty.webp",
        "scout-thumbs-up.webp",
        "scout-water.webp",
        "scout-waving.webp",
        "scout-wrench.webp",
    }
    PETE = {
        "pistol-pete-portrait.webp",
        "pistol-pete-and-scout.webp",
        "pistol-pete-laughing.webp",
    }

    @staticmethod
    def _webp_dimensions(data: bytes):
        kind = data[12:16]
        if kind == b"VP8X":
            return (
                1 + int.from_bytes(data[24:27], "little"),
                1 + int.from_bytes(data[27:30], "little"),
            )
        if kind == b"VP8 ":
            return (
                int.from_bytes(data[26:28], "little") & 0x3FFF,
                int.from_bytes(data[28:30], "little") & 0x3FFF,
            )
        if kind == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        raise AssertionError("unknown WebP chunk: %r" % (kind,))

    def test_canonical_character_assets_are_complete_webp_and_bounded(self) -> None:
        for folder, expected in (("scout", self.SCOUT), ("pete", self.PETE)):
            directory = self.ASSETS / folder
            self.assertTrue(directory.is_dir(), folder)
            actual = {path.name for path in directory.glob("*.webp")}
            self.assertEqual(actual, expected, folder)
            for name in sorted(expected):
                data = (directory / name).read_bytes()
                self.assertEqual(data[:4], b"RIFF", name)
                self.assertEqual(data[8:12], b"WEBP", name)
                width, height = self._webp_dimensions(data)
                self.assertGreater(width, 0, name)
                self.assertGreater(height, 0, name)
                self.assertLessEqual(width, 1024, name)
                self.assertLessEqual(height, 1024, name)

    def test_character_assets_are_in_wheel_package_data(self) -> None:
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('"web/assets/characters/scout/*"', pyproject)
        self.assertIn('"web/assets/characters/pete/*"', pyproject)
        manifest = (REPO_ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("recursive-include offgrid/web *", manifest)
        portable = (REPO_ROOT / "offgrid" / "portable.py").read_text(encoding="utf-8")
        self.assertIn('_copy_required(staging, source, "offgrid")', portable)
        fullbundle = (REPO_ROOT / "offgrid" / "fullbundle.py").read_text(encoding="utf-8")
        self.assertIn('copy_tree(source_root / "offgrid", target / "offgrid")', fullbundle)

    def test_lab_ui_loads_real_scout_files_without_placeholder_fallback(self) -> None:
        index = (CONTROL_DIR / "index.html").read_text(encoding="utf-8")
        script = (CONTROL_DIR / "control-language.js").read_text(encoding="utf-8")
        panel = index[index.index('id="language-panel"'):index.index('id="learn-plan-panel"')]
        self.assertIn('id="language-scout"', panel)
        self.assertIn('src="./assets/characters/scout/scout-master-fixed-eyes.webp"', panel)
        self.assertIn('alt="Scout"', panel)
        self.assertNotIn("onerror", panel)
        self.assertNotIn("onerror", script)
        self.assertNotIn("placehold", panel.lower())
        self.assertIn("setLanguageScout", script)
        referenced = set(re.findall(r"assets/characters/(?:scout|pete)/[a-z0-9-]+\.webp", script))
        self.assertTrue(referenced)
        for relative in referenced:
            self.assertTrue((self.ASSETS.parent.parent / relative).is_file(), relative)
        for name in (
            "scout-master-fixed-eyes.webp",
            "scout-teacher.webp",
            "scout-thumbs-up.webp",
            "scout-expr-confused.webp",
            "scout-expr-celebrating.webp",
        ):
            self.assertIn(name, {Path(item).name for item in referenced})
            self.assertIn(name, self.SCOUT)


if __name__ == "__main__":
    unittest.main()
