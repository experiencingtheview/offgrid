"""Apprentice Exchange: consent-based pairing, referenced lesson plans, sign-offs, credit."""

import tempfile
import unittest

from offgrid import apprentice_exchange as ax


class ApprenticeExchangeTests(unittest.TestCase):
    def _members(self, workspace):
        ax.add_member(workspace, "Ana", role="learner", skills="first aid, water")
        ax.add_member(workspace, "Ben", role="mentor", skills="first aid, repairs")

    def test_offer_requires_acceptance_and_mesh_invite_is_plain_text(self):
        with tempfile.TemporaryDirectory() as temp:
            self._members(temp)
            offered = ax.offer_pairing(temp, "ana", "ben", "first aid")
            pairing = offered["pairing"]
            self.assertEqual(pairing["status"], "pending_mentor")
            self.assertIn("OFFGRID APPRENTICE pair-1", offered["mesh_invite"])
            self.assertIn("both people must agree", offered["mesh_invite"])
            self.assertIn("STOP AND GET HELP", "\n".join(ax.format_status(ax.status(temp))))
            with self.assertRaises(ax.ExchangeError):
                ax.accept_pairing(temp, "pair-1", mentor="ana")
            with self.assertRaises(ax.ExchangeError):
                ax.sign_off(temp, "pair-1", skill="first aid", mentor_confirmed=True, learner_confirmed=True, safety_card_id="rainwater")
            accepted = ax.accept_pairing(temp, "pair-1", mentor="ben")
            self.assertEqual(accepted["pairing"]["status"], "active")
            self.assertTrue(accepted["pairing"]["consents"]["mentor"]["at"])

    def test_lesson_plan_references_only_known_topics(self):
        with tempfile.TemporaryDirectory() as temp:
            self._members(temp)
            ax.offer_pairing(temp, "ana", "ben", "first aid")
            ax.accept_pairing(temp, "pair-1", mentor="ben")
            with self.assertRaises(ax.ExchangeError):
                ax.set_lesson_plan(temp, "pair-1", topic_ids=["made-up-topic"])
            result = ax.set_lesson_plan(temp, "pair-1", topic_ids=["scavenging-safe-salvage", "water-purification"], goals="Safe first finds")
            plan = result["pairing"]["lesson_plan"]
            self.assertEqual(plan["topic_ids"], ["scavenging-safe-salvage", "water-purification"])
            self.assertIn("offgrid teach handout scavenging-safe-salvage", plan["reference_commands"])
            self.assertIn("no lesson content was copied", result["message"])
            self.assertNotIn("lesson_body", plan)

    def test_safety_signoff_requires_both_confirmations_and_known_card(self):
        with tempfile.TemporaryDirectory() as temp:
            self._members(temp)
            ax.offer_pairing(temp, "ana", "ben", "first aid")
            with self.assertRaises(ax.ExchangeError):
                ax.sign_off(temp, "pair-1", skill="first aid", mentor_confirmed=True, learner_confirmed=True, safety_card_id="rainwater")
            ax.accept_pairing(temp, "pair-1", mentor="ben")
            with self.assertRaises(ax.ExchangeError):
                ax.sign_off(temp, "pair-1", skill="first aid", mentor_confirmed=True, learner_confirmed=False, safety_card_id="rainwater")
            with self.assertRaises(ax.ExchangeError):
                ax.sign_off(temp, "pair-1", skill="first aid", mentor_confirmed=True, learner_confirmed=True, safety_card_id="not-a-card")
            result = ax.sign_off(temp, "pair-1", skill="first aid", mentor_confirmed=True, learner_confirmed=True, safety_card_id="rainwater", on="2026-03-04")
            record = result["signoff"]
            self.assertEqual(record["safety_card_id"], "rainwater")
            self.assertIn("STOP AND GET HELP", record["safety_stop_line"])
            self.assertTrue(record["mentor_confirmed"] and record["learner_confirmed"])
            self.assertEqual(record["signed_on"], "2026-03-04")

    def test_swap_credit_and_revocation(self):
        with tempfile.TemporaryDirectory() as temp:
            self._members(temp)
            ax.offer_pairing(temp, "ana", "ben", "first aid")
            ax.accept_pairing(temp, "pair-1", mentor="ben")
            with self.assertRaises(ax.ExchangeError):
                ax.record_swap(temp, "pair-1", teacher="ana", learner="ben", skill="first aid", hours=1, mentor_confirmed=True, learner_confirmed=False)
            with self.assertRaises(ax.ExchangeError):
                ax.record_swap(temp, "pair-1", teacher="ana", learner="ana", skill="first aid", hours=1, mentor_confirmed=True, learner_confirmed=True)
            result = ax.record_swap(temp, "pair-1", teacher="ana", learner="ben", skill="water storage", hours=1.5, mentor_confirmed=True, learner_confirmed=True, on="2026-03-05")
            self.assertEqual(result["credit"]["hours"], 1.5)
            credits = ax.credits_summary(temp)
            by_name = {row["name"]: row for row in credits["members"]}
            self.assertEqual(by_name["Ana"]["taught_hours"], 1.5)
            self.assertEqual(by_name["Ben"]["learned_hours"], 1.5)
            self.assertEqual(by_name["Ana"]["learned_hours"], 0.0)
            self.assertIn("not money", credits["note"])
            revoked = ax.revoke_pairing(temp, "pair-1", actor="ana")
            self.assertEqual(revoked["pairing"]["status"], "revoked")
            status = ax.status(temp, "pair-1")
            self.assertEqual(status["pairings"][0]["status"], "revoked")
            with self.assertRaises(ax.ExchangeError):
                ax.record_swap(temp, "pair-1", teacher="ana", learner="ben", skill="first aid", hours=1, mentor_confirmed=True, learner_confirmed=True)
            with self.assertRaises(ax.ExchangeError):
                ax.accept_pairing(temp, "pair-1", mentor="ben")
            self.assertEqual(len(ax.status(temp)["pairings"]), 1)  # record kept, not deleted

    def test_roles_and_duplicate_member_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            self._members(temp)
            with self.assertRaises(ax.ExchangeError):
                ax.add_member(temp, "Ana", role="learner")
            with self.assertRaises(ax.ExchangeError):
                ax.add_member(temp, "Cara", role="wizard")
            ax.add_member(temp, "Cara", role="learner")
            with self.assertRaises(ax.ExchangeError):
                ax.offer_pairing(temp, "ana", "cara", "first aid")  # Cara is not a mentor
            with self.assertRaises(ax.ExchangeError):
                ax.offer_pairing(temp, "ana", "ana", "first aid")


if __name__ == "__main__":
    unittest.main()
