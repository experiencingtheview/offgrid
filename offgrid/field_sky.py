"""Offline night sky guide: bright stars, planets and local-TLE ISS passes.

This is a quiet, local sky guide for a field camp.  It has no network code and
never fetches an ephemeris, a star catalog or a satellite TLE.

Honest limits:

* Star positions use a small built-in J2000 catalog and a simple local
  sidereal-time calculation.  They are approximate, good for finding a bright
  star by eye, not for precise pointing or navigation.
* Planet positions use low-precision orbital elements.  They are approximate
  and are not for navigation.
* OffGrid never downloads a TLE.  ISS predictions need a local TLE file you
  provide.  The built-in pass model is a simple orbit approximation and does
  not check sunlight, weather or obstructions; pass times can be off by
  several minutes.
* No telescope, camera or sensor hardware has been tested.

Safety: never look at the Sun without a certified solar filter, and never
point binoculars, a telescope or a camera at the Sun without a special-purpose
solar filter over the front of the optics.  See ``safety_viewing()``.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
CONFIG_FILE = "sky.json"
SCHEMA_VERSION = 1
DEFAULT_MIN_ALT_DEG = 10.0
DEFAULT_ISS_HOURS = 24
DEFAULT_ISS_STEP_SECONDS = 30
EARTH_RADIUS_KM = 6371.0
EARTH_MU_KM3_S2 = 398600.4418

APPROXIMATE_NOTE = (
    "Approximate positions from built-in data and simple math. "
    "Not for navigation or precise telescope pointing."
)
ISS_NOTE = (
    "Approximate pass prediction from a simplified orbit model and the local "
    "TLE you supplied. It does not check sunlight, weather or obstructions; "
    "times can be off by several minutes. OffGrid never downloads a TLE."
)
NO_TLE_MESSAGE = (
    "ISS predictions need a local TLE file you provide. "
    "OffGrid never downloads one."
)

# Bright stars, J2000 coordinates: name, RA hours, Dec degrees, magnitude,
# constellation.  Coordinates are rounded to four decimals, which is plenty
# for a find-it-by-eye guide.
STARS: Tuple[Dict[str, Any], ...] = (
    {"name": "Sirius", "ra_hours": 6.7525, "dec_deg": -16.7161, "magnitude": -1.46, "constellation": "Canis Major"},
    {"name": "Canopus", "ra_hours": 6.3992, "dec_deg": -52.6957, "magnitude": -0.74, "constellation": "Carina"},
    {"name": "Arcturus", "ra_hours": 14.2610, "dec_deg": 19.1824, "magnitude": -0.05, "constellation": "Boötes"},
    {"name": "Vega", "ra_hours": 18.6156, "dec_deg": 38.7837, "magnitude": 0.03, "constellation": "Lyra"},
    {"name": "Capella", "ra_hours": 5.2782, "dec_deg": 45.9980, "magnitude": 0.08, "constellation": "Auriga"},
    {"name": "Rigel", "ra_hours": 5.2423, "dec_deg": -8.2016, "magnitude": 0.13, "constellation": "Orion"},
    {"name": "Procyon", "ra_hours": 7.6550, "dec_deg": 5.2250, "magnitude": 0.34, "constellation": "Canis Minor"},
    {"name": "Achernar", "ra_hours": 1.6286, "dec_deg": -57.2367, "magnitude": 0.46, "constellation": "Eridanus"},
    {"name": "Betelgeuse", "ra_hours": 5.9195, "dec_deg": 7.4071, "magnitude": 0.50, "constellation": "Orion"},
    {"name": "Hadar", "ra_hours": 14.0637, "dec_deg": -60.3730, "magnitude": 0.61, "constellation": "Centaurus"},
    {"name": "Altair", "ra_hours": 19.8464, "dec_deg": 8.8683, "magnitude": 0.77, "constellation": "Aquila"},
    {"name": "Acrux", "ra_hours": 12.4433, "dec_deg": -63.0991, "magnitude": 0.77, "constellation": "Crux"},
    {"name": "Aldebaran", "ra_hours": 4.5987, "dec_deg": 16.5093, "magnitude": 0.85, "constellation": "Taurus"},
    {"name": "Spica", "ra_hours": 13.4199, "dec_deg": -11.1613, "magnitude": 0.98, "constellation": "Virgo"},
    {"name": "Antares", "ra_hours": 16.4901, "dec_deg": -26.4320, "magnitude": 1.06, "constellation": "Scorpius"},
    {"name": "Pollux", "ra_hours": 7.7553, "dec_deg": 28.0262, "magnitude": 1.14, "constellation": "Gemini"},
    {"name": "Fomalhaut", "ra_hours": 22.9608, "dec_deg": -29.6222, "magnitude": 1.16, "constellation": "Piscis Austrinus"},
    {"name": "Deneb", "ra_hours": 20.6905, "dec_deg": 45.2803, "magnitude": 1.25, "constellation": "Cygnus"},
    {"name": "Mimosa", "ra_hours": 12.7953, "dec_deg": -59.6888, "magnitude": 1.25, "constellation": "Crux"},
    {"name": "Regulus", "ra_hours": 10.1395, "dec_deg": 11.9672, "magnitude": 1.35, "constellation": "Leo"},
    {"name": "Adhara", "ra_hours": 6.9771, "dec_deg": -28.9721, "magnitude": 1.50, "constellation": "Canis Major"},
    {"name": "Castor", "ra_hours": 7.5767, "dec_deg": 31.8883, "magnitude": 1.58, "constellation": "Gemini"},
    {"name": "Shaula", "ra_hours": 17.5601, "dec_deg": -37.1038, "magnitude": 1.62, "constellation": "Scorpius"},
    {"name": "Gacrux", "ra_hours": 12.5194, "dec_deg": -57.1132, "magnitude": 1.63, "constellation": "Crux"},
    {"name": "Bellatrix", "ra_hours": 5.4189, "dec_deg": 6.3497, "magnitude": 1.64, "constellation": "Orion"},
    {"name": "Elnath", "ra_hours": 5.4382, "dec_deg": 28.6075, "magnitude": 1.65, "constellation": "Taurus"},
    {"name": "Miaplacidus", "ra_hours": 9.2200, "dec_deg": -69.7172, "magnitude": 1.67, "constellation": "Carina"},
    {"name": "Alnilam", "ra_hours": 5.6036, "dec_deg": -1.2019, "magnitude": 1.69, "constellation": "Orion"},
    {"name": "Alnair", "ra_hours": 22.1372, "dec_deg": -46.9610, "magnitude": 1.74, "constellation": "Grus"},
    {"name": "Alnitak", "ra_hours": 5.6793, "dec_deg": -1.9426, "magnitude": 1.77, "constellation": "Orion"},
    {"name": "Alioth", "ra_hours": 12.9005, "dec_deg": 55.9598, "magnitude": 1.77, "constellation": "Ursa Major"},
    {"name": "Dubhe", "ra_hours": 11.0621, "dec_deg": 61.7508, "magnitude": 1.79, "constellation": "Ursa Major"},
    {"name": "Mirfak", "ra_hours": 3.4054, "dec_deg": 49.8612, "magnitude": 1.79, "constellation": "Perseus"},
    {"name": "Wezen", "ra_hours": 7.1399, "dec_deg": -26.3932, "magnitude": 1.83, "constellation": "Canis Major"},
    {"name": "Kaus Australis", "ra_hours": 18.4029, "dec_deg": -34.3846, "magnitude": 1.85, "constellation": "Sagittarius"},
    {"name": "Alkaid", "ra_hours": 13.7923, "dec_deg": 49.3133, "magnitude": 1.86, "constellation": "Ursa Major"},
    {"name": "Polaris", "ra_hours": 2.5303, "dec_deg": 89.2641, "magnitude": 1.98, "constellation": "Ursa Minor"},
    {"name": "Algol", "ra_hours": 3.1361, "dec_deg": 40.9556, "magnitude": 2.12, "constellation": "Perseus"},
    {"name": "Denebola", "ra_hours": 11.8177, "dec_deg": 14.5721, "magnitude": 2.14, "constellation": "Leo"},
    {"name": "Mizar", "ra_hours": 13.3988, "dec_deg": 54.9254, "magnitude": 2.23, "constellation": "Ursa Major"},
)

# Low-precision orbital elements (Paul Schlyter style): value + rate * days.
# Each row: name, N, i, w, a, e, M, with value and rate pairs.
_PLANET_ELEMENTS: Tuple[Tuple[str, Tuple[Tuple[float, float], ...]], ...] = (
    (
        "Mercury",
        (
            (48.3313, 3.24587e-5),
            (7.0047, 5.00e-8),
            (29.1241, 1.01444e-5),
            (0.387098, 0.0),
            (0.205635, 5.59e-10),
            (168.6562, 4.0923344368),
        ),
    ),
    (
        "Venus",
        (
            (76.6799, 2.46590e-5),
            (3.3946, 2.75e-8),
            (54.8910, 1.38374e-5),
            (0.723330, 0.0),
            (0.006773, -1.302e-9),
            (48.0052, 1.6021302244),
        ),
    ),
    (
        "Mars",
        (
            (49.5574, 2.11081e-5),
            (1.8497, -1.78e-8),
            (286.5016, 2.92961e-5),
            (1.523688, 0.0),
            (0.093405, 2.516e-9),
            (18.6021, 0.5240207766),
        ),
    ),
    (
        "Jupiter",
        (
            (100.4542, 2.76854e-5),
            (1.3030, -1.557e-7),
            (273.8777, 1.64505e-5),
            (5.20256, 0.0),
            (0.048498, 4.469e-9),
            (19.8950, 0.0830853001),
        ),
    ),
    (
        "Saturn",
        (
            (113.6634, 2.38980e-5),
            (2.4886, -1.081e-7),
            (339.3939, 2.97661e-5),
            (9.55475, 0.0),
            (0.055546, -9.499e-9),
            (316.9670, 0.0334442282),
        ),
    ),
)

_DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


class SkyError(ValueError):
    """A sky guide setting or lookup was not valid."""


# ---------------------------------------------------------------------------
# time, coordinates and config
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise SkyError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SkyError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise SkyError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def parse_when(value: Any = None) -> datetime:
    """Return a timezone-aware UTC datetime from an ISO string or datetime."""
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    text = str(value).strip()
    if not text:
        return datetime.now(timezone.utc)
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise SkyError(
            "time must be an ISO date and time, for example 2026-12-21T03:00:00Z"
        ) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _julian_date(when: datetime) -> float:
    return when.timestamp() / 86400.0 + 2440587.5


def _gmst_deg(when: datetime) -> float:
    jd = _julian_date(when)
    t = (jd - 2451545.0) / 36525.0
    gmst = (
        280.46061837
        + 360.98564736629 * (jd - 2451545.0)
        + 0.000387933 * t * t
        - t * t * t / 38710000.0
    )
    return gmst % 360.0


def local_sidereal_time(lon_deg: float, when: Any) -> float:
    """Return local sidereal time in hours for *lon_deg* (east positive)."""
    when_dt = parse_when(when)
    lst_deg = (_gmst_deg(when_dt) + float(lon_deg)) % 360.0
    return lst_deg / 15.0


def alt_az(
    ra_hours: float,
    dec_deg: float,
    lat: float,
    lon: float,
    when: Any,
) -> Dict[str, float]:
    """Return approximate ``altitude_deg`` and ``azimuth_deg`` (N=0, E=90)."""
    when_dt = parse_when(when)
    lst_hours = local_sidereal_time(lon, when_dt)
    hour_angle = math.radians((lst_hours - float(ra_hours)) * 15.0)
    dec = math.radians(float(dec_deg))
    lat_r = math.radians(float(lat))
    sin_alt = math.sin(dec) * math.sin(lat_r) + math.cos(dec) * math.cos(lat_r) * math.cos(hour_angle)
    sin_alt = max(-1.0, min(1.0, sin_alt))
    alt = math.degrees(math.asin(sin_alt))
    y = -math.sin(hour_angle) * math.cos(dec)
    x = math.sin(dec) * math.cos(lat_r) - math.cos(dec) * math.sin(lat_r) * math.cos(hour_angle)
    az = math.degrees(math.atan2(y, x)) % 360.0
    return {"altitude_deg": round(alt, 2), "azimuth_deg": round(az, 2)}


def direction(azimuth_deg: float) -> str:
    """Turn an azimuth in degrees into an 8-point compass word."""
    index = int(((float(azimuth_deg) % 360.0) + 22.5) // 45.0) % 8
    return _DIRECTIONS[index]


def _config_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / CONFIG_FILE


def load_config(root: Any) -> Optional[Dict[str, Any]]:
    """Return the saved observer settings, or None when not set up."""
    base = Path(root).expanduser()
    raw = read_private_json(base, _config_path(base))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return None
    try:
        lat = _number(raw.get("lat"), "latitude", -90.0, 90.0)
        lon = _number(raw.get("lon"), "longitude", -180.0, 180.0)
    except SkyError:
        return None
    return {
        "version": SCHEMA_VERSION,
        "lat": lat,
        "lon": lon,
        "notes": _clean(raw.get("notes"), 300),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def configure(
    root: Any,
    *,
    lat: float,
    lon: float,
    notes: str = "",
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Save the observer latitude and longitude for this workspace."""
    base = Path(root).expanduser()
    latitude = _number(lat, "latitude", -90.0, 90.0)
    longitude = _number(lon, "longitude", -180.0, 180.0)
    config = {
        "version": SCHEMA_VERSION,
        "lat": latitude,
        "lon": longitude,
        "notes": _clean(notes, 300),
        "updated_at": utc_stamp(clock),
    }
    path = _config_path(base)
    if not safe_state_path(base, path):
        raise SkyError("the sky settings path is not safe to write")
    write_private_json(
        base,
        path,
        config,
        error_cls=SkyError,
        invalid_message="the sky settings path is not safe to write",
        failure_prefix="the sky settings could not be saved",
    )
    return config


