"""Neighborhood Mesh Map: consent-based view of who and what is reachable.

The map is a local list of neighbors, services and hubs that people asked to
add.  It uses the existing ``offgrid convoy`` pairing and Convoy Telepathy
last-heard times to show who was heard on the mesh.  It does not scan Wi-Fi,
GPS, phones or radio hardware.

Privacy limits
--------------
* A node appears only with explicit consent and the name of the person who
  gave it.
* Consent can be revoked.  Revoked details stay in local state but are hidden
  from the map, list and text output.  Nothing is deleted.
* Location is off by default.  Coordinates are stored and shown only after a
  separate explicit location opt-in.  A coarse area label and short grid cell
  are not GPS coordinates.
* Last heard is the last valid radio packet.  It is not live tracking and says
  nothing about a node that was never heard or is out of range.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .field_p5common import (
    clean,
    fail,
    finite_number,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_sources import source_records
from .field_telepathy import COVERAGE_NOTE, LAST_HEARD_NOTE, Telepathy, TelepathyError

STATE_FILENAME = "meshmap.json"
SCHEMA_VERSION = 1
MAX_NODES = 200
MAX_NAME = 120
MAX_AREA = 100
MAX_GRID = 12
MAX_NOTE = 300
MAX_SERVICES = 20
NODE_KINDS: Tuple[str, ...] = ("neighbor", "service", "hub")

SOURCE_IDS: Tuple[str, ...] = (
    "ready-plan",
    "cisa-home-network",
    "ftc-wireless-network",
)

LIMITS = (
    "This is a local consent map, not a GPS tracker or radio scanner. Only "
    "nodes added with explicit consent appear. Rigs heard on the mesh that are "
    "not on the consented node list are not shown. Reachability uses Convoy "
    "Telepathy last-heard times on a paired mesh and never promises coverage. "
    "Location stays off unless the owner gives a separate explicit opt-in; "
    "without it no coordinates are stored or shown. Revoked entries are hidden, "
    "not deleted, and location needs a fresh opt-in after consent is renewed. "
    "Do not use this map as an emergency service. Data stays local and "
    "unencrypted."
)

PRIVACY_NOTE = (
    "Node names, area labels, services, consent records and optional locations "
    "stay on this machine. No account, cloud service, telemetry, GPS or Wi-Fi "
    "scan is used. Last-heard times come from valid encrypted convoy packets."
)

SAFETY = safety_block(
    "community_mesh_privacy_and_safety",
    why=(
        "A map of who has skills, equipment or a hub can reveal where people "
        "live and when a home is empty. Sharing a location without consent can "
        "put someone in danger. A last-heard time can be old or missing, and a "
        "radio map cannot tell you whether a person or route is safe."
    ),
    recognize=(
        "A node added without consent; pressure to share a home address, exact "
        "coordinates or a live location; a map entry that reveals an empty home; "
        "a stale or missing last-heard time; someone asking you to enter a "
        "hazard, flood water, fire or damaged building to check a node; a person "
        "who withdraws consent."
    ),
    safe_procedure=(
        "Record only a person who opted in and only the services, area label and "
        "contact preference they agreed to share. Use a coarse area or short grid "
        "cell instead of a home address. Keep location off unless the owner gives "
        "a separate explicit location opt-in. Revoke consent when asked; the "
        "entry is hidden and not deleted. Treat last-heard times as old radio "
        "evidence, not live tracking. For a welfare check, call the person or "
        "local emergency services; do not send an untrained neighbor into a hazard."
    ),
    stop_and_get_help=(
        "Call local emergency services for fire, smoke, a gas leak, a downed "
        "power line, a medical emergency, a missing person or someone in flood "
        "water or a damaged building. Stop any task that feels unsafe. Do not "
        "share private details without consent."
    ),
    source_ids=SOURCE_IDS,
)


class MeshMapError(ValueError):
    """A plain-language mesh map input problem."""


class MeshMapRefused(MeshMapError):
    """An owner action was refused to keep consent or limits honest."""


def _services(value: Any) -> List[str]:
    out: List[str] = []
    for raw in str(value or "").replace(";", ",").split(","):
        item = clean(raw, 60)
        if item and item.casefold() not in {row.casefold() for row in out}:
            out.append(item)
    if len(out) > MAX_SERVICES:
        raise MeshMapError(f"at most {MAX_SERVICES} services can be listed for one node")
    return out


def _kind(value: Any) -> str:
    key = clean(value, 20).lower().replace("-", "_").replace(" ", "_")
    if key not in NODE_KINDS:
        raise MeshMapError("kind must be one of: " + ", ".join(NODE_KINDS))
    return key


def _coords(lat: Any, lon: Any, *, location_consent: bool) -> Optional[Dict[str, float]]:
    if lat is None and lon is None:
        return None
    if not location_consent:
        raise MeshMapRefused(
            "Adding coordinates needs a separate explicit location opt-in. "
            "Add --location-consent only when the owner agrees to share this location."
        )
    if lat is None or lon is None:
        raise MeshMapError("location needs both --lat and --lon")
    latitude = finite_number(lat, "latitude", error_cls=MeshMapError)
    longitude = finite_number(lon, "longitude", error_cls=MeshMapError)
    if latitude < -90 or latitude > 90:
        raise MeshMapError("latitude must be between -90 and 90")
    if longitude < -180 or longitude > 180:
        raise MeshMapError("longitude must be between -180 and 180")
    return {"lat": round(latitude, 5), "lon": round(longitude, 5)}


class NeighborhoodMeshMap:
    def __init__(self, root: Any, *, radio_path: Any = None, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self.telepathy = Telepathy(self.root, radio_path=radio_path, clock=clock)

    def _now(self) -> str:
        return stamp(self.clock)

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return {"version": SCHEMA_VERSION, "nodes": []}
        raw_nodes = state.get("nodes") if isinstance(state.get("nodes"), list) else []
        return {
            "version": SCHEMA_VERSION,
            "nodes": [dict(row) for row in raw_nodes if isinstance(row, dict)],
        }

    def _save(self, state: Dict[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, state, error_cls=MeshMapError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "mesh-map", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def _find(self, state: Mapping[str, Any], node_id: Any) -> Dict[str, Any]:
        ident = clean(node_id, 60)
        for row in state["nodes"]:
            if row.get("id") == ident:
                return row
        raise MeshMapError("node not found: " + (ident or "(missing)"))

    def add_node(
        self,
        name: Any,
        *,
        kind: Any = "neighbor",
        services: Any = "",
        area: Any = "",
        grid: Any = "",
        note: Any = "",
        consent: bool = False,
        consent_by: Any = "",
        location_consent: bool = False,
        lat: Any = None,
        lon: Any = None,
    ) -> Dict[str, Any]:
        if consent is not True:
            raise MeshMapRefused(
                "Adding a node to the mesh map needs explicit consent. "
                "Add --consent and --consent-by."
            )
        clean_name = clean(name, MAX_NAME)
        if not clean_name:
            raise MeshMapError("node name or label cannot be empty")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise MeshMapError("consent-by is required: name the person who gave consent")
        clean_kind = _kind(kind)
        clean_services = _services(services)
        if clean_kind == "service" and not clean_services:
            raise MeshMapError("a service node needs at least one service with --services")
        clean_grid = clean(grid, MAX_GRID).upper()
        if clean_grid and not all(ch.isalnum() or ch in "-_" for ch in clean_grid):
            raise MeshMapError("grid is a short owner-entered cell label such as B3, not GPS")
        location = _coords(lat, lon, location_consent=bool(location_consent))
        state = self._load()
        if len(state["nodes"]) >= MAX_NODES:
            raise MeshMapRefused("mesh map node list is full; no nodes were deleted")
        node = {
            "id": new_id("node", [row.get("id") for row in state["nodes"]]),
            "name": clean_name,
            "kind": clean_kind,
            "services": clean_services,
            "area": clean(area, MAX_AREA) or "Unassigned",
            "grid": clean_grid,
            "note": clean(note, MAX_NOTE),
            "consent": True,
            "consent_by": by,
            "consent_at": self._now(),
            "revoked_at": "",
            "location_consent": bool(location_consent),
            "location": location,
            "location_consent_at": self._now() if location_consent and location else "",
            "location_revoked_at": "",
            "created_at": self._now(),
        }
        state["nodes"].append(node)
        self._save(state)
        self._log("decision", "Mesh map node consent recorded", clean_name, node_id=node["id"])
        return {
            "ok": True,
            "node": self._node_view(node),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    @staticmethod
    def _node_view(row: Mapping[str, Any]) -> Dict[str, Any]:
        if row.get("consent"):
            item = dict(row)
            item["content_hidden"] = False
            location = row.get("location") if isinstance(row.get("location"), Mapping) else None
            if row.get("location_consent") and location:
                item["location"] = dict(location)
            else:
                item["location"] = None
            return item
        return {
            "id": row.get("id"),
            "consent": False,
            "consent_at": row.get("consent_at", ""),
            "revoked_at": row.get("revoked_at", ""),
            "location_consent": False,
            "content_hidden": True,
        }

    def list_nodes(self, *, include_revoked: bool = False) -> List[Dict[str, Any]]:
        rows = self._load()["nodes"]
        out: List[Dict[str, Any]] = []
        for row in rows:
            if row.get("consent") or include_revoked:
                out.append(self._node_view(row))
        return out

    def revoke_node(self, node_id: Any) -> Dict[str, Any]:
        state = self._load()
        node = self._find(state, node_id)
        if not node.get("consent"):
            raise MeshMapRefused("that node consent is already revoked")
        node["consent"] = False
        node["revoked_at"] = self._now()
        if node.get("location_consent"):
            node["location_consent"] = False
            node["location_revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Mesh map node consent revoked", "", node_id=node["id"])
        return {
            "ok": True,
            "node": self._node_view(node),
            "message": (
                "Consent revoked. That node and its details are hidden and not deleted. "
                "Location needs a new opt-in after consent is renewed."
            ),
        }

    def reconsent_node(self, node_id: Any, *, consent: bool = False, consent_by: Any = "") -> Dict[str, Any]:
        if consent is not True:
            raise MeshMapRefused("Renewing consent needs --consent and --consent-by.")
        by = clean(consent_by, MAX_NAME)
        if not by:
            raise MeshMapError("consent-by is required")
        state = self._load()
        node = self._find(state, node_id)
        node["consent"] = True
        node["consent_by"] = by
        node["consent_at"] = self._now()
        node["revoked_at"] = ""
        self._save(state)
        self._log("decision", "Mesh map node consent renewed", "", node_id=node["id"])
        return {"ok": True, "node": self._node_view(node)}

    def set_location(
        self,
        node_id: Any,
        *,
        lat: Any,
        lon: Any,
        consent: bool = False,
    ) -> Dict[str, Any]:
        if consent is not True:
            raise MeshMapRefused(
                "Saving a location needs explicit location opt-in. Add --location-consent."
            )
        state = self._load()
        node = self._find(state, node_id)
        if not node.get("consent"):
            raise MeshMapRefused("that node consent is revoked; renew consent first")
        location = _coords(lat, lon, location_consent=True)
        assert location is not None
        node["location_consent"] = True
        node["location"] = location
        node["location_consent_at"] = self._now()
        node["location_revoked_at"] = ""
        self._save(state)
        self._log("decision", "Mesh map location opt-in saved", "", node_id=node["id"])
        return {
            "ok": True,
            "node": self._node_view(node),
            "message": "Location opt-in saved. Nothing was sent to the mesh.",
            "limits": LIMITS,
        }

    def revoke_location(self, node_id: Any) -> Dict[str, Any]:
        state = self._load()
        node = self._find(state, node_id)
        if not node.get("location_consent"):
            raise MeshMapRefused("location sharing is already off for that node")
        node["location_consent"] = False
        node["location_revoked_at"] = self._now()
        self._save(state)
        self._log("decision", "Mesh map location opt-in revoked", "", node_id=node["id"])
        return {
            "ok": True,
            "node": self._node_view(node),
            "message": "Location opt-in revoked. Coordinates are hidden and not deleted.",
        }

    def _telemetry(self) -> Dict[str, Any]:
        try:
            return self.telepathy.status()
        except (TelepathyError, OSError):
            return {"paired": False, "peers": [], "shares": {}}

    def map_view(self) -> Dict[str, Any]:
        state = self._load()
        tele = self._telemetry()
        peers = [dict(row) for row in tele.get("peers") or [] if isinstance(row, Mapping)]
        peers_by_label: Dict[str, List[Dict[str, Any]]] = {}
        for peer in peers:
            label = clean(peer.get("label"), MAX_NAME).casefold()
            if label:
                peers_by_label.setdefault(label, []).append(peer)
        active = [row for row in state["nodes"] if row.get("consent")]
        matched_peer_ids: set = set()
        nodes: List[Dict[str, Any]] = []
        for row in active:
            view = self._node_view(row)
            peer_rows = peers_by_label.get(clean(row.get("name"), MAX_NAME).casefold(), [])
            peer = peer_rows[0] if peer_rows else None
            reachable = False
            peer_id = ""
            heard_at = ""
            heard_display = "unknown"
            freshness = "unknown"
            peer_status = None
            location = view.get("location")
            if peer is not None:
                peer_id = str(peer.get("id") or "")
                matched_peer_ids.add(peer_id)
                freshness = str(peer.get("freshness") or "unknown")
                reachable = freshness == "fresh"
                heard_at = str(peer.get("last_heard_at") or "")
                heard_display = str(peer.get("last_heard_display") or "unknown")
                if isinstance(peer.get("status"), Mapping):
                    peer_status = {
                        "state": clean(peer["status"].get("state"), 40) or "ok",
                        "text": clean(peer["status"].get("text"), 300),
                    }
                if location is None and row.get("location_consent"):
                    peer_position = peer.get("position")
                    if isinstance(peer_position, Mapping):
                        try:
                            location = _coords(
                                peer_position.get("lat"),
                                peer_position.get("lon"),
                                location_consent=True,
                            )
                        except MeshMapError:
                            location = None
            view.update(
                {
                    "reachable": reachable,
                    "matched_peer_id": peer_id,
                    "last_heard_at": heard_at,
                    "last_heard_display": heard_display,
                    "freshness": freshness,
                    "mesh_status": peer_status,
                    "location": location,
                    "location_visible": bool(location) and bool(row.get("location_consent")),
                }
            )
            nodes.append(view)
        peers_view: List[Dict[str, Any]] = []
        for peer in peers:
            ident = str(peer.get("id") or "")
            mapped = next((row for row in nodes if row.get("matched_peer_id") == ident), None)
            if mapped is None:
                # A peer that is not on the consented node list stays hidden.
                continue
            peers_view.append(
                {
                    "id": ident,
                    "label": clean(peer.get("label"), MAX_NAME) or "Convoy member",
                    "last_heard_at": str(peer.get("last_heard_at") or ""),
                    "last_heard_display": str(peer.get("last_heard_display") or "unknown"),
                    "freshness": str(peer.get("freshness") or "unknown"),
                    "reachable": str(peer.get("freshness") or "") == "fresh",
                    "mapped_node_id": mapped.get("id"),
                    "has_shared_position": isinstance(peer.get("position"), Mapping),
                }
            )
        return {
            "ok": True,
            "paired": bool(tele.get("paired")),
            "convoy": tele.get("convoy"),
            "rig": tele.get("rig"),
            "position_sharing": bool((tele.get("shares") or {}).get("position", False)),
            "node_count": len(active),
            "revoked_count": sum(1 for row in state["nodes"] if not row.get("consent")),
            "reachable_count": sum(1 for row in nodes if row.get("reachable")),
            "nodes": nodes,
            "mesh_peers": peers_view,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "coverage_note": COVERAGE_NOTE,
            "last_heard_note": LAST_HEARD_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def receive(self) -> Dict[str, Any]:
        try:
            result = self.telepathy.receive()
        except TelepathyError as exc:
            raise MeshMapRefused("convoy mesh unavailable: " + clean(str(exc), 160)) from None
        view = self.map_view()
        view["receive"] = {
            "ok": bool(result.get("ok")),
            "accepted": len(result.get("accepted") or []),
            "duplicates": int(result.get("duplicates") or 0),
            "relayed": int(result.get("relayed") or 0),
            "queued": int(result.get("queued") or 0),
            "error": clean(result.get("error"), 200),
        }
        return view

    def status(self) -> Dict[str, Any]:
        return self.map_view()

    def format_status(self, data: Mapping[str, Any]) -> str:
        mesh = "not paired" if not data.get("paired") else str((data.get("convoy") or {}).get("name") or "convoy")
        lines = [
            "Neighborhood Mesh Map (consent-based)",
            f"Mesh: {mesh}  Position sharing: {'on' if data.get('position_sharing') else 'off'}  "
            f"Nodes: {data.get('node_count', 0)}  Reachable: {data.get('reachable_count', 0)}",
        ]
        for row in data.get("nodes") or []:
            status = "reachable" if row.get("reachable") else str(row.get("freshness") or "unknown")
            services = ", ".join(row.get("services") or []) or row.get("kind", "")
            where = row.get("area", "")
            if row.get("grid"):
                where += f" ({row['grid']})"
            heard = row.get("last_heard_display") or "unknown"
            line = f"- {row.get('id')}  {row.get('name')}  {row.get('kind')}  {services}  area={where}  {status}; last heard {heard}"
            location = row.get("location")
            if isinstance(location, Mapping) and row.get("location_visible"):
                line += f"  location {location.get('lat')}, {location.get('lon')} (opted in)"
            elif not row.get("location_consent"):
                line += "  location not shared"
            lines.append(line)
        lines.append(str(data.get("limits", LIMITS)))
        lines.append(COVERAGE_NOTE)
        lines.append(LAST_HEARD_NOTE)
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "node-add",
            "node-list",
            "node-revoke",
            "node-reconsent",
            "location-set",
            "location-revoke",
            "receive",
            "map",
            "status",
            "safety",
            "sources",
        ],
        help="node-add, node-list, node-revoke, node-reconsent, location-set, location-revoke, receive, map, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="node name or id")
    parser.add_argument("--node", default="", help="node id")
    parser.add_argument("--name", default="", help="node-add: node name or label")
    parser.add_argument("--kind", default="neighbor", help="node-add: neighbor, service or hub")
    parser.add_argument("--services", default="", help="node-add: comma-separated services or skills")
    parser.add_argument("--area", default="", help="node-add: coarse area label (not an address)")
    parser.add_argument("--grid", default="", help="node-add: short cell label such as B3 (no GPS)")
    parser.add_argument("--consent", action="store_true", help="node-add or reconsent: explicit consent")
    parser.add_argument("--consent-by", dest="consent_by", default="", help="name of the person who gave consent")
    parser.add_argument("--location-consent", dest="location_consent", action="store_true", help="separate explicit opt-in to store/show location")
    parser.add_argument("--lat", type=float, default=None, help="location-set/node-add: latitude (needs --location-consent)")
    parser.add_argument("--lon", type=float, default=None, help="location-set/node-add: longitude (needs --location-consent)")
    parser.add_argument("--all", dest="include_all", action="store_true", help="node-list: include revoked records")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--radio", default="", help="shared local radio file for the simulated convoy mesh")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    radio_path = Path(args.radio).expanduser() if str(getattr(args, "radio", "") or "").strip() else None
    mesh_map = NeighborhoodMeshMap(workspace, radio_path=radio_path)
    try:
        if action == "node-add":
            result = mesh_map.add_node(
                str(getattr(args, "name", "") or "").strip() or value,
                kind=getattr(args, "kind", "neighbor"),
                services=getattr(args, "services", ""),
                area=getattr(args, "area", ""),
                grid=getattr(args, "grid", ""),
                note=getattr(args, "note", ""),
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
                location_consent=bool(getattr(args, "location_consent", False)),
                lat=getattr(args, "lat", None),
                lon=getattr(args, "lon", None),
            )
            if as_json:
                print_json(result)
            else:
                row = result["node"]
                print(f"Added {row['id']}  {row['name']}  {row['kind']}  consent by {row['consent_by']}")
                print(PRIVACY_NOTE)
            return 0
        if action == "node-list":
            rows = mesh_map.list_nodes(include_revoked=bool(getattr(args, "include_all", False)))
            if as_json:
                print_json({"ok": True, "nodes": rows})
            elif not rows:
                print("No mesh map nodes are saved.")
            else:
                for row in rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  consent=False  (details hidden)")
                    else:
                        print(
                            f"{row.get('id')}  {row.get('name')}  {row.get('kind')}  "
                            f"area={row.get('area')}  services={', '.join(row.get('services') or []) or '-'}"
                        )
            return 0
        if action == "node-revoke":
            ident = str(getattr(args, "node", "") or "").strip() or value
            result = mesh_map.revoke_node(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "node-reconsent":
            ident = str(getattr(args, "node", "") or "").strip() or value
            result = mesh_map.reconsent_node(
                ident,
                consent=bool(getattr(args, "consent", False)),
                consent_by=getattr(args, "consent_by", ""),
            )
            if as_json:
                print_json(result)
            else:
                print("Consent renewed for " + str(result["node"]["name"]))
            return 0
        if action == "location-set":
            ident = str(getattr(args, "node", "") or "").strip() or value
            result = mesh_map.set_location(
                ident,
                lat=getattr(args, "lat", None),
                lon=getattr(args, "lon", None),
                consent=bool(getattr(args, "location_consent", False)),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "location-revoke":
            ident = str(getattr(args, "node", "") or "").strip() or value
            result = mesh_map.revoke_location(ident)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "receive":
            data = mesh_map.receive()
            if as_json:
                print_json(data)
            else:
                rec = data.get("receive") or {}
                print(
                    f"Received {rec.get('accepted', 0)} mesh packet(s); "
                    f"reachable nodes: {data.get('reachable_count', 0)}."
                )
                print(mesh_map.format_status(data))
            return 0 if (data.get("receive") or {}).get("ok", True) else 1
        if action in ("map", "status"):
            data = mesh_map.status()
            if as_json:
                print_json(data)
            else:
                print(mesh_map.format_status(data))
            return 0
        if action == "safety":
            block = mesh_map.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = mesh_map.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Mesh Map could not finish", "unknown action", as_json)
        return 2
    except MeshMapError as exc:
        fail(
            "Mesh Map could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, MeshMapRefused),
        )
        return 1 if isinstance(exc, MeshMapRefused) else 2
    except (TelepathyError, OSError, ValueError) as exc:
        fail("Mesh Map could not finish", str(exc), as_json)
        return 2


__all__ = [
    "LIMITS",
    "NODE_KINDS",
    "NeighborhoodMeshMap",
    "MeshMapError",
    "MeshMapRefused",
    "PRIVACY_NOTE",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
