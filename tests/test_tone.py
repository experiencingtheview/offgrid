"""OffGrid's voice: witty, supportive, and never in the way of a fact."""

import unittest

from offgrid.agents import ROSTER, get_agent
from offgrid.prompt import HONESTY
from offgrid.studio import CHAT_ONLY_SYSTEM
from offgrid.tone import VOICE


class VoiceTests(unittest.TestCase):
    def test_voice_is_witty_and_supportive(self):
        self.assertIn("Be witty, warm and brief", VOICE)
        self.assertIn("Support the person without flattery", VOICE)
        self.assertIn("never at the person's expense", VOICE)

    def test_every_agent_speaks_with_the_voice(self):
        for key in ROSTER:
            self.assertIn(VOICE, get_agent(key).system(), key)

    def test_voice_keeps_serious_moments_plain(self):
        voice = " ".join(VOICE.split())
        self.assertIn("Never use a joke to soften", voice)
        self.assertIn("The joke comes after the fix", voice)

    def test_voice_respects_strict_formats(self):
        voice = " ".join(VOICE.split())
        self.assertIn("If your role asks for JSON", voice)
        self.assertIn("keep the voice inside the values", voice)

    def test_chat_hub_uses_the_voice_and_stays_honest(self):
        self.assertIn(VOICE, CHAT_ONLY_SYSTEM)
        self.assertIn("do not know", CHAT_ONLY_SYSTEM)
        self.assertIn("Never invent", CHAT_ONLY_SYSTEM)

    def test_chat_hub_leads_with_a_concrete_tone(self):
        self.assertTrue(CHAT_ONLY_SYSTEM.startswith("You are OffGrid"))
        self.assertIn("The test failed; you did not", CHAT_ONLY_SYSTEM)
        self.assertIn("at most 3 short paragraphs", CHAT_ONLY_SYSTEM)

    def test_chat_hub_names_the_risk_first(self):
        text = " ".join(CHAT_ONLY_SYSTEM.split())
        self.assertIn("could lose data", text)
        self.assertIn("copy what you can to a different disk", text)
        self.assertIn("until the data and the way back are safe", text)

    def test_honesty_still_comes_last(self):
        system = get_agent("coder").system()
        self.assertLess(system.index(VOICE), system.index(HONESTY))
        self.assertTrue(system.endswith(HONESTY))


if __name__ == "__main__":
    unittest.main()
