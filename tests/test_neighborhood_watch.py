"""Neighborhood Watch shares alert patterns only, never camera or media fields."""

import tempfile
import unittest
from datetime import datetime, timezone

from offgrid import neighborhood_watch as nw

NOON = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


class NeighborhoodWatchTests(unittest.TestCase):
    def test_sharing_is_off_until_explicit_consent(self):
        with tempfile.TemporaryDirectory() as temp:
            status = nw.status(temp)
            self.assertFalse(status["enabled"])
            self.assertIn("Never shared", " ".join(nw.format_status(status)))
            with self.assertRaises(nw.WatchError):
                nw.enable(temp, "North ridge")
            with self.assertRaises(nw.WatchError):
                nw.build_bulletin(temp, now=NOON)
            result = nw.enable(temp, "North ridge", consent=True)
            self.assertTrue(result["enabled"])
            nw.ingest_alerts(temp, [{"key": "motion", "severity": "warning", "at": "2026-01-01T10:00:00Z", "detail": "private raw text"}], now=NOON)
            bulletin = nw.build_bulletin(temp, now=NOON)
            self.assertEqual(bulletin["neighborhood"], "North ridge")
            self.assertEqual(bulletin["patterns"][0]["key"], "motion")
            self.assertEqual(bulletin["patterns"][0]["warning"], 1)
            self.assertEqual(bulletin["patterns"][0]["trend"], "new")
            self.assertFalse(bulletin["contains_camera_data"])
            self.assertTrue(bulletin["opt_in"])
            self.assertNotIn("private raw text", str(bulletin))
            self.assertNotIn("camera", str([key for key in bulletin if key != "contains_camera_data"]).lower())

    def test_camera_and_media_fields_are_refused_everywhere(self):
        with tempfile.TemporaryDirectory() as temp:
            nw.enable(temp, "North ridge", consent=True)
            for bad in (
                {"key": "motion", "severity": "warning", "camera_feed": "rtsp://x"},
                {"key": "motion", "severity": "warning", "image": "abc"},
                {"key": "motion", "severity": "warning", "meta": {"video": "x"}},
                {"key": "motion", "severity": "warning", "faces": []},
            ):
                with self.assertRaises(nw.WatchError):
                    nw.ingest_alerts(temp, [bad])
            bulletin = nw.build_bulletin(temp, now=NOON)
            # A received payload with a media field, or a missing false marker, is refused.
            bad_payload = dict(bulletin)
            bad_payload["camera_feed"] = "x"
            with self.assertRaises(nw.WatchError):
                nw.receive_bulletin(temp, bad_payload)
            missing_marker = dict(bulletin)
            missing_marker.pop("contains_camera_data")
            with self.assertRaises(nw.WatchError):
                nw.receive_bulletin(temp, missing_marker)
            with self.assertRaises(nw.WatchError):
                nw.enable(temp, "RTSP camera feed", consent=True)

    def test_receive_summary_trend_and_disable(self):
        with tempfile.TemporaryDirectory() as temp:
            nw.enable(temp, "North ridge", consent=True)
            nw.ingest_alerts(temp, [{"key": "motion", "severity": "warning", "at": "2026-01-01T08:00:00Z"}], now=NOON)
            bulletin = nw.build_bulletin(temp, now=NOON)
            received = nw.receive_bulletin(temp, __import__("json").dumps(bulletin))
            self.assertEqual(received["received_count"], 1)
            summary = nw.summary(temp)
            self.assertEqual(summary["neighbor_patterns"][0]["key"], "motion")
            self.assertEqual(summary["neighbor_patterns"][0]["total"], 1)
            self.assertIn("not confirmed reports", summary["note"])
            disabled = nw.disable(temp)
            self.assertFalse(disabled["enabled"])
            self.assertFalse(nw.status(temp)["enabled"])
            self.assertEqual(nw.status(temp)["bucket_count"], 1)  # patterns kept, not deleted
            with self.assertRaises(nw.WatchError):
                nw.build_bulletin(temp, now=NOON)

    def test_trend_compares_previous_window(self):
        with tempfile.TemporaryDirectory() as temp:
            nw.enable(temp, "North ridge", consent=True)
            nw.ingest_alerts(
                temp,
                [
                    {"key": "motion", "severity": "warning", "at": "2025-12-31T06:00:00Z"},
                    {"key": "motion", "severity": "warning", "at": "2025-12-31T06:30:00Z"},
                    {"key": "motion", "severity": "warning", "at": "2026-01-01T10:00:00Z"},
                ],
                now=NOON,
            )
            bulletin = nw.build_bulletin(temp, now=NOON, hours=24)
            self.assertEqual(bulletin["patterns"][0]["total"], 1)
            self.assertEqual(bulletin["patterns"][0]["trend"], "fewer")
            with self.assertRaises(nw.WatchError):
                nw.receive_bulletin(temp, {"schema": "wrong"})
            self.assertIn("no camera", "\n".join(nw.format_bulletin(bulletin)).lower())


if __name__ == "__main__":
    unittest.main()
