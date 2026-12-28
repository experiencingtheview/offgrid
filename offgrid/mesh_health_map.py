"""Community Mesh Health Map: blurred, opt-in mesh coverage aggregates.

The map never stores or shares exact coordinates, node names, or device ids.
Each record is placed in a coarse grid cell at once, and battery and recency
are bucketed. Sharing is off until explicit consent. OffGrid builds a local
blurred map or HTML sketch; it does not upload or send anything.
"""

from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common

FILENAME = "mesh_health_map.json"
SIGNALS = ("good", "ok", "weak")
RECENCIES = ("under_1h", "under_24h", "older")
BATTERY_BUCKETS = ("0-19", "20-39", "40-59", "60-79", "80-100")
FORBIDDEN_KEY_PARTS = ("lat", "lon", "coord", "exact", "gps", "node_id", "node_name", "alias", "camera", "photo", "video", "feed", "device", "mac", "timestamp")


HealthMapError = common.Round14Error


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"enabled": False, "consent": False, "grid_degrees": 1.0, "cells": {}})


def _grid(value: Any) -> float:
    number = common.as_number(value, "grid degrees", low=0.25, high=5.0)
    return round(number, 3)


def enable(workspace: Any, *, consent: bool = False, grid_degrees: Any = 1.0) -> Dict[str, Any]:
    if not consent:
        raise HealthMapError("explicit consent is required to enable the mesh health map. Use --consent after you understand it shares only blurred cell counts.")
    grid = _grid(grid_degrees)
    state = _state(workspace)
    old_grid = float(state.get("grid_degrees", 1.0))
    changed = old_grid != grid
    had_cells = bool(state.get("cells"))
    state["enabled"] = True
    state["consent"] = True
    state["grid_degrees"] = grid
    if changed:
        state["cells"] = {}
    common.save_state(workspace, FILENAME, state)
    message = f"Mesh health map enabled at {grid} degree grid cells. Only blurred cell counts are shared."
    if changed and had_cells:
        message += " Grid size changed, so old cells were cleared."
    return {"message": message, "enabled": True, "grid_degrees": grid, "blurred": True}


