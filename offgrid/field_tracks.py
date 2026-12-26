"""Animal Track & Sign ID: local track comparison with wildlife safety.

OffGrid compares what you observed to a small built-in field list.  It is a
local guide, not a wildlife camera and not a biologist.

Honest limits:

* A candidate is a possible match only.  Tracks and sign vary with soil, age,
  weather, gait and the individual animal.  OffGrid cannot confirm the animal
  from a few answers and never sees the track.
* Never follow or approach wildlife, and never touch a sick, injured or dead
  animal.  Tracks and scat do not tell you where the animal is now.
* Optional photos are copied and hashed as a local reference only.  OffGrid
  does not analyze images and makes no identification from a photo.
* Everything stays on this machine in ``.offgrid/field/tracks.json`` and
  ``.offgrid/field/tracks/photos/``.  There is no cloud, account or telemetry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "tracks.json"
PHOTO_SUBDIRECTORY = "tracks/photos"
SCHEMA_VERSION = 1
MAX_ID = 40
MAX_LABEL = 120
MAX_NOTE = 500
MAX_OBSERVATIONS = 400
MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_CATALOG_ROWS = 100

LIMITS = (
    "Possible matches only, not certain. Tracks and sign vary with soil, age, "
    "weather, gait and the individual animal. OffGrid compares your words to a "
    "local list, does not see the track, and does not analyze photos. Never "
    "follow or approach wildlife."
)

CATALOG: Tuple[Dict[str, Any], ...] = (
    {
        "id": "deer",
        "name": "Deer (white-tailed or mule deer)",
        "track_shape": "cloven hoof",
        "toes": 2,
        "claws": "no",
        "front_size_in": (2.0, 3.5),
        "hind_size_in": (1.8, 3.2),
        "gaits": ("walk", "trot", "bound", "gallop"),
        "scat": "oval pellets, often in loose groups, made of plant matter",
        "signs": ("browse line", "rubs", "beds", "antler rubs", "chewed twigs"),
        "habitat": ("woods", "field edges", "suburbs", "brush"),
        "region": "North America",
        "notes": "Two pointed toes form a heart or split-heart print. Dewclaws may show in soft ground.",
        "safety_note": "Watch from a distance. Do not corner a deer; if threatened, back away and get indoors or into a vehicle.",
    },
    {
        "id": "raccoon",
        "name": "Raccoon",
        "track_shape": "hand-like five toes",
        "toes": 5,
        "claws": "yes",
        "front_size_in": (1.5, 3.0),
        "hind_size_in": (2.0, 3.75),
        "gaits": ("walk", "trot"),
        "scat": "tubular with blunt ends, often on logs, rocks or raised spots",
        "signs": ("hand-like prints", "latrine sites", "trash raids", "giant tracks beside small prints"),
        "habitat": ("woods near water", "creeks", "suburbs", "farms"),
        "region": "North America",
        "notes": "Front prints look like small hands with five long toes; hind prints are longer and also show five toes.",
        "safety_note": "Raccoons are a common rabies species. Never approach, corner or feed a raccoon. Call animal control for a sick or injured one.",
    },
    {
        "id": "skunk",
        "name": "Skunk",
        "track_shape": "five toes with long claws",
        "toes": 5,
        "claws": "yes",
        "front_size_in": (1.2, 2.2),
        "hind_size_in": (1.2, 2.2),
        "gaits": ("walk",),
        "scat": "small, often in shallow pits or latrine areas",
        "signs": ("digging pits", "spray odor", "burrow under a porch or shed"),
        "habitat": ("fields", "woods edges", "suburbs", "under buildings"),
        "region": "North America",
        "notes": "Five toes with long front claws for digging. Prints are often close together.",
        "safety_note": "Skunks are a common rabies species and can spray. Keep people and pets away and call animal control rather than handling it.",
    },
    {
        "id": "red-fox",
        "name": "Red fox",
        "track_shape": "four toes with claws",
        "toes": 4,
        "claws": "yes",
        "front_size_in": (1.8, 2.5),
        "hind_size_in": (1.6, 2.3),
        "gaits": ("walk", "trot"),
        "scat": "twisted, pointed at the ends, often on trails or rocks",
        "signs": ("tracks in a straight line", "den holes", "feathers or fur"),
        "habitat": ("fields", "woods edges", "suburbs", "farms"),
        "region": "North America",
        "notes": "Four toes usually show claw marks. Prints are narrower than a dog's and often in a neat straight line.",
        "safety_note": "Foxes are a common rabies species. Do not approach or feed one; call animal control for a sick or injured animal.",
    },
    {
        "id": "coyote",
        "name": "Coyote",
        "track_shape": "four toes with claws",
        "toes": 4,
        "claws": "yes",
        "front_size_in": (2.3, 3.5),
        "hind_size_in": (2.0, 3.0),
        "gaits": ("walk", "trot", "gallop"),
        "scat": "twisted, often full of hair, seeds or berries",
        "signs": ("tracks in a straight line", "trails", "howls", "kills or cached food"),
        "habitat": ("open country", "woods edges", "suburbs", "farms"),
        "region": "North America",
        "notes": "Four toes with claws, often narrower and more oval than a dog print. Middle toes sit close together.",
        "safety_note": "Keep pets leashed and small animals indoors. Never feed or follow a coyote; back away slowly and call local wildlife or animal control if one acts bold.",
    },
    {
        "id": "domestic-dog",
        "name": "Domestic dog",
        "track_shape": "four toes with claws",
        "toes": 4,
        "claws": "yes",
        "front_size_in": (1.5, 3.5),
        "hind_size_in": (1.3, 3.0),
        "gaits": ("walk", "trot", "gallop"),
        "scat": "variable, often near paths or yards",
        "signs": ("tracks near homes or trails", "barked trees or posts", "paired tracks"),
        "habitat": ("anywhere people live", "trails", "suburbs", "farms"),
        "region": "North America",
        "notes": "Four toes with blunt claws, often rounder and wider than a fox or coyote print. Size varies widely by breed.",
        "safety_note": "Approach an unknown dog with care. Do not reach for a strange or frightened dog; ask the owner or call animal control.",
    },
    {
        "id": "domestic-cat",
        "name": "Domestic cat",
        "track_shape": "four toes, no claws usually",
        "toes": 4,
        "claws": "no",
        "front_size_in": (1.0, 1.8),
        "hind_size_in": (0.9, 1.7),
        "gaits": ("walk",),
        "scat": "small, often buried in loose soil or litter",
        "signs": ("tracks near buildings", "scratch marks", "buried scat"),
        "habitat": ("homes", "barns", "suburbs"),
        "region": "North America",
        "notes": "Round prints with four toes and usually no claw marks because claws retract.",
        "safety_note": "An unknown cat may scratch or bite. Wash any scratch or bite with soap and water and seek medical care if needed.",
    },
    {
        "id": "rabbit",
        "name": "Rabbit (cottontail or hare)",
        "track_shape": "four toes, long hind feet",
        "toes": 4,
        "claws": "no",
        "front_size_in": (1.0, 1.8),
        "hind_size_in": (2.5, 5.0),
        "gaits": ("bound", "hop"),
        "scat": "round pellets, often in small piles",
        "signs": ("clipped vegetation", "burrows", "runways in grass"),
        "habitat": ("fields", "woods edges", "suburbs", "brush"),
        "region": "North America",
        "notes": "Hind feet are much longer than front feet. In a bound, the large hind prints land ahead of the smaller front prints.",
        "safety_note": "Do not handle wild rabbits; they can scratch or bite and carry diseases. Keep pets away.",
    },
    {
        "id": "squirrel",
        "name": "Squirrel",
        "track_shape": "five toes front, four toes hind",
        "toes": 5,
        "claws": "yes",
        "front_size_in": (0.6, 1.1),
        "hind_size_in": (0.9, 1.7),
        "gaits": ("bound", "hop"),
        "scat": "small pellets, often under trees",
        "signs": ("chewed nuts", "middens", "gnaw marks", "leaf nests"),
        "habitat": ("woods", "parks", "suburbs", "trees"),
        "region": "North America",
        "notes": "Front prints show five toes; hind prints show four longer toes. Small hand-like prints in pairs near trees.",
        "safety_note": "Wild squirrels can bite. Do not hand-feed them; wash hands after outdoor contact.",
    },
    {
        "id": "opossum",
        "name": "Opossum",
        "track_shape": "hand-like five toes with thumb",
        "toes": 5,
        "claws": "yes",
        "front_size_in": (1.8, 2.8),
        "hind_size_in": (1.6, 2.7),
        "gaits": ("walk",),
        "scat": "variable, often near food sources",
        "signs": ("hand-like prints", "opposable thumb print on hind foot", "raids pet food"),
        "habitat": ("woods", "suburbs", "farms", "brush"),
        "region": "North America",
        "notes": "Five toes with a wide spread; the hind foot has an opposable thumb-like toe that leaves a distinct gap.",
        "safety_note": "Do not corner or touch an opossum. It may hiss or bare teeth; keep pets away and call animal control if needed.",
    },
    {
        "id": "black-bear",
        "name": "Black bear",
        "track_shape": "five toes with long claws, broad hind foot",
        "toes": 5,
        "claws": "yes",
        "front_size_in": (3.5, 6.0),
        "hind_size_in": (5.0, 9.0),
        "gaits": ("walk", "gallop"),
        "scat": "large, variable, often full of seeds, berries or hair",
        "signs": ("claw marks on trees", "torn logs", "large scat", "tracks in pairs"),
        "habitat": ("forests", "mountains", "brush", "near camps"),
        "region": "North America",
        "notes": "Large prints with five toes and long claws; the hind foot is long and human-like. Front claws often show clearly.",
        "safety_note": "Do not follow a bear. Stay calm, back away slowly, and do not run. If a bear approaches or threatens you, call local emergency services or the wildlife agency. Never approach cubs.",
    },
    {
        "id": "mouse-rat",
        "name": "Mouse or rat",
        "track_shape": "tiny four-to-five-toed prints with tail drag",
        "toes": 4,
        "claws": "yes",
        "front_size_in": (0.2, 0.8),
        "hind_size_in": (0.3, 0.9),
        "gaits": ("bound", "walk"),
        "scat": "tiny dark pellets, often along walls or in corners",
        "signs": ("gnaw marks", "burrows", "tail drag mark", "nests"),
        "habitat": ("homes", "barns", "fields", "storage areas"),
        "region": "North America",
        "notes": "Front prints have four toes; hind prints have five. A thin tail drag may run between or along the prints.",
        "safety_note": "Do not handle rodents or their droppings. Wash hands after touching traps or storage areas and call a pest professional for an indoor problem.",
    },
    {
        "id": "bird",
        "name": "Bird (ground bird or waterfowl)",
        "track_shape": "bird, three toes forward with one back, or webbed",
        "toes": 4,
        "claws": "yes",
        "front_size_in": (0.5, 2.5),
        "hind_size_in": (0.5, 2.5),
        "gaits": ("walk", "hop"),
        "scat": "droppings, often white or dark with white material",
        "signs": ("feathers", "droppings", "webbed prints near water", "three-toe prints"),
        "habitat": ("shorelines", "fields", "yards", "woods"),
        "region": "North America",
        "notes": "Most ground birds leave three toes forward and one back; waterfowl show webbing between the toes.",
        "safety_note": "Do not touch sick or dead birds. Report dead birds to local wildlife or health authorities and wash hands after outdoor contact.",
    },
)

REQUIRED_FIELDS = (
    "id",
    "name",
    "track_shape",
    "toes",
    "claws",
    "front_size_in",
    "hind_size_in",
    "gaits",
    "scat",
    "signs",
    "habitat",
    "region",
    "notes",
    "safety_note",
)


class TrackError(ValueError):
    """A track query or observation is not valid."""


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _photo_dir(root: Path) -> Path:
    directory = root / STATE_DIRECTORY / PHOTO_SUBDIRECTORY
    for guard in (root / ".offgrid", root / STATE_DIRECTORY, directory):
        if is_link_like(guard):
            raise TrackError("the tracks folder must not be a symbolic link")
        if guard.exists() and not guard.is_dir():
            raise TrackError("the tracks path is not a folder")
    return directory


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state: Dict[str, Any] = {"version": SCHEMA_VERSION, "observations": []}
    if isinstance(raw, Mapping) and raw.get("version") == SCHEMA_VERSION:
        rows = raw.get("observations")
        if isinstance(rows, list):
            clean: List[Dict[str, Any]] = []
            for row in rows[:MAX_OBSERVATIONS]:
                if not isinstance(row, Mapping):
                    continue
                ident = _clean(row.get("id"), MAX_ID)
                label = _clean(row.get("label"), MAX_LABEL)
                photo = row.get("photo")
                if not ident or not label or not isinstance(photo, Mapping):
                    continue
                clean.append(
                    {
                        "id": ident,
                        "label": label,
                        "photo": {
                            "name": _clean(photo.get("name"), 160),
                            "path": _clean(photo.get("path"), 400),
                            "sha256": _clean(photo.get("sha256"), 64),
                            "bytes": int(photo.get("bytes") or 0),
                        },
                        "note": _clean(row.get("note"), MAX_NOTE),
                        "added_at": _clean(row.get("added_at"), 40),
                        "analyzed_by_offgrid": False,
                    }
                )
            state["observations"] = clean
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise TrackError("the tracks state path is not safe to write")
    write_private_json(
        root,
        path,
        {
            "version": SCHEMA_VERSION,
            "observations": list(state.get("observations") or [])[:MAX_OBSERVATIONS],
        },
        error_cls=TrackError,
        invalid_message="the tracks state path is not safe to write",
        failure_prefix="the tracks state could not be saved",
    )


def _record_sources() -> List[Dict[str, str]]:
    return source_records(
        ["cdc-rabies", "ready-animals", "ready-plan", "medlineplus-first-aid"]
    )


def safety_block() -> Dict[str, Any]:
    """Complete wildlife safety block shared by every result."""
    return {
        "why": (
            "Wild animals can carry rabies and other diseases. Tracks and sign "
            "show that an animal has been here. They do not show where it is now "
            "or whether it is safe to approach. Rabies is fatal once symptoms "
            "start, but it can be prevented with prompt medical care."
        ),
        "recognize": (
            "Raccoons, skunks, bats and foxes are common rabies species in the "
            "United States. Warning signs include an animal that is injured, "
            "sick, dead, acting strangely, or normally active at night seen out "
            "in the day. A bite or scratch can be small and still spread rabies."
        ),
        "safe_procedure": (
            "Keep your distance from all wildlife. Never approach, touch, feed "
            "or corner an animal, and never touch a dead animal. Keep pets "
            "leashed and vaccinated, and keep them away from wildlife. Wash your "
            "hands after being outdoors. Observe tracks from a safe place and "
            "do not follow them toward an animal."
        ),
        "stop_and_get_help": (
            "If a person or pet is bitten or scratched, wash the wound with soap "
            "and water right away and seek medical care urgently. Call animal "
            "control for a sick, injured or dead animal. Call local emergency "
            "services if an animal is an immediate threat to someone."
        ),
        "sources": _record_sources(),
    }


def _claws_match(animal_claws: str, query_claws: str) -> bool:
    if not query_claws or query_claws == "unknown":
        return True
    if animal_claws == "unknown" or animal_claws == "sometimes" or query_claws == "sometimes":
        return True
    return animal_claws == query_claws


def _toes_match(animal_toes: Any, query_toes: int) -> bool:
    if isinstance(animal_toes, int):
        return animal_toes == query_toes
    if isinstance(animal_toes, (list, tuple)) and len(animal_toes) >= 2:
        try:
            low, high = int(animal_toes[0]), int(animal_toes[1])
        except (TypeError, ValueError):
            return False
        return low <= query_toes <= high
    return False


def _size_match(animal: Mapping[str, Any], query_size: float) -> bool:
    for key in ("front_size_in", "hind_size_in"):
        pair = animal.get(key)
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        try:
            low, high = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            continue
        tolerance = (high - low) * 0.15
        if low - tolerance <= query_size <= high + tolerance:
            return True
    return False


def _text_tokens(text: str) -> List[str]:
    return [part for part in re.split(r"[^a-z0-9]+", text.casefold()) if len(part) >= 2]


def _field_text(animal: Mapping[str, Any], key: str) -> str:
    value = animal.get(key)
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value).casefold()
    return str(value or "").casefold()


def _match_animal(animal: Mapping[str, Any], query: Mapping[str, Any]) -> Tuple[int, List[str]]:
    score = 0
    reasons: List[str] = []
    if query.get("toes") is not None:
        if not _toes_match(animal.get("toes"), int(query["toes"])):
            return 0, []
        score += 3
        reasons.append(f"toes match {query['toes']}")
    if query.get("claws"):
        if not _claws_match(str(animal.get("claws") or "unknown"), str(query["claws"])):
            return 0, []
        score += 2
        reasons.append(f"claws match {query['claws']}")
    if query.get("size_in") is not None:
        if not _size_match(animal, float(query["size_in"])):
            return 0, []
        score += 2
        reasons.append("track size is in the listed range")
    if query.get("gait"):
        tokens = _text_tokens(str(query["gait"]))
        if not tokens or not any(token in _field_text(animal, "gaits") for token in tokens):
            return 0, []
        score += 2
        reasons.append(f"gait matches {query['gait']}")
    text_filters = (
        ("scat", "scat", 1),
        ("habitat", "habitat", 1),
        ("region", "region", 1),
        ("sign", "signs", 1),
    )
    for query_key, animal_key, points in text_filters:
        value = str(query.get(query_key) or "").strip()
        if not value:
            continue
        tokens = _text_tokens(value)
        haystack = _field_text(animal, animal_key)
        if query_key == "region":
            haystack = haystack + " " + _field_text(animal, "notes")
        if not tokens or not any(token in haystack for token in tokens):
            return 0, []
        score += points
        reasons.append(f"{query_key} matches {value}")
    return score, reasons


class TrackGuide:
    """Local track and sign comparator with hashed photo references."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _log(
        self, category: str, title: str, detail: str = "", meta: Optional[Mapping[str, Any]] = None
    ) -> None:
        try:
            log_record(
                self.root,
                category,
                "tracks",
                title,
                detail,
                meta=dict(meta) if isinstance(meta, Mapping) else None,
                clock=self.clock,
            )
        except FieldLogError:
            pass

    # -- catalog ------------------------------------------------------------
    def catalog(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in CATALOG]

    def show(self, animal_id: Any) -> Dict[str, Any]:
        key = _clean(animal_id, MAX_ID).lower()
        for row in CATALOG:
            if row["id"] == key:
                return dict(row)
        raise TrackError(f"No animal named {animal_id!r} is in the local catalog")

    # -- identify -----------------------------------------------------------
    def identify(
        self,
        *,
        toes: Any = None,
        claws: Any = "",
        size_in: Any = None,
        gait: Any = "",
        scat: Any = "",
        habitat: Any = "",
        region: Any = "",
        sign: Any = "",
    ) -> Dict[str, Any]:
        query: Dict[str, Any] = {
            "toes": None,
            "claws": "",
            "size_in": None,
            "gait": _clean(gait, 60).lower(),
            "scat": _clean(scat, 120).lower(),
            "habitat": _clean(habitat, 120).lower(),
            "region": _clean(region, 80).lower(),
            "sign": _clean(sign, 120).lower(),
        }
        if toes is not None and str(toes).strip() != "":
            if isinstance(toes, bool):
                raise TrackError("toes must be a whole number from 2 to 5")
            try:
                value = int(toes)
            except (TypeError, ValueError):
                raise TrackError("toes must be a whole number from 2 to 5") from None
            if value != toes or value < 2 or value > 5:
                raise TrackError("toes must be a whole number from 2 to 5")
            query["toes"] = value
        claw_text = _clean(claws, 20).lower()
        if claw_text:
            if claw_text not in ("yes", "no", "sometimes", "unknown"):
                raise TrackError("claws must be yes, no, sometimes or unknown")
            query["claws"] = claw_text
        if size_in is not None and str(size_in).strip() != "":
            if isinstance(size_in, bool):
                raise TrackError("size must be a number in inches from 0.1 to 30")
            try:
                size = float(size_in)
            except (TypeError, ValueError):
                raise TrackError("size must be a number in inches from 0.1 to 30") from None
            if size != size or size < 0.1 or size > 30:
                raise TrackError("size must be a number in inches from 0.1 to 30")
            query["size_in"] = round(size, 2)
        if not any(
            query[key] not in (None, "")
            for key in ("toes", "claws", "size_in", "gait", "scat", "habitat", "region", "sign")
        ):
            raise TrackError(
                "Give at least one clue to compare: toe count, claws, size, gait, scat, habitat, region or sign"
            )
        matches: List[Dict[str, Any]] = []
        for animal in CATALOG:
            score, reasons = _match_animal(animal, query)
            if score <= 0:
                continue
            matches.append(
                {
                    "id": animal["id"],
                    "name": animal["name"],
                    "score": score,
                    "match_reasons": reasons,
                    "caveats": [
                        "Possible match only. OffGrid did not see the track.",
                        "Track size and shape vary with soil, age, weather and gait.",
                    ],
                    "safety_note": animal["safety_note"],
                }
            )
        matches.sort(key=lambda row: (-row["score"], row["name"].casefold()))
        matches = matches[:MAX_CATALOG_ROWS]
        note = (
            "These are possible matches only. OffGrid compares your observations "
            "to a local list. It does not see the track and cannot confirm the "
            "animal. Never follow or approach wildlife."
        )
        if not matches:
            note = (
                "No local animal matched every clue. Try fewer clues or check the "
                "track again. OffGrid cannot confirm the animal. Never follow or "
                "approach wildlife."
            )
        self._log(
            "action",
            "Compared track clues to the local catalog",
            f"{len(matches)} possible match(es).",
            {"matches": len(matches)},
        )
        return {
            "query": query,
            "matches": matches,
            "certainty": "possible matches only",
            "note": note,
            "safety": safety_block(),
        }

    # -- photo reference ----------------------------------------------------
    def photo_add(self, label: Any, photo_path: Any, *, note: Any = "") -> Dict[str, Any]:
        text = _clean(label, MAX_LABEL)
        if not text:
            raise TrackError("give the observation a short label, for example front gate print")
        if not str(photo_path or "").strip():
            raise TrackError("give a photo path")
        source = Path(str(photo_path)).expanduser()
        if is_link_like(source):
            raise TrackError("the photo must be a real file, not a symbolic link")
        if not source.is_file():
            raise TrackError("the photo file does not exist")
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise TrackError(f"the photo could not be read: {exc}") from None
        if not data:
            raise TrackError("the photo file is empty")
        if len(data) > MAX_PHOTO_BYTES:
            raise TrackError("the photo is too large (maximum 20 MB)")
        digest = hashlib.sha256(data).hexdigest()
        ident = uuid.uuid4().hex[:12]
        suffix = source.suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix or ""):
            suffix = ".bin"
        directory = _photo_dir(self.root)
        if not safe_state_path(self.root, directory / "placeholder"):
            raise TrackError("the tracks photo folder is not safe to write")
        try:
            ensure_private_dir(directory)
            target = directory / f"{ident}{suffix}"
            if is_link_like(target):
                raise TrackError("the tracks photo path is a symbolic link")
            temporary = target.with_name(target.name + ".tmp")
            if is_link_like(temporary):
                raise TrackError("the tracks photo path is a symbolic link")
            temporary.write_bytes(data)
            temporary.replace(target)
            harden_file(target)
        except TrackError:
            raise
        except OSError as exc:
            raise TrackError(f"the photo copy could not be saved: {exc}") from None
        now = self._now()
        observation = {
            "id": ident,
            "label": text,
            "photo": {
                "name": _clean(source.name, 160),
                "path": f"{STATE_DIRECTORY}/{PHOTO_SUBDIRECTORY}/{target.name}",
                "sha256": digest,
                "bytes": len(data),
            },
            "note": _clean(note, MAX_NOTE),
            "added_at": now,
            "analyzed_by_offgrid": False,
        }
        state = _load_state(self.root)
        state["observations"].append(observation)
        state["observations"] = state["observations"][-MAX_OBSERVATIONS:]
        _save_state(self.root, state)
        self._log(
            "action",
            "Saved a track photo reference",
            f"Observation {text!r} saved with SHA-256. No image analysis.",
            {"observation_id": ident},
        )
        return dict(observation)

    def list_observations(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in _load_state(self.root)["observations"]]

    def show_observation(self, observation_id: Any) -> Dict[str, Any]:
        ident = _clean(observation_id, MAX_ID)
        for row in _load_state(self.root)["observations"]:
            if row.get("id") == ident:
                return dict(row)
        raise TrackError(f"No track observation with id {observation_id!r} is saved")

    # -- shared -------------------------------------------------------------
    def safety(self) -> Dict[str, Any]:
        return safety_block()

    def sources(self) -> List[Dict[str, str]]:
        return _record_sources()

    def format_status(self) -> str:
        return (
            f"Local track catalog: {len(CATALOG)} animals. "
            f"Saved photo observations: {len(self.list_observations())}. "
            "Matches are possible only. OffGrid does not see the track or analyze photos."
        )


