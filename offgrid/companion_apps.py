"""Auto-install checklist for the phone companion and phone-hub setup.

OffGrid never installs an app.  Each item links to an official store page that
the user opens and approves.  An app is marked done only after the browser
sees the phone leave the page for the app and the user confirms the app
opened.  First-open configuration steps are recorded only after that check.

When the phone has no internet, a store request is queued honestly for the
next connection.  OffGrid never shows an app as installed or verified when it
is not.  State is kept per surface (``companion`` and ``phone_hub``) in one
private file under ``.offgrid``.
"""

from __future__ import annotations

import secrets
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .private_state import (
    parse_iso_stamp,
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid"
STATE_FILENAME = "companion-apps.json"
SCHEMA_VERSION = 1
SURFACES = ("companion", "phone_hub")
PLATFORMS = ("android", "ios", "other")
STATUSES = (
    "not_started",
    "link_opened",
    "deferred_offline",
    "awaiting_verify",
    "verified",
    "skipped",
)
STATUS_LABELS = {
    "not_started": "Not started",
    "link_opened": "Store opened - not verified yet",
    "deferred_offline": "Needs internet once - queued",
    "awaiting_verify": "Not verified yet",
    "verified": "Opens correctly",
    "skipped": "Skipped",
}
ATTEMPT_TTL_SECONDS = 10 * 60
MAX_ATTEMPTS = 5
ALLOWED_LINK_HOSTS = frozenset(
    {
        "play.google.com",
        "apps.apple.com",
        "meshtastic.org",
        "github.com",
        "tak.gov",
    }
)
INSTALL_NOTE = (
    "OffGrid never installs apps. The store page opens only when you tap it, "
    "and you approve the install there."
)
VERIFY_NOTE = (
    "After you install it, tap \"Check that it opens\". OffGrid must see your "
    "phone leave this page and you must confirm that the app opened."
)
OFFLINE_NOTE = (
    "Store pages need internet once. OffGrid queues the link for the next "
    "connection and never claims an app is installed while offline."
)

# Official links were checked against the official Meshtastic site, the
# official MeshCore repository README, and the CivTAK Google Play listing.
# Keep every URL on an allowlisted official host and HTTPS only.
APPS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "meshtastic",
        "name": "Meshtastic",
        "purpose": (
            "Send and receive messages and alerts over small LoRa radios when "
            "Wi-Fi and phone signal are down."
        ),
        "links": {
            "android": {
                "label": "Google Play",
                "url": "https://play.google.com/store/apps/details?id=com.geeksville.mesh",
                "note": "Official Meshtastic Android app.",
            },
            "ios": {
                "label": "App Store",
                "url": "https://apps.apple.com/us/app/meshtastic/id1586432531",
                "note": "Official Meshtastic iPhone app.",
            },
            "other": {
                "label": "Official Meshtastic site",
                "url": "https://meshtastic.org/",
                "note": "Open the official site and choose the download for this device.",
            },
        },
        "official": {
            "label": "Official Meshtastic docs",
            "url": "https://meshtastic.org/",
        },
        "android_package": "com.geeksville.mesh",
        "config": (
            {
                "id": "open",
                "text": (
                    "Open Meshtastic and allow Bluetooth and Nearby devices when "
                    "the phone asks."
                ),
            },
            {
                "id": "region",
                "text": (
                    "Connect to your radio, then open Settings > LoRa (or tap Set "
                    "your region on the device card). Set Region to United States "
                    "(US)."
                ),
            },
            {
                "id": "preset",
                "text": (
                    "In the same LoRa screen, set Modem preset to LongFast and tap "
                    "Send or Save. Every node in your group must use the same "
                    "preset to hear each other."
                ),
            },
        ),
        "config_summary": "Region: United States (US). Preset: LongFast.",
        "safety": (
            "Radio rules differ by country. Set the region that applies where "
            "you are, and only use settings that are allowed there."
        ),
    },
    {
        "id": "meshcore",
        "name": "MeshCore",
        "purpose": (
            "Chat and share short messages over low-power mesh radios with a "
            "simple companion app."
        ),
        "links": {
            "android": {
                "label": "Google Play",
                "url": "https://play.google.com/store/apps/details?id=com.liamcottle.meshcore.android",
                "note": "Official MeshCore Android app.",
            },
            "ios": {
                "label": "App Store",
                "url": "https://apps.apple.com/us/app/meshcore/id6742354151?platform=iphone",
                "note": "Official MeshCore iPhone app.",
            },
            "other": {
                "label": "Official MeshCore repository",
                "url": "https://github.com/ripplebiz/MeshCore",
                "note": "Open the official MeshCore project page for other devices.",
            },
        },
        "official": {
            "label": "Official MeshCore project",
            "url": "https://github.com/ripplebiz/MeshCore",
        },
        "android_package": "com.liamcottle.meshcore.android",
        "config": (
            {
                "id": "open",
                "text": "Open MeshCore and allow Bluetooth when the phone asks.",
            },
            {
                "id": "radio",
                "text": (
                    "Turn on your MeshCore companion radio and connect to it in "
                    "the app."
                ),
            },
            {
                "id": "preset",
                "text": (
                    "Choose your MeshCore preset. Pick the preset your radio or "
                    "local group uses for your area; keep the app default when "
                    "you are not sure. Radios must use the same preset to talk."
                ),
            },
        ),
        "config_summary": "Preset: use the preset for your radio or local group.",
        "safety": (
            "Check the radio settings allowed where you are, and keep firmware "
            "and app updates current."
        ),
    },
    {
        "id": "atak",
        "name": "ATAK",
        "purpose": (
            "See maps and team positions, including offline map tiles and the "
            "Meshtastic plugin."
        ),
        "links": {
            "android": {
                "label": "Google Play (CivTAK)",
                "url": "https://play.google.com/store/apps/details?id=com.atakmap.app.civ",
                "note": "Official CivTAK Android app.",
            },
            "ios": {
                "label": "Official TAK download page",
                "url": "https://tak.gov/",
                "note": (
                    "CivTAK is an Android app. Open the official TAK page and "
                    "check the download for this device."
                ),
            },
            "other": {
                "label": "Official TAK download page",
                "url": "https://tak.gov/",
                "note": "Open the official TAK page and choose the download for this device.",
            },
        },
        "official": {
            "label": "Official TAK download page",
            "url": "https://tak.gov/",
        },
        "android_package": "com.atakmap.app.civ",
        "config": (
            {
                "id": "open",
                "text": (
                    "Open ATAK (CivTAK) and allow location, storage and "
                    "nearby-device permissions."
                ),
            },
            {
                "id": "tiles",
                "text": (
                    "While you still have internet, download offline map tiles "
                    "for your home area. Open the map, pan over your home, and "
                    "use ATAK's offline map or tile download controls to save "
                    "that area before you go out of signal."
                ),
            },
            {
                "id": "meshtastic",
                "text": (
                    "Add the Meshtastic plugin: install or enable the ATAK "
                    "plugin from the Meshtastic app (or from ATAK's plugin "
                    "list), then open ATAK and confirm the Meshtastic plugin "
                    "loads. Labels vary by version; use Meshtastic's official "
                    "TAK guide if a name differs."
                ),
            },
        ),
        "config_summary": "Offline tiles: home area. Plugin: Meshtastic.",
        "safety": (
            "Offline tiles work only inside the area you downloaded. Check "
            "that your maps cover the places you plan to visit."
        ),
    },
)
APP_BY_ID = {str(item["id"]): item for item in APPS}


