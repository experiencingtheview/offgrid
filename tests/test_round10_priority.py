"""Tests for the round ten priority tools: River Watch, Preservation Coach, Elder Translator."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from offgrid import elder_translator, fermentation_coach, river_watch, safety_cards


class RiverWatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def configured(self):
        river_watch.configure(self.root, "Oak Creek", "Bridge mark", bankfull_cm=80, danger_cm=120, rise_watch_cm_per_hour=5, rise_danger_cm_per_hour=15)

    def test_configure_rejects_bad_limits_and_requires_config(self):
        with self.assertRaises(ValueError):
            river_watch.configure(self.root, "Oak Creek", "Bridge", bankfull_cm=100, danger_cm=90)
        with self.assertRaises(ValueError):
            river_watch.record(self.root, 50, now=self.now)
        self.configured()
        status = river_watch.status(self.root, now=self.now)
        self.assertEqual(status["level"], "unknown")
        self.assertIn("not an official flood warning", status["official_warning_note"].lower())

    def test_normal_and_stale_is_unknown_not_safe(self):
        self.configured()
        result = river_watch.record(self.root, 30, observed_at=self.now.isoformat(), now=self.now)
        self.assertEqual(result["evaluation"]["level"], "normal")
        self.assertIn("second reading", result["evaluation"]["rate_note"].lower())
        later = self.now + timedelta(minutes=121)
        stale = river_watch.watch(self.root, now=later)
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["level"], "unknown")
        self.assertIn("not assume it is safe", stale["plain"].lower())
        self.assertIn("STOP AND GET HELP", stale["stop_line"])

    def test_rising_danger_records_one_local_alert(self):
        self.configured()
        river_watch.record(self.root, 50, observed_at=self.now.isoformat(), now=self.now)
        river_watch.record(self.root, 90, observed_at=(self.now + timedelta(hours=1)).isoformat(), now=self.now + timedelta(hours=1))
        first = river_watch.watch(self.root, now=self.now + timedelta(minutes=61))
        self.assertEqual(first["level"], "danger")
        self.assertTrue(first["alert_recorded"])
        self.assertTrue(first["alert_id"])
        second = river_watch.watch(self.root, now=self.now + timedelta(minutes=62))
        self.assertFalse(second["alert_recorded"])
        self.assertEqual(second["alert_id"], first["alert_id"])
        self.assertEqual(len(river_watch.history(self.root)), 2)

    def test_rain_and_bankfull_warning(self):
        self.configured()
        result = river_watch.record(self.root, 85, rain_mm=30, observed_at=self.now.isoformat(), now=self.now)
        self.assertEqual(result["evaluation"]["level"], "warning")
        watch = river_watch.watch(self.root, now=self.now)
        self.assertTrue(watch["alert_recorded"])
        self.assertIn("Move people", watch["action"])
        self.assertIn("oak creek", watch["message"].lower())


class FermentationCoachTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        self.today = self.now.date().isoformat()

    def tearDown(self):
        self.temp.cleanup()

    def test_refuses_unsafe_methods_and_low_acid_water_bath(self):
        for method in ("oven", "open_kettle", "microwave", "dishwasher", "sun"):
            report = fermentation_coach.plan("fruit", method)
            self.assertEqual(report["verdict"], "UNSAFE_METHOD_REFUSED")
            self.assertFalse(report["safe_to_proceed"])
        low = fermentation_coach.plan("low_acid_vegetable", "water_bath")
        self.assertEqual(low["verdict"], "UNSAFE_METHOD_REFUSED")
        self.assertIn("pressure canning", low["plain"].lower())
        meat = fermentation_coach.plan("meat_fish", "water_bath")
        self.assertFalse(meat["safe_to_proceed"])
        self.assertIn("STOP AND GET HELP", low["stop_line"])

    def test_pressure_and_fermenting_gates_and_sources(self):
        pressure = fermentation_coach.plan("low_acid_vegetable", "pressure_canning")
        self.assertEqual(pressure["verdict"], "USE_TESTED_RECIPE")
        self.assertTrue(pressure["tested_recipe_required"])
        self.assertIn("no_processing_times", pressure)
        self.assertTrue(all(url in str(pressure["sources"]) for url in ("nchfp.uga.edu", "cdc.gov", "usda.gov")))
        self.assertFalse(fermentation_coach.plan("meat_fish", "fermenting")["safe_to_proceed"])
        self.assertFalse(fermentation_coach.plan("meat_fish", "pickling")["safe_to_proceed"])
        self.assertFalse(fermentation_coach.plan("soup_stock", "root_cellar")["safe_to_proceed"])
        self.assertTrue(fermentation_coach.plan("fermented_vegetable", "fermenting")["safe_to_proceed"])
        self.assertIn("salt", " ".join(fermentation_coach.plan("fermented_vegetable", "fermenting")["gates"]).lower())

    def test_batch_log_requires_current_trusted_source(self):
        with self.assertRaises(ValueError):
            fermentation_coach.log_batch(self.root, "low_acid_vegetable", "water_bath", "https://nchfp.uga.edu/x", self.today, now=self.now)
        with self.assertRaises(ValueError):
            fermentation_coach.log_batch(self.root, "fruit", "water_bath", "https://example.com/recipe", self.today, now=self.now)
        with self.assertRaises(ValueError):
            fermentation_coach.log_batch(self.root, "fruit", "water_bath", "http://nchfp.uga.edu/x", self.today, now=self.now)
        old = (self.now - timedelta(days=366)).date().isoformat()
        with self.assertRaises(ValueError):
            fermentation_coach.log_batch(self.root, "fruit", "water_bath", "https://nchfp.uga.edu/recipe", old, now=self.now)
        future = (self.now + timedelta(days=1)).date().isoformat()
        with self.assertRaises(ValueError):
            fermentation_coach.log_batch(self.root, "fruit", "water_bath", "https://nchfp.uga.edu/recipe", future, now=self.now)
        result = fermentation_coach.log_batch(
            self.root, "fruit", "water_bath", "https://nchfp.uga.edu/resources/category/usda-guide", self.today,
            batch_name="Peach jars", recipe_title="Tested peach recipe", altitude_ft=1200, now=self.now,
        )
        self.assertEqual(result["batch"]["id"], "batch-1")
        self.assertEqual(len(fermentation_coach.batches(self.root)), 1)
        self.assertIn("STOP AND GET HELP", " ".join(fermentation_coach.format_batch(result)))
        status = fermentation_coach.status(self.root)
        self.assertEqual(status["count"], 1)
        self.assertEqual(len(status["sources"]), 4)

    def test_card_exists_and_has_sources(self):
        card = safety_cards.get_card("preservation")
        self.assertGreaterEqual(len(card["recognize"]), 2)
        self.assertGreaterEqual(len(card["safe_procedure"]), 3)
        self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))


class ElderTranslatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_glossary_plain_translation_and_scam_warning(self):
        self.assertGreaterEqual(len(elder_translator.topics()), 20)
        wifi = elder_translator.translate("How do I use Wi-Fi?")
        self.assertTrue(wifi["found"])
        self.assertEqual(wifi["term"], "Wi-Fi")
        self.assertIn("wireless", wifi["plain"])
        self.assertGreaterEqual(len(wifi["steps"]), 2)
        unknown = elder_translator.translate("quantum flux capacitor")
        self.assertFalse(unknown["found"])
        self.assertIn("password", unknown["plain"].lower())
        scam = elder_translator.translate("I got a suspicious message about a gift card")
        self.assertTrue(scam["found"])
        self.assertIsNotNone(scam["safety"])
        self.assertIn("STOP AND GET HELP", scam["safety"]["stop_line"])
        self.assertGreaterEqual(len(scam["safety"]["sources"]), 2)
        self.assertTrue(all(source["url"].startswith("https://") for source in scam["safety"]["sources"]))
        formatted = " ".join(elder_translator.format_translation(scam))
        self.assertIn("Federal Trade Commission", formatted)
        self.assertIn("https://consumer.ftc.gov/", formatted)
        # Word boundaries stop false matches inside unrelated words.
        self.assertFalse(elder_translator.translate("Why is my invoice wrong?")["found"])
        self.assertFalse(elder_translator.translate("I am happy")["found"])
        self.assertFalse(elder_translator.translate("economic")["found"])
        with self.assertRaises(ValueError):
            elder_translator.translate("")

    def test_speak_is_honest_about_missing_engine(self):
        no_engine = elder_translator.speak_translation("wifi", speaker=lambda text: (False, "no local voice engine found"))
        self.assertFalse(no_engine["spoken"])
        self.assertIn("no local voice", no_engine["speak_message"].lower())
        yes = elder_translator.speak_translation("password", speaker=lambda text: (True, "spoke"))
        self.assertTrue(yes["spoken"])
        self.assertEqual(yes["speak_message"], "spoke")

    def test_page_is_offline_big_button_and_no_overwrite(self):
        output = self.root / "elder.html"
        result = elder_translator.make_page(output)
        self.assertTrue(output.is_file())
        html = output.read_text(encoding="utf-8")
        self.assertIn("font-size: 26px", html)
        self.assertIn("min-height: 76px", html)
        self.assertIn("speechSynthesis", html)
        self.assertIn('role="status"', html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<script src", html)
        self.assertNotIn("<link", html)
        self.assertFalse(result["external_links"])
        with self.assertRaises(ValueError):
            elder_translator.make_page(output)
        with self.assertRaises(ValueError):
            elder_translator.make_page("")


if __name__ == "__main__":
    unittest.main()