def format_animal(animal: Mapping[str, Any]) -> str:
    lines = [
        f"{animal.get('name')} [{animal.get('id')}]",
        f"  Track: {animal.get('track_shape')}",
        f"  Toes: {animal.get('toes')}; claws: {animal.get('claws')}",
        f"  Front size: {animal.get('front_size_in')} in; hind size: {animal.get('hind_size_in')} in",
        f"  Gaits: {', '.join(animal.get('gaits') or [])}",
        f"  Scat: {animal.get('scat')}",
        f"  Other sign: {', '.join(animal.get('signs') or [])}",
        f"  Habitat: {', '.join(animal.get('habitat') or [])}",
        f"  Notes: {animal.get('notes')}",
        f"  Safety: {animal.get('safety_note')}",
    ]
    return "\n".join(lines)


def format_matches(result: Mapping[str, Any]) -> str:
    lines = [f"Certainty: {result.get('certainty', 'possible matches only')}"]
    matches = result.get("matches") or []
    if not matches:
        lines.append(str(result.get("note") or "No matches."))
    for index, row in enumerate(matches, 1):
        lines.append(f"{index}. {row.get('name')} (score {row.get('score')})")
        for reason in row.get("match_reasons") or []:
            lines.append(f"   - {reason}")
        lines.append(f"   Safety: {row.get('safety_note')}")
    lines.append(str(result.get("note") or ""))
    safety = result.get("safety") or {}
    if safety.get("stop_and_get_help"):
        lines.append("Stop and get help: " + str(safety["stop_and_get_help"]))
    return "\n".join(line for line in lines if line)