def disable(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    state["enabled"] = False
    state["consent"] = False
    common.save_state(workspace, FILENAME, state)
    return {"message": "Mesh health map sharing is off. Local blurred counts stay on this computer.", "enabled": False}


def _grid_counts(grid: float) -> tuple[int, int]:
    """Return count of latitude and longitude cells covering the whole globe."""
    return max(1, int(math.ceil(180.0 / grid - 1e-9))), max(1, int(math.ceil(360.0 / grid - 1e-9)))


def cell_for(lat: Any, lon: Any, grid: float) -> str:
    latitude = common.as_number(lat, "latitude", low=-90.0, high=90.0)
    longitude = common.as_number(lon, "longitude", low=-180.0, high=180.0)
    lat_cells, lon_cells = _grid_counts(grid)
    a = min(lat_cells - 1, max(0, math.floor((latitude + 90.0) / grid)))
    b = min(lon_cells - 1, max(0, math.floor((longitude + 180.0) / grid)))
    return f"{a},{b}"


def cell_center(cell: str, grid: float) -> tuple[float, float]:
    match = re.fullmatch(r"(-?\d+),(-?\d+)", str(cell or ""))
    if not match:
        raise HealthMapError("cell id is not a blurred grid cell")
    a, b = int(match.group(1)), int(match.group(2))
    lat_cells, lon_cells = _grid_counts(grid)
    if a < 0 or a >= lat_cells or b < 0 or b >= lon_cells:
        raise HealthMapError("cell id is outside the allowed grid")
    lat = min(90.0, -90.0 + (a + 0.5) * grid)
    lon = min(180.0, -180.0 + (b + 0.5) * grid)
    return round(lat, 2), round(lon, 2)


def _battery_bucket(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    pct = common.as_number(value, "battery percent", low=0.0, high=100.0)
    if pct >= 80:
        return "80-100"
    if pct >= 60:
        return "60-79"
    if pct >= 40:
        return "40-59"
    if pct >= 20:
        return "20-39"
    return "0-19"


def record_node(
    workspace: Any,
    *,
    lat: Any,
    lon: Any,
    signal: str = "ok",
    battery_pct: Optional[Any] = None,
    recency: str = "under_24h",
) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("enabled") or not state.get("consent"):
        raise HealthMapError("mesh health map is off. Enable it with explicit consent first.")
    grid = float(state.get("grid_degrees", 1.0))
    sig = str(signal or "").strip().lower()
    if sig not in SIGNALS:
        raise HealthMapError(f"signal must be one of: {', '.join(SIGNALS)}")
    recent = str(recency or "").strip().lower()
    if recent not in RECENCIES:
        raise HealthMapError(f"recency must be one of: {', '.join(RECENCIES)}")
    cell = cell_for(lat, lon, grid)
    bucket = _battery_bucket(battery_pct)
    cells = state.setdefault("cells", {})
    row = cells.setdefault(cell, {"nodes": 0, "signals": {k: 0 for k in SIGNALS}, "recency": {k: 0 for k in RECENCIES}, "battery": {k: 0 for k in BATTERY_BUCKETS}})
    row["nodes"] = int(row.get("nodes", 0)) + 1
    row.setdefault("signals", {})[sig] = int(row.get("signals", {}).get(sig, 0)) + 1
    row.setdefault("recency", {})[recent] = int(row.get("recency", {}).get(recent, 0)) + 1
    if bucket:
        row.setdefault("battery", {})[bucket] = int(row.get("battery", {}).get(bucket, 0)) + 1
    common.save_state(workspace, FILENAME, state)
    return {
        "message": "Blurred mesh reading saved to a grid cell. No exact coordinates or node name were stored.",
        "cell": cell,
        "grid_degrees": grid,
        "signal": sig,
        "battery_bucket": bucket,
        "recency": recent,
        "contains_exact_locations": False,
    }


def bulletin(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("enabled") or not state.get("consent"):
        raise HealthMapError("mesh health map is off. Enable it with explicit consent first.")
    grid = float(state.get("grid_degrees", 1.0))
    cells = []
    for cell, row in sorted((state.get("cells") or {}).items()):
        lat, lon = cell_center(cell, grid)
        cells.append(
            {
                "cell": cell,
                "center_lat": lat,
                "center_lon": lon,
                "nodes": int(row.get("nodes", 0)),
                "good": int(row.get("signals", {}).get("good", 0)),
                "ok": int(row.get("signals", {}).get("ok", 0)),
                "weak": int(row.get("signals", {}).get("weak", 0)),
                "recency": dict(row.get("recency") or {}),
                "battery": dict(row.get("battery") or {}),
            }
        )
    return {
        "schema": "offgrid.mesh-health-map/1",
        "blurred": True,
        "contains_exact_locations": False,
        "grid_degrees": grid,
        "cell_count": len(cells),
        "node_count": sum(row["nodes"] for row in cells),
        "cells": cells,
        "note": "Blurred cell counts only. No exact coordinates, node names, or device ids are included. OffGrid does not send this map.",
    }


def _check_keys(value: Any, path: str = "map") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            lowered = str(key).lower()
            if lowered in ("center_lat", "center_lon", "grid_degrees", "contains_exact_locations"):
                _check_keys(child, path + "." + lowered)
                continue
            if any(part in lowered for part in FORBIDDEN_KEY_PARTS):
                raise HealthMapError(f"received map refused: field {path}.{key} looks like exact or personal data")
            _check_keys(child, path + "." + lowered)
    elif isinstance(value, list):
        for child in value:
            _check_keys(child, path)


def receive_bulletin(workspace: Any, payload: Any) -> Dict[str, Any]:
    state = _state(workspace)
    if not state.get("enabled") or not state.get("consent"):
        raise HealthMapError("mesh health map is off. Enable it with explicit consent first.")
    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except ValueError:
            raise HealthMapError("received map is not valid JSON") from None
    else:
        data = payload
    if not isinstance(data, dict):
        raise HealthMapError("received map must be a JSON object")
    if data.get("schema") != "offgrid.mesh-health-map/1":
        raise HealthMapError("received map has an unknown schema")
    if data.get("blurred") is not True or data.get("contains_exact_locations") is not False:
        raise HealthMapError("received map refused: it must be marked blurred and must not contain exact locations")
    grid = float(state.get("grid_degrees", 1.0))
    if common.as_number(data.get("grid_degrees"), "grid degrees", low=0.25, high=5.0) != grid:
        raise HealthMapError(f"received map grid does not match this map's {grid} degree grid; maps from different grids are not mixed")
    _check_keys(data)
    cells = data.get("cells")
    if not isinstance(cells, list) or len(cells) > 500:
        raise HealthMapError("received map must have a cells list of at most 500 cells")
    allowed = {"cell", "center_lat", "center_lon", "nodes", "good", "ok", "weak", "recency", "battery"}
    clean_cells = []
    for entry in cells:
        if not isinstance(entry, dict) or set(entry) - allowed:
            raise HealthMapError("received map has an unexpected cell field")
        cell = str(entry.get("cell") or "")
        lat, lon = cell_center(cell, grid)
        if "center_lat" in entry and abs(float(entry["center_lat"]) - lat) > 0.011:
            raise HealthMapError("received map has an off-grid center point")
        if "center_lon" in entry and abs(float(entry["center_lon"]) - lon) > 0.011:
            raise HealthMapError("received map has an off-grid center point")
        nodes = int(common.as_number(entry.get("nodes"), "cell nodes", low=0.0, high=100000.0))
        counts = {key: int(common.as_number(entry.get(key, 0), f"cell {key}", low=0.0, high=100000.0)) for key in ("good", "ok", "weak")}
        if nodes <= 0 or sum(counts.values()) != nodes:
            raise HealthMapError("received map cell counts do not add up")
        clean_cells.append({"cell": cell, "center_lat": lat, "center_lon": lon, "nodes": nodes, **counts})
    received = state.setdefault("received", [])
    received.append({"received_at": common.now_iso(), "grid_degrees": grid, "cells": clean_cells})
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Received blurred map with {len(clean_cells)} cell(s). Counts saved locally as unconfirmed reports.",
        "cells_received": len(clean_cells),
        "cells": clean_cells,
        "note": "Received maps are unconfirmed community reports. They contain no exact locations.",
    }


def export_map(workspace: Any, output: Any) -> Dict[str, Any]:
    data = bulletin(workspace)
    path = Path(output).expanduser()
    if path.exists():
        raise HealthMapError(f"refusing to overwrite existing file: {path}")
    if not data["cells"]:
        raise HealthMapError("no blurred cells saved yet; record a few mesh readings first")
    grid = data["grid_degrees"]
    max_nodes = max(row["nodes"] for row in data["cells"])
    width, height, pad, size = 720, 460, 45, 36
    lats = [row["center_lat"] for row in data["cells"]]
    lons = [row["center_lon"] for row in data["cells"]]
    span_lat = max(1.0, max(lats) - min(lats) + grid)
    span_lon = max(1.0, max(lons) - min(lons) + grid)
    scale = min((width - 2 * pad) / span_lon, (height - 2 * pad) / span_lat)
    rects = []
    for row in data["cells"]:
        x = pad + (row["center_lon"] - min(lons)) * scale
        y = pad + (max(lats) - row["center_lat"]) * scale
        shade = 0.25 + 0.65 * (row["nodes"] / max_nodes)
        rects.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(10.0, grid * scale):.1f}" height="{max(10.0, grid * scale):.1f}" '
            f'fill="rgb(40,{int(150 - 80 * shade)},{int(120 + 60 * shade)})" stroke="#10201a" stroke-width="1" />'
        )
        rects.append(f'<text x="{x + 5:.1f}" y="{y + 18:.1f}" font-size="11" fill="#ffffff">{row["nodes"]}</text>')
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Blurred Mesh Health Map</title>
<style>body{{font-family:sans-serif;margin:24px;background:#f4f1e8;color:#18211d}}svg{{background:#e8ede7;border:1px solid #9aa79f}}</style></head>
<body><h1>Blurred Mesh Health Map</h1>
<p>Grid: {grid} degrees. Cells: {data['cell_count']}. Nodes: {data['node_count']}.</p>
<p><strong>Blurred:</strong> this map shows coarse cell counts only. It has no exact coordinates, node names, or device ids.</p>
<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Blurred mesh health grid">
{''.join(rects)}
</svg>
<p>Numbers in cells are node counts. Stronger colour means more nodes. Offline file; it makes no network requests.</p>
</body></html>
"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document, encoding="utf-8")
    except OSError as exc:
        raise HealthMapError(f"could not write map file: {exc}") from None
    return {"message": f"Offline blurred map written: {path}", "map_file": str(path), "blurred": True, "contains_exact_locations": False}


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    cells = state.get("cells") or {}
    return {
        "enabled": bool(state.get("enabled")),
        "consent": bool(state.get("consent")),
        "grid_degrees": float(state.get("grid_degrees", 1.0)),
        "cell_count": len(cells),
        "node_count": sum(int(row.get("nodes", 0)) for row in cells.values()),
        "received_reports": len(state.get("received") or []),
        "blurred": True,
        "contains_exact_locations": False,
        "note": "Off by default. When enabled, only blurred grid-cell counts are shared. OffGrid does not send the map.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    return [
        "Community Mesh Health Map",
        f"Enabled: {'yes' if report['enabled'] else 'no'}  |  Grid: {report['grid_degrees']} degrees  |  Cells: {report['cell_count']}  |  Nodes: {report['node_count']}",
        "This map is always blurred: it stores only coarse cell counts, never exact coordinates or node names.",
        str(report["note"]),
    ]


def format_bulletin(data: Mapping[str, Any]) -> List[str]:
    lines = [
        "Blurred Mesh Health Map bulletin",
        f"Grid: {data['grid_degrees']} degrees  |  Cells: {data['cell_count']}  |  Nodes: {data['node_count']}",
        "Blurred: yes  |  Exact locations: no",
    ]
    for row in data["cells"]:
        lines.append(
            f"  Cell {row['cell']} (about {row['center_lat']}, {row['center_lon']}): {row['nodes']} node(s) - good {row['good']}, ok {row['ok']}, weak {row['weak']}"
        )
    if not data["cells"]:
        lines.append("  No blurred cells yet.")
    lines.append(str(data["note"]))
    return lines
