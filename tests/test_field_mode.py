import math
import tempfile
import unittest
from pathlib import Path

from offgrid import field_mode as fm


class EmergencyCardTests(unittest.TestCase):
    def test_exactly_the_four_safe_cards_exist(self):
        cards = fm.emergency_cards()
        self.assertEqual([card["id"] for card in cards], ["first_aid", "water", "fire", "power"])
        self.assertEqual(fm.CARD_IDS, ("first_aid", "water", "fire", "power"))
        for card in cards:
            self.assertGreaterEqual(len(card["steps"]), 3)
            self.assertGreaterEqual(len(card["do_not"]), 2)
            self.assertEqual(card["disclaimer"], fm.CARD_DISCLAIMER)
            self.assertIn("not medical or professional advice", card["disclaimer"])
            self.assertIn("local emergency services", card["disclaimer"])
            for chunk in [card["intro"], card["call_first"], *card["steps"], *card["do_not"]]:
                self.assertTrue(chunk.strip())
                self.assertLessEqual(len(chunk), fm.MAX_SPEECH_CHARS)
                self.assertFalse(any(ord(ch) < 32 or ord(ch) == 127 for ch in chunk))

    def test_cards_call_for_help_first_and_refuse_dangerous_acts(self):
        first_aid = fm.get_emergency_card("first_aid")
        self.assertIn("Call local emergency services first", first_aid["call_first"])
        self.assertTrue(any("chest compressions" in step for step in first_aid["steps"]))
        self.assertTrue(any("Do not move a person" in item for item in first_aid["do_not"]))

        fire = fm.get_emergency_card("fire")
        self.assertIn("Call local emergency services first", fire["call_first"])
        joined_fire = " ".join([*fire["steps"], *fire["do_not"]])
        self.assertIn("Do not use water on electrical, oil or grease fires.", joined_fire)

        power = fm.get_emergency_card("power")
        joined_power = " ".join([*power["steps"], *power["do_not"]])
        self.assertIn("Backfeeding can kill utility workers.", joined_power)
        self.assertIn("Do not work on live mains wiring", joined_power)
        self.assertIn("Carbon monoxide can kill.", joined_power)
        self.assertNotIn("connect a generator to house wiring without", " ".join(power["do_not"]).lower())

        water = fm.get_emergency_card("water")
        joined_water = " ".join([*water["steps"], *water["do_not"]])
        self.assertIn("rolling boil for at least 1 minute", joined_water)
        self.assertIn("Do not drink untreated surface water", joined_water)
        self.assertIn("Follow local public-health advice", water["call_first"])

    def test_lookup_aliases_bounds_and_copying(self):
        self.assertEqual(fm.get_emergency_card("First-Aid")["id"], "first_aid")
        self.assertEqual(fm.get_emergency_card("drinking water")["id"], "water")
        self.assertEqual(fm.get_emergency_card("electrical")["id"], "power")
        for bad in ("unknown", "x" * (fm.MAX_ID_CHARS + 1), "", None, 7):
            with self.assertRaises(fm.FieldModeError):
                fm.get_emergency_card(bad)
        first = fm.emergency_cards()
        first[0]["title"] = "changed"
        self.assertEqual(fm.emergency_cards()[0]["title"], "First aid")
        original = fm.get_emergency_card("water")
        original["steps"].append("changed")
        self.assertNotIn("changed", fm.get_emergency_card("water")["steps"])

    def test_printable_plain_text_is_copyable_and_safe(self):
        text = fm.card_plain_text("first_aid")
        self.assertEqual(text, fm.card_plain_text("first_aid"))
        self.assertIn("FIRST AID", text)
        self.assertIn("CALL FIRST:", text)
        self.assertIn("1. ", text)
        self.assertIn("- Do not move a person", text)
        self.assertIn(fm.CARD_DISCLAIMER, text)
        self.assertNotIn("\x00", text)
        self.assertTrue(text.endswith("\n"))
        all_text = fm.all_cards_plain_text()
        for title in ("FIRST AID", "WATER", "FIRE", "POWER"):
            self.assertIn(title, all_text)
        self.assertIn(fm.CARD_DISCLAIMER, all_text)
        self.assertLessEqual(len(all_text), 24_000)
        with self.assertRaises(fm.FieldModeError):
            fm.card_plain_text("missing")


