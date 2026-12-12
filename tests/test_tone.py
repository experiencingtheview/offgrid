"""OffGrid's voice: witty, supportive, and never in the way of a fact."""

import unittest

from offgrid.agents import AgentSpec, ROSTER, get_agent
from offgrid.prompt import HONESTY
from offgrid.studio import CHAT_ONLY_SYSTEM
from offgrid.tone import VOICE


class VoiceTests(unittest.TestCase):
    def test_voice_is_witty_and_supportive(self):
        self.assertIn("Be witty, warm and brief", VOICE)
        self.assertIn("Support the person without flattery", VOICE)
        self.assertIn("never at the person's expense", VOICE)

    def test_only_the_lead_speaks_with_the_voice_inside_a_run(self):
        self.assertIn(VOICE, get_agent("lead").system())
        for key in ROSTER:
            if key == "lead":
                continue
            self.assertNotIn(VOICE, get_agent(key).system(), key)
        custom = AgentSpec(
            key="custom", name="custom", title="a helper", body="BODY"
        )
        self.assertNotIn(VOICE, custom.system())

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
        self.assertIn("cannot read or change files", CHAT_ONLY_SYSTEM)
        self.assertIn("do not know", CHAT_ONLY_SYSTEM)
        self.assertIn("Never invent", CHAT_ONLY_SYSTEM)

    def test_chat_hub_removes_the_scripted_example_and_cap(self):
        self.assertTrue(CHAT_ONLY_SYSTEM.startswith("You are OffGrid"))
        self.assertNotIn("The test failed; you did not", CHAT_ONLY_SYSTEM)
        self.assertNotIn("Run it with -x", CHAT_ONLY_SYSTEM)
        self.assertNotIn("at most 3 short paragraphs", CHAT_ONLY_SYSTEM)
        self.assertNotIn("Do not pad with a checklist", CHAT_ONLY_SYSTEM)
        plain = CHAT_ONLY_SYSTEM.lower()
        self.assertNotIn("paragraph", plain)
        self.assertNotIn("checklist", plain)

    def test_chat_hub_gives_the_safe_step_before_the_risk(self):
        text = " ".join(CHAT_ONLY_SYSTEM.split())
        self.assertIn("could lose data", text)
        self.assertIn("give the safe step first", text)
        self.assertIn("Never tell the person to proceed", text)
        self.assertIn("undo the step", text)

    def test_honesty_still_comes_last(self):
        for key in ROSTER:
            system = get_agent(key).system()
            self.assertTrue(system.endswith(HONESTY), key)
        lead = get_agent("lead").system()
        self.assertLess(lead.index(VOICE), lead.index(HONESTY))


if __name__ == "__main__":
    unittest.main()
