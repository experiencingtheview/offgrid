"""One-at-a-time chat queue with cancellation and a cool-down after heavy use.

A phone hub has one small CPU and one local model server.  Letting several
browsers start a chat at the same time makes every reply slow and heats the
phone.  This module is the small, dependency-free gate used by Studio:

* jobs wait in FIFO order and only one job holds the active slot;
* a queued job can be cancelled before it starts;
* an active job can be cancelled cooperatively (the streaming loop polls
  ``is_cancelled`` or waits on ``cancel_event``);
* a heavy job (long runtime or an explicit ``heavy=True``) starts a cool-down
  before the next job may start.

The guard stores only request ids and timing data, never chat text.  It is
thread-safe and makes no network or filesystem calls.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Deque, Dict, Iterator, List, Optional, Set, Union

Ticket = Dict[str, Any]
TicketLike = Union[str, Ticket]


class LoadGuardError(Exception):
    """Base error for the chat load guard."""


class QueueFullError(LoadGuardError):
    """The waiting queue already has the maximum number of jobs."""

    def __init__(self, message: str, retry_after: Optional[int] = None) -> None:
        super().__init__(message)
        self.retry_after = int(retry_after) if retry_after is not None else None


class ChatCancelled(LoadGuardError):
    """A job was cancelled before or during its turn."""

    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__(f"chat request {request_id} was cancelled")


class ChatTimeout(LoadGuardError, TimeoutError):
    """A job did not get the active slot before its timeout."""

    def __init__(self, request_id: str, timeout: float) -> None:
        self.request_id = request_id
        self.timeout = timeout
        super().__init__(
            f"chat request {request_id} waited more than {timeout:g} seconds"
        )


class DuplicateRequestError(LoadGuardError):
    """Another pending or active job already uses this request id."""


def _finite_number(value: Any, name: str, *, minimum: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise LoadGuardError(f"{name} must be a number") from exc
    if not math.isfinite(number) or number < minimum:
        raise LoadGuardError(f"{name} must be a finite number >= {minimum:g}")
    return number


def _clean_request_id(value: Any) -> str:
    if not isinstance(value, str):
        raise LoadGuardError("request id must be text")
    if not value or value != value.strip():
        raise LoadGuardError("request id must not be empty or padded with spaces")
    if len(value) > 128:
        raise LoadGuardError("request id is too long (maximum 128 characters)")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise LoadGuardError("request id must not contain control characters")
    return value


class ChatLoadGuard:
    """Thread-safe FIFO gate for one model call at a time.

    ``max_queue`` is the number of jobs that may wait behind the active slot.
    A first job is always admitted when the guard is idle.  Times are measured
    with ``clock`` (wall time by default) so tests can inject a fake clock;
    ``timeout`` and condition waits use the real monotonic clock.

    Recent job durations feed a plain backpressure estimate: when a burst
    fills the queue, ``backpressure()`` and the queue-full error say how many
    seconds a new request should wait before retrying.
    """

    def __init__(
        self,
        max_queue: int = 8,
        cooldown_seconds: float = 5.0,
        heavy_seconds: float = 20.0,
        clock: Callable[[], float] = time.time,
        poll_interval: float = 0.02,
        default_service_seconds: float = 5.0,
    ) -> None:
        if isinstance(max_queue, bool):
            raise LoadGuardError("max_queue must be an integer >= 0")
        try:
            queue_limit = int(max_queue)
        except (TypeError, ValueError) as exc:
            raise LoadGuardError("max_queue must be an integer >= 0") from exc
        if queue_limit < 0:
            raise LoadGuardError("max_queue must be an integer >= 0")
        self.max_queue = queue_limit
        self.cooldown_seconds = _finite_number(
            cooldown_seconds, "cooldown_seconds", minimum=0.0
        )
        self.heavy_seconds = _finite_number(
            heavy_seconds, "heavy_seconds", minimum=0.0
        )
        self.poll_interval = _finite_number(
            poll_interval, "poll_interval", minimum=0.001
        )
        self.default_service_seconds = _finite_number(
            default_service_seconds, "default_service_seconds", minimum=0.0
        )
        if not callable(clock):
            raise LoadGuardError("clock must be callable")
        self.clock = clock

        self._condition = threading.Condition()
        self._waiting: Deque[str] = deque()
        self._active: Optional[str] = None
        self._active_started: Optional[float] = None
        self._cooldown_until: float = 0.0
        self._events: Dict[str, threading.Event] = {}
        self._cancelled: Set[str] = set()
        self._durations: Deque[float] = deque(maxlen=20)

    # -- ids -------------------------------------------------------------
    @staticmethod
    def _coerce_id(ticket_or_id: TicketLike) -> str:
        if isinstance(ticket_or_id, dict):
            value = ticket_or_id.get("id")
        else:
            value = ticket_or_id
        return _clean_request_id(value)

    # -- queue -----------------------------------------------------------
    def enqueue(self, request_id: Optional[str] = None) -> Ticket:
        """Add a job to the waiting queue and return ``{id, position}``."""
        rid = uuid.uuid4().hex if request_id is None else _clean_request_id(request_id)
        with self._condition:
            if rid in self._events:
                raise DuplicateRequestError(
                    f"chat request {rid} is already active or waiting"
                )
            limit = self.max_queue
            if self._active is None and not self._waiting:
                # The idle guard always has room for one job; the limit counts
                # jobs waiting behind an active one.
                limit = max(limit, 1)
            if len(self._waiting) >= limit:
                raise QueueFullError(
                    f"chat queue is full ({self.max_queue} waiting jobs)",
                    retry_after=self._retry_after_locked(),
                )
            self._waiting.append(rid)
            self._events[rid] = threading.Event()
            position = len(self._waiting)
            self._condition.notify_all()
            return {"id": rid, "position": position}

    def _remove_waiting_locked(self, rid: str) -> None:
        try:
            self._waiting.remove(rid)
        except ValueError:
            pass

    def _drop_pending_locked(self, rid: str) -> None:
        self._remove_waiting_locked(rid)
        if self._active != rid:
            self._events.pop(rid, None)
            self._cancelled.discard(rid)
        self._condition.notify_all()

    def _cancel_locked(self, rid: str) -> bool:
        event = self._events.get(rid)
        if event is None:
            return False
        if rid in self._waiting:
            self._remove_waiting_locked(rid)
            event.set()
            self._cancelled.add(rid)
            self._condition.notify_all()
            return True
        if self._active == rid:
            event.set()
            self._cancelled.add(rid)
            self._condition.notify_all()
            return True
        return False

    def cancel(self, ticket_or_id: TicketLike) -> bool:
        """Cancel a queued job or signal an active job to stop.

        A queued job is removed at once.  An active job keeps the slot until
        its worker calls ``finish`` (or exits a ``slot`` context), so the next
        chat cannot overlap it.  Returns True when the job was queued or
        active; cancelling an already finished or unknown id returns False.
        """
        rid = self._coerce_id(ticket_or_id)
        with self._condition:
            return self._cancel_locked(rid)

    def wait(
        self,
        ticket_or_id: TicketLike,
        cancel_check: Optional[Callable[[], bool]] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """Block until this job owns the active slot, then return its id.

        Raises ``ChatCancelled`` if the job is cancelled, ``ChatTimeout`` if
        ``timeout`` seconds pass before it starts, and ``LoadGuardError`` for
        an unknown or already-active ticket.  If the wait fails, a queued job
        is removed so it cannot block later jobs.
        """
        rid = self._coerce_id(ticket_or_id)
        if timeout is not None:
            timeout_value = _finite_number(timeout, "timeout", minimum=0.0)
            deadline: Optional[float] = time.monotonic() + timeout_value
        else:
            timeout_value = 0.0
            deadline = None

        while True:
            should_cancel = False
            if cancel_check is not None:
                try:
                    should_cancel = bool(cancel_check())
                except BaseException:
                    with self._condition:
                        self._drop_pending_locked(rid)
                    raise
            with self._condition:
                if should_cancel:
                    self._cancel_locked(rid)
                if rid in self._cancelled and self._active != rid:
                    self._remove_waiting_locked(rid)
                    self._events.pop(rid, None)
                    self._cancelled.discard(rid)
                    self._condition.notify_all()
                    raise ChatCancelled(rid)
                if self._active == rid:
                    raise LoadGuardError(f"chat request {rid} is already active")
                if rid not in self._waiting:
                    raise LoadGuardError(f"chat request {rid} is not pending")

                now = float(self.clock())
                if self._active is None and self._waiting[0] == rid:
                    remaining_cooldown = self._cooldown_until - now
                    if remaining_cooldown <= 0:
                        self._waiting.popleft()
                        self._active = rid
                        self._active_started = now
                        self._condition.notify_all()
                        return rid

                if deadline is not None and time.monotonic() >= deadline:
                    self._drop_pending_locked(rid)
                    raise ChatTimeout(rid, timeout_value)

                interval: Optional[float] = None
                if cancel_check is not None:
                    interval = self.poll_interval
                elif self._cooldown_until > now:
                    interval = min(
                        self.poll_interval,
                        max(0.001, self._cooldown_until - now),
                    )
                if deadline is not None:
                    remaining = max(0.0, deadline - time.monotonic())
                    interval = remaining if interval is None else min(interval, remaining)
                self._condition.wait(interval)

    def finish(self, ticket_or_id: TicketLike, heavy: Optional[bool] = None) -> bool:
        """Release the active slot and start cool-down when the job was heavy.

        A job is heavy when ``heavy`` is truthy or its runtime reached
        ``heavy_seconds``.  Returns True when this call released the slot and
        False when the id was not the active job (for example, a duplicate
        call from cleanup).
        """
        rid = self._coerce_id(ticket_or_id)
        with self._condition:
            if self._active != rid:
                if rid in self._cancelled and rid not in self._waiting:
                    self._events.pop(rid, None)
                    self._cancelled.discard(rid)
                    self._condition.notify_all()
                return False
            now = float(self.clock())
            started = self._active_started if self._active_started is not None else now
            elapsed = max(0.0, now - started)
            self._durations.append(elapsed)
            is_heavy = bool(heavy) or elapsed >= self.heavy_seconds
            if is_heavy and self.cooldown_seconds > 0:
                self._cooldown_until = max(self._cooldown_until, now + self.cooldown_seconds)
            self._active = None
            self._active_started = None
            self._events.pop(rid, None)
            self._cancelled.discard(rid)
            self._condition.notify_all()
            return True

    @contextlib.contextmanager
    def slot(
        self,
        request_id: Optional[str] = None,
        *,
        cancel_check: Optional[Callable[[], bool]] = None,
        timeout: Optional[float] = None,
    ) -> Iterator[str]:
        """Enqueue, wait, yield the request id, and always finish the slot."""
        ticket = self.enqueue(request_id)
        rid = ticket["id"]
        self.wait(ticket, cancel_check=cancel_check, timeout=timeout)
        try:
            yield rid
        finally:
            self.finish(rid)

    # -- cancellation observation ---------------------------------------
    def cancel_event(self, ticket_or_id: TicketLike) -> Optional[threading.Event]:
        """Return the cancellation event for a pending/active job, if any."""
        rid = self._coerce_id(ticket_or_id)
        with self._condition:
            return self._events.get(rid)

    def is_cancelled(self, ticket_or_id: TicketLike) -> bool:
        """True when this pending/active job has been asked to stop."""
        rid = self._coerce_id(ticket_or_id)
        with self._condition:
            event = self._events.get(rid)
            return bool(event is not None and event.is_set())

    # -- status ----------------------------------------------------------
    @property
    def active_request_id(self) -> Optional[str]:
        with self._condition:
            return self._active

    @property
    def queued_ids(self) -> List[str]:
        with self._condition:
            return list(self._waiting)

    @property
    def cooldown_remaining(self) -> float:
        with self._condition:
            now = float(self.clock())
            return max(0.0, self._cooldown_until - now)

    def _average_service_seconds_locked(self) -> float:
        if self._durations:
            return sum(self._durations) / len(self._durations)
        return float(self.default_service_seconds)

    def _retry_after_locked(self) -> int:
        """Whole seconds a new job should wait when the guard is congested."""
        now = float(self.clock())
        cooldown = max(0.0, self._cooldown_until - now)
        ahead = len(self._waiting) + (1 if self._active is not None else 0)
        wait = cooldown + ahead * self._average_service_seconds_locked()
        if wait <= 0:
            return 0
        return max(1, min(300, int(math.ceil(wait))))

    def backpressure(self) -> Dict[str, Any]:
        """Plain burst/backpressure view for the browser and status pages.

        ``status()`` keeps its small fixed shape for existing callers; this
        adds the queue depth, an average service time and a retry estimate.
        """
        with self._condition:
            now = float(self.clock())
            cooldown = max(0.0, self._cooldown_until - now)
            depth = len(self._waiting)
            limit = self.max_queue
            if self._active is None and not self._waiting:
                limit = max(limit, 1)
            accepting = depth < limit
            if not accepting:
                level = "full"
            elif cooldown > 0:
                level = "cooling"
            elif self._active is not None or depth:
                level = "busy"
            else:
                level = "idle"
            avg = self._average_service_seconds_locked()
            retry_after = 0 if level == "idle" else max(1, self._retry_after_locked())
            if level == "idle":
                plain = "The chat queue is idle and ready."
            elif level == "full":
                plain = (
                    f"The chat queue is full with {depth} waiting. "
                    f"A new chat should wait about {retry_after} seconds."
                )
            elif level == "cooling":
                plain = (
                    f"The phone is cooling down after a heavy reply. "
                    f"A new chat should wait about {retry_after} seconds."
                )
            else:
                active_note = "1 chat running" if self._active is not None else "no chat running"
                plain = (
                    f"The phone is busy ({active_note}, {depth} waiting). "
                    f"A new chat should wait about {retry_after} seconds."
                )
            return {
                "level": level,
                "accepting": bool(accepting),
                "active": self._active is not None,
                "queue_depth": depth,
                "queue_limit": self.max_queue,
                "cooldown_remaining": float(cooldown),
                "average_service_seconds": round(float(avg), 2),
                "samples": len(self._durations),
                "retry_after_seconds": int(retry_after),
                "plain": plain,
            }

    def status(self) -> Dict[str, Any]:
        """Return timing/count data with no chat text or personal content."""
        with self._condition:
            now = float(self.clock())
            cooldown = max(0.0, self._cooldown_until - now)
            active_seconds = (
                max(0.0, now - self._active_started)
                if self._active is not None and self._active_started is not None
                else 0.0
            )
            return {
                "active": self._active,
                "queued": list(self._waiting),
                "queue_limit": self.max_queue,
                "cooldown_remaining": float(cooldown),
                "active_seconds": float(active_seconds),
                "cancelled": len(self._cancelled),
            }

    def reset(self) -> None:
        """Stop the guard for shutdown or a test: cancel jobs and clear state."""
        with self._condition:
            pending: List[str] = list(self._waiting)
            if self._active is not None:
                pending.append(self._active)
            for rid in pending:
                event = self._events.get(rid)
                if event is not None:
                    event.set()
                self._cancelled.add(rid)
            self._waiting.clear()
            self._active = None
            self._active_started = None
            self._cooldown_until = 0.0
            self._durations.clear()
            self._condition.notify_all()


__all__ = [
    "ChatCancelled",
    "ChatLoadGuard",
    "ChatTimeout",
    "DuplicateRequestError",
    "LoadGuardError",
    "QueueFullError",
]