# ---------------------------------------------------------------------------
# stars
# ---------------------------------------------------------------------------
def _star_id(name: str) -> str:
    return name.strip().lower().replace(" ", "-")


def _star_rows() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for item in STARS:
        row = dict(item)
        row["id"] = _star_id(str(item["name"]))
        rows.append(row)
    return rows


def star_info(name_or_id: str, lat: float, lon: float, when: Any) -> Dict[str, Any]:
    """Look up one bright star and compute its approximate place in the sky."""
    needle = _clean(name_or_id, 80).lower().replace("_", "-")
    if not needle:
        raise SkyError("give a star name")
    found = None
    for row in _star_rows():
        if needle in (row["id"], str(row["name"]).lower()):
            found = row
            break
    if found is None:
        raise SkyError(f"unknown star: {name_or_id}")
    when_dt = parse_when(when)
    pos = alt_az(found["ra_hours"], found["dec_deg"], lat, lon, when_dt)
    found.update(
        {
            "altitude_deg": pos["altitude_deg"],
            "azimuth_deg": pos["azimuth_deg"],
            "direction": direction(pos["azimuth_deg"]),
            "visible": pos["altitude_deg"] > 0.0,
            "when": when_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "note": APPROXIMATE_NOTE,
        }
    )
    return found


def visible_stars(
    lat: float, lon: float, when: Any, min_alt_deg: float = DEFAULT_MIN_ALT_DEG
) -> List[Dict[str, Any]]:
    """Return bright stars at or above *min_alt_deg*, highest first."""
    minimum = _number(min_alt_deg, "minimum altitude", -90.0, 90.0)
    when_dt = parse_when(when)
    out: List[Dict[str, Any]] = []
    for row in _star_rows():
        pos = alt_az(row["ra_hours"], row["dec_deg"], lat, lon, when_dt)
        if pos["altitude_deg"] >= minimum:
            row.update(
                {
                    "altitude_deg": pos["altitude_deg"],
                    "azimuth_deg": pos["azimuth_deg"],
                    "direction": direction(pos["azimuth_deg"]),
                }
            )
            out.append(row)
    out.sort(key=lambda item: (-float(item["altitude_deg"]), str(item["name"])))
    return out


