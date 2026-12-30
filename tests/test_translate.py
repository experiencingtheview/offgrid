"""Tests for offline translation, phrasebook, Field localization and language proofs."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import tarfile
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import cli, i18n, local_tts, phrasebook, translate
from offgrid.config import Config
from offgrid.models import Completion
from offgrid.phone import PhoneGateway
from offgrid.providers import ProviderError
from offgrid.studio import StudioChatRunner, StudioServer
from offgrid.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "offgrid" / "web"

ANSWERS = {
    "Where is the nearest hospital?": "¿Dónde está el hospital más cercano?",
    "I need drinking water.": "Necesito agua potable.",
    "Call an ambulance.": "Llame a una ambulancia.",
    "Do not enter. The building is not safe.": "No entre. El edificio no es seguro.",
    "Necesito ayuda.": "I need help.",
    "¿Dónde está el agua potable?": "Where is the drinking water?",
    "Llame a los servicios de emergencia.": "Call the emergency services.",
    "El fuego no está controlado.": "The fire is not controlled.",
}


def fake_translator(text, source, target):
    return ANSWERS[text]


def fake_request(port, path, method="GET", payload=None, headers=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


class PhrasebookTests(unittest.TestCase):
    def test_spanish_first_phrases_cover_six_categories(self):
        payload = phrasebook.payload("es")
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["spanish_first"])
        self.assertEqual(payload["locale"], "es")
        self.assertEqual(len(payload["categories"]), 6)
        self.assertGreaterEqual(payload["count"], 30)
        ids = [item["id"] for item in payload["phrases"]]
        self.assertEqual(len(ids), len(set(ids)))
        for item in payload["phrases"]:
            self.assertTrue(item["en"] and item["es"] and item["say"])
            self.assertIn(item["category"], [row["id"] for row in payload["categories"]])
        self.assertIn("emergency", ids)
        self.assertIn("do-not-enter", ids)

    def test_search_get_and_speak(self):
        hits = phrasebook.search_phrases("hospital", locale="es")
        self.assertEqual([item["id"] for item in hits], ["hospital"])
        self.assertEqual(phrasebook.speak_text("hospital", "es"), "¿Dónde está el hospital?")
        self.assertEqual(phrasebook.speak_text("hospital", "en"), "Where is the hospital?")
        self.assertIn("no entre", phrasebook.search_phrases("do not enter", locale="en")[0]["es"].lower())
        with self.assertRaises(KeyError):
            phrasebook.get_phrase("not-a-phrase")

    def test_phrasebook_has_no_links_or_network_calls(self):
        source = (ROOT / "offgrid" / "phrasebook.py").read_text(encoding="utf-8")
        self.assertNotIn("http://", source)
        self.assertNotIn("https://", source)
        for forbidden in ("urllib", "requests", "socket", "telemetry.send"):
            self.assertNotIn(forbidden, source)


class LocalizationTests(unittest.TestCase):
    def test_english_and_spanish_ui_have_the_same_keys(self):
        self.assertEqual(set(i18n.FIELD_UI_EN), set(i18n.FIELD_UI_ES))
        self.assertGreaterEqual(len(i18n.FIELD_UI_ES), 60)
        for key in i18n.FIELD_UI_ES:
            self.assertTrue(i18n.FIELD_UI_ES[key].strip(), key)
            self.assertTrue(i18n.FIELD_UI_EN[key].strip(), key)
        self.assertEqual(i18n.t("title", "es"), "OffGrid Field")
        self.assertEqual(i18n.normalize_locale("es-MX"), "es")
        self.assertEqual(i18n.normalize_locale("fr"), "en")

    def test_snapshot_localization_keeps_ids_and_reports_partial_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gateway = PhoneGateway(
                root,
                Config(workspace=str(root), color=False, verbose=0),
                port=0,
                bind_host="127.0.0.1",
                address="127.0.0.1",
            )
            self.addCleanup(gateway.stop, True)
            english = gateway.field_snapshot("en")
            spanish = gateway.field_snapshot("es")
            self.assertEqual(english["locale"], "en")
            self.assertEqual(spanish["locale"], "es")
            self.assertEqual([c["id"] for c in english["cards"]], [c["id"] for c in spanish["cards"]])
            self.assertEqual(
                [c["id"] for c in english["checklists"]],
                [c["id"] for c in spanish["checklists"]],
            )
            self.assertEqual(len(spanish["cards"]), 4)
            self.assertEqual(len(spanish["checklists"]), 5)
            for card in spanish["cards"]:
                self.assertNotEqual(card["title"], "")
                self.assertIn("LLAME PRIMERO", card["text"])
            for checklist in spanish["checklists"]:
                self.assertIn("Comprobaciones:", checklist["text"])
            self.assertEqual(spanish["ui"]["title"], "OffGrid Field")
            self.assertEqual(spanish["phrasebook"]["locale"], "es")
            self.assertEqual(spanish["disclaimer"], i18n.FIELD_DISCLAIMER_ES)
        report = i18n.coverage_report()
        self.assertEqual(report["claim"], "partial")
        self.assertTrue(any("stay in English" in line for line in report["not_covered"]))
        self.assertFalse(any("translation panel: Spanish" in line for line in report["covered"]))


class TranslationCoreTests(unittest.TestCase):
    def test_clean_output_strips_prefix_and_fences(self):
        self.assertEqual(
            translate.clean_translation_output('Translation: "¿Dónde está el hospital?"'),
            "¿Dónde está el hospital?",
        )
        self.assertEqual(
            translate.clean_translation_output("```\nNecesito agua.\n```"),
            "Necesito agua.",
        )
        self.assertEqual(
            translate.clean_translation_output("Español: Hola\nNota: informal"),
            "Hola",
        )
        with self.assertRaises(translate.TranslationError):
            translate.clean_translation_output("   ")

    def test_text_translation_works_both_ways(self):
        en_es = translate.translate_text(
            lambda text, s, t: ANSWERS[text], "Where is the nearest hospital?", source="en", target="es"
        )
        self.assertTrue(en_es["ok"])
        self.assertEqual(en_es["text"], "¿Dónde está el hospital más cercano?")
        self.assertEqual(en_es["language"], "es")
        self.assertEqual(en_es["mode"], "text")
        es_en = translate.translate_text(
            lambda text, s, t: ANSWERS[text], "Necesito ayuda.", source="es", target="en"
        )
        self.assertEqual(es_en["text"], "I need help.")
        self.assertEqual(es_en["language"], "es")

    def test_language_pair_validation_and_empty_input(self):
        with self.assertRaises(translate.TranslationError):
            translate.pair_language("en", "fr")
        with self.assertRaises(translate.TranslationError):
            translate.pair_language("es", "es")
        with self.assertRaises(translate.TranslationError):
            translate.translate_text(fake_translator, "  ", source="en", target="es")
        with self.assertRaises(translate.TranslationError):
            translate.translate_text(fake_translator, "x", source="en", target="es", mode="radio")

    def test_mesh_mode_enforces_byte_budget_on_input_and_output(self):
        ok = translate.translate_text(
            lambda text, s, t: "¿Dónde está el hospital?",
            "Where is the hospital?",
            source="en",
            target="es",
            mode="mesh",
        )
        self.assertEqual(ok["mode"], "mesh")
        self.assertEqual(ok["mesh_limit_bytes"], translate.MESH_MAX_BYTES)
        self.assertLessEqual(ok["bytes"], translate.MESH_MAX_BYTES)
        with self.assertRaises(translate.TranslationError) as too_long_input:
            translate.translate_text(
                fake_translator, "a" * 201, source="en", target="es", mode="mesh"
            )
        self.assertIn("mesh message is too long", str(too_long_input.exception))
        with self.assertRaises(translate.TranslationError) as too_long_output:
            translate.translate_text(
                lambda text, s, t: "é" * 120,
                "short",
                source="en",
                target="es",
                mode="mesh",
            )
        self.assertIn("translated mesh message is too long", str(too_long_output.exception))

    def test_translation_without_proof_is_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = translate.languages_payload(tmp)
            rows = {row["code"]: row for row in payload["languages"]}
            self.assertEqual(rows["en"]["role"], "base")
            self.assertIsNone(rows["en"]["verified"])
            self.assertEqual(rows["es"]["claim"], "unverified")
            self.assertFalse(rows["es"]["verified"])
            self.assertEqual(rows["es"]["reason"], "no_proof")
            self.assertIn("no cloud", payload["policy"].lower())
            self.assertIn("draft", payload["draft_note"].lower())

    def test_no_cloud_or_account_code_in_translate_module(self):
        source = (ROOT / "offgrid" / "translate.py").read_text(encoding="utf-8")
        for forbidden in ("urllib", "requests", "http.client", "socket", "https://"):
            self.assertNotIn(forbidden, source)


class LanguageProofTests(unittest.TestCase):
    def _run(self, root, translator=fake_translator, **kwargs):
        model_file = kwargs.pop("model_file", None)
        if model_file is None and "model_size_gb" not in kwargs:
            models = Path(root) / "models"
            models.mkdir(parents=True, exist_ok=True)
            model_file = models / "tiny.gguf"
            model_file.write_bytes(b"\0" * 2_000_000)
        return translate.run_language_proof(
            root,
            "es",
            translator,
            model_key="tiny-test",
            model_size_gb=kwargs.pop("model_size_gb", None),
            model_file=model_file,
            platform_name=kwargs.pop("platform_name", "test-device"),
            now=lambda: 1_800_000_000.0,
            monotonic=kwargs.pop("monotonic", lambda: 0.0),
            **kwargs,
        )

    @staticmethod
    def _clock(step):
        value = {"t": 0.0}

        def tick():
            value["t"] += step
            return value["t"]

        return tick

    def test_passing_proof_is_saved_and_marks_language_verified_on_that_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            card = self._run(Path(tmp), monotonic=self._clock(0.2))
            self.assertTrue(card["ok"], card)
            self.assertEqual(card["claim"], "verified")
            self.assertEqual(card["reason"], "passed")
            self.assertEqual(card["accuracy"], {"passed": 8, "total": 8, "ratio": 1.0})
            self.assertLessEqual(card["elapsed_seconds"]["average"], 8.0)
            self.assertTrue(card["saved"])
            self.assertEqual(len(card["model_sha256"]), 64)
            self.assertEqual(len(card["device_id"]), 32)
            self.assertEqual(card["model_file"], "tiny.gguf")
            path = translate.proof_path(tmp, "es")
            self.assertTrue(path.is_file())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["suite_version"], translate.SPOT_CHECK_SUITE_VERSION)
            self.assertEqual(len(saved["checks"]), 8)
            good = translate.language_status(tmp, "es", platform_name="test-device")
            self.assertTrue(good["verified"])
            self.assertEqual(good["claim"], "verified")
            self.assertEqual(good["reason"], "passed")
            # A proof from another platform must not teach this device to
            # claim the language as verified.
            other = translate.language_status(tmp, "es", platform_name="other-phone")
            self.assertFalse(other["verified"])
            self.assertEqual(other["claim"], "unverified")
            self.assertEqual(other["reason"], "proof_is_for_another_device")
            self.assertEqual(other["proof_platform"], "test-device")
            # Two phones with the same platform label have different device
            # ids; copying only the proof card to a second workspace fails.
            with tempfile.TemporaryDirectory() as other_tmp:
                copied = translate.proof_path(other_tmp, "es")
                copied.parent.mkdir(parents=True, exist_ok=True)
                copied.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
                second = translate.language_status(other_tmp, "es", platform_name="test-device")
                self.assertFalse(second["verified"])
                self.assertEqual(second["reason"], "proof_is_for_another_device")

    def test_failed_accuracy_keeps_language_unverified_and_saves_the_failure(self):
        def bad_translator(text, source, target):
            return "Lo siento, no puedo traducir eso."

        with tempfile.TemporaryDirectory() as tmp:
            card = self._run(Path(tmp), translator=bad_translator)
            self.assertFalse(card["ok"])
            self.assertEqual(card["claim"], "unverified")
            self.assertEqual(card["reason"], "accuracy_failed")
            self.assertLess(card["accuracy"]["ratio"], 1.0)
            self.assertTrue(card["saved"])
            status = translate.language_status(tmp, "es", platform_name="test-device")
            self.assertFalse(status["verified"])
            self.assertEqual(status["claim"], "unverified")

    def test_slow_proof_and_large_or_unknown_model_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            slow = self._run(Path(tmp), monotonic=self._clock(20.0))
            self.assertFalse(slow["ok"])
            self.assertEqual(slow["reason"], "too_slow")
            self.assertEqual(slow["claim"], "unverified")
        with tempfile.TemporaryDirectory() as tmp:
            card = self._run(Path(tmp), model_size_gb=9.0)
            self.assertFalse(card["ok"])
            self.assertEqual(card["reason"], "model_too_large")
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            card = translate.run_language_proof(
                tmp,
                "es",
                lambda text, s, t: calls.append(text) or "hola",
                model_size_gb=None,
                platform_name="test-device",
            )
            self.assertFalse(card["ok"])
            self.assertEqual(card["reason"], "model_size_unknown")
            self.assertEqual(calls, [])
            self.assertTrue(card["saved"])
        # A self-reported size without a real model file is not accepted.
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            card = translate.run_language_proof(
                tmp,
                "es",
                lambda text, s, t: calls.append(text) or ANSWERS[text],
                model_size_gb=0.4,
                platform_name="test-device",
            )
            self.assertFalse(card["ok"])
            self.assertEqual(card["reason"], "model_file_required")
            self.assertEqual(calls, [])
            self.assertEqual(translate.language_status(tmp, "es", platform_name="test-device")["claim"], "unverified")

    def test_proof_with_unknown_translator_messages_is_redacted(self):
        def leaky(text, source, target):
            raise RuntimeError("provider failed with token=supersecret123")

        with tempfile.TemporaryDirectory() as tmp:
            card = self._run(Path(tmp), translator=leaky)
            self.assertFalse(card["ok"])
            raw = translate.proof_path(tmp, "es").read_text(encoding="utf-8")
            self.assertNotIn("supersecret123", raw)
            self.assertIn("[redacted]", raw)

    def test_old_suite_version_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(self._run(Path(tmp), monotonic=self._clock(0.2))["ok"])
            path = translate.proof_path(tmp, "es")
            card = json.loads(path.read_text(encoding="utf-8"))
            card["suite_version"] = 0
            path.write_text(json.dumps(card), encoding="utf-8")
            status = translate.language_status(tmp, "es", platform_name="test-device")
            self.assertFalse(status["verified"])
            self.assertEqual(status["reason"], "proof_failed")


class TranslationProviderTests(unittest.TestCase):
    class Provider:
        def __init__(self):
            self.calls = []

        def chat(self, messages, **kwargs):
            self.calls.append(messages)
            return Completion(text=ANSWERS[messages[-1].content], prompt_tokens=2, completion_tokens=2)

    def test_prompt_asks_for_only_the_translation(self):
        messages = translate.build_translation_messages("Where is the hospital?", "en", "es")
        self.assertEqual(messages[0].role, "system")
        self.assertIn("Translate", messages[0].content)
        self.assertIn("only the translation", messages[0].content)
        self.assertEqual(messages[1].content, "Where is the hospital?")

    def test_provider_wrapper_uses_local_chat_only(self):
        provider = self.Provider()
        result = translate.translate_with_provider(provider, "I need drinking water.", "en", "es")
        self.assertEqual(result, "Necesito agua potable.")
        self.assertEqual(len(provider.calls), 1)

    def test_cli_refuses_non_local_endpoint_before_any_request(self):
        parser = cli.build_parser()
        args = parser.parse_args(["translate", "text", "--text", "hola", "--endpoint", "https://api.example.com/v1"])
        with self.assertRaises(ProviderError) as error:
            cli._translation_provider(args)
        self.assertIn("private LAN", str(error.exception))

    def test_cli_status_and_phrasebook_json_are_offline_and_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["translate", "status", "--json", "--root", tmp])
            self.assertEqual(code, 0)
            data = json.loads(out.getvalue())
            rows = {row["code"]: row for row in data["languages"]}
            self.assertEqual(rows["es"]["claim"], "unverified")
            self.assertGreaterEqual(data["phrasebook"]["count"], 30)
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["translate", "phrasebook", "hospital", "--json", "--lang", "es"])
            self.assertEqual(code, 0)
            hits = json.loads(out.getvalue())
            self.assertEqual(hits["phrases"][0]["id"], "hospital")


class StudioTranslationTests(unittest.TestCase):
    class Provider:
        def __init__(self):
            self.calls = []

        def health(self):
            return True, ""

        def chat(self, messages, **kwargs):
            self.calls.append(list(messages))
            text = messages[-1].content
            return Completion(text=ANSWERS.get(text, "Hola"), prompt_tokens=3, completion_tokens=3)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(workspace=str(self.root), color=False, verbose=0, command_policy="deny")
        self.provider = self.Provider()
        patcher = mock.patch("offgrid.studio.open_provider", return_value=self.provider)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.runner = StudioChatRunner(self.config, Workspace(str(self.root)))
        self.server = StudioServer("127.0.0.1", 0, self.runner)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.stop)
        self.addCleanup(self.thread.join, 2)

    def test_get_status_shows_unverified_spanish_and_phrasebook(self):
        status, _, body = fake_request(self.server.port, "/v1/offgrid/translate?lang=es")
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        rows = {row["code"]: row for row in data["languages"]}
        self.assertEqual(rows["es"]["claim"], "unverified")
        self.assertFalse(rows["es"]["verified"])
        self.assertIn("draft", data["draft_note"].lower())
        self.assertGreaterEqual(data["phrasebook"]["count"], 30)
        self.assertEqual(data["phrasebook"]["locale"], "es")
        self.assertIn("voice", [m["id"] for m in data["modes"]])

    def test_translate_endpoint_translates_and_reports_verification(self):
        status, _, body = fake_request(
            self.server.port,
            "/v1/offgrid/translate",
            "POST",
            {"text": "I need drinking water.", "source": "en", "target": "es", "mode": "text"},
        )
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertEqual(data["text"], "Necesito agua potable.")
        self.assertTrue(data["ok"])
        self.assertFalse(data["verification"]["verified"])
        self.assertEqual(data["verification"]["claim"], "unverified")
        self.assertEqual(len(self.provider.calls), 1)

    def test_mesh_endpoint_rejects_a_long_message(self):
        status, _, body = fake_request(
            self.server.port,
            "/v1/offgrid/translate",
            "POST",
            {"text": "x" * 201, "source": "en", "target": "es", "mode": "mesh"},
        )
        self.assertEqual(status, 400)
        self.assertIn("mesh message is too long", data_error(body))
        self.assertEqual(self.provider.calls, [])

    def test_proof_endpoint_requires_a_real_model_file_and_ignores_client_size(self):
        status, _, body = fake_request(
            self.server.port,
            "/v1/offgrid/translate/proof",
            "POST",
            {"language": "es", "model_size_gb": 0.4, "model_key": "tiny"},
        )
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "model_size_unknown")
        self.assertEqual(data["claim"], "unverified")
        self.assertEqual(self.provider.calls, [])
        # A real model file in the workspace lets the proof run; its real size
        # and SHA-256 are recorded.
        models = self.root / "models"
        models.mkdir(parents=True, exist_ok=True)
        (models / "tiny.gguf").write_bytes(b"\0" * 2_000_000)
        status, _, body = fake_request(
            self.server.port,
            "/v1/offgrid/translate/proof",
            "POST",
            {"language": "es", "device_label": "test-box"},
        )
        self.assertEqual(status, 200, body)
        card = json.loads(body)
        self.assertTrue(card["ok"], card)
        self.assertEqual(card["claim"], "verified")
        self.assertEqual(card["model_file"], "tiny.gguf")
        self.assertEqual(len(card["model_sha256"]), 64)
        self.assertTrue((self.root / ".offgrid" / "command-center" / "translation-proofs" / "es.json").is_file())
        status, _, body = fake_request(self.server.port, "/v1/offgrid/translate")
        rows = {row["code"]: row for row in json.loads(body)["languages"]}
        self.assertTrue(rows["es"]["verified"])
        self.assertEqual(rows["es"]["claim"], "verified")

    def test_voice_relay_uses_the_hub_loopback_helper(self):
        wav = b"RIFF" + b"\0" * 60
        calls = []

        def fake_voice(path, body, content_type):
            calls.append((path, body, content_type))
            if path == "/transcribe":
                return 200, "application/json", b'{"ok": true, "text": "I need water."}'
            return 200, "audio/wav", wav

        with mock.patch("offgrid.studio._local_voice_call", side_effect=fake_voice):
            status, _, body = fake_request(
                self.server.port,
                "/v1/offgrid/translate/transcribe",
                "POST",
                {"audio_base64": base64.b64encode(b"RIFF" + b"\0" * 60).decode("ascii"), "lang": "en"},
            )
            self.assertEqual(status, 200, body)
            self.assertEqual(json.loads(body)["text"], "I need water.")
            self.assertEqual(calls[0][0], "/transcribe")
            self.assertEqual(calls[0][2], "audio/wav")
            status, headers, body = fake_request(
                self.server.port,
                "/v1/offgrid/translate/speech",
                "POST",
                {"text": "Necesito agua.", "lang": "es"},
            )
            self.assertEqual(status, 200, body)
            self.assertEqual(body, wav)
            self.assertTrue(headers["Content-Type"].startswith("audio/wav"))
            forwarded = json.loads(calls[1][1].decode("utf-8"))
            self.assertEqual(forwarded["lang"], "es")
            self.assertEqual(calls[1][0], "/tts")

    def test_voice_relay_reports_helper_failure_honestly(self):
        with mock.patch(
            "offgrid.studio._local_voice_call",
            return_value=(503, "application/json", b'{"error": "local speech model is missing"}'),
        ):
            status, _, body = fake_request(
                self.server.port,
                "/v1/offgrid/translate/speech",
                "POST",
                {"text": "Hola", "lang": "es"},
            )
        self.assertEqual(status, 503)
        self.assertIn("local speech model is missing", data_error(body))

    def test_translate_endpoints_require_auth_when_key_is_set(self):
        server = StudioServer("127.0.0.1", 0, self.runner, api_key="secret")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, _ = fake_request(server.port, "/v1/offgrid/translate")
            self.assertEqual(status, 401)
            status, _, _ = fake_request(
                server.port,
                "/v1/offgrid/translate",
                "POST",
                {"text": "hola", "source": "es", "target": "en"},
            )
            self.assertEqual(status, 401)
        finally:
            server.stop()
            thread.join(timeout=2)


def data_error(body):
    payload = json.loads(body)
    error = payload.get("error")
    return error.get("message", "") if isinstance(error, dict) else str(error or "")


class LocalSpanishVoiceTests(unittest.TestCase):
    def test_spanish_tts_catalog_entry_has_no_lexicon_and_own_folder(self):
        model = local_tts.catalog("piper-es-es-davefx-medium-int8")
        self.assertEqual(model.lang, "es")
        self.assertEqual(model.model_file, "es_ES-davefx-medium.onnx")
        self.assertEqual(model.lexicon_file, "")
        self.assertEqual(model.archive_sha256, "8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125")
        self.assertIn("es_ES-davefx-medium-int8", model.archive_url)
        self.assertEqual(local_tts.model_id_for_lang("es"), model.id)
        self.assertEqual(local_tts.model_id_for_lang("es-MX"), model.id)
        with mock.patch.dict(os.environ, {"OFFGRID_TTS_MODEL_DIR_ES": "/tmp/es-voice"}, clear=False):
            self.assertEqual(local_tts.default_model_dir("es"), "/tmp/es-voice")
        with self.assertRaises(local_tts.LocalTTSError):
            local_tts.model_id_for_lang("fr")

    def test_spanish_health_message_and_paths(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OFFGRID_TTS_COMMAND", None)
            os.environ.pop("OFFGRID_TTS_ENGINE", None)
            empty = Path(tmp) / "missing"
            status = local_tts.tts_health(empty, lang="es")
            self.assertFalse(status["ok"])
            self.assertIn("--tts-model-es", status["detail"])
            self.assertEqual(status["lang"], "es")
            es_dir = Path(tmp) / "tts-es"
            (es_dir / "espeak-ng-data").mkdir(parents=True)
            (es_dir / "tokens.txt").write_text("a\n", encoding="utf-8")
            (es_dir / "es_ES-davefx-medium.onnx").write_bytes(b"fake")
            paths = local_tts.model_paths(es_dir, "es")
            self.assertEqual(paths["model"], str(es_dir / "es_ES-davefx-medium.onnx"))
            self.assertEqual(paths["lexicon"], "")
            self.assertTrue(paths["data_dir"].endswith("espeak-ng-data"))

    def test_spanish_voice_mock_and_install_without_lexicon(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = local_tts.synthesize_wav("Hola", mock=True, lang="es")
            self.assertTrue(data.startswith(b"RIFF"))
            archive = Path(tmp) / "es.tar.bz2"
            with tarfile.open(archive, "w:bz2") as bundle:
                files = {
                    "es_ES-davefx-medium.onnx": b"onnx",
                    "es_ES-davefx-medium.onnx.json": b"{}",
                    "tokens.txt": b"a\n",
                    "MODEL_CARD": b"card",
                    "espeak-ng-data/phontab": b"data",
                }
                for name, content in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    bundle.addfile(info, io.BytesIO(content))
            dest = Path(tmp) / "installed"
            with mock.patch.dict(os.environ, {"OFFGRID_TTS_ENGINE": "mock"}, clear=False), mock.patch.object(
                local_tts, "verify_sha256", return_value="ok"
            ):
                result = local_tts.install_model(
                    "piper-es-es-davefx-medium-int8", dest, archive_path=archive
                )
            self.assertTrue(result["installed"])
            self.assertEqual(result["model_id"], "piper-es-es-davefx-medium-int8")
            self.assertTrue((dest / "es_ES-davefx-medium.onnx").is_file())
            self.assertTrue((dest / "espeak-ng-data").is_dir())
            self.assertFalse((dest / "lexicon-en-us.txt").exists())
            meta = json.loads((dest / "model.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["lang"], "es")
            self.assertNotIn("https://", json.dumps(result))

    def test_setup_script_and_voice_helper_wire_spanish_voice(self):
        setup = (ROOT / "scripts" / "termux_voice_setup.sh").read_text(encoding="utf-8")
        helper = (ROOT / "scripts" / "termux_voice.py").read_text(encoding="utf-8")
        for marker in (
            "--tts-model-es",
            "vits-piper-es_ES-davefx-medium-int8.tar.bz2",
            "8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125",
            "OFFGRID_TTS_MODEL_DIR_ES",
            "--check-tts-es",
        ):
            self.assertIn(marker, setup)
        for marker in ("--tts-model-dir-es", "tts_model_dir_es", '"tts_es"', "lang=lang"):
            self.assertIn(marker, helper)


class TranslationWebAssetTests(unittest.TestCase):
    def test_translation_panel_is_local_and_uses_safe_dom(self):
        index = (WEB / "index.html").read_text(encoding="utf-8")
        script = (WEB / "offgrid-translate.js").read_text(encoding="utf-8")
        styles = (WEB / "offgrid-translate.css").read_text(encoding="utf-8")
        self.assertIn('<script src="./offgrid-translate.js" defer></script>', index)
        self.assertIn('<link href="./offgrid-translate.css" rel="stylesheet">', index)
        for endpoint in (
            "/v1/offgrid/translate",
            "/v1/offgrid/translate/transcribe",
            "/v1/offgrid/translate/speech",
        ):
            self.assertIn(endpoint, script)
        self.assertIn('credentials: "same-origin"', script)
        self.assertIn("NOT verified on this device", script)
        self.assertGreaterEqual(script.count("textContent"), 10)
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "setInterval("):
            self.assertNotIn(unsafe, script)
        self.assertNotIn("cdn.", script + styles)
        self.assertNotIn("http://", script)
        self.assertNotIn("https://", script)
        self.assertIn("#offgrid-translate-toggle", styles)

    def test_field_page_has_language_selector_and_spanish_phrasebook_assets(self):
        html = (WEB / "phone" / "field.html").read_text(encoding="utf-8")
        script = (WEB / "phone" / "field.js").read_text(encoding="utf-8")
        self.assertIn('id="field-language"', html)
        self.assertIn('value="es"', html)
        self.assertIn("lang=", script)
        self.assertIn("es-ES", script)
        self.assertIn("group_phrasebook", script)
        self.assertIn("phrasebook", script)
        self.assertGreaterEqual(script.count("prepareInstall();"), 2)
        self.assertIn("languageSelect.value", script)
        self.assertNotIn("http://", script)
        self.assertNotIn("https://", script)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FieldHttpSpanishTests(unittest.TestCase):
    def test_field_api_serves_spanish_over_http_after_pairing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gateway = PhoneGateway(
                root,
                Config(workspace=str(root), color=False, verbose=0),
                port=0,
                bind_host="127.0.0.1",
                address="127.0.0.1",
            )
            self.addCleanup(gateway.stop, True)
            pairing = gateway.pair()
            opener = urllib.request.build_opener(NoRedirect)
            try:
                opener.open(pairing["url"], timeout=10)
                self.fail("pairing redirect should not follow")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 302)
                cookie = exc.headers["Set-Cookie"].split(";", 1)[0]
            base = f"http://127.0.0.1:{gateway.port}"
            req = urllib.request.Request(
                base + "/phone/api/field?lang=es", headers={"Cookie": cookie}
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                self.assertEqual(response.status, 200)
                data = json.loads(response.read())
            self.assertEqual(data["locale"], "es")
            self.assertEqual(data["ui"]["title"], "OffGrid Field")
            self.assertEqual(data["cards"][0]["title"], "Primeros auxilios")
            self.assertIn("LLAME PRIMERO", data["cards"][0]["text"])
            self.assertEqual(len(data["cards"]), 4)
            self.assertEqual(len(data["checklists"]), 5)
            self.assertEqual(data["phrasebook"]["locale"], "es")
            page = urllib.request.Request(base + "/phone/field/?lang=es")
            with urllib.request.urlopen(page, timeout=10) as response:
                html = response.read().decode("utf-8")
            self.assertIn('id="field-language"', html)
            self.assertIn('value="es"', html)


class TranslationDocsTests(unittest.TestCase):
    def test_docs_state_the_rules_and_do_not_claim_phone_proof(self):
        doc = (ROOT / "docs" / "TRANSLATION.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        flat = " ".join(doc.replace("**", "").split())
        for phrase in (
            "2.5 GB",
            "8.0 seconds",
            "all 8 spot-checks",
            "200 UTF-8 bytes",
            "no radio transport",
            "NOT verified on this device",
            "have not been verified on phone hardware",
            "has not been heard or timed on a phone",
            "No model proof has been run on phone hardware in this round",
            'claim: "partial"',
            "8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125",
            "127.0.0.1:8100",
            "Automated tests use fakes",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)
        self.assertIn("docs/TRANSLATION.md", readme)
        self.assertIn("docs/TRANSLATION.md", changelog)
        self.assertIn('"docs/TRANSLATION.md"', pyproject)
        self.assertNotIn("Spanish model translation is verified", flat)

    def test_packaging_lists_include_the_translation_doc(self):
        for relative in ("offgrid/portable.py", "offgrid/_bundle.py", ".github/workflows/tests.yml"):
            with self.subTest(path=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                self.assertIn("docs/TRANSLATION.md", text)


if __name__ == "__main__":
    unittest.main()
