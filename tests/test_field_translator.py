"""Tests for the offline Spanish and English phrasebook (field_translator)."""

from __future__ import annotations

import argparse
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from offgrid import field_translator


class PhrasebookTests(unittest.TestCase):
    def test_cards_are_complete_and_balanced(self) -> None:
        rows = field_translator.cards()
        self.assertGreaterEqual(len(rows), 24)
        for category in field_translator.CATEGORIES:
            count = len(field_translator.cards(category))
            self.assertGreaterEqual(count, 8, category)
        ids = [card["id"] for card in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for card in rows:
            with self.subTest(card=card["id"]):
                self.assertIn(card["category"], field_translator.CATEGORIES)
                self.assertTrue(card["en"].strip())
                self.assertTrue(card["es"].strip())
                self.assertTrue(card["note"].strip())
                self.assertNotEqual(card["en"], card["es"])

    def test_disclaimer_is_plain_and_calls_services_first(self) -> None:
        text = field_translator.disclaimer()
        self.assertEqual(text, field_translator.DISCLAIMER)
        self.assertIn("not medical or legal advice", text.lower())
        self.assertIn("local emergency services", text.lower())
        for card in field_translator.cards():
            if card["category"] == "emergency":
                self.assertIn(
                    "local emergency services",
                    card["note"].lower(),
                    card["id"],
                )

    def test_list_filter_and_language(self) -> None:
        rows = field_translator.cards("medical", "es")
        self.assertEqual(len(rows), 8)
        for card in rows:
            self.assertEqual(card["category"], "medical")
            self.assertEqual(card["text"], card["es"])
        english = field_translator.cards("mechanical", "en")
        self.assertTrue(all(card["text"] == card["en"] for card in english))

    def test_find_and_validation(self) -> None:
        card = field_translator.find("call-ambulance")
        self.assertEqual(card["es"], "Llame a una ambulancia.")
        with self.assertRaises(field_translator.TranslatorError):
            field_translator.find("missing-card")
        with self.assertRaises(field_translator.TranslatorError):
            field_translator.cards(lang="fr")
        with self.assertRaises(field_translator.TranslatorError):
            field_translator.cards(category="unknown")
        with self.assertRaises(field_translator.TranslatorError):
            field_translator.search("")

    def test_search_works_in_both_languages(self) -> None:
        by_english = field_translator.search("chest pain", lang="en")
        self.assertEqual([card["id"] for card in by_english], ["chest-pain"])
        self.assertEqual(by_english[0]["text"], "I have chest pain.")
        by_spanish = field_translator.search("dolor en el pecho", lang="es")
        self.assertEqual([card["id"] for card in by_spanish], ["chest-pain"])
        self.assertEqual(by_spanish[0]["text"], "Tengo dolor en el pecho.")
        self.assertEqual(field_translator.search("zzzz-no-match"), [])

    def test_translate_both_directions_tolerates_case_and_punctuation(self) -> None:
        forward = field_translator.translate("  CALL an ambulance! ", source="en")
        self.assertIsNotNone(forward)
        self.assertEqual(forward["id"], "call-ambulance")
        self.assertEqual(forward["translation"], "Llame a una ambulancia.")
        self.assertEqual(forward["target_lang"], "es")
        backward = field_translator.translate("llame a una ambulancia", source="es")
        self.assertIsNotNone(backward)
        self.assertEqual(backward["translation"], "Call an ambulance.")
        self.assertEqual(backward["target_lang"], "en")
        self.assertIsNone(field_translator.translate("not in the book", source="en"))


class SpeechTests(unittest.TestCase):
    def test_speak_uses_injected_local_speaker(self) -> None:
        seen = []

        def speaker(text: str, voice: str = "") -> tuple:
            seen.append((text, voice))
            return True, "spoken locally"

        result = field_translator.speak("flat-tire", lang="es", speaker=speaker)
        self.assertTrue(result["ok"])
        self.assertTrue(result["local_only"])
        self.assertEqual(result["engine"], "local")
        self.assertEqual(result["text"], "El neumático está desinflado.")
        self.assertEqual(result["phrase_id"], "flat-tire")
        self.assertEqual(seen, [("El neumático está desinflado.", "")])
        self.assertIn("spoken locally", result["message"])

    def test_speak_reports_failure_and_exception_plainly(self) -> None:
        failed = field_translator.speak(
            "need-help", speaker=lambda text: (False, "No local voice engine was found.")
        )
        self.assertFalse(failed["ok"])
        self.assertIn("No local voice", failed["message"])

        def broken(text: str) -> tuple:
            raise RuntimeError("audio device missing")

        errored = field_translator.speak("need-help", speaker=broken)
        self.assertFalse(errored["ok"])
        self.assertIn("audio device missing", errored["message"])
        self.assertTrue(errored["local_only"])

    def test_speak_default_uses_existing_local_engine(self) -> None:
        with mock.patch("offgrid.voice.speak", return_value=(True, "spoken")) as patch:
            result = field_translator.speak("call-ambulance", lang="en")
        self.assertTrue(result["ok"])
        self.assertTrue(patch.called)
        with mock.patch(
            "offgrid.voice.speak", return_value=(False, "No local voice engine was found.")
        ):
            missing = field_translator.speak("call-ambulance", lang="en")
        self.assertFalse(missing["ok"])
        self.assertIn("No local voice", missing["message"])
        self.assertTrue(missing["local_only"])

    def test_listen_without_recognizer_is_honest(self) -> None:
        result = field_translator.listen()
        self.assertFalse(result["ok"])
        self.assertIsNone(result["matched_card"])
        self.assertEqual(result["transcript"], "")
        self.assertIn("no audio", result["message"].lower())
        self.assertTrue(result["local_only"])

    def test_listen_with_injected_recognizer_matches_both_languages(self) -> None:
        result = field_translator.listen(
            recognizer=lambda seconds: (True, "¿Dónde le duele?", ""),
            lang="es",
            seconds=3.0,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["transcript"], "¿Dónde le duele?")
        self.assertEqual(result["matched_card"]["id"], "where-does-it-hurt")
        self.assertEqual(result["matched_card"]["translation"], "Where does it hurt?")
        self.assertTrue(result["local_only"])

        english = field_translator.listen(
            recognizer=lambda: "The engine will not start.", lang="en"
        )
        self.assertTrue(english["ok"])
        self.assertEqual(english["matched_card"]["id"], "engine-wont-start")
        self.assertEqual(english["matched_card"]["translation"], "El motor no arranca.")

    def test_listen_reports_unknown_and_failed_recognizer(self) -> None:
        unknown = field_translator.listen(
            recognizer=lambda seconds: (True, "something not in the book", ""),
            lang="en",
        )
        self.assertTrue(unknown["ok"])
        self.assertIsNone(unknown["matched_card"])
        self.assertIn("No saved card", unknown["message"])

        failed = field_translator.listen(
            recognizer=lambda seconds: (False, "", "microphone is off"), lang="en"
        )
        self.assertFalse(failed["ok"])
        self.assertIn("microphone is off", failed["message"])


class TranslatorCliTests(unittest.TestCase):
    def _run(self, argv):
        parser = argparse.ArgumentParser(prog="offgrid translator")
        field_translator.add_arguments(parser)
        args = parser.parse_args(argv)
        out = io.StringIO()
        with redirect_stdout(out):
            code = field_translator.handle_cli(args)
        return code, out.getvalue()

    def test_list_show_and_search_json(self) -> None:
        code, out = self._run(["list", "--category", "emergency", "--lang", "es", "--json"])
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(row["category"] == "emergency" for row in rows))
        self.assertTrue(all(row["text"] == row["es"] for row in rows))

        code, out = self._run(["show", "fuel-leak", "--json", "--workspace", "ignored"])
        self.assertEqual(code, 0)
        card = json.loads(out)
        self.assertEqual(card["id"], "fuel-leak")
        self.assertIn("combustible", card["es"].lower())

        code, out = self._run(["search", "ambulance", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual([row["id"] for row in json.loads(out)], ["call-ambulance"])

        code, out = self._run(["categories", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), ["emergency", "medical", "mechanical"])

    def test_translate_and_errors_are_plain(self) -> None:
        code, out = self._run(["translate", "Call the police.", "--lang", "en"])
        self.assertEqual(code, 0)
        self.assertIn("Llame a la policía.", out)
        code, out = self._run(["translate", "nothing here", "--json"])
        self.assertEqual(code, 1)
        self.assertIsNone(json.loads(out)["card"])
        code, out = self._run(["show", "missing"])
        self.assertEqual(code, 2)
        self.assertIn("could not finish", out)

    def test_say_and_listen_cli(self) -> None:
        with mock.patch(
            "offgrid.voice.speak", return_value=(False, "No local voice engine was found.")
        ):
            code, out = self._run(["say", "need-help", "--lang", "es", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertEqual(data["text"], "Necesito ayuda.")
        self.assertTrue(data["local_only"])

        code, out = self._run(["listen", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertIn("no audio", data["message"].lower())


class TranslatorSourceTests(unittest.TestCase):
    def test_no_network_imports_in_module(self) -> None:
        source = (
            Path(__file__).resolve().parents[1]
            / "offgrid"
            / "field_translator.py"
        ).read_text(encoding="utf-8")
        forbidden = re.compile(
            r"^\s*(?:import|from)\s+(?:urllib|requests|socket|http\.client|httpx|aiohttp|openai)\b",
            re.MULTILINE,
        )
        self.assertIsNone(forbidden.search(source))
        self.assertNotIn("urlopen", source)


if __name__ == "__main__":
    unittest.main()
