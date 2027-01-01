"""Auto-install checklist tests for the phone companion and phone-hub setup."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from offgrid.companion_apps import (
    ALLOWED_LINK_HOSTS,
    APPS,
    ChecklistError,
    ChecklistStore,
    PLATFORMS,
    catalog,
)


class CatalogTests(unittest.TestCase):
    def test_catalog_has_the_three_required_apps(self) -> None:
        self.assertEqual([app["id"] for app in APPS], ["meshtastic", "meshcore", "atak"])
        self.assertEqual([app["name"] for app in APPS], ["Meshtastic", "MeshCore", "ATAK"])

    def test_every_store_and_official_link_is_official_https(self) -> None:
        for platform in PLATFORMS:
            for app in catalog(platform):
                urls = [app["store"].get("url", ""), app["official"].get("url", "")]
                for url in urls:
                    with self.subTest(platform=platform, app=app["id"], url=url):
                        parsed = urllib.parse.urlsplit(url)
                        self.assertEqual(parsed.scheme, "https")
                        self.assertIn(parsed.hostname, ALLOWED_LINK_HOSTS)
                        self.assertNotIn("@", parsed.netloc)
                        self.assertEqual(parsed.fragment, "")
                self.assertFalse(app["store"]["url"].startswith("javascript:"))
                self.assertTrue(app["install_note"].startswith("OffGrid never installs apps"))

    def test_android_links_are_official_play_listings(self) -> None:
        android = {app["id"]: app for app in catalog("android")}
        self.assertIn(
            "id=com.geeksville.mesh", android["meshtastic"]["store"]["url"]
        )
        self.assertIn(
            "id=com.liamcottle.meshcore.android", android["meshcore"]["store"]["url"]
        )
        self.assertIn("id=com.atakmap.app.civ", android["atak"]["store"]["url"])
        self.assertEqual(android["meshtastic"]["android_package"], "com.geeksville.mesh")
        self.assertEqual(android["atak"]["android_package"], "com.atakmap.app.civ")

    def test_ios_links_and_atak_fallback_are_official(self) -> None:
        ios = {app["id"]: app for app in catalog("ios")}
        self.assertIn("apps.apple.com", ios["meshtastic"]["store"]["url"])
        self.assertIn("apps.apple.com", ios["meshcore"]["store"]["url"])
        self.assertEqual(ios["atak"]["store"]["url"], "https://tak.gov/")
        self.assertIn("Android", ios["atak"]["store"]["note"])
        self.assertEqual(ios["meshtastic"]["android_package"], "")
        other = {app["id"]: app for app in catalog("other")}
        self.assertEqual(other["meshtastic"]["store"]["url"], "https://meshtastic.org/")
        self.assertIn("github.com/ripplebiz/MeshCore", other["meshcore"]["store"]["url"])

    def test_first_open_config_covers_required_steps(self) -> None:
        apps = {app["id"]: app for app in APPS}
        meshtastic = " ".join(step["text"] for step in apps["meshtastic"]["config"])
        self.assertIn("United States", meshtastic)
        self.assertIn("LongFast", meshtastic)
        self.assertIn("Region", meshtastic)
        meshcore = " ".join(step["text"] for step in apps["meshcore"]["config"])
        self.assertIn("preset", meshcore.lower())
        atak = " ".join(step["text"] for step in apps["atak"]["config"])
        self.assertIn("offline map tiles", atak.lower())
        self.assertIn("home area", atak.lower())
        self.assertIn("Meshtastic plugin", atak)
        for app in APPS:
            ids = [step["id"] for step in app["config"]]
            self.assertGreaterEqual(len(ids), 3)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertTrue(app["config_summary"])
            self.assertTrue(app["safety"])


class ChecklistStateBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1_800_000_000.0
        self.store = ChecklistStore(self.root, clock=lambda: self.now)

    def app(self, surface="companion", app_id="meshtastic", **kwargs):
        platform = kwargs.get("platform", "android")
        snapshot = self.store.snapshot(
            surface, platform=platform, online=kwargs.get("online", True)
        )
        return next(item for item in snapshot["apps"] if item["id"] == app_id)

    def verify(self, surface="companion", app_id="meshtastic", platform="android"):
        started = self.store.begin_verify(surface, app_id, platform=platform)
        self.assertTrue(started["attempt_id"])
        result = self.store.record_open_check(
            surface,
            app_id,
            attempt_id=started["attempt_id"],
            observed_switch=True,
            user_confirmed=True,
            platform=platform,
        )
        self.assertTrue(result["verified"])
        return result


class ChecklistStateVerificationTests(ChecklistStateBase):
    def test_snapshot_starts_not_started_and_never_claims_installed(self) -> None:
        snap = self.store.snapshot("companion", platform="android")
        self.assertEqual(snap["surface"], "companion")
        self.assertTrue(snap["no_silent_install"])
        self.assertEqual([a["id"] for a in snap["apps"]], ["meshtastic", "meshcore", "atak"])
        self.assertEqual(snap["pending"], [])
        for app in snap["apps"]:
            self.assertEqual(app["status"], "not_started")
            self.assertFalse(app["verified"])
            self.assertFalse(app["installed"])
            self.assertFalse(app["config_complete"])
            spec = next(item for item in APPS if item["id"] == app["id"])
            self.assertEqual(len(app["config_steps"]), len(spec["config"]))
            self.assertTrue(all(not step["done"] for step in app["config_steps"]))
            self.assertTrue(app["store"]["url"].startswith("https://"))

    def test_open_store_marks_link_opened_only_not_installed(self) -> None:
        result = self.store.open_store("companion", "meshtastic", platform="android", online=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["deferred"])
        self.assertIn("play.google.com", result["store_url"])
        app = result["app"]
        self.assertEqual(app["status"], "link_opened")
        self.assertFalse(app["verified"])
        self.assertFalse(app["installed"])
        self.assertIn("not marked it done", result["message"])
        # A store link was opened, but verification cannot be skipped ahead.
        with self.assertRaises(ChecklistError):
            self.store.set_config_step("companion", "meshtastic", "region", True)

    def test_verification_requires_both_observed_switch_and_user_confirmation(self) -> None:
        self.store.open_store("companion", "meshtastic", platform="android", online=True)
        started = self.store.begin_verify("companion", "meshtastic", platform="android")
        attempt_id = started["attempt_id"]
        self.assertTrue(attempt_id)
        self.assertEqual(self.app()["status"], "awaiting_verify")
        self.assertFalse(self.app()["verified"])

        only_observed = self.store.record_open_check(
            "companion",
            "meshtastic",
            attempt_id=attempt_id,
            observed_switch=True,
            user_confirmed=False,
            platform="android",
        )
        self.assertFalse(only_observed["verified"])
        self.assertIn("did not confirm", only_observed["message"])
        self.assertEqual(only_observed["app"]["status"], "awaiting_verify")
        self.assertFalse(only_observed["app"]["installed"])

        only_confirmed = self.store.record_open_check(
            "companion",
            "meshtastic",
            attempt_id=attempt_id,
            observed_switch=False,
            user_confirmed=True,
            platform="android",
        )
        self.assertFalse(only_confirmed["verified"])
        self.assertIn("did not see the phone leave", only_confirmed["message"])

        confirmed = self.store.record_open_check(
            "companion",
            "meshtastic",
            attempt_id=attempt_id,
            observed_switch=True,
            user_confirmed=True,
            platform="android",
        )
        self.assertTrue(confirmed["verified"])
        self.assertEqual(confirmed["app"]["status"], "verified")
        self.assertTrue(confirmed["app"]["verified"])
        self.assertTrue(confirmed["app"]["installed"])
        self.assertEqual(confirmed["app"]["status_label"], "Opens correctly")
        self.assertIn("Confirmed", confirmed["message"])

        saved = self.app()
        self.assertEqual(saved["status"], "verified")
        json.loads((self.root / ".offgrid" / "companion-apps.json").read_text(encoding="utf-8"))

    def test_wrong_or_expired_attempt_is_refused(self) -> None:
        self.store.open_store("companion", "meshtastic", platform="android", online=True)
        started = self.store.begin_verify("companion", "meshtastic")
        with self.assertRaises(ChecklistError):
            self.store.record_open_check(
                "companion",
                "meshtastic",
                attempt_id="not-the-id",
                observed_switch=True,
                user_confirmed=True,
            )
        with self.assertRaises(ChecklistError):
            self.store.record_open_check(
                "companion",
                "meshtastic",
                attempt_id=started["attempt_id"],
                observed_switch="yes",
                user_confirmed=True,
            )
        with self.assertRaises(ChecklistError):
            self.store.record_open_check(
                "companion",
                "meshtastic",
                attempt_id=started["attempt_id"],
                observed_switch=True,
                user_confirmed=1,
            )
        self.now += 11 * 60
        with self.assertRaises(ChecklistError) as caught:
            self.store.record_open_check(
                "companion",
                "meshtastic",
                attempt_id=started["attempt_id"],
                observed_switch=True,
                user_confirmed=True,
            )
        self.assertIn("expired", str(caught.exception).lower())
        self.assertEqual(self.app()["status"], "link_opened")

    def test_record_open_check_without_begin_is_refused(self) -> None:
        with self.assertRaises(ChecklistError):
            self.store.record_open_check(
                "companion",
                "meshtastic",
                attempt_id="anything",
                observed_switch=True,
                user_confirmed=True,
            )

    def test_first_open_config_steps_require_verified_app_and_track_completion(self) -> None:
        self.store.open_store("companion", "atak", platform="android", online=True)
        with self.assertRaises(ChecklistError):
            self.store.set_config_step("companion", "atak", "tiles", True)
        self.verify("companion", "atak")
        step_ids = [step["id"] for step in APPS[2]["config"]]
        first = self.store.set_config_step("companion", "atak", step_ids[0], True)
        self.assertFalse(first["app"]["config_complete"])
        with self.assertRaises(ChecklistError):
            self.store.set_config_step("companion", "atak", "unknown-step", True)
        for step_id in step_ids[1:]:
            last = self.store.set_config_step("companion", "atak", step_id, True)
        self.assertTrue(last["app"]["config_complete"])
        app = self.app(app_id="atak")
        self.assertTrue(all(step["done"] for step in app["config_steps"]))
        cleared = self.store.set_config_step("companion", "atak", step_ids[0], False)
        self.assertFalse(cleared["app"]["config_complete"])
        self.assertEqual(cleared["app"]["config_steps"][0]["done"], False)

    def test_skip_and_skip_config_are_honest(self) -> None:
        skipped = self.store.skip("companion", "meshcore")
        self.assertTrue(skipped["app"]["skipped"])
        self.assertFalse(skipped["app"]["verified"])
        self.assertFalse(skipped["app"]["installed"])
        self.assertIn("not marked installed", skipped["message"])
        with self.assertRaises(ChecklistError):
            self.store.begin_verify("companion", "meshcore")
        # Try again path: the surface can still open the store after a skip.
        reopened = self.store.open_store("companion", "meshcore", platform="android", online=True)
        self.assertEqual(reopened["app"]["status"], "link_opened")
        self.verify("companion", "meshcore")
        with self.assertRaises(ChecklistError):
            self.store.skip("companion", "meshcore")
        skipped_config = self.store.skip_config("companion", "meshcore")
        self.assertTrue(skipped_config["app"]["config_skipped"])
        self.assertFalse(skipped_config["app"]["config_complete"])

    def test_surfaces_are_separate(self) -> None:
        self.verify("companion", "meshtastic")
        self.assertTrue(self.app("companion", "meshtastic")["verified"])
        hub = self.app("phone_hub", "meshtastic")
        self.assertEqual(hub["status"], "not_started")
        self.assertFalse(hub["verified"])
        hub_done = self.verify("phone_hub", "meshtastic")
        self.assertTrue(hub_done["verified"])
        self.assertTrue(self.app("phone_hub", "meshtastic")["verified"])

    def test_unknown_inputs_are_refused(self) -> None:
        with self.assertRaises(ChecklistError):
            self.store.snapshot("elsewhere")
        with self.assertRaises(ChecklistError):
            self.store.snapshot("companion", platform="blackberry")
        with self.assertRaises(ChecklistError):
            self.store.open_store("companion", "unknown", platform="android", online=True)
        with self.assertRaises(ChecklistError):
            self.store.open_store("companion", "meshtastic", platform="android", online="yes")
        with self.assertRaises(ChecklistError):
            self.store.set_config_step("companion", "meshtastic", "bad", True)
        with self.assertRaises(ChecklistError):
            self.store.skip("nope", "meshtastic")
        self.assertEqual(self.store.pending("companion"), [])


class OfflineChecklistTests(ChecklistStateBase):
    def test_offline_store_request_is_queued_and_never_claimed_installed(self) -> None:
        result = self.store.open_store("companion", "atak", platform="android", online=False)
        self.assertTrue(result["ok"])
        self.assertTrue(result["deferred"])
        self.assertNotIn("store_url", result)
        self.assertIn("did not install anything", result["message"])
        app = result["app"]
        self.assertTrue(app["deferred_offline"])
        self.assertEqual(app["status"], "deferred_offline")
        self.assertFalse(app["verified"])
        self.assertFalse(app["installed"])
        self.assertEqual(app["status_label"], "Needs internet once - queued")
        self.assertEqual(self.store.pending("companion"), [{"id": "atak", "name": "ATAK"}])
        snap = self.store.snapshot("companion", platform="android", online=False)
        self.assertFalse(snap["online"])
        self.assertEqual(snap["pending"], [{"id": "atak", "name": "ATAK"}])

        # The deferred app cannot skip the internet step or be verified as done.
        with self.assertRaises(ChecklistError):
            self.store.resume_deferred("companion", "atak", platform="android", online=False)
        with self.assertRaises(ChecklistError):
            self.store.resume_deferred("companion", "meshtastic", platform="android", online=True)
        self.assertFalse(self.app(app_id="atak")["verified"])

    def test_deferred_download_resumes_honestly_when_online(self) -> None:
        self.store.open_store("companion", "atak", platform="android", online=False)
        resumed = self.store.resume_deferred(
            "companion", "atak", platform="android", online=True
        )
        self.assertTrue(resumed["ok"])
        self.assertTrue(resumed["resumed"])
        self.assertFalse(resumed["deferred"])
        self.assertIn("play.google.com", resumed["store_url"])
        self.assertIn("connection is back", resumed["message"].lower())
        self.assertIn("not installed", resumed["message"].lower())
        self.assertEqual(resumed["app"]["status"], "not_started")
        self.assertFalse(resumed["app"]["verified"])
        self.assertFalse(resumed["app"]["installed"])
        self.assertEqual(self.store.pending("companion"), [])
        # Still needs the real open check before it can be marked done.
        with self.assertRaises(ChecklistError):
            self.store.set_config_step("companion", "atak", "open", True)

    def test_offline_after_link_opened_marks_needs_internet_once(self) -> None:
        self.store.open_store("companion", "meshcore", platform="android", online=True)
        queued = self.store.open_store("companion", "meshcore", platform="android", online=False)
        self.assertTrue(queued["deferred"])
        self.assertEqual(queued["app"]["status"], "deferred_offline")
        self.assertFalse(queued["app"]["verified"])

    def test_apply_action_dispatches_and_rejects_unknown_actions(self) -> None:
        opened = self.store.apply_action(
            "companion",
            {"action": "open_store", "app_id": "meshtastic", "online": False},
        )
        self.assertTrue(opened["deferred"])
        with self.assertRaises(ChecklistError):
            self.store.apply_action("companion", {"action": "launch"})
        with self.assertRaises(ChecklistError):
            self.store.apply_action("companion", "open_store")

    def test_phone_hub_surface_queues_and_resumes_separately(self) -> None:
        self.store.open_store("phone_hub", "meshtastic", platform="android", online=False)
        self.assertEqual(
            self.store.pending("phone_hub"), [{"id": "meshtastic", "name": "Meshtastic"}]
        )
        self.assertEqual(self.store.pending("companion"), [])
        self.assertEqual(self.app("companion", "meshtastic")["status"], "not_started")


if __name__ == "__main__":
    unittest.main()