# ---------------------------------------------------------------------------
# planets (low-precision orbital elements)
# ---------------------------------------------------------------------------
def _kepler_e(mean_anomaly_deg: float, eccentricity: float) -> float:
    m = math.radians(mean_anomaly_deg % 360.0)
    e = eccentricity
    ecc = m + e * math.sin(m) * (1.0 + e * math.cos(m))
    for _ in range(12):
        delta = (ecc - e * math.sin(ecc) - m) / (1.0 - e * math.cos(ecc))
        ecc -= delta
        if abs(delta) < 1e-12:
            break
    return ecc


def _sun_vector(days: float) -> Tuple[float, float, float, float]:
    """Return Sun geocentric ecliptic (x, y, z=0), ecliptic longitude deg, obliquity."""
    w = 282.9404 + 4.70935e-5 * days
    e = 0.016709 - 1.151e-9 * days
    m = 356.0470 + 0.9856002585 * days
    ecc = _kepler_e(m, e)
    xv = math.cos(ecc) - e
    yv = math.sqrt(1.0 - e * e) * math.sin(ecc)
    v = math.degrees(math.atan2(yv, xv))
    r = math.hypot(xv, yv)
    lon_deg = (v + w) % 360.0
    lon = math.radians(lon_deg)
    obliquity = 23.4393 - 3.563e-7 * days
    return r * math.cos(lon), r * math.sin(lon), lon_deg, obliquity


