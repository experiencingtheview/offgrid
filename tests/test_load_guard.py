import threading
import time
import unittest

from offgrid.load_guard import (
    ChatCancelled,
    ChatLoadGuard,
    ChatTimeout,
    DuplicateRequestError,
    LoadGuardError,
    QueueFullError,
)


def wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


class ChatLoadGuardTests(unittest.TestCase):
    def setUp(self):
        self.clock = [100.0]
        self.guard = ChatLoadGuard(
            max_queue=8,
            cooldown_seconds=5.0,
            heavy_seconds=20.0,
            clock=lambda: self.clock[0],
            poll_interval=0.005,
        )

    def test_fifo_and_only_one_active_job(self):
        order = []
        tickets = [self.guard.enqueue(name) for name in ("a", "b", "c")]
        self.assertEqual(tickets[0], {"id": "a", "position": 1})
        self.assertEqual(tickets[1]["position"], 2)
        self.assertEqual(tickets[2]["position"], 3)

        self.assertEqual(self.guard.wait(tickets[0]), "a")
        order.append("a")
        self.assertEqual(self.guard.active_request_id, "a")
        self.assertEqual(self.guard.queued_ids, ["b", "c"])

        def worker(ticket):
            self.assertEqual(self.guard.wait(ticket), ticket["id"])
            order.append(ticket["id"])
            while self.guard.active_request_id != ticket["id"]:
                time.sleep(0.001)
            # Hold the slot until the main thread releases it via finish().
            self.assertTrue(
                wait_until(lambda: self.guard.active_request_id != ticket["id"])
            )

        threads = []
        for ticket in tickets[1:]:
            thread = threading.Thread(target=worker, args=(ticket,), daemon=True)
            thread.start()
            threads.append(thread)
            time.sleep(0.02)
            self.assertEqual(self.guard.active_request_id, "a")

        self.assertTrue(self.guard.finish("a"))
        self.assertTrue(wait_until(lambda: self.guard.active_request_id == "b"))
        self.assertEqual(order, ["a", "b"])
        self.assertEqual(self.guard.queued_ids, ["c"])
        self.assertTrue(self.guard.finish("b"))
        self.assertTrue(wait_until(lambda: self.guard.active_request_id == "c"))
        self.assertEqual(order, ["a", "b", "c"])
        self.assertTrue(self.guard.finish("c"))
        for thread in threads:
            thread.join(timeout=1.0)
            self.assertFalse(thread.is_alive())
        self.assertIsNone(self.guard.active_request_id)
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(order, ["a", "b", "c"])

    def test_queue_limit_and_cleanup_after_full_error(self):
        guard = ChatLoadGuard(
            max_queue=2,
            cooldown_seconds=0.0,
            heavy_seconds=60.0,
            clock=lambda: self.clock[0],
        )
        first = guard.enqueue("first")
        self.assertEqual(guard.wait(first), "first")
        guard.enqueue("second")
        guard.enqueue("third")
        with self.assertRaises(QueueFullError):
            guard.enqueue("fourth")
        self.assertEqual(guard.queued_ids, ["second", "third"])
        self.assertEqual(guard.status()["cancelled"], 0)
        guard.finish("first")
        self.assertEqual(guard.wait("second"), "second")
        guard.finish("second")

    def test_zero_queue_limit_still_admits_first_idle_job(self):
        guard = ChatLoadGuard(max_queue=0, cooldown_seconds=0.0)
        self.assertEqual(guard.wait(guard.enqueue("one")), "one")
        with self.assertRaises(QueueFullError):
            guard.enqueue("two")
        guard.finish("one")
        self.assertEqual(guard.wait(guard.enqueue("two")), "two")
        guard.finish("two")

    def test_generated_ids_and_duplicate_rejection(self):
        first = self.guard.enqueue()
        second = self.guard.enqueue()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.guard.wait(first), first["id"])
        with self.assertRaises(DuplicateRequestError):
            self.guard.enqueue(first["id"])
        with self.assertRaises(DuplicateRequestError):
            self.guard.enqueue(second["id"])
        self.guard.finish(first)
        self.guard.wait(second)
        self.guard.finish(second)
        # A finished id can be used again after cleanup.
        self.guard.wait(self.guard.enqueue(first["id"]))
        self.guard.finish(first["id"])

    def test_invalid_request_ids_and_parameters(self):
        for bad in ("", " padded", "has\nnewline", "x" * 129, 12, None):
            if bad is None:
                continue
            with self.assertRaises(LoadGuardError):
                self.guard.enqueue(bad)
        with self.assertRaises(LoadGuardError):
            self.guard.enqueue(123)
        with self.assertRaises(LoadGuardError):
            ChatLoadGuard(max_queue=-1)
        with self.assertRaises(LoadGuardError):
            ChatLoadGuard(max_queue=True)
        with self.assertRaises(LoadGuardError):
            ChatLoadGuard(cooldown_seconds=-1)
        with self.assertRaises(LoadGuardError):
            ChatLoadGuard(heavy_seconds=float("nan"))

    def test_cancel_queued_job_unblocks_waiter_and_cleans_up(self):
        self.assertEqual(self.guard.wait(self.guard.enqueue("active")), "active")
        self.guard.enqueue("queued")
        outcome = []

        def waiter():
            try:
                self.guard.wait("queued")
                outcome.append("started")
            except ChatCancelled as exc:
                outcome.append(exc.request_id)

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        self.assertTrue(wait_until(lambda: self.guard.queued_ids == ["queued"]))
        self.assertTrue(self.guard.cancel("queued"))
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, ["queued"])
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(self.guard.active_request_id, "active")
        self.assertFalse(self.guard.is_cancelled("queued"))
        self.assertEqual(self.guard.status()["cancelled"], 0)
        self.guard.finish("active")
        self.guard.wait(self.guard.enqueue("next"))
        self.guard.finish("next")

    def test_cancel_queued_without_waiter_still_raises_on_wait(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")
        self.assertTrue(self.guard.cancel("queued"))
        self.assertTrue(self.guard.is_cancelled("queued"))
        with self.assertRaises(ChatCancelled):
            self.guard.wait("queued")
        self.assertFalse(self.guard.is_cancelled("queued"))
        self.assertEqual(self.guard.queued_ids, [])
        self.guard.finish("active")
        self.assertFalse(self.guard.cancel("active"))
        self.assertFalse(self.guard.cancel("missing"))

    def test_cancel_active_sets_event_and_keeps_slot_until_finish(self):
        ticket = self.guard.enqueue("active")
        self.guard.wait(ticket)
        event = self.guard.cancel_event(ticket)
        self.assertIsNotNone(event)
        self.assertFalse(event.is_set())
        self.assertFalse(self.guard.is_cancelled(ticket))
        self.assertTrue(self.guard.cancel(ticket))
        self.assertTrue(event.is_set())
        self.assertTrue(self.guard.is_cancelled(ticket))
        self.assertEqual(self.guard.active_request_id, "active")
        self.assertEqual(self.guard.status()["cancelled"], 1)
        self.guard.enqueue("later")
        blocked = []
        thread = threading.Thread(
            target=lambda: blocked.append(self.guard.wait("later")), daemon=True
        )
        thread.start()
        time.sleep(0.05)
        self.assertEqual(blocked, [])
        self.assertEqual(self.guard.active_request_id, "active")
        self.assertTrue(self.guard.finish("active"))
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(blocked, ["later"])
        self.assertFalse(self.guard.is_cancelled("active"))
        self.assertIsNone(self.guard.cancel_event("active"))
        self.guard.finish("later")

    def test_wait_timeout_removes_job_and_leaves_queue_usable(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("slow")
        start = time.monotonic()
        with self.assertRaises(ChatTimeout) as caught:
            self.guard.wait("slow", timeout=0.05)
        self.assertGreaterEqual(time.monotonic() - start, 0.04)
        self.assertEqual(caught.exception.request_id, "slow")
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(self.guard.status()["cancelled"], 0)
        with self.assertRaises(LoadGuardError):
            self.guard.wait("slow")
        self.guard.finish("active")
        self.assertEqual(self.guard.wait(self.guard.enqueue("next"), timeout=0.5), "next")
        self.guard.finish("next")

    def test_zero_timeout_acquires_idle_slot_but_not_busy_queue(self):
        self.assertEqual(self.guard.wait(self.guard.enqueue("idle"), timeout=0), "idle")
        self.guard.enqueue("busy")
        with self.assertRaises(ChatTimeout):
            self.guard.wait("busy", timeout=0)
        self.assertEqual(self.guard.queued_ids, [])
        self.guard.finish("idle")

    def test_cancel_check_polls_and_cleans_pending_job(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")
        checks = []

        def stop_now():
            checks.append(1)
            return True

        with self.assertRaises(ChatCancelled):
            self.guard.wait("queued", cancel_check=stop_now)
        self.assertEqual(checks, [1])
        self.assertEqual(self.guard.queued_ids, [])
        self.guard.finish("active")

    def test_cancel_check_may_call_guard_cancel_without_deadlock(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")
        result = []
        thread = threading.Thread(
            target=lambda: result.append(
                self._wait_with_cancel("queued")
            ),
            daemon=True,
        )
        thread.start()
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, ["cancelled"])
        self.assertEqual(self.guard.queued_ids, [])
        self.guard.finish("active")

    def _wait_with_cancel(self, request_id):
        def check():
            self.guard.cancel(request_id)
            return False

        try:
            self.guard.wait(request_id, cancel_check=check)
            return "started"
        except ChatCancelled:
            return "cancelled"

    def test_cancel_check_exception_removes_pending_job(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")

        def broken():
            raise RuntimeError("probe failed")

        with self.assertRaises(RuntimeError):
            self.guard.wait("queued", cancel_check=broken)
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(self.guard.status()["cancelled"], 0)
        self.guard.finish("active")

    def test_heavy_runtime_starts_cooldown_until_clock_passes(self):
        self.guard.wait(self.guard.enqueue("heavy"))
        self.clock[0] = 121.0  # 21 seconds, past heavy_seconds=20
        self.assertTrue(self.guard.finish("heavy"))
        self.assertEqual(self.guard.active_request_id, None)
        self.assertEqual(self.guard.cooldown_remaining, 5.0)
        status = self.guard.status()
        self.assertEqual(status["cooldown_remaining"], 5.0)
        self.assertEqual(status["active_seconds"], 0.0)
        self.assertEqual(status["active"], None)
        self.assertEqual(status["queued"], [])

        self.guard.enqueue("next")
        started = []
        thread = threading.Thread(
            target=lambda: started.append(self.guard.wait("next")), daemon=True
        )
        thread.start()
        time.sleep(0.04)
        self.assertEqual(started, [])
        self.clock[0] = 125.5
        time.sleep(0.04)
        self.assertEqual(started, [])
        self.clock[0] = 126.0
        self.assertTrue(wait_until(lambda: started == ["next"]))
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.guard.cooldown_remaining, 0.0)
        self.assertTrue(self.guard.finish("next"))
        self.assertEqual(self.guard.cooldown_remaining, 0.0)

    def test_explicit_heavy_flag_and_non_heavy_job(self):
        self.guard.wait(self.guard.enqueue("quick-heavy"))
        self.assertTrue(self.guard.finish("quick-heavy", heavy=True))
        self.assertEqual(self.guard.cooldown_remaining, 5.0)
        self.clock[0] = 106.0
        self.assertEqual(self.guard.wait(self.guard.enqueue("short")), "short")
        self.assertTrue(self.guard.finish("short", heavy=False))
        self.assertEqual(self.guard.cooldown_remaining, 0.0)
        self.assertEqual(self.guard.wait(self.guard.enqueue("after")), "after")
        self.guard.finish("after")

    def test_exact_heavy_threshold_counts_as_heavy(self):
        self.guard.wait(self.guard.enqueue("edge"))
        self.clock[0] = 120.0
        self.assertTrue(self.guard.finish("edge"))
        self.assertEqual(self.guard.cooldown_remaining, 5.0)

    def test_free_form_heavy_parameter_is_truthy_not_only_true(self):
        self.guard.wait(self.guard.enqueue("a"))
        self.assertTrue(self.guard.finish("a", heavy=1))
        self.assertEqual(self.guard.cooldown_remaining, 5.0)

    def test_wait_for_unknown_or_already_active_job_errors(self):
        with self.assertRaises(LoadGuardError):
            self.guard.wait("unknown")
        self.guard.wait(self.guard.enqueue("active"))
        with self.assertRaises(LoadGuardError):
            self.guard.wait("active")
        self.assertFalse(self.guard.finish("missing"))
        self.guard.finish("active")

    def test_slot_context_releases_on_exception_and_heavy_elapsed(self):
        with self.assertRaises(ValueError):
            with self.guard.slot("work") as rid:
                self.assertEqual(rid, "work")
                self.assertEqual(self.guard.active_request_id, "work")
                self.clock[0] = 130.0
                raise ValueError("model failed")
        self.assertIsNone(self.guard.active_request_id)
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(self.guard.cooldown_remaining, 5.0)
        self.clock[0] = 135.0
        with self.guard.slot("next") as rid:
            self.assertEqual(rid, "next")
            self.assertEqual(self.guard.active_request_id, "next")
        self.assertIsNone(self.guard.active_request_id)

    def test_slot_context_does_not_finish_when_wait_cancelled(self):
        self.guard.wait(self.guard.enqueue("active"))
        outcome = []

        def worker():
            try:
                with self.guard.slot("queued"):
                    outcome.append("ran")
            except ChatCancelled as exc:
                outcome.append(exc.request_id)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.assertTrue(wait_until(lambda: self.guard.queued_ids == ["queued"]))
        self.assertTrue(self.guard.cancel("queued"))
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, ["queued"])
        self.assertEqual(self.guard.active_request_id, "active")
        self.assertEqual(self.guard.status()["cancelled"], 0)
        self.guard.finish("active")

    def test_status_shape_and_active_seconds_use_clock(self):
        status = self.guard.status()
        self.assertEqual(
            set(status),
            {
                "active",
                "queued",
                "queue_limit",
                "cooldown_remaining",
                "active_seconds",
                "cancelled",
            },
        )
        self.assertEqual(status["queue_limit"], 8)
        self.assertEqual(status["queued"], [])
        self.guard.wait(self.guard.enqueue("timed"))
        self.clock[0] = 103.5
        status = self.guard.status()
        self.assertEqual(status["active"], "timed")
        self.assertEqual(status["active_seconds"], 3.5)
        self.assertEqual(status["cancelled"], 0)
        self.guard.finish("timed")
        self.assertEqual(self.guard.status()["active_seconds"], 0.0)

    def test_reset_cancels_waiters_and_clears_queue(self):
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")
        outcome = []
        thread = threading.Thread(
            target=lambda: outcome.append(self._wait_outcome("queued")), daemon=True
        )
        thread.start()
        time.sleep(0.03)
        self.guard.reset()
        thread.join(timeout=1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, ["cancelled"])
        self.assertIsNone(self.guard.active_request_id)
        self.assertEqual(self.guard.queued_ids, [])
        self.assertEqual(self.guard.cooldown_remaining, 0.0)
        self.assertFalse(self.guard.finish("active"))
        self.assertEqual(self.guard.wait(self.guard.enqueue("fresh")), "fresh")
        self.guard.finish("fresh")

    def _wait_outcome(self, request_id):
        try:
            self.guard.wait(request_id)
            return "started"
        except ChatCancelled:
            return "cancelled"

    def test_cancel_check_exception_while_active_does_not_drop_active(self):
        # Defensive: wait is never allowed to own an active slot, but a
        # broken cancel_check must not erase an unrelated active job.
        self.guard.wait(self.guard.enqueue("active"))
        self.guard.enqueue("queued")

        def broken():
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            self.guard.wait("queued", cancel_check=broken)
        self.assertEqual(self.guard.active_request_id, "active")
        self.guard.finish("active")


if __name__ == "__main__":
    unittest.main()
