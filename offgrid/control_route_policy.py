"""Single source for Command Center route allow-lists and lock policy.

The HTTP server checks these allow-lists before it dispatches a request.  The
application layer uses the same lock policy to refuse private routes while the
workspace lock is locked.  Keep new routes and their lock rules together here.
"""

from __future__ import annotations

ALLOWED_POST_PATHS = frozenset(
    {
        "/api/onboarding",
        "/api/system",
        "/api/model/provision",
        "/api/model/provision/start",
        "/api/model/provision/cancel",
        "/api/model/provision/cleanup",
        "/api/model/start",
        "/api/model/stop",
        "/api/model/chat",
        "/api/model/chat/stream",
        "/api/model/chat/cancel",
        "/api/model/repair",
        "/api/model/proof",
        "/api/model/peer-settings",
        "/api/model/local-endpoint/check",
        "/api/model/remove",
        "/api/chat/clear",
        "/api/chat/threads/new",
        "/api/chat/threads/select",
        "/api/chat/threads/rename",
        "/api/chat/threads/delete",
        "/api/chat/threads/replace",
        "/api/trash/restore",
        "/api/trash/delete",
        "/api/trash/clear",
        "/api/privacy/cleanup",
        "/api/system/field-pack/preview",
        "/api/system/field-pack/install",
        "/api/learning/profile",
        "/api/learning/topics",
        "/api/learning/order",
        "/api/learning/project",
        "/api/learning/start",
        "/api/learning/quick-start",
        "/api/learning/practice",
        "/api/learning/answer",
        "/api/learning/topic/update",
        "/api/learning/topic/archive",
        "/api/learning/topic/delete",
        "/api/learning/weak-spot/clear",
        "/api/learning/review/postpone",
        "/api/learning/reset",
        "/api/learning/delete",
        "/api/security/events",
        "/api/security/ack",
        "/api/security/actions/apply",
        "/api/security/actions/undo",
        "/api/security/actions/discard",
        "/api/security/safety-eval",
        "/api/security/autofix",
        "/api/security/autofix/history/clear",
        "/api/drones/add",
        "/api/drones/update",
        "/api/drones/remove",
        "/api/drones/telemetry",
        "/api/drones/telemetry/read",
        "/api/drones/plan",
        "/api/drones/preflight",
        "/api/drones/execute",
        "/api/library/import",
        "/api/library/search",
        "/api/library/read",
        "/api/library/save",
        "/api/library/manuals/search",
        "/api/library/manuals/remove",
        "/api/library/manuals/import-batch",
        "/api/library/notes/read",
        "/api/library/notes/update",
        "/api/library/notes/delete",
        "/api/library/notes/undo",
        "/api/library/notes/drafts",
        "/api/library/notes/drafts/delete",
        "/api/coding/create",
        "/api/coding/read",
        "/api/coding/write",
        "/api/coding/run",
        "/api/coding/rename",
        "/api/coding/delete",
        "/api/coding/workbench/propose",
        "/api/coding/workbench/hint",
        "/api/coding/workbench/apply",
        "/api/coding/workbench/reject",
        "/api/coding/workbench/undo",
        "/api/coding/workbench/check",
        "/api/backup/create",
        "/api/backup/verify",
        "/api/backup/drill",
        "/api/backup/inspect",
        "/api/backup/preview",
        "/api/backup/restore",
        "/api/backup/schedule",
        "/api/backup/schedule/run",
        "/api/lock/setup",
        "/api/lock/unlock",
        "/api/lock/lock",
        "/api/lock/disable",
        "/api/support/bundle",
        "/api/field-mode/speech",
        "/api/field-mode/voice",
        "/api/field-mode/packet",
        "/api/field-mode/review",
        "/api/field-mode/kit",
        "/api/field-mode/presets/save",
        "/api/field-mode/presets/delete",
        "/api/hub/pair",
        "/api/hub/revoke",
        "/api/hub/revoke-all",
        "/api/hub/fleet-wake",
        "/api/guided-setup",
        "/api/companion/pair",
    }
)
ALLOWED_GET_PATHS = frozenset(
    {
        "/health",
        "/api/overview",
        "/api/onboarding",
        "/api/system",
        "/api/model",
        "/api/model/provision/status",
        "/api/model/proof",
        "/api/model/peers",
        "/api/model/health",
        "/api/model/chat/stream",
        "/api/lock/status",
        "/api/chat/history",
        "/api/chat/threads",
        "/api/trash",
        "/api/trash/preview",
        "/api/library/notes/drafts",
        "/api/library/notes/undo",
        "/api/search",
        "/api/learning",
        "/api/learning/progress",
        "/api/learning/export",
        "/api/security",
        "/api/drones",
        "/api/library",
        "/api/library/manuals/read",
        "/api/coding",
        "/api/coding/git",
        "/api/hub",
        "/api/guided-setup",
        "/api/field-mode",
        "/api/field-mode/presets",
        "/api/system/readiness",
        "/api/whats-new",
        "/api/privacy",
        "/api/backup/status",
        "/api/backup/schedule",
    }
)

# Whole route families that touch private notes, chats, or the library.
# Prefix matching keeps all routes in these families locked, including future
# routes, so individual entries for these families are not repeated below.
LOCKED_ROUTE_PREFIXES = ("/api/library", "/api/coding", "/api/field-mode/presets")
LOCKED_GET_PATHS = frozenset(
    {
        "/api/chat/history",
        "/api/chat/threads",
        "/api/trash",
        "/api/trash/preview",
        "/api/learning/export",
        "/api/model/chat/stream",
        "/api/backup/status",
        "/api/backup/schedule",
    }
)
LOCKED_POST_PATHS = frozenset(
    {
        "/api/model/chat",
        "/api/model/chat/stream",
        "/api/chat/clear",
        "/api/chat/threads/new",
        "/api/chat/threads/select",
        "/api/chat/threads/rename",
        "/api/chat/threads/delete",
        "/api/chat/threads/replace",
        "/api/trash/restore",
        "/api/trash/delete",
        "/api/trash/clear",
        "/api/backup/create",
        "/api/backup/verify",
        "/api/backup/drill",
        "/api/backup/inspect",
        "/api/backup/preview",
        "/api/backup/restore",
        "/api/backup/schedule",
        "/api/backup/schedule/run",
        "/api/field-mode/kit",
        "/api/system/field-pack/preview",
        "/api/system/field-pack/install",
        "/api/learning/delete",
    }
)


def is_locked_route(route: str, method: str) -> bool:
    """Return True when *route* needs the private lock to be unlocked."""
    paths = LOCKED_GET_PATHS if method == "GET" else LOCKED_POST_PATHS
    if route in paths:
        return True
    return any(
        route == prefix or route.startswith(prefix + "/")
        for prefix in LOCKED_ROUTE_PREFIXES
    )


__all__ = [
    "ALLOWED_GET_PATHS",
    "ALLOWED_POST_PATHS",
    "LOCKED_GET_PATHS",
    "LOCKED_POST_PATHS",
    "LOCKED_ROUTE_PREFIXES",
    "is_locked_route",
]