def planet_positions(when: Any) -> List[Dict[str, Any]]:
    """Return approximate geocentric positions for five bright planets."""
    when_dt = parse_when(when)
    days = _julian_date(when_dt) - 2451543.5
    xs, ys, _sun_lon, obliquity = _sun_vector(days)
    obliquity_rad = math.radians(obliquity)
    out: List[Dict[str, Any]] = []
    for name, pairs in _PLANET_ELEMENTS:
        n_deg, i_deg, w_deg, a, e, m_deg = (
            pair[0] + pair[1] * days for pair in pairs
        )
        ecc = _kepler_e(m_deg, e)
        xv = a * (math.cos(ecc) - e)
        yv = a * math.sqrt(1.0 - e * e) * math.sin(ecc)
        v = math.atan2(yv, xv)
        r = math.hypot(xv, yv)
        # Rotate from orbital plane by argument of perihelion, inclination, node.
        x1 = r * math.cos(v + math.radians(w_deg))
        y1 = r * math.sin(v + math.radians(w_deg))
        i_rad = math.radians(i_deg)
        y2 = y1 * math.cos(i_rad)
        z2 = y1 * math.sin(i_rad)
        node = math.radians(n_deg)
        xh = x1 * math.cos(node) - y2 * math.sin(node)
        yh = x1 * math.sin(node) + y2 * math.cos(node)
        zh = z2
        # Geocentric ecliptic coordinates (add the Sun vector).
        xg = xh + xs
        yg = yh + ys
        zg = zh
        # Ecliptic to equatorial.
        xe = xg
        ye = yg * math.cos(obliquity_rad) - zg * math.sin(obliquity_rad)
        ze = yg * math.sin(obliquity_rad) + zg * math.cos(obliquity_rad)
        distance = math.sqrt(xe * xe + ye * ye + ze * ze)
        ra_rad = math.atan2(ye, xe) % (2.0 * math.pi)
        dec_rad = math.atan2(ze, math.hypot(xe, ye))
        out.append(
            {
                "name": name,
                "ra_hours": round(ra_rad * 24.0 / (2.0 * math.pi), 4),
                "dec_deg": round(math.degrees(dec_rad), 4),
                "distance_au": round(distance, 3),
                "note": APPROXIMATE_NOTE,
            }
        )
    return out


