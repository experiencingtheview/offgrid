"""Checks for the High-tier model and kit planning guide."""

import json
import unittest
from pathlib import Path

from offgrid import _bundle, cli, config, easy, fullbundle

REPO_ROOT = Path(__file__).resolve().parent.parent


class ModelKitPlanningTests(unittest.TestCase):
    def setUp(self):
        self.doc = (REPO_ROOT / "docs" / "MODEL_KITS.md").read_text(encoding="utf-8")
        self.flat = " ".join(self.doc.split())
        self.plain = self.flat.replace("**", "").replace("`", "")
        self.lower = self.plain.lower()
        self.readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.control = (REPO_ROOT / "docs" / "CONTROL_CENTER.md").read_text(
            encoding="utf-8"
        )
        self.changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    def test_candidate_facts_and_hardware_gates_are_recorded(self):
        for phrase in (
            "Meta Muse Glimmer 1.5",
            "30B",
            "text and images",
            "1M tokens",
            "Apache 2.0",
            "ollama run muse-glimmer-1.5",
            "about 19 GB",
            "single 24 GB GPU or a 32 GB memory machine",
            "4-bit KV cache",
            "not a phone, Pi or Broke Boy brain",
            "High kit / small-server-room tier only",
            "Keep small tiers on small models",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)
        self.assertIn("do not promise muse glimmer 1.5 in any kit for sale", self.lower)
        for phrase in (
            "exact hardware being sold",
            "context length that fits",
            "power draw measured",
            "watts, not just ram",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.lower)

    def test_integration_points_keep_local_first_rules(self):
        for phrase in (
            "http://127.0.0.1:11434/v1",
            "one of the local endpoints OffGrid probes",
            "llama.cpp on port 8080 is probed first",
            "offgrid models add Glimmer",
            "muse-glimmer-1.5",
            "--allow-remote",
            "Do not use --allow-remote here.",
            "loopback local-model endpoint",
            "local_endpoint_enabled",
            "local_endpoint_url",
            "local_endpoint_model",
            "takes priority over the embedded model and the LAN peer",
            "does not fall back to the embedded model, a LAN peer or cloud",
            "Testers must not expect Ollama to appear as an embedded model",
            "No account, API key, cloud fallback or telemetry",
            "explicit user action",
            "131,072 tokens",
            "CPU-only build",
            "not in the bundled model catalog",
            "not covered by the embedded resource guard or model proof",
            "offline lessons",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_loopback_endpoint_limits_are_documented(self):
        self.assertNotIn(
            "Command Center cannot use an external Ollama endpoint today", self.plain
        )
        self.assertNotIn(
            "Do not tell testers to look for an Ollama setting in the Command Center",
            self.plain,
        )
        for phrase in (
            "loopback local-model endpoint",
            "Loopback only",
            "127.0.0.1",
            "localhost",
            "::1",
            "refuses credentials, query strings, fragments and every other host",
            "resolves the host once to loopback addresses only and pins the connection",
            "proxies and redirects are disabled",
            "never sends an Authorization header",
            "not started, stopped, downloaded or guarded by OffGrid",
            "not covered by the embedded resource guard or model proof",
            "off by default",
            "Check endpoint",
            "read-only GET /v1/models check",
            "OLLAMA_HOST=127.0.0.1:11434 ollama serve",
            "$env:OLLAMA_HOST=\"127.0.0.1:11434\"; ollama serve",
            "ollama pull muse-glimmer-1.5",
            "High-kit trial checklist for the loopback Ollama endpoint",
            "chat header route note and the model pill",
            "encrypted backup and restore keeps the loopback settings",
            "ignore proxy environment variables and refuse redirects",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)
        self.assertIn("local_endpoint_enabled", self.doc)
        self.assertIn("not downloaded, started, stopped or guarded by OffGrid", self.control)
        self.assertIn("http://127.0.0.1:11434/v1", self.control)

    def test_exact_sale_test_steps_are_listed(self):
        for phrase in (
            "ollama show muse-glimmer-1.5",
            "nvidia-smi for NVIDIA, rocm-smi for AMD, intel_gpu_top for Intel",
            "A 24 GB AMD or Intel GPU kit uses its own tool, not nvidia-smi.",
            "OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q4_0 OLLAMA_CONTEXT_LENGTH=1048576 ollama serve",
            "curl http://127.0.0.1:11434/api/generate",
            "4096, 16384, 32768, 65536, 131072, 262144, 524288 and 1048576",
            "ollama ps",
            "4k, 16k, 32k, 64k, 128k, 256k, 512k and 1M tokens",
            "production context length with safe memory headroom",
            "at least 10% of GPU VRAM and 10% of system RAM free",
            "at least 5 tokens/second",
            "at least 120% of any advertised runtime",
            "at least 20% below",
            "no thermal throttling occurs during the 10-minute sustained run",
            "sustained text generation",
            "watt-hours for one typical coding task",
            "runtime on the actual battery",
            "sudden power loss",
            "dated test report",
            "does not change prices or enable checkout",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.plain)

    def test_documented_local_endpoint_and_command_are_valid(self):
        self.assertIn("http://127.0.0.1:11434/v1", config.CANDIDATE_ENDPOINTS)
        self.assertNotIn("default endpoint `http://127.0.0.1:11434/v1`", self.flat)
        args = cli.build_parser().parse_args(
            [
                "models",
                "add",
                "Glimmer",
                "--url",
                "http://127.0.0.1:11434/v1",
                "--model-id",
                "muse-glimmer-1.5",
            ]
        )
        self.assertEqual(args.command, "models")
        self.assertEqual(args.action, "add")
        self.assertEqual(args.name, "Glimmer")
        self.assertEqual(args.model_url, "http://127.0.0.1:11434/v1")
        self.assertEqual(args.model_id, "muse-glimmer-1.5")

    def test_candidate_is_not_bundled_or_selected_by_setup(self):
        bundled = json.dumps(fullbundle.MODELS, ensure_ascii=False).lower()
        self.assertNotIn("glimmer", bundled)
        self.assertNotIn("muse", bundled)
        choices = json.dumps(easy.MODEL_CHOICES, ensure_ascii=False).lower()
        self.assertNotIn("glimmer", choices)
        self.assertNotIn("muse", choices)

    def test_guide_is_linked_and_packaged(self):
        self.assertIn("[docs/MODEL_KITS.md](docs/MODEL_KITS.md)", self.readme)
        self.assertIn("[MODEL_KITS.md](MODEL_KITS.md)", self.control)
        self.assertIn("docs/MODEL_KITS.md", self.changelog)
        self.assertIn("docs/MODEL_KITS.md", _bundle.MIN_ASSETS)
        self.assertIn("MODEL_KITS.md", fullbundle.DOC_ASSETS)
        self.assertIn('"docs/MODEL_KITS.md"', (REPO_ROOT / "offgrid" / "portable.py").read_text(encoding="utf-8"))
        self.assertIn('"docs/MODEL_KITS.md"', (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("docs/MODEL_KITS.md", (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
        self.assertIn("MODEL_KITS.md", (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