class ChecklistError(ValueError):
    """A checklist request that the phone page can explain."""


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text[:limit]


def _whole_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise ChecklistError(f"{label} must be true or false")
    return value


def _link_for(app: Mapping[str, Any], platform: str) -> Optional[Dict[str, str]]:
    links = app.get("links")
    if not isinstance(links, Mapping):
        return None
    raw = links.get(platform) or links.get("other")
    if not isinstance(raw, Mapping):
        return None
    url = _validated_link(raw.get("url"))
    if not url:
        return None
    return {
        "label": _clean(raw.get("label"), 80),
        "url": url,
        "note": _clean(raw.get("note"), 200),
    }


def _validated_link(value: Any) -> str:
    """Return a safe official HTTPS link, or an empty string."""
    raw = str(value or "").strip()
    if not raw or len(raw) > 400 or any(ch.isspace() for ch in raw):
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    if parsed.username or parsed.password or parsed.port:
        return ""
    host = parsed.netloc.lower()
    if host not in ALLOWED_LINK_HOSTS:
        return ""
    if host == "github.com" and not parsed.path.startswith("/ripplebiz/MeshCore"):
        return ""
    if parsed.fragment:
        return ""
    return raw


def _official_for(app: Mapping[str, Any]) -> Dict[str, str]:
    official = app.get("official")
    if not isinstance(official, Mapping):
        return {"label": "", "url": ""}
    return {
        "label": _clean(official.get("label"), 80),
        "url": _validated_link(official.get("url")),
    }


