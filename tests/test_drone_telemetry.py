"""Tests for the read-only drone telemetry snapshot reader."""

import json
import threading
import unittest
import urllib.error
from unittest import mock
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from offgrid import drone_telemetry
from offgrid.http_servers import OffGridHTTPServer
from offgrid.drone_telemetry import (
    DroneTelemetryError,
    fetch_telemetry,
    merge_into_preflight,
    normalize_telemetry,
    preflight_inputs,
    to_drone_center_telemetry,
    validate_snapshot_url,
)

from offgrid.drone_center import DroneCenter


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.now = float(now)

    def __call__(self):
        return self.now


class FakeResponse:
    def __init__(self, status=200, body=b"{}", headers=None, url=""):
        self.status = status
        self.body = body
        self.headers = headers or {}
        self.url = url
        self.read_calls = []
        self.closed = False

    def read(self, limit=-1):
        self.read_calls.append(limit)
        if limit is not None and limit >= 0:
            return self.body[:limit]
        return self.body

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.response


GOOD_URL = "http://192.168.1.50:8080/telemetry"
LOCAL_URL = "http://127.0.0.1:8787/telemetry"


def _payload(**overrides):
    data = {
        "battery_percent": 78.5,
        "gps_satellites": 11,
        "link_ok": True,
        "home_set": True,
        "lat": 40.015,
        "lon": -105.27,
        "altitude_m": 24.0,
        "heading": 135,
        "timestamp": "2026-12-18T12:00:00Z",
    }
    data.update(overrides)
    return data


class UrlAndInputTests(unittest.TestCase):
    def test_accepts_private_lan_and_loopback_urls(self):
        for url in (
            GOOD_URL,
            LOCAL_URL,
            "http://localhost:8787/telemetry",
            "http://[::1]:8787/telemetry",
            "https://drone.local/telemetry",
            "http://10.0.0.5/telemetry",
        ):
            with self.subTest(url=url):
                self.assertEqual(validate_snapshot_url(url), url)

    def test_rejects_public_credentialed_and_malformed_urls(self):
        bad_urls = (
            "http://example.com/telemetry",
            "http://8.8.8.8/telemetry",
            "http://169.254.169.254/latest/meta-data",
            "http://0.0.0.0/telemetry",
            "ftp://127.0.0.1/telemetry",
            "http://user:supersecret@127.0.0.1/telemetry",
            "http://127.0.0.1/telemetry?token=supersecret",
            "http://127.0.0.1/telemetry#fragment",
            "http://127.0.0.1:99999/telemetry",
            "http://127.0.0.1/telemetry\nnext",
            "http://127.0.0.1/telemetry bad",
            "",
            "   ",
            123,
            "http://127.0.0.1/" + "x" * 600,
        )
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(DroneTelemetryError) as ctx:
                    validate_snapshot_url(url)
                self.assertNotIn("supersecret", str(ctx.exception))

    def test_fetch_limits_and_timeout_validation(self):
        for timeout in (0, -1, 11, True, "fast", float("nan")):
            with self.subTest(timeout=timeout):
                with self.assertRaises(DroneTelemetryError):
                    fetch_telemetry(LOCAL_URL, timeout=timeout, opener=FakeOpener(FakeResponse()))
        for limit in (10, True, 1.5, "lots", 2 * 1024 * 1024):
            with self.subTest(limit=limit):
                with self.assertRaises(DroneTelemetryError):
                    fetch_telemetry(LOCAL_URL, max_bytes=limit, opener=FakeOpener(FakeResponse()))