class FieldChecklistTests(unittest.TestCase):
    def test_checklists_have_steps_and_links_to_existing_learning_and_library(self):
        known_topics = {"survival-priorities", "water-purification", "fire-safety", "first-aid-basics", "electrical-safety", "energy-battery-basics"}
        known_collections = {"water", "medicine", "medicine-wiki", "disaster", "appropedia"}
        items = fm.field_checklists()
        self.assertEqual(
            [item["id"] for item in items],
            [
                "before_work",
                "water",
                "fire",
                "first_aid",
                "power",
                "cistern_disinfection",
                "battery_fire",
                "road_stop_lines",
                "night_power",
                "drone_repeater_flight",
            ],
        )
        for item in items:
            self.assertGreaterEqual(len(item["steps"]), 4)
            self.assertGreaterEqual(len(item["stop_conditions"]), 2)
            self.assertTrue(item["links"])
            sections = set()
            for link in item["links"]:
                self.assertEqual(set(link), {"section", "target", "label"})
                sections.add(link["section"])
                if link["section"] == "learn":
                    self.assertIn(link["target"], known_topics)
                elif link["section"] == "library":
                    self.assertIn(link["target"], known_collections)
                self.assertTrue(link["label"].strip())
            self.assertTrue(sections.issubset({"learn", "library"}))
        plain = fm.checklist_plain_text("water")
        self.assertIn("MAKE WATER SAFE", plain)
        self.assertIn("Stop conditions:", plain)
        self.assertIn(fm.CARD_DISCLAIMER, plain)
        with self.assertRaises(fm.FieldModeError):
            fm.get_field_checklist("missing")
        with self.assertRaises(fm.FieldModeError):
            fm.get_field_checklist("x" * 200)

    def test_checklist_plain_text_does_not_rescan_saved_guides(self):
        from unittest import mock

        with mock.patch.object(
            fm,
            "saved_guide_links",
            side_effect=AssertionError("plain checklist text should not list guides"),
        ):
            plain = fm.checklist_plain_text("water")
        self.assertIn("MAKE WATER SAFE", plain)
        self.assertIn("Stop conditions:", plain)
        with self.assertRaises(fm.FieldModeError):
            fm.checklist_plain_text("missing")

    def test_checklist_plain_text_has_no_unused_root_argument(self):
        import inspect

        signature = inspect.signature(fm.checklist_plain_text)
        self.assertEqual(list(signature.parameters), ["checklist_id"])
        with self.assertRaises(TypeError):
            fm.checklist_plain_text("water", Path("."))

    def test_round_eleven_safety_sheets_are_printable_checklists(self):
        expected = {
            "cistern_disinfection": ("CISTERN", "bleach", "local health department"),
            "battery_fire": ("BATTERY FIRE", "Do not touch", "local emergency services"),
            "road_stop_lines": ("ROAD AND TRAIL", "Never enter flood water", "downed power line"),
            "night_power": ("NIGHT POWER", "Never silence", "critical loads exceed"),
        }
        items = {item["id"]: item for item in fm.field_checklists()}
        for checklist_id, markers in expected.items():
            with self.subTest(checklist_id=checklist_id):
                self.assertIn(checklist_id, items)
                item = items[checklist_id]
                self.assertGreaterEqual(len(item["steps"]), 4)
                self.assertGreaterEqual(len(item["stop_conditions"]), 2)
                self.assertTrue(item["links"])
                plain = fm.checklist_plain_text(checklist_id)
                self.assertIn("Stop conditions:", plain)
                self.assertIn(fm.CARD_DISCLAIMER, plain)
                for marker in markers:
                    self.assertIn(marker, plain)
                self.assertNotIn("\x00", plain)
                self.assertLessEqual(len(plain), fm.MAX_PLAIN_TEXT_CHARS)

    def test_saved_guides_become_links_when_root_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guides = root / ".offgrid" / "guides"
            guides.mkdir(parents=True)
            (guides / "solar.md").write_text("# Build guide: Roof solar\n\n- [ ] Mount panel\n", encoding="utf-8")
            links = fm.saved_guide_links(root)
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["section"], "guides")
            self.assertEqual(links[0]["label"], "Roof solar")
            self.assertEqual(links[0]["target"], ".offgrid/guides/solar.md")
            items = fm.field_checklists(root)
            self.assertEqual(items[0]["saved_guides"], links)
            self.assertEqual(fm.saved_guide_links(root / "missing"), [])
            self.assertEqual(fm.saved_guide_links(None), [])

    def test_overview_summarises_cards_checklists_and_power_rules(self):
        overview = fm.field_mode_overview()
        self.assertEqual(overview["title"], "Field mode")
        self.assertEqual(overview["disclaimer"], fm.CARD_DISCLAIMER)
        self.assertEqual([card["id"] for card in overview["cards"]], ["first_aid", "water", "fire", "power"])
        self.assertEqual(len(overview["checklists"]), len(fm.CHECKLIST_IDS))
        phrases = [item["phrase"] for item in overview["voice_commands"]]
        for phrase in ("next", "previous", "repeat", "stop", "emergency", "water", "fire", "first aid", "power"):
            self.assertIn(phrase, phrases)
        self.assertEqual(overview["low_power"]["pause_battery_percent"], 20.0)
        self.assertEqual(overview["low_power"]["pause_temperature_c"], 40.0)
        self.assertIsNone(overview["speech"])

    def test_overview_includes_speech_status_when_given(self):
        speech = fm.FieldSpeech(health=lambda: {"ok": True, "backend": "mock", "detail": "test"})
        overview = fm.field_mode_overview(speech=speech)
        self.assertEqual(overview["speech"]["backend"], "mock")
        self.assertTrue(overview["speech"]["ok"])


