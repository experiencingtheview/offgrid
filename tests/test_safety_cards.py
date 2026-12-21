"""Safety cards state hazard, recognition, safe steps, stop line, and sources."""

import unittest

from offgrid import safety_cards


class SafetyCardTests(unittest.TestCase):
    def test_every_card_has_required_fields_and_https_sources(self):
        self.assertGreaterEqual(len(safety_cards.card_ids()), 10)
        for card_id in safety_cards.card_ids():
            card = safety_cards.get_card(card_id)
            self.assertEqual(card["id"], card_id)
            self.assertTrue(card["title"])
            self.assertTrue(card["why"])
            self.assertGreaterEqual(len(card["recognize"]), 2)
            self.assertGreaterEqual(len(card["safe_procedure"]), 3)
            self.assertTrue(card["stop_line"].startswith("STOP AND GET HELP"))
            self.assertTrue(card["sources"])
            for source in card["sources"]:
                self.assertTrue(source["authority"])
                self.assertTrue(source["title"])
                self.assertTrue(source["url"].startswith("https://"))
                self.assertEqual(source["checked_on"], safety_cards.CHECKED_ON)

    def test_format_contains_plain_explanation_and_sources(self):
        text = "\n".join(safety_cards.format_card(safety_cards.get_card("propane")))
        for expected in ("Why it matters:", "Signs to recognize:", "Safe steps:", "STOP AND GET HELP", "Sources", "https://www.nfpa.org/58"):
            self.assertIn(expected, text)

    def test_aliases_work_and_unknown_ids_are_rejected(self):
        self.assertEqual(safety_cards.get_card("fuel")["id"], "propane")
        self.assertEqual(safety_cards.get_card("apprentice")["id"], "mentoring")
        with self.assertRaises(ValueError):
            safety_cards.get_card("not-a-real-card")

    def test_rainwater_card_says_untreated_water_is_not_safe_to_drink(self):
        card = safety_cards.get_card("rainwater")
        joined = " ".join([card["why"], *card["safe_procedure"], card["stop_line"]]).lower()
        self.assertIn("do not drink untreated rainwater", joined)
        self.assertTrue(any("cdc.gov/drinking-water" in s["url"] for s in card["sources"]))


if __name__ == "__main__":
    unittest.main()
