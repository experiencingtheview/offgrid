"""Tests for live auto-fly run control (background runs, progress, stop)."""

from __future__ import annotations

import copy
import threading
import time
import unittest

from offgrid.drone_runs import DroneRunError, DroneRunRegistry


def wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


class FakeAutopilot:
    """Stands in for DroneAutopilot.auto_fly_mission."""

    def __init__(
        self,
        *,
        release=None,
        result=None,
        exception=None,
        honor_stop=True,
        events=None,
    ):
        self.release = release
        self.result = result
        self.exception = exception
        self.honor_stop = honor_stop
        self.events = (
            events
            if events is not None
            else [{"event": "start", "mission_id": "mission-1"}]
        )
        self.entered = threading.Event()
        self.calls = []

    def auto_fly_mission(self, mission_id, **kwargs):
        self.calls.append({"mission_id": mission_id, "kwargs": kwargs})
        progress = kwargs.get("progress") or (lambda event: None)
        stop = kwargs.get("stop") or (lambda: False)
        for event in self.events:
            progress(event)
        self.entered.set()
        while True:
            if self.honor_stop and stop():
                progress({"event": "step", "stop": "user_stop"})
                result = dict(self.result or {"ok": True})
                outcome = dict(result.get("outcome") or {})
                outcome["stopped_by_user"] = True
                result["outcome"] = outcome
                return result
            if self.release is None or self.release.is_set():
                break
            time.sleep(0.01)
        if self.exception is not None:
            raise self.exception
        return copy.deepcopy(self.result if self.result is not None else {"ok": True})