def catalog(platform: str = "android") -> List[Dict[str, Any]]:
    """Return the public app catalog with validated official links only."""
    chosen = platform if platform in PLATFORMS else "other"
    out: List[Dict[str, Any]] = []
    for app in APPS:
        out.append(
            {
                "id": app["id"],
                "name": app["name"],
                "purpose": app["purpose"],
                "store": _link_for(app, chosen)
                or {
                    "label": "",
                    "url": "",
                    "note": "No official store link is listed for this device.",
                },
                "official": _official_for(app),
                "android_package": str(app.get("android_package") or "")
                if chosen == "android"
                else "",
                "config": [
                    {"id": str(step["id"]), "text": str(step["text"])}
                    for step in app["config"]
                ],
                "config_summary": str(app.get("config_summary") or ""),
                "safety": str(app.get("safety") or ""),
                "install_note": INSTALL_NOTE,
                "verify_note": VERIFY_NOTE,
                "offline_note": OFFLINE_NOTE,
            }
        )
    return out


def _empty_row() -> Dict[str, Any]:
    return {
        "status": "not_started",
        "platform": "",
        "link_opened_at": "",
        "deferred_at": "",
        "verified_at": "",
        "skipped_at": "",
        "config": {},
        "config_complete": False,
        "config_skipped": False,
        "attempt": None,
        "history": [],
    }


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "surfaces": {surface: {} for surface in SURFACES},
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    surfaces = raw.get("surfaces")
    if not isinstance(surfaces, Mapping):
        return state
    for surface in SURFACES:
        rows = surfaces.get(surface)
        if not isinstance(rows, Mapping):
            continue
        for app_id in APP_BY_ID:
            item = rows.get(app_id)
            if not isinstance(item, Mapping):
                continue
            row = _empty_row()
            status = str(item.get("status") or "not_started")
            row["status"] = status if status in STATUSES else "not_started"
            row["platform"] = (
                str(item.get("platform") or "")
                if str(item.get("platform") or "") in PLATFORMS
                else ""
            )
            for key in ("link_opened_at", "deferred_at", "verified_at", "skipped_at"):
                row[key] = _clean(item.get(key), 40)
            config = item.get("config")
            if isinstance(config, Mapping):
                for step in APP_BY_ID[app_id]["config"]:
                    if config.get(step["id"]) is True:
                        row["config"][step["id"]] = True
            row["config_complete"] = bool(
                row["config"] and len(row["config"]) == len(APP_BY_ID[app_id]["config"])
            )
            row["config_skipped"] = bool(item.get("config_skipped"))
            attempt = item.get("attempt")
            if isinstance(attempt, Mapping) and attempt.get("id"):
                row["attempt"] = {
                    "id": _clean(attempt.get("id"), 40),
                    "started_at": _clean(attempt.get("started_at"), 40),
                    "observed_switch": bool(attempt.get("observed_switch")),
                    "user_confirmed": bool(attempt.get("user_confirmed")),
                }
            history = item.get("history")
            if isinstance(history, list):
                row["history"] = [
                    _clean(entry, 80) for entry in history[-MAX_ATTEMPTS:]
                ]
            state["surfaces"][surface][app_id] = row
    return state