def visible_planets(
    lat: float, lon: float, when: Any, min_alt_deg: float = DEFAULT_MIN_ALT_DEG
) -> List[Dict[str, Any]]:
    """Return planets at or above *min_alt_deg*, highest first."""
    minimum = _number(min_alt_deg, "minimum altitude", -90.0, 90.0)
    when_dt = parse_when(when)
    out: List[Dict[str, Any]] = []
    for row in planet_positions(when_dt):
        pos = alt_az(row["ra_hours"], row["dec_deg"], lat, lon, when_dt)
        if pos["altitude_deg"] >= minimum:
            item = dict(row)
            item.update(
                {
                    "altitude_deg": pos["altitude_deg"],
                    "azimuth_deg": pos["azimuth_deg"],
                    "direction": direction(pos["azimuth_deg"]),
                    "when": when_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
            out.append(item)
    out.sort(key=lambda item: (-float(item["altitude_deg"]), str(item["name"])))
    return out


# ---------------------------------------------------------------------------
# ISS from a local TLE (no download)
# ---------------------------------------------------------------------------
def parse_tle(text: str) -> Dict[str, Any]:
    """Parse a local three-line TLE (name plus two element lines)."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if len(lines) < 3:
        raise SkyError(
            "a TLE needs three lines: a name line, line 1 and line 2"
        )
    if not (lines[-2].startswith("1 ") and lines[-1].startswith("2 ")):
        raise SkyError(
            "the TLE lines must start with '1 ' and '2 ' after the name line"
        )
    name = lines[-3][:80]
    line1, line2 = lines[-2], lines[-1]
    one = line1.split()
    two = line2.split()
    if len(one) < 4 or len(two) < 8:
        raise SkyError("the TLE does not have enough fields")
    epoch_token = one[3]
    if len(epoch_token) < 5 or not epoch_token[:5].isdigit():
        raise SkyError("the TLE epoch is not in YYDDD.DDDDDDDD form")
    try:
        yy = int(epoch_token[:2])
        day = float(epoch_token[2:])
    except ValueError:
        raise SkyError("the TLE epoch is not a valid number") from None
    if day < 1.0 or day >= 367.0:
        raise SkyError("the TLE epoch day is out of range")
    year = 2000 + yy if yy < 57 else 1900 + yy
    try:
        epoch_dt = datetime(year, 1, 1, tzinfo=timezone.utc) + timedelta(days=day - 1.0)
    except (ValueError, OverflowError):
        raise SkyError("the TLE epoch is out of range") from None
    try:
        satnum = two[1]
        inclination = float(two[2])
        raan = float(two[3])
        ecc_token = two[4]
        eccentricity = float("0." + ecc_token) if "." not in ecc_token else float(ecc_token)
        arg_perigee = float(two[5])
        mean_anomaly = float(two[6])
        mean_motion = float(two[7])
    except (ValueError, IndexError):
        raise SkyError("the TLE element fields could not be read") from None
    if not (0.0 <= inclination <= 180.0):
        raise SkyError("the TLE inclination is out of range")
    if eccentricity < 0.0 or eccentricity >= 1.0:
        raise SkyError("the TLE eccentricity is out of range")
    if mean_motion <= 0.0 or mean_motion > 25.0:
        raise SkyError("the TLE mean motion is out of range")
    return {
        "name": name,
        "satnum": satnum,
        "epoch_iso": epoch_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "epoch": epoch_dt,
        "inclination_deg": inclination,
        "raan_deg": raan % 360.0,
        "eccentricity": eccentricity,
        "arg_perigee_deg": arg_perigee % 360.0,
        "mean_anomaly_deg": mean_anomaly % 360.0,
        "mean_motion_rev_day": mean_motion,
    }


def _tle_public(tle: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in tle.items() if key != "epoch"}


def _observer_ecef(lat: float, lon: float) -> Tuple[float, float, float]:
    lat_r = math.radians(lat)
    lon_r = math.radians(lon)
    return (
        EARTH_RADIUS_KM * math.cos(lat_r) * math.cos(lon_r),
        EARTH_RADIUS_KM * math.cos(lat_r) * math.sin(lon_r),
        EARTH_RADIUS_KM * math.sin(lat_r),
    )


def _eci_to_enu(
    x: float, y: float, z: float, lat: float, lon: float, when: datetime, obs: Tuple[float, float, float]
) -> Tuple[float, float, float]:
    theta = math.radians(_gmst_deg(when))
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    ex = cos_t * x + sin_t * y
    ey = -sin_t * x + cos_t * y
    ez = z
    dx, dy, dz = ex - obs[0], ey - obs[1], ez - obs[2]
    lat_r = math.radians(lat)
    lon_r = math.radians(lon)
    east = -math.sin(lon_r) * dx + math.cos(lon_r) * dy
    north = (
        -math.sin(lat_r) * math.cos(lon_r) * dx
        - math.sin(lat_r) * math.sin(lon_r) * dy
        + math.cos(lat_r) * dz
    )
    up = (
        math.cos(lat_r) * math.cos(lon_r) * dx
        + math.cos(lat_r) * math.sin(lon_r) * dy
        + math.sin(lat_r) * dz
    )
    return east, north, up


def _iss_positions(
    tle: Mapping[str, Any], lat: float, lon: float, when: datetime, obs: Tuple[float, float, float]
) -> Tuple[float, float]:
    """Return (elevation_deg, azimuth_deg) for a simplified orbit model."""
    epoch = tle["epoch"]
    dt_seconds = (when - epoch).total_seconds()
    n = float(tle["mean_motion_rev_day"]) * 2.0 * math.pi / 86400.0
    a = (EARTH_MU_KM3_S2 / (n * n)) ** (1.0 / 3.0)
    e = float(tle["eccentricity"])
    m = math.radians(float(tle["mean_anomaly_deg"])) + n * dt_seconds
    ecc = m
    for _ in range(8):
        delta = (ecc - e * math.sin(ecc) - m) / (1.0 - e * math.cos(ecc))
        ecc -= delta
        if abs(delta) < 1e-12:
            break
    xv = a * (math.cos(ecc) - e)
    yv = a * math.sqrt(1.0 - e * e) * math.sin(ecc)
    true_anomaly = math.atan2(yv, xv)
    r = math.hypot(xv, yv)
    u = true_anomaly + math.radians(float(tle["arg_perigee_deg"]))
    node = math.radians(float(tle["raan_deg"]))
    inc = math.radians(float(tle["inclination_deg"]))
    x = r * (math.cos(node) * math.cos(u) - math.sin(node) * math.sin(u) * math.cos(inc))
    y = r * (math.sin(node) * math.cos(u) + math.cos(node) * math.sin(u) * math.cos(inc))
    z = r * math.sin(u) * math.sin(inc)
    east, north, up = _eci_to_enu(x, y, z, lat, lon, when, obs)
    distance = math.sqrt(east * east + north * north + up * up)
    if distance <= 0.0:
        return -90.0, 0.0
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, up / distance))))
    azimuth = math.degrees(math.atan2(east, north)) % 360.0
    return elevation, azimuth


def iss_passes(
    lat: float,
    lon: float,
    start: Any,
    tle_text: Any = None,
    *,
    hours: float = DEFAULT_ISS_HOURS,
    step_seconds: int = DEFAULT_ISS_STEP_SECONDS,
    min_alt_deg: float = DEFAULT_MIN_ALT_DEG,
) -> Dict[str, Any]:
    """Find approximate local ISS passes from a TLE you supply."""
    if not tle_text:
        return {"ok": False, "passes": [], "approximate": True, "message": NO_TLE_MESSAGE}
    tle = tle_text if isinstance(tle_text, Mapping) else parse_tle(str(tle_text))
    when_start = parse_when(start)
    try:
        span_hours = float(hours)
        step = int(step_seconds)
        minimum = float(min_alt_deg)
    except (TypeError, ValueError):
        raise SkyError("hours and step must be numbers") from None
    if span_hours <= 0.0 or span_hours > 24.0 * 14.0:
        raise SkyError("hours must be between 0 and 336")
    if step < 5 or step > 600:
        raise SkyError("step seconds must be between 5 and 600")
    if minimum < -90.0 or minimum > 90.0:
        raise SkyError("minimum altitude must be between -90 and 90")
    latitude = _number(lat, "latitude", -90.0, 90.0)
    longitude = _number(lon, "longitude", -180.0, 180.0)
    obs = _observer_ecef(latitude, longitude)
    passes: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    total_seconds = int(round(span_hours * 3600.0))
    for offset in range(0, total_seconds + 1, step):
        when_dt = when_start + timedelta(seconds=offset)
        elevation, azimuth = _iss_positions(tle, latitude, longitude, when_dt, obs)
        above = elevation >= minimum
        if above and current is None:
            current = {
                "start_dt": when_dt,
                "start_azimuth": azimuth,
                "peak_dt": when_dt,
                "peak_elevation": elevation,
                "peak_azimuth": azimuth,
                "end_dt": when_dt,
                "end_azimuth": azimuth,
            }
        elif above and current is not None:
            current["end_dt"] = when_dt
            current["end_azimuth"] = azimuth
            if elevation > current["peak_elevation"]:
                current["peak_dt"] = when_dt
                current["peak_elevation"] = elevation
                current["peak_azimuth"] = azimuth
        elif not above and current is not None:
            passes.append(current)
            current = None
    if current is not None:
        passes.append(current)
    formatted: List[Dict[str, Any]] = []
    for item in passes:
        formatted.append(
            {
                "start": item["start_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "peak": item["peak_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end": item["end_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "max_elevation_deg": round(float(item["peak_elevation"]), 1),
                "start_azimuth": round(float(item["start_azimuth"]), 1),
                "peak_azimuth": round(float(item["peak_azimuth"]), 1),
                "end_azimuth": round(float(item["end_azimuth"]), 1),
                "peak_direction": direction(item["peak_azimuth"]),
            }
        )
    return {
        "ok": True,
        "approximate": True,
        "satellite": tle.get("name", ""),
        "tle": _tle_public(tle),
        "passes": formatted,
        "note": ISS_NOTE,
    }


# ---------------------------------------------------------------------------
# safety
# ---------------------------------------------------------------------------
def cold_night_note() -> Dict[str, Any]:
    """Short cold-weather safety note for night observing."""
    return {
        "id": "cold-night",
        "level": "notice",
        "title": "Cold nights are colder than you expect",
        "why": (
            "Extremely cold air can cause frostbite and hypothermia. Uncovered "
            "skin and the extremities such as hands and feet are most prone to "
            "frostbite."
        ),
        "recognize": (
            "Numb or pale fingers, toes, ears or nose; uncontrollable "
            "shivering; confusion or slurred speech."
        ),
        "safe_procedure": (
            "Wear layers, a hat, gloves and warm boots. Cover exposed skin. "
            "Keep dry and take breaks indoors or in a warm vehicle. Watch for "
            "frostbite and hypothermia and act at the first sign."
        ),
        "stop_and_get_help": (
            "For severe shivering, confusion, slurred speech, drowsiness or "
            "loss of feeling, get medical help at once. Get indoors and warm "
            "the body slowly; do not rub frozen skin."
        ),
        "sources": source_records(["nws-cold"]),
    }


def safety_viewing() -> Dict[str, Any]:
    """Return complete Sun and night viewing safety guidance with sources."""
    return {
        "id": "sun-viewing",
        "level": "critical",
        "title": "Never look at the Sun without a certified solar filter",
        "why": (
            "Except during the brief total phase of a total solar eclipse, it "
            "is not safe to look directly at the Sun without specialized eye "
            "protection for solar viewing. Viewing any part of the bright Sun "
            "through a camera lens, binoculars or telescope without a "
            "special-purpose solar filter secured over the front of the optics "
            "will instantly cause severe eye injury."
        ),
        "recognize": (
            "You are about to look toward the Sun, an eclipse or bright sky "
            "near the Sun. Ordinary sunglasses, homemade filters, smoked "
            "glass, exposed film and damaged or scratched filters are not "
            "safe. A safe solar filter has ISO 12312-2 certification, the "
            "maker's name and address, and no tears, scratches or damage."
        ),
        "safe_procedure": (
            "For night viewing, do not point binoculars, telescopes or "
            "cameras at the Sun. For solar viewing, use undamaged ISO "
            "12312-2 eclipse glasses or handheld solar viewers; put a "
            "special-purpose solar filter over the front of binoculars, "
            "telescopes and camera lenses; supervise children; and inspect "
            "the filter before every use."
        ),
        "stop_and_get_help": (
            "If you or someone else looked at the Sun and has eye pain, "
            "blurred vision, a central blind spot or changed vision, get "
            "medical help right away. Do not rub the eyes or drive yourself."
        ),
        "sources": source_records(["nasa-sun-safety", "nps-solar-filter"]),
    }


def sources() -> List[Dict[str, str]]:
    """Return the official sources used by this module."""
    return source_records(["nasa-sun-safety", "nps-solar-filter", "nws-cold"])


# ---------------------------------------------------------------------------
# formatting and CLI
# ---------------------------------------------------------------------------
def format_star(row: Mapping[str, Any]) -> str:
    altitude = row.get("altitude_deg")
    az = row.get("azimuth_deg")
    where = ""
    if altitude is not None and az is not None:
        where = f" - altitude {altitude:g} deg, azimuth {az:g} deg ({row.get('direction', '')})"
    return (
        f"{row.get('name')} ({row.get('constellation')}, magnitude {row.get('magnitude')})"
        f"{where}"
    )


def format_planet(row: Mapping[str, Any]) -> str:
    where = ""
    if row.get("altitude_deg") is not None:
        where = (
            f" - altitude {row['altitude_deg']:g} deg, azimuth "
            f"{row['azimuth_deg']:g} deg ({row.get('direction', '')})"
        )
    return (
        f"{row.get('name')} - RA {row.get('ra_hours')} h, Dec {row.get('dec_deg')} deg"
        f"{where}"
    )


def format_pass(row: Mapping[str, Any]) -> str:
    return (
        f"{row['start']} to {row['end']}, peak {row['peak']} at "
        f"{row['max_elevation_deg']} deg in the {row['peak_direction']} "
        f"(azimuth {row['peak_azimuth']} deg)"
    )


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _lat_lon(args: argparse.Namespace) -> Tuple[float, float]:
    lat = getattr(args, "lat", None)
    lon = getattr(args, "lon", None)
    if lat is None or lon is None:
        saved = load_config(Path(getattr(args, "workspace", ".") or ".").expanduser())
        if saved is not None:
            if lat is None:
                lat = saved["lat"]
            if lon is None:
                lon = saved["lon"]
    if lat is None or lon is None:
        raise SkyError(
            "give --lat and --lon, or save them first with: offgrid sky setup --lat LAT --lon LON"
        )
    return (
        _number(lat, "latitude", -90.0, 90.0),
        _number(lon, "longitude", -180.0, 180.0),
    )


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="stars",
        choices=["setup", "stars", "planets", "iss", "catalog", "safety", "sources"],
        help="setup, stars, planets, iss, catalog, safety or sources",
    )
    parser.add_argument("--lat", type=float, default=None, help="observer latitude in degrees (-90 to 90)")
    parser.add_argument("--lon", type=float, default=None, help="observer longitude in degrees (-180 to 180)")
    parser.add_argument("--at", default="", help="observation time in ISO UTC, for example 2026-12-21T03:00:00Z")
    parser.add_argument("--min-alt", dest="min_alt", type=float, default=DEFAULT_MIN_ALT_DEG, help="minimum altitude in degrees (default 10)")
    parser.add_argument("--tle", default="", help="path to a local TLE file for ISS passes (OffGrid never downloads one)")
    parser.add_argument("--hours", type=float, default=DEFAULT_ISS_HOURS, help="ISS pass search window in hours (default 24)")
    parser.add_argument("--name", default="", help="star name for lookup")
    parser.add_argument("--note", default="", help="setup: site note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "stars") or "stars"
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "setup":
            if args.lat is None or args.lon is None:
                raise SkyError("setup needs --lat and --lon")
            config = configure(workspace, lat=args.lat, lon=args.lon, notes=args.note)
            if as_json:
                _print_json(config)
            else:
                print(
                    f"Saved sky observer at latitude {config['lat']:g}, "
                    f"longitude {config['lon']:g}. No network was used."
                )
            return 0
        if action == "catalog":
            rows = _star_rows()
            if as_json:
                _print_json({"stars": rows, "count": len(rows), "note": APPROXIMATE_NOTE})
            else:
                for row in rows:
                    print(format_star(row))
            return 0
        if action == "safety":
            payload = {
                "viewing": safety_viewing(),
                "cold_night": cold_night_note(),
                "sources": sources(),
            }
            if as_json:
                _print_json(payload)
            else:
                for item in (safety_viewing(), cold_night_note()):
                    print(f"{item['level'].upper()}: {item['title']}")
                    print(f"  Why: {item['why']}")
                    print(f"  Recognize: {item['recognize']}")
                    print(f"  Safe procedure: {item['safe_procedure']}")
                    print(f"  Stop and get help: {item['stop_and_get_help']}")
                    for source in item["sources"]:
                        print(f"  Source: {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        if action == "sources":
            rows = sources()
            if as_json:
                _print_json(rows)
            else:
                for source in rows:
                    print(f"- {source['publisher']}, {source['title']} ({source['url']})")
            return 0
        lat, lon = _lat_lon(args)
        when = parse_when(args.at or None)
        if action == "stars":
            if args.name:
                row = star_info(args.name, lat, lon, when)
                if as_json:
                    _print_json(row)
                else:
                    print(format_star(row))
                return 0
            rows = visible_stars(lat, lon, when, args.min_alt)
            if as_json:
                _print_json({"when": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "stars": rows, "note": APPROXIMATE_NOTE})
            elif not rows:
                print("No bright stars from the built-in list are at or above that altitude right now.")
            else:
                for row in rows:
                    print(format_star(row))
            return 0
        if action == "planets":
            rows = visible_planets(lat, lon, when, args.min_alt)
            if as_json:
                _print_json({"when": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "planets": rows, "note": APPROXIMATE_NOTE})
            elif not rows:
                print("No bright planets are at or above that altitude right now.")
            else:
                for row in rows:
                    print(format_planet(row))
            return 0
        if action == "iss":
            tle_text = ""
            if args.tle:
                path = Path(args.tle).expanduser()
                if not path.is_file():
                    raise SkyError(f"no such TLE file: {args.tle}")
                tle_text = path.read_text(encoding="utf-8", errors="replace")
            result = iss_passes(
                lat,
                lon,
                when,
                tle_text or None,
                hours=args.hours,
                min_alt_deg=args.min_alt,
            )
            if as_json:
                _print_json(result)
            elif not result.get("ok"):
                print(result["message"])
            else:
                print(result["note"])
                if not result["passes"]:
                    print("No passes found in this window at or above the set altitude. Try more hours.")
                for row in result["passes"]:
                    print(format_pass(row))
            return 0
        raise SkyError(f"unknown sky action: {action}")
    except (SkyError, OSError) as exc:
        print(f"Sky guide could not finish: {exc}")
        return 2


__all__ = [
    "STARS",
    "SkyError",
    "alt_az",
    "configure",
    "cold_night_note",
    "direction",
    "iss_passes",
    "load_config",
    "local_sidereal_time",
    "parse_tle",
    "planet_positions",
    "safety_viewing",
    "sources",
    "star_info",
    "visible_planets",
    "visible_stars",
]