class VoiceCommandTests(unittest.TestCase):
    def test_phrase_matching_returns_simple_intents(self):
        cases = {
            "next": "next",
            "Next please.": "next",
            "go on": "next",
            "previous": "previous",
            "go back": "previous",
            "say that again": "repeat",
            "repeat": "repeat",
            "stop now": "stop",
            "quiet": "stop",
            "emergency": "emergency",
            "help": "emergency",
            "water": "water",
            "I need drinking water": "water",
            "boil water": "water",
            "fire": "fire",
            "there is smoke": "fire",
            "first aid": "first_aid",
            "first-aid": "first_aid",
            "she needs medical help": "first_aid",
            "power": "power",
            "start the generator": "power",
            "battery is hot": "power",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                result = fm.match_voice_command(text)
                self.assertTrue(result["known"])
                self.assertEqual(result["intent"], expected)
        self.assertEqual(fm.match_voice_command("first aid")["target"], "first_aid")
        self.assertEqual(fm.match_voice_command("water")["target"], "water")
        self.assertEqual(fm.match_voice_command("next")["target"], None)

    def test_unknown_short_words_and_bounds(self):
        for text in ("banana", "firefighter", "waterproof", "nextdoor", "powerful", ""):
            result = fm.match_voice_command(text)
            self.assertFalse(result["known"])
            self.assertEqual(result["intent"], "unknown")
            self.assertIsNone(result["target"])
        with self.assertRaises(fm.FieldModeError):
            fm.match_voice_command(None)
        with self.assertRaises(fm.FieldModeError):
            fm.match_voice_command("next " * 100)
        with self.assertRaises(fm.FieldModeError):
            fm.match_voice_command(12)

    def test_voice_input_strips_controls_and_redacts_secrets(self):
        result = fm.match_voice_command("next\x00\x07")
        self.assertEqual(result["intent"], "next")
        self.assertNotIn("\x00", result["raw"])
        secret = fm.match_voice_command("token=abc12345 next")
        self.assertEqual(secret["intent"], "next")
        self.assertNotIn("abc12345", secret["raw"])
        self.assertIn("[redacted]", secret["raw"])
        long_raw = fm.match_voice_command("next " + "a" * 150)
        self.assertLessEqual(len(long_raw["raw"]), fm.MAX_RAW_CHARS)
        self.assertTrue(long_raw["raw"].endswith("..."))


class FieldReaderTests(unittest.TestCase):
    def test_sequence_navigation_repeat_stop_and_wrap_bounds(self):
        reader = fm.FieldReader()
        self.assertEqual(reader.index, 0)
        self.assertGreater(reader.total, 20)
        self.assertEqual(reader.current()["kind"], "overview")
        self.assertIn("first aid", reader.current()["text"].lower())

        first = reader.go_next()
        self.assertTrue(first["changed"])
        self.assertEqual(first["index"], 1)
        self.assertEqual(first["slide"]["card_id"], "first_aid")
        again = reader.repeat()
        self.assertTrue(again["repeated"])
        self.assertEqual(again["index"], 1)
        self.assertFalse(again["changed"])
        back = reader.go_previous()
        self.assertEqual(back["index"], 0)
        clamped = reader.go_previous()
        self.assertEqual(clamped["index"], 0)
        self.assertFalse(clamped["changed"])

        stopped = reader.stop()
        self.assertTrue(stopped["stopped"])
        self.assertFalse(stopped["active"])
        self.assertFalse(stopped["slide"]["active"])
        resumed = reader.repeat()
        self.assertFalse(resumed["stopped"])
        self.assertTrue(resumed["active"])

        while reader.index < reader.total - 1:
            reader.go_next()
        end = reader.go_next()
        self.assertEqual(end["index"], reader.total - 1)
        self.assertFalse(end["changed"])
        self.assertEqual(end["message"], "End of field guide.")

    def test_every_slide_is_bounded_and_safe(self):
        reader = fm.FieldReader()
        seen = set()
        for _ in range(reader.total):
            slide = reader.current()
            self.assertTrue(slide["text"].strip())
            self.assertLessEqual(len(slide["text"]), fm.MAX_SPEECH_CHARS)
            self.assertFalse(any(ord(ch) < 32 or ord(ch) == 127 for ch in slide["text"]))
            self.assertIn(slide["kind"], {"overview", "card", "checklist"})
            seen.add(slide["kind"])
            reader.go_next()
        self.assertEqual(seen, {"overview", "card", "checklist"})

    def test_voice_navigation_and_topic_selection(self):
        reader = fm.FieldReader()
        result = reader.handle_voice("water")
        self.assertTrue(result["handled"])
        self.assertEqual(result["intent"], "water")
        self.assertEqual(result["slide"]["card_id"], "water")
        self.assertEqual(result["slide"]["step"], None)
        self.assertIn("Water.", result["slide"]["text"])

        result = reader.handle_voice("first aid")
        self.assertEqual(result["slide"]["card_id"], "first_aid")
        result = reader.handle_voice("fire")
        self.assertEqual(result["slide"]["card_id"], "fire")
        result = reader.handle_voice("power")
        self.assertEqual(result["slide"]["card_id"], "power")

        result = reader.handle_voice("next")
        self.assertEqual(result["slide"]["card_id"], "power")
        self.assertEqual(result["slide"]["step"], 1)
        result = reader.handle_voice("previous")
        self.assertEqual(result["slide"]["step"], None)
        result = reader.handle_voice("repeat")
        self.assertTrue(result["repeated"])
        result = reader.handle_voice("stop")
        self.assertTrue(result["stopped"])
        result = reader.handle_voice("next")
        self.assertFalse(result["stopped"])

        result = reader.handle_voice("emergency")
        self.assertTrue(result["handled"])
        self.assertEqual(result["index"], 0)
        self.assertEqual(result["slide"]["kind"], "overview")

        before = reader.index
        result = reader.handle_voice("banana")
        self.assertFalse(result["handled"])
        self.assertEqual(result["intent"], "unknown")
        self.assertEqual(reader.index, before)

    def test_voice_next_previous_and_repeat_reach_checklists(self):
        reader = fm.FieldReader()
        checklist_ids = [item["id"] for item in fm.field_checklists()]
        self.assertTrue(checklist_ids)
        for _ in range(reader.total):
            if reader.current()["kind"] == "checklist":
                break
            reader.go_next()
        first = reader.current()
        self.assertEqual(first["kind"], "checklist")
        self.assertEqual(first["checklist_id"], checklist_ids[0])
        self.assertIsNone(first["step"])
        repeated = reader.handle_voice("repeat")
        self.assertTrue(repeated["repeated"])
        self.assertEqual(repeated["slide"]["checklist_id"], checklist_ids[0])
        self.assertEqual(repeated["index"], first["index"])
        previous = reader.handle_voice("previous")
        self.assertEqual(previous["slide"]["kind"], "card")
        forward = reader.handle_voice("next")
        self.assertEqual(forward["slide"]["checklist_id"], checklist_ids[0])
        seen = [checklist_ids[0]]
        while reader.index < reader.total - 1:
            step = reader.go_next()
            checklist_id = step["slide"].get("checklist_id")
            if checklist_id and checklist_id not in seen:
                seen.append(checklist_id)
            if len(seen) == len(checklist_ids):
                break
        self.assertEqual(seen, checklist_ids)

    def test_unknown_voice_and_bad_card_and_no_checklists(self):
        reader = fm.FieldReader(include_checklists=False)
        kinds = set()
        for _ in range(reader.total):
            kinds.add(reader.current()["kind"])
            reader.go_next()
        self.assertNotIn("checklist", kinds)
        with self.assertRaises(fm.FieldModeError):
            reader.select_card("not-a-card")
        with self.assertRaises(fm.FieldModeError):
            reader.select_card("x" * 200)
        self.assertEqual(reader.select_card("first-aid")["slide"]["card_id"], "first_aid")
        monkey = reader.current()
        monkey["text"] = "changed"
        self.assertNotEqual(reader.current()["text"], "changed")


class FieldSpeechTests(unittest.TestCase):
    def test_unavailable_engine_never_pretends_or_synthesizes(self):
        called = {"synth": False}

        def synth(text, out_path=None):
            called["synth"] = True
            return b"RIFFxxxxWAVE"

        speech = fm.FieldSpeech(
            health=lambda: {"ok": False, "backend": "unconfigured", "detail": "model missing"},
            synthesize=synth,
        )
        status = speech.status()
        self.assertFalse(status["ok"])
        self.assertFalse(status["available"])
        self.assertIn("model missing", status["detail"])
        result = speech.speak("Wash your hands.")
        self.assertFalse(result["ok"])
        self.assertFalse(result["available"])
        self.assertEqual(result["audio"], b"")
        self.assertEqual(result["bytes"], 0)
        self.assertEqual(result["path"], "")
        self.assertIn("model missing", result["reason"])
        self.assertFalse(called["synth"])

    def test_available_engine_returns_audio_and_path(self):
        received = {}

        def synth(text, out_path=None):
            received["text"] = text
            received["out_path"] = out_path
            if out_path is not None:
                Path(out_path).write_bytes(b"RIFF" + b"\x00" * 8 + b"WAVE")
                return Path(out_path).read_bytes()
            return b"RIFFxxxxWAVE"

        speech = fm.FieldSpeech(
            health=lambda: {"ok": True, "backend": "mock", "detail": "test tone"},
            synthesize=synth,
        )
        result = speech.speak("Boil the water.")
        self.assertTrue(result["ok"])
        self.assertTrue(result["available"])
        self.assertEqual(result["backend"], "mock")
        self.assertEqual(result["spoken"], "Boil the water.")
        self.assertEqual(result["audio"], b"RIFFxxxxWAVE")
        self.assertEqual(result["bytes"], 12)
        self.assertEqual(result["mime"], "audio/wav")
        self.assertEqual(result["path"], "")
        self.assertIsNone(received["out_path"])

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "card.wav"
            result = speech.speak("Drink water.", out_path=target)
            self.assertTrue(result["ok"])
            self.assertEqual(result["path"], str(target))
            self.assertEqual(received["out_path"], target)
            self.assertTrue(target.is_file())

    def test_speech_text_is_bounded_cleaned_and_redacted(self):
        seen = []

        def synth(text, out_path=None):
            seen.append(text)
            return b"RIFFxxxxWAVE"

        speech = fm.FieldSpeech(
            health=lambda: {"ok": True, "backend": "mock", "detail": "ok"},
            synthesize=synth,
        )
        result = speech.speak("hello\x00\x07 world")
        self.assertTrue(result["ok"])
        self.assertEqual(result["spoken"], "hello world")
        self.assertNotIn("\x00", seen[0])

        secret = speech.speak("my password=hunter2 next")
        self.assertNotIn("hunter2", secret["spoken"])
        self.assertIn("[redacted]", secret["spoken"])
        self.assertNotIn("hunter2", seen[-1])

        with self.assertRaises(fm.FieldModeError):
            speech.speak("x" * (fm.MAX_SPEECH_CHARS + 1))
        with self.assertRaises(fm.FieldModeError):
            speech.speak("")
        with self.assertRaises(fm.FieldModeError):
            speech.speak("   \x00  ")
        with self.assertRaises(fm.FieldModeError):
            speech.speak(None)

    def test_engine_failure_and_bad_audio_are_clear_unavailable_results(self):
        def broken(text, out_path=None):
            raise RuntimeError("speaker broke")

        speech = fm.FieldSpeech(
            health=lambda: {"ok": True, "backend": "command", "detail": "ok"},
            synthesize=broken,
        )
        result = speech.speak("Read this card.")
        self.assertFalse(result["ok"])
        self.assertFalse(result["available"])
        self.assertIn("speaker broke", result["detail"])
        self.assertEqual(result["audio"], b"")

        bad_health = fm.FieldSpeech(health=lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        status = bad_health.status()
        self.assertFalse(status["ok"])
        self.assertIn("boom", status["detail"])

        bad_shape = fm.FieldSpeech(health=lambda: "yes", synthesize=lambda text, out_path=None: b"x")
        self.assertFalse(bad_shape.status()["ok"])

        for audio in (b"", "not bytes", None):
            speech = fm.FieldSpeech(
                health=lambda: {"ok": True, "backend": "mock", "detail": "ok"},
                synthesize=lambda text, out_path=None, audio=audio: audio,
            )
            result = speech.speak("Read this card.")
            self.assertFalse(result["ok"])
            self.assertIn("no audio", result["detail"])

    def test_speak_text_wrapper_and_max_chars_override(self):
        result = fm.speak_text(
            "Short line.",
            health=lambda: {"ok": True, "backend": "mock", "detail": "ok"},
            synthesize=lambda text, out_path=None: b"RIFFxxxxWAVE",
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["spoken"], "Short line.")
        small = fm.FieldSpeech(
            health=lambda: {"ok": True, "backend": "mock", "detail": "ok"},
            synthesize=lambda text, out_path=None: b"RIFFxxxxWAVE",
            max_chars=5,
        )
        with self.assertRaises(fm.FieldModeError):
            fm.speak_text("one two three four", speech=small)


class HeavyJobRuleTests(unittest.TestCase):
    def test_default_pause_thresholds(self):
        paused = fm.heavy_job_decision(battery_percent=20)
        self.assertTrue(paused["pause"])
        self.assertEqual(paused["action"], "pause")
        self.assertTrue(paused["reasons"])
        self.assertIn("20%", paused["reasons"][0])

        self.assertFalse(fm.heavy_job_decision(battery_percent=20.1)["pause"])
        self.assertEqual(fm.heavy_job_decision(battery_percent=50)["action"], "ok")
        self.assertFalse(fm.heavy_job_decision()["pause"])
        self.assertFalse(fm.heavy_job_decision(battery_percent=None, temperature_c=None)["pause"])

        hot = fm.heavy_job_decision(temperature_c=40)
        self.assertTrue(hot["pause"])
        self.assertIn("40 C", hot["reasons"][0])
        self.assertFalse(fm.heavy_job_decision(temperature_c=39.9)["pause"])

        charging = fm.heavy_job_decision(battery_percent=5, charging=True)
        self.assertFalse(charging["pause"])
        self.assertEqual(charging["action"], "ok")
        charging_hot = fm.heavy_job_decision(battery_percent=5, temperature_c=41, charging=True)
        self.assertTrue(charging_hot["pause"])
        self.assertEqual(len(charging_hot["reasons"]), 1)

        both = fm.heavy_job_decision(battery_percent=10, temperature_c=45)
        self.assertTrue(both["pause"])
        self.assertEqual(len(both["reasons"]), 2)

    def test_hysteresis_waits_for_resume_levels(self):
        hold_battery = fm.heavy_job_decision(battery_percent=25, previously_paused=True)
        self.assertTrue(hold_battery["pause"])
        self.assertEqual(hold_battery["action"], "hold_pause")
        self.assertIn("30%", hold_battery["reasons"][0])

        resume_battery = fm.heavy_job_decision(battery_percent=30, previously_paused=True)
        self.assertFalse(resume_battery["pause"])
        self.assertEqual(resume_battery["action"], "resume")

        resume_charge = fm.heavy_job_decision(
            battery_percent=22, charging=True, previously_paused=True
        )
        self.assertFalse(resume_charge["pause"])
        self.assertEqual(resume_charge["action"], "resume")

        hold_temp = fm.heavy_job_decision(temperature_c=35.5, previously_paused=True)
        self.assertTrue(hold_temp["pause"])
        self.assertIn("35 C", hold_temp["reasons"][0])
        resume_temp = fm.heavy_job_decision(temperature_c=35, previously_paused=True)
        self.assertFalse(resume_temp["pause"])
        self.assertEqual(resume_temp["action"], "resume")

        hold_both = fm.heavy_job_decision(
            battery_percent=29, temperature_c=36, previously_paused=True
        )
        self.assertTrue(hold_both["pause"])
        self.assertEqual(len(hold_both["reasons"]), 2)

        missing = fm.heavy_job_decision(previously_paused=True)
        self.assertTrue(missing["pause"])
        self.assertEqual(missing["action"], "hold_pause")
        self.assertIn("missing", missing["reasons"][0])

        self.assertTrue(fm.should_pause_heavy_jobs(battery_percent=10))
        self.assertFalse(fm.should_pause_heavy_jobs(battery_percent=80))

    def test_custom_thresholds_are_validated(self):
        result = fm.heavy_job_decision(
            battery_percent=40,
            temperature_c=38,
            low_battery_percent=40,
            resume_battery_percent=45,
            high_temperature_c=38,
            resume_temperature_c=36,
        )
        self.assertTrue(result["pause"])
        self.assertEqual(result["thresholds"]["low_battery_percent"], 40.0)
        self.assertEqual(len(result["reasons"]), 2)
        with self.assertRaises(fm.FieldModeError):
            fm.heavy_job_decision(low_battery_percent=50, resume_battery_percent=40)
        with self.assertRaises(fm.FieldModeError):
            fm.heavy_job_decision(high_temperature_c=35, resume_temperature_c=40)

    def test_invalid_readings_are_refused(self):
        bad_cases = [
            {"battery_percent": -1},
            {"battery_percent": 101},
            {"battery_percent": True},
            {"battery_percent": "50"},
            {"battery_percent": float("nan")},
            {"battery_percent": float("inf")},
            {"temperature_c": -51},
            {"temperature_c": 101},
            {"temperature_c": False},
            {"temperature_c": "20"},
            {"charging": "yes"},
            {"previously_paused": "no"},
            {"low_battery_percent": -1},
            {"resume_battery_percent": 101},
            {"high_temperature_c": -1},
            {"resume_temperature_c": 101},
        ]
        for kwargs in bad_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(fm.FieldModeError):
                    fm.heavy_job_decision(**kwargs)
        self.assertTrue(math.isfinite(fm.heavy_job_decision(battery_percent=100)["battery_percent"]))


if __name__ == "__main__":
    unittest.main()