class FetchTests(unittest.TestCase):
    def test_valid_fetch_is_one_read_only_get(self):
        clock = FakeClock()
        body = json.dumps(_payload()).encode("utf-8")
        response = FakeResponse(status=200, body=body, url=GOOD_URL)
        opener = FakeOpener(response=response)
        result = fetch_telemetry(GOOD_URL, opener=opener, clock=clock, timeout=2.5)

        self.assertEqual(len(opener.requests), 1)
        request = opener.requests[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertEqual(opener.timeouts, [2.5])
        self.assertTrue(response.closed)
        self.assertEqual(response.read_calls, [drone_telemetry.DEFAULT_MAX_BYTES + 1])

        self.assertTrue(result["read_only"])
        self.assertEqual(result["source"], GOOD_URL)
        self.assertEqual(result["battery_percent"], 78.5)
        self.assertEqual(result["gps_satellites"], 11)
        self.assertIs(result["link_ok"], True)
        self.assertIs(result["home_set"], True)
        self.assertEqual(result["lat"], 40.015)
        self.assertEqual(result["lon"], -105.27)
        self.assertEqual(result["altitude_m"], 24.0)
        self.assertEqual(result["heading_deg"], 135.0)
        self.assertEqual(result["timestamp"], "2026-12-18T12:00:00Z")
        self.assertEqual(result["updated_at"], 1797595200.0)
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["warnings"], [])

    def test_wrapper_and_nested_aliases_are_mapped(self):
        clock = FakeClock()
        payload = {
            "telemetry": {
                "battery": {"percent": 73.24},
                "gps": {"satellites": 9},
                "link": {"quality": 82},
                "home": {"set": True},
                "position": {"lat": 40.1, "lon": -105.2, "altitude_m": 22.56},
                "attitude": {"heading": -30},
                "distance_m": 12.3,
                "timestamp": 1800000000,
                "ignored_note": "hidden password: supersecret",
            },
            "source": "secret label",
        }
        result = normalize_telemetry(payload, source="local bridge", clock=clock)
        self.assertEqual(result["battery_percent"], 73.2)
        self.assertEqual(result["gps_satellites"], 9)
        self.assertIs(result["link_ok"], True)
        self.assertEqual(result["link_quality"], 82.0)
        self.assertIs(result["home_set"], True)
        self.assertEqual(result["lat"], 40.1)
        self.assertEqual(result["lon"], -105.2)
        self.assertEqual(result["altitude_m"], 22.6)
        self.assertEqual(result["heading_deg"], 330.0)
        self.assertEqual(result["distance_m"], 12.3)
        self.assertEqual(result["timestamp"], "2027-01-15T08:00:00Z")
        self.assertEqual(result["source"], "local bridge")
        self.assertIn("estimated from link_quality", " ".join(result["warnings"]))
        dumped = json.dumps(result)
        self.assertNotIn("supersecret", dumped)
        self.assertNotIn("ignored_note", dumped)
        self.assertNotIn("secret label", dumped)

    def test_link_quality_mapping_and_conflict_warning(self):
        low = normalize_telemetry(
            {"battery_percent": 50, "gps_satellites": 8, "link_quality": 20, "home_set": False},
            clock=FakeClock(),
        )
        self.assertIs(low["link_ok"], False)
        explicit = normalize_telemetry(
            {
                "battery_percent": 50,
                "gps_satellites": 8,
                "link_ok": False,
                "link_quality": 90,
                "home_set": False,
            },
            clock=FakeClock(),
        )
        self.assertIs(explicit["link_ok"], False)
        self.assertIn("disagree", " ".join(explicit["warnings"]))

    def test_partial_snapshot_reports_missing_without_inventing_values(self):
        result = normalize_telemetry({"lat": 40.0, "timestamp": "not a time"}, clock=FakeClock())
        self.assertEqual(result["lat"], 40.0)
        self.assertNotIn("lon", result)
        self.assertNotIn("battery_percent", result)
        self.assertEqual(
            result["missing"],
            ["battery_percent", "gps_satellites", "link_ok", "home_set"],
        )
        self.assertIn("only one of lat and lon", " ".join(result["warnings"]))
        self.assertIn("timestamp was not valid", " ".join(result["warnings"]))
        self.assertEqual(result["updated_at"], FakeClock().now)
        self.assertNotIn("not a time", " ".join(result["warnings"]))

    def test_invalid_values_are_refused(self):
        cases = (
            {"battery_percent": 101},
            {"battery_percent": -1},
            {"battery_percent": "full"},
            {"battery_percent": True},
            {"gps_satellites": 41},
            {"gps_satellites": -1},
            {"gps_satellites": 3.5},
            {"gps_satellites": True},
            {"link_ok": "maybe"},
            {"link_ok": 2},
            {"link_quality": 101},
            {"link_quality": -1},
            {"home_set": "unknown"},
            {"lat": 91},
            {"lon": -181},
            {"altitude_m": -1},
            {"altitude_m": 1001},
            {"heading": 361},
            {"heading": -361},
            {"distance_m": -0.1},
            {"distance_m": 100001},
        )
        for fields in cases:
            with self.subTest(fields=fields):
                with self.assertRaises(DroneTelemetryError):
                    normalize_telemetry(_payload(**fields), clock=FakeClock())
        for bad in (
            [],
            "text",
            None,
            {},
            {"unknown": "secret"},
            {"battery_percent": float("nan")},
            {"gps_satellites": float("inf")},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(DroneTelemetryError):
                    normalize_telemetry(bad, clock=FakeClock())

    def test_oversized_response_and_declared_length_are_refused(self):
        body = json.dumps(_payload(padding="x" * 400)).encode("utf-8")
        response = FakeResponse(status=200, body=body, url=GOOD_URL)
        opener = FakeOpener(response=response)
        with self.assertRaises(DroneTelemetryError) as ctx:
            fetch_telemetry(GOOD_URL, opener=opener, max_bytes=256)
        self.assertIn("too large", str(ctx.exception))
        self.assertTrue(response.closed)

        response = FakeResponse(
            status=200,
            body=b"{}",
            headers={"Content-Length": str(100000)},
            url=GOOD_URL,
        )
        opener = FakeOpener(response=response)
        with self.assertRaises(DroneTelemetryError) as ctx:
            fetch_telemetry(GOOD_URL, opener=opener, max_bytes=512)
        self.assertIn("too large", str(ctx.exception))
        self.assertTrue(response.closed)

    def test_http_errors_redirects_and_bad_json_are_refused_without_leaks(self):
        secret = "password: supersecret"

        def error_case(error):
            opener = FakeOpener(error=error)
            with self.assertRaises(DroneTelemetryError) as ctx:
                fetch_telemetry(GOOD_URL, opener=opener)
            return str(ctx.exception)

        message = error_case(
            urllib.error.HTTPError(GOOD_URL, 500, secret, {}, None)
        )
        self.assertIn("HTTP 500", message)
        self.assertNotIn("supersecret", message)

        message = error_case(
            urllib.error.HTTPError(GOOD_URL, 302, "Found", {"Location": "http://8.8.8.8/"}, None)
        )
        self.assertIn("redirect", message)

        message = error_case(urllib.error.URLError("connection refused"))
        self.assertIn("did not answer", message)

        response = FakeResponse(
            status=200,
            body=b'{"battery_percent": 80, "secret": "topsecret',  # broken JSON
            url=GOOD_URL,
        )
        opener = FakeOpener(response=response)
        with self.assertRaises(DroneTelemetryError) as ctx:
            fetch_telemetry(GOOD_URL, opener=opener)
        self.assertIn("valid UTF-8 JSON", str(ctx.exception))
        self.assertNotIn("topsecret", str(ctx.exception))

        response = FakeResponse(status=200, body=b"{}", url="http://127.0.0.1/other")
        opener = FakeOpener(response=response)
        with self.assertRaises(DroneTelemetryError) as ctx:
            fetch_telemetry(LOCAL_URL, opener=opener)
        self.assertIn("redirect", str(ctx.exception))

    def test_default_opener_refuses_real_redirect_on_loopback(self):
        target = {"hits": 0}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path == "/other":
                    target["hits"] += 1
                    body = json.dumps(_payload()).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/other")
                self.end_headers()

            def log_message(self, *args):
                return

        server = OffGridHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/telemetry"
        with self.assertRaises(DroneTelemetryError) as ctx:
            fetch_telemetry(url, timeout=2.0)
        self.assertIn("redirect", str(ctx.exception))
        self.assertEqual(target["hits"], 0)

    def test_source_never_leaks_url_credentials_when_normalizing_directly(self):
        result = normalize_telemetry(
            _payload(),
            source="http://operator:supersecret@192.168.1.9/telemetry?token=abc123",
            clock=FakeClock(),
        )
        self.assertNotIn("supersecret", result["source"])
        self.assertNotIn("abc123", result["source"])
        self.assertEqual(result["source"], "http://192.168.1.9/telemetry")


class ConversionTests(unittest.TestCase):
    def test_preflight_inputs_and_drone_center_shape(self):
        snapshot = normalize_telemetry(_payload(), source=GOOD_URL, clock=FakeClock())
        inputs = preflight_inputs(snapshot)
        self.assertEqual(
            inputs,
            {
                "battery_percent": 78.5,
                "gps_satellites": 11,
                "link_ok": True,
                "home_set": True,
                "altitude_m": 24.0,
            },
        )
        shaped = to_drone_center_telemetry(snapshot)
        self.assertEqual(shaped["mode"], "read-only")
        self.assertEqual(shaped["source"], GOOD_URL)
        self.assertEqual(shaped["battery_percent"], 78.5)
        self.assertIs(shaped["link_ok"], True)
        self.assertNotIn("lat", shaped)
        self.assertNotIn("heading_deg", shaped)
        self.assertEqual(shaped["updated_at"], snapshot["updated_at"])

    def test_merge_into_preflight_annotates_copy_and_keeps_checks(self):
        snapshot = normalize_telemetry(
            {
                "battery_percent": 80,
                "gps_satellites": 9,
                "link_ok": True,
                "home_set": True,
            },
            source=GOOD_URL,
            clock=FakeClock(),
        )
        report = {
            "ok": False,
            "mission_id": "m1",
            "checks": [{"id": "battery", "ok": True}, {"id": "gps", "ok": False}],
        }
        before = json.dumps(report, sort_keys=True)
        merged = merge_into_preflight(report, snapshot)
        self.assertEqual(json.dumps(report, sort_keys=True), before)
        self.assertEqual(merged["checks"], report["checks"])
        self.assertFalse(merged["ok"])
        self.assertTrue(merged["telemetry"]["read_only"])
        self.assertEqual(merged["telemetry"]["source"], GOOD_URL)
        self.assertEqual(merged["telemetry"]["inputs"]["gps_satellites"], 9)
        self.assertEqual(merged["telemetry"]["missing"], [])

        partial = normalize_telemetry({"battery_percent": 50}, clock=FakeClock())
        annotated = merge_into_preflight(report, partial)
        self.assertIn("warnings", annotated)
        self.assertIn("gps_satellites", annotated["telemetry"]["missing"])
        self.assertNotIn("gps_satellites", annotated["telemetry"]["inputs"])

    def test_can_be_applied_to_drone_center_preflight_without_new_api(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            center = DroneCenter(Path(tmp), clock=FakeClock())
            drone = center.add_drone(
                "Field Survey",
                kind="quadcopter",
                geofence={"center": {"lat": 40.0, "lon": -105.0}, "radius_m": 500},
            )
            snapshot = normalize_telemetry(
                {
                    "battery_percent": 90,
                    "gps_satellites": 12,
                    "link_ok": True,
                    "home_set": True,
                },
                clock=FakeClock(),
            )
            mission = center.plan_mission(
                drone_id=drone["id"],
                waypoints=[{"lat": 40.0, "lon": -105.0}, {"lat": 40.0005, "lon": -105.0}],
                altitude_m=30,
                speed_mps=5,
                purpose="inspection",
                payload="camera",
            )
            report = center.preflight(
                mission["id"], telemetry_override=preflight_inputs(snapshot)
            )
            merged = merge_into_preflight(report, snapshot)
            self.assertTrue(report["ok"], report)
            self.assertTrue(merged["ok"])
            self.assertTrue(merged["telemetry"]["read_only"])
            self.assertEqual(merged["telemetry"]["inputs"]["battery_percent"], 90.0)
            self.assertEqual(report["telemetry_source"], "read-only")
            checks = {item["id"]: item["ok"] for item in report["checks"]}
            for check_id in ("battery", "link", "gps", "home", "failsafe"):
                self.assertTrue(checks[check_id], check_id)
            self.assertEqual(center.telemetry(drone["id"])["mode"], "unavailable")


class ReadOnlySurfaceTests(unittest.TestCase):
    def test_module_only_exports_read_only_helpers(self):
        expected = {
            "DroneTelemetryError",
            "PREFLIGHT_FIELDS",
            "DEFAULT_TIMEOUT",
            "DEFAULT_MAX_BYTES",
            "validate_snapshot_url",
            "normalize_telemetry",
            "fetch_telemetry",
            "preflight_inputs",
            "to_drone_center_telemetry",
            "merge_into_preflight",
        }
        self.assertEqual(set(drone_telemetry.__all__), expected)
        forbidden = ("arm", "takeoff", "upload", "send_command", "write", "execute")
        for name in dir(drone_telemetry):
            lowered = name.lower()
            if name.startswith("__"):
                continue
            with self.subTest(name=name):
                self.assertFalse(
                    any(word in lowered for word in forbidden),
                    f"unexpected command-like name: {name}",
                )

    def test_fetch_telemetry_default_uses_pinned_opener(self):
        body = json.dumps(_payload()).encode("utf-8")
        opener = FakeOpener(
            response=FakeResponse(status=200, body=body, url=GOOD_URL)
        )
        with mock.patch.object(
            drone_telemetry, "pinned_http_opener", return_value=opener
        ) as pinned:
            result = fetch_telemetry(GOOD_URL)
        self.assertTrue(pinned.called)
        self.assertEqual(pinned.call_args.args[0].host, "192.168.1.50")
        self.assertEqual(result["source"], GOOD_URL)

    def test_no_write_http_methods_are_used(self):
        source = Path(drone_telemetry.__file__).read_text(encoding="utf-8")
        for marker in ('method="POST"', "method='POST'", 'method="PUT"', 'method="DELETE"'):
            self.assertNotIn(marker, source)
        body = json.dumps(_payload()).encode("utf-8")
        opener = FakeOpener(response=FakeResponse(status=200, body=body, url=GOOD_URL))
        fetch_telemetry(GOOD_URL, opener=opener)
        request = opener.requests[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)


if __name__ == "__main__":
    unittest.main()