class DroneRunRegistryTests(unittest.TestCase):
    def test_status_is_none_before_any_run(self) -> None:
        registry = DroneRunRegistry()
        self.assertIsNone(registry.status())
        self.assertIsNone(registry.latest())
        self.assertFalse(registry.active())

    def test_start_runs_in_background_and_finishes(self) -> None:
        registry = DroneRunRegistry()
        release = threading.Event()
        provider = object()
        fake = FakeAutopilot(
            release=release,
            honor_stop=False,
            result={
                "ok": True,
                "report": {"steps": [1]},
                "message": "Auto-fly finished the route and returned home.",
            },
        )
        record = registry.start(
            fake,
            "mission-1",
            body={
                "replies": ["Who is that flying there?"],
                "task_data": "north fence",
                "surroundings": {"camera": ["One person at the north gate"]},
                "telemetry": {"battery_percent": 80},
                "confirm": True,
                "unknown": "ignored",
            },
            provider=provider,
        )
        self.assertEqual(record["state"], "running")
        self.assertTrue(record["run_id"].startswith("run-"))
        self.assertEqual(record["mission_id"], "mission-1")
        self.assertEqual(record["events"], [])
        self.assertTrue(fake.entered.wait(3))
        self.assertTrue(registry.active())
        current = registry.status()
        self.assertEqual(current["state"], "running")
        self.assertEqual(current["run_id"], record["run_id"])
        self.assertEqual(
            current["events"], [{"event": "start", "mission_id": "mission-1"}]
        )
        call = fake.calls[0]
        self.assertEqual(call["mission_id"], "mission-1")
        kwargs = call["kwargs"]
        self.assertIs(kwargs["confirm"], False)
        self.assertIs(kwargs["provider"], provider)
        self.assertTrue(callable(kwargs["progress"]))
        self.assertTrue(callable(kwargs["stop"]))
        self.assertIs(kwargs["stop"](), False)
        self.assertEqual(kwargs["replies"], ["Who is that flying there?"])
        self.assertEqual(kwargs["task_data"], "north fence")
        self.assertEqual(
            kwargs["surroundings"], {"camera": ["One person at the north gate"]}
        )
        self.assertEqual(kwargs["telemetry"], {"battery_percent": 80})
        self.assertNotIn("unknown", kwargs)
        release.set()
        self.assertTrue(
            wait_for(lambda: registry.status()["state"] == "finished")
        )
        final = registry.status()
        self.assertTrue(final["ok"])
        self.assertIsNotNone(final["finished_at"])
        self.assertIsNone(final["error"])
        self.assertEqual(final["result"]["report"], {"steps": [1]})
        self.assertFalse(registry.active())
        self.assertEqual(registry.latest()["run_id"], record["run_id"])

    def test_start_passes_only_present_body_keys(self) -> None:
        registry = DroneRunRegistry()
        fake = FakeAutopilot(honor_stop=False, result={"ok": True})
        registry.start(fake, "mission-1", body=None)
        self.assertTrue(
            wait_for(lambda: registry.latest() and not registry.active())
        )
        kwargs = fake.calls[0]["kwargs"]
        for key in ("replies", "task_data", "surroundings", "telemetry"):
            self.assertNotIn(key, kwargs)
        fake2 = FakeAutopilot(honor_stop=False, result={"ok": True})
        registry.start(
            fake2, "mission-2", body={"replies": None, "task_data": "gate check"}
        )
        self.assertTrue(
            wait_for(
                lambda: registry.latest()["mission_id"] == "mission-2"
                and not registry.active()
            )
        )
        kwargs2 = fake2.calls[0]["kwargs"]
        self.assertNotIn("replies", kwargs2)
        self.assertEqual(kwargs2["task_data"], "gate check")

    def test_stop_requests_return_home(self) -> None:
        registry = DroneRunRegistry()
        release = threading.Event()
        fake = FakeAutopilot(
            release=release,
            honor_stop=True,
            result={
                "ok": True,
                "outcome": {"safety_stop": None},
                "message": "Auto-fly stopped by the user; the drone returned home.",
            },
        )
        record = registry.start(fake, "mission-1", body={"replies": ["hello"]})
        self.assertTrue(fake.entered.wait(3))
        stopped = registry.stop()
        self.assertTrue(stopped["stopped"])
        self.assertEqual(stopped["run_id"], record["run_id"])
        self.assertTrue(
            wait_for(lambda: registry.status()["state"] == "finished")
        )
        final = registry.status()
        self.assertTrue(final["ok"])
        self.assertTrue(final["stopped"])
        self.assertTrue(final["result"]["outcome"]["stopped_by_user"])
        self.assertEqual(
            final["result"]["message"],
            "Auto-fly stopped by the user; the drone returned home.",
        )
        self.assertEqual(final["events"][-1], {"event": "step", "stop": "user_stop"})
        self.assertIs(fake.calls[0]["kwargs"]["stop"](), True)

    def test_stop_by_run_id_and_finished_run_errors(self) -> None:
        registry = DroneRunRegistry()
        fake = FakeAutopilot(
            release=threading.Event(), honor_stop=True, result={"ok": True}
        )
        record = registry.start(fake, "mission-1")
        self.assertTrue(fake.entered.wait(3))
        stopped = registry.stop(record["run_id"])
        self.assertTrue(stopped["stopped"])
        self.assertTrue(
            wait_for(lambda: registry.status()["state"] == "finished")
        )
        with self.assertRaises(DroneRunError) as ctx:
            registry.stop(record["run_id"])
        self.assertEqual(str(ctx.exception), "that run already finished")
        with self.assertRaises(DroneRunError) as ctx:
            registry.stop("run-missing")
        self.assertEqual(str(ctx.exception), "run not found")
        with self.assertRaises(DroneRunError) as ctx:
            registry.stop()
        self.assertEqual(str(ctx.exception), "no AI auto-fly run is active")

    def test_second_start_while_running_raises_then_restart_works(self) -> None:
        registry = DroneRunRegistry()
        release = threading.Event()
        first = FakeAutopilot(release=release, honor_stop=False, result={"ok": True})
        record = registry.start(first, "mission-1")
        self.assertTrue(first.entered.wait(3))
        with self.assertRaises(DroneRunError) as ctx:
            registry.start(FakeAutopilot(honor_stop=False), "mission-2")
        self.assertEqual(
            str(ctx.exception), "AI auto-fly is already running; wait for it to finish"
        )
        release.set()
        self.assertTrue(
            wait_for(lambda: registry.status()["state"] == "finished")
        )
        second = FakeAutopilot(honor_stop=False, result={"ok": True, "second": True})
        new_record = registry.start(second, "mission-2")
        self.assertNotEqual(new_record["run_id"], record["run_id"])
        self.assertTrue(
            wait_for(
                lambda: registry.latest()["run_id"] == new_record["run_id"]
                and registry.latest()["state"] == "finished"
            )
        )
        self.assertTrue(registry.latest()["result"]["second"])

    def test_failed_run_gets_state_and_redacted_error(self) -> None:
        registry = DroneRunRegistry()
        fake = FakeAutopilot(
            honor_stop=False,
            exception=RuntimeError(
                "bridge login failed password=hunter2secret for the drone link"
            ),
        )
        registry.start(fake, "mission-1")
        self.assertTrue(
            wait_for(
                lambda: registry.latest() is not None
                and registry.latest()["state"] != "running"
            )
        )
        final = registry.latest()
        self.assertEqual(final["state"], "failed")
        self.assertFalse(final["ok"])
        self.assertIsNone(final["result"])
        self.assertIn("[redacted]", final["error"])
        self.assertNotIn("hunter2secret", final["error"])
        self.assertIsNotNone(final["finished_at"])
        self.assertFalse(registry.active())

    def test_non_dict_result_and_audio_payloads_are_removed(self) -> None:
        registry = DroneRunRegistry()
        registry.start(
            FakeAutopilot(honor_stop=False, result=["not", "a", "dict"]), "mission-1"
        )
        self.assertTrue(
            wait_for(lambda: registry.latest() and not registry.active())
        )
        final = registry.latest()
        self.assertEqual(final["state"], "finished")
        self.assertFalse(final["ok"])
        self.assertEqual(
            final["result"],
            {"ok": False, "message": "the autopilot returned no result"},
        )
        fake = FakeAutopilot(
            honor_stop=False,
            result={
                "ok": True,
                "audio": b"raw-bytes",
                "report": {
                    "audio_base64": "QUJD",
                    "conversation": [
                        {
                            "speaker": "drone",
                            "text": "Hello",
                            "audio": b"some-audio",
                            "audio_base64": "QUJD",
                        }
                    ],
                },
            },
        )
        registry.start(fake, "mission-2")
        self.assertTrue(
            wait_for(
                lambda: registry.latest()["mission_id"] == "mission-2"
                and not registry.active()
            )
        )
        result = registry.latest()["result"]
        self.assertNotIn("audio", result)
        self.assertNotIn("audio_base64", result["report"])
        self.assertEqual(result["report"]["conversation"][0]["text"], "Hello")
        self.assertNotIn("audio", result["report"]["conversation"][0])
        self.assertNotIn("audio_base64", result["report"]["conversation"][0])

    def test_events_are_bounded_and_oversized_events_are_trimmed(self) -> None:
        registry = DroneRunRegistry()
        release = threading.Event()
        events = [{"event": "step", "n": index} for index in range(60)]
        events.append(
            {"event": "step", "huge": "x" * 5000, "steps_count": 5, "battery_percent": 61.5}
        )
        fake = FakeAutopilot(
            release=release, honor_stop=False, events=events, result={"ok": True}
        )
        registry.start(fake, "mission-1")
        self.assertTrue(fake.entered.wait(3))
        release.set()
        self.assertTrue(
            wait_for(lambda: registry.status()["state"] == "finished")
        )
        final = registry.status()
        self.assertEqual(len(final["events"]), 40)
        self.assertEqual(final["events"][0], {"event": "step", "n": 21})
        last = final["events"][-1]
        self.assertEqual(last["event"], "step")
        self.assertTrue(last["truncated"])
        self.assertEqual(last["steps_count"], 5)
        self.assertEqual(last["battery_percent"], 61.5)
        self.assertNotIn("huge", last)

    def test_status_and_start_validation(self) -> None:
        registry = DroneRunRegistry()
        with self.assertRaises(DroneRunError) as ctx:
            registry.status("run-missing")
        self.assertEqual(str(ctx.exception), "run not found")
        with self.assertRaises(DroneRunError) as ctx:
            registry.status("   ")
        self.assertEqual(str(ctx.exception), "a run id is required")
        with self.assertRaises(DroneRunError) as ctx:
            registry.start(FakeAutopilot(), "  ")
        self.assertEqual(str(ctx.exception), "mission_id is required")
        with self.assertRaises(DroneRunError) as ctx:
            registry.start(FakeAutopilot(), "mission-1", body=["not", "a", "mapping"])
        self.assertEqual(str(ctx.exception), "body must be an object")
        self.assertFalse(registry.active())
        self.assertIsNone(registry.status())

    def test_history_keeps_only_the_last_runs(self) -> None:
        registry = DroneRunRegistry(max_runs=2)
        run_ids = []
        for index in range(3):
            fake = FakeAutopilot(
                honor_stop=False, result={"ok": True, "index": index}
            )
            record = registry.start(fake, f"mission-{index}")
            run_ids.append(record["run_id"])
            self.assertTrue(
                wait_for(
                    lambda run_id=record["run_id"]: not registry.active()
                    and registry.latest()["run_id"] == run_id
                    and registry.latest()["state"] == "finished"
                )
            )
        self.assertEqual(registry.latest()["run_id"], run_ids[-1])
        self.assertEqual(registry.status(run_ids[1])["run_id"], run_ids[1])
        with self.assertRaises(DroneRunError):
            registry.status(run_ids[0])

    def test_status_returns_a_copy(self) -> None:
        registry = DroneRunRegistry()
        fake = FakeAutopilot(honor_stop=False, result={"ok": True, "report": {"a": 1}})
        record = registry.start(fake, "mission-1")
        self.assertTrue(
            wait_for(lambda: registry.latest() and not registry.active())
        )
        snapshot = registry.status(record["run_id"])
        snapshot["state"] = "tampered"
        snapshot["result"]["report"]["a"] = 99
        again = registry.status(record["run_id"])
        self.assertEqual(again["state"], "finished")
        self.assertEqual(again["result"]["report"]["a"], 1)


if __name__ == "__main__":
    unittest.main()