class ChecklistStore:
    """Per-surface app install checklist with honest verification states."""

    def __init__(
        self,
        root: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._lock = threading.RLock()
        self.path = self.root / STATE_DIRECTORY / STATE_FILENAME

    # -- storage ---------------------------------------------------------
    def _now(self) -> float:
        try:
            value = float(self.clock()) if callable(self.clock) else time.time()
            if value != value:
                value = time.time()
        except Exception:  # noqa: BLE001 - keep timestamps usable
            value = time.time()
        return value

    def _stamp(self) -> str:
        return utc_stamp(self._now)

    def _load(self) -> Dict[str, Any]:
        return _normalize_state(read_private_json(self.root, self.path))

    def _save(self, state: Mapping[str, Any]) -> None:
        if not safe_state_path(self.root, self.path):
            raise ChecklistError("the app checklist path is not safe to write")
        write_private_json(
            self.root,
            self.path,
            state,
            error_cls=ChecklistError,
            invalid_message="the app checklist path is not safe to write",
            failure_prefix="the app checklist could not be saved",
        )

    @staticmethod
    def _check_surface(surface: Any) -> str:
        text = str(surface or "").strip().lower()
        if text not in SURFACES:
            raise ChecklistError("unknown checklist surface")
        return text

    @staticmethod
    def _check_platform(platform: Any) -> str:
        text = str(platform or "").strip().lower()
        if text not in PLATFORMS:
            raise ChecklistError("platform must be android, ios or other")
        return text

    @staticmethod
    def _app(app_id: Any) -> Dict[str, Any]:
        clean = str(app_id or "").strip().lower()
        app = APP_BY_ID.get(clean)
        if app is None:
            raise ChecklistError("unknown app in the checklist")
        return app

    def _row(
        self, state: Dict[str, Any], surface: str, app_id: str
    ) -> Dict[str, Any]:
        rows = state["surfaces"][surface]
        if app_id not in rows:
            rows[app_id] = _empty_row()
        return rows[app_id]

    # -- views -----------------------------------------------------------
    def _app_view(
        self,
        app: Mapping[str, Any],
        row: Mapping[str, Any],
        platform: str,
    ) -> Dict[str, Any]:
        status = str(row.get("status") or "not_started")
        verified = status == "verified"
        steps = []
        for step in app["config"]:
            steps.append(
                {
                    "id": step["id"],
                    "text": step["text"],
                    "done": bool((row.get("config") or {}).get(step["id"])),
                }
            )
        config_complete = bool(
            status == "verified"
            and steps
            and all(step["done"] for step in steps)
        )
        link = _link_for(app, platform) or {
            "label": "",
            "url": "",
            "note": "No official store link is listed for this device.",
        }
        attempt = row.get("attempt") if isinstance(row.get("attempt"), Mapping) else None
        return {
            "id": app["id"],
            "name": app["name"],
            "purpose": app["purpose"],
            "status": status,
            "status_label": STATUS_LABELS.get(status, "Not started"),
            "verified": verified,
            "installed": verified,
            "skipped": status == "skipped",
            "deferred_offline": status == "deferred_offline",
            "awaiting_verify": status == "awaiting_verify",
            "store": link,
            "official": _official_for(app),
            "android_package": str(app.get("android_package") or "")
            if platform == "android"
            else "",
            "install_note": INSTALL_NOTE,
            "verify_note": VERIFY_NOTE,
            "offline_note": OFFLINE_NOTE,
            "config_steps": steps,
            "config_complete": bool(config_complete),
            "config_skipped": bool(row.get("config_skipped")),
            "config_summary": str(app.get("config_summary") or ""),
            "safety": str(app.get("safety") or ""),
            "link_opened_at": str(row.get("link_opened_at") or ""),
            "deferred_at": str(row.get("deferred_at") or ""),
            "verified_at": str(row.get("verified_at") or ""),
            "skipped_at": str(row.get("skipped_at") or ""),
            "attempt_id": str(attempt.get("id") or "") if attempt else "",
        }

    def apply_action(
        self,
        surface: Any,
        payload: Any,
        *,
        platform_default: Any = "android",
    ) -> Dict[str, Any]:
        """Run one checklist action for a server route."""
        if not isinstance(payload, Mapping):
            raise ChecklistError("send a JSON object with an action")
        action = str(payload.get("action") or "")
        platform = payload.get("platform") or platform_default
        online = payload.get("online", True)
        app_id = payload.get("app_id")
        if action == "open_store":
            return self.open_store(surface, app_id, platform=platform, online=online)
        if action == "resume":
            return self.resume_deferred(
                surface, app_id, platform=platform, online=online
            )
        if action == "begin_verify":
            return self.begin_verify(surface, app_id, platform=platform)
        if action == "record_open_check":
            return self.record_open_check(
                surface,
                app_id,
                attempt_id=payload.get("attempt_id"),
                observed_switch=payload.get("observed_switch"),
                user_confirmed=payload.get("user_confirmed"),
                platform=platform,
            )
        if action == "config_step":
            return self.set_config_step(
                surface, app_id, payload.get("step_id"), payload.get("done")
            )
        if action == "skip_config":
            return self.skip_config(surface, app_id)
        if action == "skip":
            return self.skip(surface, app_id)
        raise ChecklistError("unknown app checklist action")

    def snapshot(
        self,
        surface: Any,
        *,
        platform: Any = "android",
        online: Any = True,
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        chosen_platform = self._check_platform(platform)
        is_online = _whole_bool(online, "online")
        with self._lock:
            state = self._load()
            apps = []
            pending = []
            for app in APPS:
                row = self._row(state, chosen_surface, str(app["id"]))
                view = self._app_view(app, row, chosen_platform)
                apps.append(view)
                if view["deferred_offline"]:
                    pending.append({"id": app["id"], "name": app["name"]})
        return {
            "ok": True,
            "surface": chosen_surface,
            "platform": chosen_platform,
            "online": is_online,
            "apps": apps,
            "pending": pending,
            "online_note": (
                "OffGrid never installs apps for you. You approve every store page."
            ),
            "offline_note": OFFLINE_NOTE,
            "no_silent_install": True,
        }

    def pending(self, surface: Any) -> List[Dict[str, str]]:
        chosen_surface = self._check_surface(surface)
        with self._lock:
            state = self._load()
            rows = state["surfaces"][chosen_surface]
            return [
                {"id": str(app["id"]), "name": app["name"]}
                for app in APPS
                if str((rows.get(app["id"]) or {}).get("status") or "") == "deferred_offline"
            ]

    # -- actions ---------------------------------------------------------
    def open_store(
        self,
        surface: Any,
        app_id: Any,
        *,
        platform: Any = "android",
        online: Any = True,
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        chosen_platform = self._check_platform(platform)
        app = self._app(app_id)
        is_online = _whole_bool(online, "online")
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            if row["status"] == "verified":
                return {
                    "ok": True,
                    "deferred": False,
                    "app": self._app_view(app, row, chosen_platform),
                    "message": f"{app['name']} is already confirmed to open on this phone.",
                }
            if not is_online:
                row["status"] = "deferred_offline"
                row["deferred_at"] = self._stamp()
                row["platform"] = chosen_platform
                row["history"].append(f"store queued offline at {row['deferred_at']}")
                self._save(state)
                return {
                    "ok": True,
                    "deferred": True,
                    "app": self._app_view(app, row, chosen_platform),
                    "message": (
                        f"{app['name']} needs internet once. It is queued for the "
                        "next connection. OffGrid did not install anything."
                    ),
                }
            link = _link_for(app, chosen_platform)
            if not link or not link.get("url"):
                raise ChecklistError(
                    f"No official store link is listed for {app['name']} on this device."
                )
            row["status"] = "link_opened"
            row["link_opened_at"] = self._stamp()
            row["platform"] = chosen_platform
            row["deferred_at"] = ""
            row["history"].append(f"store opened at {row['link_opened_at']}")
            self._save(state)
            return {
                "ok": True,
                "deferred": False,
                "store_url": link["url"],
                "app": self._app_view(app, row, chosen_platform),
                "message": (
                    f"{app['name']} store page is ready. You install it yourself; "
                    "OffGrid never installs apps and has not marked it done."
                ),
            }

    def resume_deferred(
        self,
        surface: Any,
        app_id: Any,
        *,
        platform: Any = "android",
        online: Any = True,
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        chosen_platform = self._check_platform(platform)
        app = self._app(app_id)
        is_online = _whole_bool(online, "online")
        if not is_online:
            raise ChecklistError(
                "The phone is still offline. The download stays queued until "
                "there is internet once."
            )
        link = _link_for(app, chosen_platform)
        if not link or not link.get("url"):
            raise ChecklistError(
                f"No official store link is listed for {app['name']} on this device."
            )
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            if row["status"] != "deferred_offline":
                raise ChecklistError(
                    f"{app['name']} is not waiting in the offline queue."
                )
            # The hub cannot know that the phone opened the store.  Clear the
            # offline queue truthfully and leave the app not started; the store
            # opens only when the user taps the link.
            row["status"] = "not_started"
            row["deferred_at"] = ""
            row["platform"] = chosen_platform
            row["history"].append(f"offline queue cleared at {self._stamp()}")
            self._save(state)
            return {
                "ok": True,
                "resumed": True,
                "deferred": False,
                "store_url": link["url"],
                "app": self._app_view(app, row, chosen_platform),
                "message": (
                    "The connection is back. The store link is ready - tap it to "
                    f"open the store for {app['name']}. OffGrid has not installed "
                    "it or marked it done."
                ),
            }

    def begin_verify(
        self,
        surface: Any,
        app_id: Any,
        *,
        platform: Any = "android",
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        chosen_platform = self._check_platform(platform)
        app = self._app(app_id)
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            if row["status"] == "verified":
                return {
                    "ok": True,
                    "already_verified": True,
                    "attempt_id": "",
                    "app": self._app_view(app, row, chosen_platform),
                    "message": f"{app['name']} is already confirmed to open on this phone.",
                }
            if row["status"] == "skipped":
                raise ChecklistError(
                    f"{app['name']} is skipped. Choose to try it again before checking."
                )
            started = self._stamp()
            row["attempt"] = {
                "id": secrets.token_hex(8),
                "started_at": started,
                "observed_switch": False,
                "user_confirmed": False,
            }
            row["status"] = "awaiting_verify"
            row["platform"] = chosen_platform
            row["history"].append(f"open check started at {started}")
            self._save(state)
            attempt_id = str(row["attempt"]["id"])
            return {
                "ok": True,
                "already_verified": False,
                "attempt_id": attempt_id,
                "app": self._app_view(app, row, chosen_platform),
                "message": (
                    f"Open {app['name']} on your phone, then come back here. "
                    "OffGrid will ask you to confirm that it opened."
                ),
            }

    def record_open_check(
        self,
        surface: Any,
        app_id: Any,
        *,
        attempt_id: Any,
        observed_switch: Any,
        user_confirmed: Any,
        platform: Any = "android",
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        chosen_platform = self._check_platform(platform)
        app = self._app(app_id)
        saw_switch = _whole_bool(observed_switch, "observed_switch")
        confirmed = _whole_bool(user_confirmed, "user_confirmed")
        supplied = _clean(attempt_id, 40)
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            attempt = row.get("attempt")
            if not isinstance(attempt, Mapping) or not attempt.get("id"):
                raise ChecklistError(
                    f"Start the open check for {app['name']} first, then confirm it opened."
                )
            if supplied != str(attempt.get("id")):
                raise ChecklistError(
                    f"That open check is not current for {app['name']}. Start a new check."
                )
            started = parse_iso_stamp(attempt.get("started_at"))
            if started is None or self._now() - started > ATTEMPT_TTL_SECONDS:
                row["attempt"] = None
                row["status"] = "link_opened" if row.get("link_opened_at") else "not_started"
                self._save(state)
                raise ChecklistError(
                    f"The open check for {app['name']} expired. Start a new check."
                )
            attempt = dict(attempt)
            attempt["observed_switch"] = saw_switch
            attempt["user_confirmed"] = confirmed
            if saw_switch and confirmed:
                row["status"] = "verified"
                row["verified_at"] = self._stamp()
                row["attempt"] = attempt
                row["history"].append(f"open verified at {row['verified_at']}")
                self._save(state)
                return {
                    "ok": True,
                    "verified": True,
                    "app": self._app_view(app, row, chosen_platform),
                    "message": (
                        f"Confirmed: {app['name']} opened on this phone. "
                        "First-open steps are ready below."
                    ),
                }
            row["attempt"] = attempt
            row["status"] = "awaiting_verify"
            self._save(state)
            reason = (
                "the page did not see the phone leave for the app"
                if not saw_switch
                else "you did not confirm that the app opened"
            )
            return {
                "ok": True,
                "verified": False,
                "app": self._app_view(app, row, chosen_platform),
                "message": (
                    f"Not marked done: {reason}. Open {app['name']} and try the "
                    "check again."
                ),
            }

    def set_config_step(
        self,
        surface: Any,
        app_id: Any,
        step_id: Any,
        done: Any,
    ) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        app = self._app(app_id)
        finished = _whole_bool(done, "done")
        wanted = _clean(step_id, 60)
        step_ids = [str(step["id"]) for step in app["config"]]
        if wanted not in step_ids:
            raise ChecklistError("unknown first-open step")
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            if row["status"] != "verified":
                raise ChecklistError(
                    f"Confirm that {app['name']} opens before recording the "
                    "first-open steps."
                )
            config = dict(row.get("config") or {})
            if finished:
                config[wanted] = True
            else:
                config.pop(wanted, None)
            row["config"] = config
            row["config_complete"] = bool(
                config and all(config.get(item) is True for item in step_ids)
            )
            row["history"].append(
                f"first-open step {wanted} {'done' if finished else 'cleared'}"
            )
            self._save(state)
            return {
                "ok": True,
                "app": self._app_view(app, row, str(row.get("platform") or "other") if str(row.get("platform") or "other") in PLATFORMS else "other"),
            }

    def skip_config(self, surface: Any, app_id: Any) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        app = self._app(app_id)
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            row["config_skipped"] = True
            row["history"].append(f"first-open steps skipped at {self._stamp()}")
            self._save(state)
            return {
                "ok": True,
                "app": self._app_view(app, row, str(row.get("platform") or "other") if str(row.get("platform") or "other") in PLATFORMS else "other"),
                "message": (
                    f"First-open steps for {app['name']} are skipped. You can do "
                    "them later."
                ),
            }

    def skip(self, surface: Any, app_id: Any) -> Dict[str, Any]:
        chosen_surface = self._check_surface(surface)
        app = self._app(app_id)
        with self._lock:
            state = self._load()
            row = self._row(state, chosen_surface, str(app["id"]))
            if row["status"] == "verified":
                raise ChecklistError(
                    f"{app['name']} is already confirmed to open. It cannot be skipped now."
                )
            row["status"] = "skipped"
            row["skipped_at"] = self._stamp()
            row["attempt"] = None
            row["deferred_at"] = ""
            row["history"].append(f"skipped at {row['skipped_at']}")
            self._save(state)
            return {
                "ok": True,
                "app": self._app_view(app, row, str(row.get("platform") or "other") if str(row.get("platform") or "other") in PLATFORMS else "other"),
                "message": (
                    f"{app['name']} is skipped. It is not marked installed or made. "
                    "You can try it again later."
                ),
            }


__all__ = [
    "ALLOWED_LINK_HOSTS",
    "APPS",
    "ChecklistError",
    "ChecklistStore",
    "INSTALL_NOTE",
    "OFFLINE_NOTE",
    "PLATFORMS",
    "STATUSES",
    "SURFACES",
    "VERIFY_NOTE",
    "catalog",
]