def format_observation(observation: Mapping[str, Any]) -> str:
    photo = observation.get("photo") or {}
    return "\n".join(
        [
            f"Observation {observation.get('id')}: {observation.get('label')}",
            f"  Photo: {photo.get('name', '')} (SHA-256 {photo.get('sha256', '')})",
            f"  Note: {observation.get('note', '') or 'none'}",
            "  Image analysis: none. OffGrid stored the photo as a local reference only.",
        ]
    )


def format_safety(safety: Mapping[str, Any]) -> str:
    lines = [
        "Why: " + str(safety.get("why", "")),
        "Recognize: " + str(safety.get("recognize", "")),
        "Safe procedure: " + str(safety.get("safe_procedure", "")),
        "Stop and get help: " + str(safety.get("stop_and_get_help", "")),
    ]
    for source in safety.get("sources") or []:
        lines.append(f"Source: {source.get('publisher')} - {source.get('title')} ({source.get('url')})")
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid tracks`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="catalog",
        choices=["identify", "catalog", "show", "photo-add", "observations", "safety", "sources"],
        help="identify, catalog, show, photo-add, observations, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="animal id, observation label or observation id")
    parser.add_argument("--toes", type=int, default=None, help="number of toes in the track (2 to 5)")
    parser.add_argument(
        "--claws", choices=["yes", "no", "sometimes", "unknown"], default="", help="claw marks"
    )
    parser.add_argument("--size-in", dest="size_in", type=float, default=None, help="track length in inches")
    parser.add_argument("--gait", default="", help="walk, trot, bound, hop or gallop")
    parser.add_argument("--scat", default="", help="scat description words")
    parser.add_argument("--habitat", default="", help="habitat words, for example woods or field")
    parser.add_argument("--region", default="", help="region words")
    parser.add_argument("--sign", default="", help="other sign words, for example pellets or browse")
    parser.add_argument("--id", dest="ident", default="", help="animal id or observation id")
    parser.add_argument("--photo", default="", help="photo path for photo-add")
    parser.add_argument("--label", default="", help="observation label for photo-add")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid tracks`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "catalog") or "catalog"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    guide = TrackGuide(workspace)
    try:
        if action == "catalog":
            rows = guide.catalog()
            if as_json:
                _print_json({"animals": rows, "count": len(rows), "limits": LIMITS})
            else:
                for row in rows:
                    print(f"- {row['name']} [{row['id']}]: {row['track_shape']}")
            return 0
        if action == "show":
            ident = str(getattr(args, "ident", "") or "").strip() or value
            if not ident:
                print("Use: offgrid tracks show ANIMAL_ID")
                return 2
            animal = guide.show(ident)
            if as_json:
                _print_json(animal)
            else:
                print(format_animal(animal))
            return 0
        if action == "identify":
            filters = {
                "toes": getattr(args, "toes", None),
                "claws": getattr(args, "claws", "") or "",
                "size_in": getattr(args, "size_in", None),
                "gait": getattr(args, "gait", "") or "",
                "scat": getattr(args, "scat", "") or "",
                "habitat": getattr(args, "habitat", "") or "",
                "region": getattr(args, "region", "") or "",
                "sign": getattr(args, "sign", "") or "",
            }
            if value and not any(
                filters[key] not in (None, "")
                for key in ("toes", "claws", "size_in", "gait", "scat", "habitat", "region", "sign")
            ):
                filters["sign"] = value
            result = guide.identify(**filters)
            if as_json:
                _print_json(result)
            else:
                print(format_matches(result))
            return 0
        if action == "photo-add":
            label = str(getattr(args, "label", "") or "").strip() or str(getattr(args, "ident", "") or "").strip() or value
            photo = str(getattr(args, "photo", "") or "").strip()
            if not label or not photo:
                print("Use: offgrid tracks photo-add --label LABEL --photo PATH")
                return 2
            observation = guide.photo_add(label, photo, note=getattr(args, "note", "") or "")
            if as_json:
                _print_json(observation)
            else:
                print(format_observation(observation))
            return 0
        if action == "observations":
            rows = guide.list_observations()
            if as_json:
                _print_json({"observations": rows, "count": len(rows), "limits": LIMITS})
            elif not rows:
                print("No track photo observations are saved yet.")
            else:
                for index, row in enumerate(rows):
                    if index:
                        print("")
                    print(format_observation(row))
            return 0
        if action == "safety":
            block = guide.safety()
            if as_json:
                _print_json(block)
            else:
                print(format_safety(block))
            return 0
        if action == "sources":
            rows = guide.sources()
            if as_json:
                _print_json({"sources": rows, "limits": LIMITS})
            else:
                for source in rows:
                    print(f"- {source['publisher']}: {source['title']} ({source['url']})")
            return 0
        print("Unknown tracks action.")
        return 2
    except (TrackError, OSError) as exc:
        if as_json:
            _print_json({"ok": False, "error": str(exc)})
        else:
            print(f"Tracks could not finish: {exc}")
        return 2
