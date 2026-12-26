"""Community Field-Pack Reviews: signed local reviews that work offline.

A review names a field pack, records a 1 to 5 rating and text, and is signed
with a local Ed25519 key.  Reviews can be exported as a bundle and imported on
another machine with no network.  Signatures are checked locally.  A valid
signature proves that the holder of a key signed the text; OffGrid cannot prove
who owns that key, and there is no central authority or rating service.

Limits
------
* A review is one person's opinion.  It is not a safety audit or a promise that
  a pack is safe or malware-free.  Verify packs with ``offgrid field-pack
  verify`` before use.
* The signing key is stored in an owner-only local file.  Anyone with that file
  can make signatures for that key.  There is no key recovery service.
* Exported bundles are not uploaded.  They are written only to the path the
  owner names.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from . import _ed25519, release
from .field_p5common import (
    clean,
    fail,
    load_state,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_pack import (
    FieldPackError,
    generate_signing_key,
    signing_key_info,
    verify_pack_signature,
)
from .field_sources import source_records
from .path_safety import is_link_like
from .private_state import safe_state_path

STATE_FILENAME = "packreviews.json"
KEY_FILENAME = "packreviews-key.txt"
SCHEMA_VERSION = 1
BUNDLE_FORMAT = "offgrid-pack-reviews/1"
BUNDLE_VERSION = 1
REVIEW_DOMAIN = b"offgrid-pack-review-v1\n"
MAX_REVIEWS = 500
MAX_BUNDLE_REVIEWS = 200
MAX_TITLE = 120
MAX_BODY = 1200
MAX_REVIEWER = 100
MAX_BUNDLE_BYTES = 5 * 1024 * 1024

SOURCE_IDS: Tuple[str, ...] = (
    "cisa-home-network",
    "cisa-report-incident",
    "ready-plan",
)

LIMITS = (
    "Reviews are personal opinions, not safety audits or malware tests. A valid "
    "signature proves only that the holder of a key signed the review; OffGrid "
    "does not verify who owns the key and has no central authority or rating "
    "service. Check a field pack with offgrid field-pack verify before use. "
    "Keys and reviews stay local unless the owner exports a bundle by hand. "
    "No account, cloud service, telemetry or upload is used."
)

PRIVACY_NOTE = (
    "Review text, reviewer labels and signing keys stay on this machine. The "
    "private signing key is stored in an owner-only file and is never printed. "
    "Exported bundles are written only to the path you choose."
)

SAFETY = safety_block(
    "field_pack_and_review_safety",
    why=(
        "A field pack can contain software, models, documents or instructions "
        "that may be unsafe, damaged, outdated or malicious. A friendly review "
        "or a valid signature does not prove a pack is safe. Opening unknown "
        "files, running unverified programs or following risky instructions can "
        "hurt people or damage a computer."
    ),
    recognize=(
        "A pack with a failed or missing signature where one is expected; a "
        "review that promises perfect safety; pressure to install a pack before "
        "checking it; unexpected programs, scripts or links in a pack; a request "
        "to share private keys, passwords or personal details in a review; a "
        "review score that conflicts with the pack contents."
    ),
    safe_procedure=(
        "Verify the pack with offgrid field-pack verify and check its signature. "
        "Read reviews as opinions and look for specific evidence. Never share a "
        "private key or password in a review. Keep a known-good copy before "
        "installing anything. Open unknown files only after checking them. Use "
        "trusted official sources and a qualified person for safety-critical work."
    ),
    stop_and_get_help=(
        "Stop if a pack asks for passwords, keys or permission to disable "
        "security, or if a file behaves like malware. Disconnect the machine from "
        "other devices, report a cyber incident to local authorities or CISA, and "
        "ask a qualified person for help. Call local emergency services for fire, "
        "injury or immediate danger."
    ),
    source_ids=SOURCE_IDS,
)


class PackReviewError(ValueError):
    """A plain-language pack review input problem."""


class PackReviewRefused(PackReviewError):
    """An action was refused to keep signing, consent or limits honest."""


def _key_path(root: Path) -> Path:
    return Path(root).expanduser() / ".offgrid" / "field" / KEY_FILENAME


def _clean_number(value: Any) -> int:
    if isinstance(value, bool):
        raise PackReviewError("rating must be a whole number from 1 to 5")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise PackReviewError("rating must be a whole number from 1 to 5") from None
    if str(value).strip() not in {str(number)} and not isinstance(value, int):
        raise PackReviewError("rating must be a whole number from 1 to 5")
    if number < 1 or number > 5:
        raise PackReviewError("rating must be a whole number from 1 to 5")
    return number


def _review_payload(row: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "version": 1,
        "review_id": str(row.get("id") or ""),
        "reviewer": str(row.get("reviewer") or ""),
        "pack_name": str(row.get("pack_name") or ""),
        "pack_version": str(row.get("pack_version") or ""),
        "pack_platform": str(row.get("pack_platform") or ""),
        "pack_hash": str(row.get("pack_hash") or ""),
        "pack_signature_status": str(row.get("pack_signature_status") or ""),
        "rating": int(row.get("rating") or 0),
        "title": str(row.get("title") or ""),
        "body": str(row.get("body") or ""),
        "created_at": str(row.get("created_at") or ""),
    }


def _message(row: Mapping[str, Any]) -> bytes:
    body = json.dumps(_review_payload(row), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return REVIEW_DOMAIN + body.encode("utf-8")


def _public_hex(seed: bytes) -> Tuple[str, str]:
    public = _ed25519.public_key(seed)
    return release.key_id_for_public_key(public), public.hex()


def _seed_from_key_file(path: Path) -> bytes:
    if is_link_like(path) or not path.is_file():
        raise PackReviewRefused("No local review key yet. Run: offgrid pack-reviews key-create")
    try:
        raw = path.read_text(encoding="ascii").strip()
        seed = bytes.fromhex(raw)
    except (OSError, ValueError, UnicodeError):
        raise PackReviewError("the local review key file is damaged; keep it and create a new key") from None
    if len(seed) != 32:
        raise PackReviewError("the local review key file is damaged; keep it and create a new key")
    return seed


def _write_json_file(out_path: Any, payload: Mapping[str, Any]) -> Path:
    raw = str(out_path or "").strip()
    if not raw:
        raise PackReviewError("give an output path with --out PATH")
    target = Path(raw).expanduser()
    if is_link_like(target):
        raise PackReviewError("the output path must not be a symbolic link")
    if target.exists() and target.is_dir():
        raise PackReviewError("the output path is a folder; choose a file name")
    if target.exists():
        raise PackReviewRefused(
            "that output file already exists. Choose a new path; nothing was overwritten or deleted."
        )
    if not target.parent.is_dir():
        raise PackReviewError(f"the output folder was not found: {target.parent}")
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".pack-reviews-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except OSError as exc:
        raise PackReviewError(f"the bundle could not be written: {exc}") from None
    finally:
        try:
            if temporary:
                os.unlink(temporary)
        except OSError:
            pass
    return target


class PackReviewBoard:
    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "reviews": [], "known_keys": {}}

    def _load(self) -> Dict[str, Any]:
        state = load_state(self.root, STATE_FILENAME, {})
        if state.get("version") != SCHEMA_VERSION:
            return self._default()
        keys = state.get("known_keys") if isinstance(state.get("known_keys"), Mapping) else {}
        clean_keys = {
            str(key): str(value)
            for key, value in list(keys.items())[:1000]
            if isinstance(key, str) and isinstance(value, str)
        }
        rows = state.get("reviews") if isinstance(state.get("reviews"), list) else []
        return {
            "version": SCHEMA_VERSION,
            "reviews": [dict(row) for row in rows if isinstance(row, dict)],
            "known_keys": clean_keys,
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(self.root, STATE_FILENAME, dict(state), error_cls=PackReviewError)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(self.root, category, "pack-reviews", title, detail, at=self._now(), **meta)

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    def key_info(self) -> Dict[str, Any]:
        path = _key_path(self.root)
        if not path.is_file():
            return {"exists": False, "key_id": "", "public_key": "", "algorithm": "ed25519"}
        seed = _seed_from_key_file(path)
        key_id, public_hex = _public_hex(seed)
        return {
            "exists": True,
            "key_id": key_id,
            "public_key": public_hex,
            "algorithm": "ed25519",
            "trusted_key": f"{key_id}={public_hex}",
        }

    def key_create(self) -> Dict[str, Any]:
        path = _key_path(self.root)
        created = False
        if not path.is_file():
            if not safe_state_path(self.root, path):
                raise PackReviewError("the review key path is not safe to write")
            try:
                generate_signing_key(path)
            except FieldPackError as exc:
                raise PackReviewError(str(exc)) from None
            created = True
        info = signing_key_info(path)
        key_id = str(info["key_id"])
        public_hex = str(info["public_key"])
        state = self._load()
        state["known_keys"][key_id] = public_hex
        self._save(state)
        if created:
            self._log("decision", "Review signing key created", key_id)
        return {
            "ok": True,
            "created": created,
            "key_id": key_id,
            "public_key": public_hex,
            "algorithm": "ed25519",
            "trusted_key": f"{key_id}={public_hex}",
            "note": "The private key stays in an owner-only local file and is never printed.",
        }

    def verify_review(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        try:
            public = bytes.fromhex(str(row.get("public_key") or ""))
            signature = bytes.fromhex(str(row.get("signature") or ""))
        except ValueError:
            return {"valid": False, "key_known": False, "reason": "bad encoding"}
        if len(public) != 32 or len(signature) != 64:
            return {"valid": False, "key_known": False, "reason": "wrong key or signature length"}
        key_id = release.key_id_for_public_key(public)
        state = self._load()
        known = state["known_keys"].get(key_id) == public.hex()
        if str(row.get("key_id") or "") != key_id:
            return {"valid": False, "key_known": known, "reason": "key id mismatch"}
        try:
            valid = bool(_ed25519.verify(public, _message(row), signature))
        except (TypeError, ValueError):
            valid = False
        return {
            "valid": valid,
            "key_known": known,
            "key_id": key_id,
            "public_key": public.hex(),
            "identity_verified": False,
            "reason": "" if valid else "signature does not match the review text",
        }

    def _review_view(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        check = self.verify_review(row)
        item["signature_valid"] = bool(check["valid"])
        item["key_known"] = bool(check["key_known"])
        item["identity_verified"] = False
        item["signature_note"] = (
            "Signature is valid. OffGrid cannot verify who owns the key."
            if check["valid"]
            else "Signature is not valid: " + str(check.get("reason") or "check failed")
        )
        return item

    def review_add(
        self,
        pack_path: Any,
        *,
        rating: Any,
        title: Any,
        body: Any = "",
        reviewer: Any = "",
    ) -> Dict[str, Any]:
        path_text = str(pack_path or "").strip()
        if not path_text:
            raise PackReviewError("name a field pack folder or zip with --pack PATH")
        pack = Path(path_text).expanduser()
        try:
            metadata = verify_pack_signature(pack)
        except FieldPackError as exc:
            raise PackReviewError("field pack could not be read: " + str(exc)) from None
        score = _clean_number(rating)
        clean_title = clean(title, MAX_TITLE)
        if not clean_title:
            raise PackReviewError("review title cannot be empty")
        clean_body = clean(body, MAX_BODY)
        clean_reviewer = clean(reviewer, MAX_REVIEWER) or "Local reviewer"
        state = self._load()
        if len(state["reviews"]) >= MAX_REVIEWS:
            raise PackReviewRefused("review list is full; no reviews were deleted")
        key = self.key_create()
        seed = _seed_from_key_file(_key_path(self.root))
        key_id, public_hex = _public_hex(seed)
        row = {
            "id": new_id("review", [item.get("id") for item in state["reviews"]]),
            "version": 1,
            "reviewer": clean_reviewer,
            "pack_name": clean(pack.name, 160),
            "pack_version": clean(metadata.get("version"), 80),
            "pack_platform": clean(metadata.get("platform"), 60),
            "pack_hash": clean(metadata.get("manifest_sha256"), 64),
            "pack_signature_status": clean(metadata.get("signature_status"), 40),
            "rating": score,
            "title": clean_title,
            "body": clean_body,
            "created_at": self._now(),
            "key_id": key_id,
            "public_key": public_hex,
        }
        row["signature"] = _ed25519.sign(seed, _message(row)).hex()
        check = self.verify_review(row)
        if not check["valid"]:
            raise PackReviewError("the review signature could not be verified")
        state = self._load()
        state["known_keys"][key_id] = public_hex
        state["reviews"].append(row)
        self._save(state)
        self._log(
            "observation",
            "Field-pack review signed",
            f"{row['pack_name']} rating={score}",
            review_id=row["id"],
        )
        return {
            "ok": True,
            "review": self._review_view(row),
            "key_id": key_id,
            "message": "Review signed locally. Nothing was uploaded.",
            "limits": LIMITS,
        }

    def review_list(self, *, pack_hash: Any = "") -> List[Dict[str, Any]]:
        wanted = clean(pack_hash, 64).lower()
        rows = [row for row in self._load()["reviews"] if not wanted or str(row.get("pack_hash") or "").lower() == wanted]
        return [self._review_view(row) for row in rows]

    def review_show(self, review_id: Any) -> Dict[str, Any]:
        ident = clean(review_id, 60)
        for row in self._load()["reviews"]:
            if row.get("id") == ident:
                return self._review_view(row)
        raise PackReviewError("review not found: " + (ident or "(missing)"))

    def bundle_export(self, out_path: Any) -> Dict[str, Any]:
        state = self._load()
        rows = [self._review_view(row) for row in state["reviews"]]
        public_keys: Dict[str, str] = {}
        for row in rows:
            key_id = str(row.get("key_id") or "")
            public_hex = str(row.get("public_key") or "")
            if key_id and public_hex:
                public_keys[key_id] = public_hex
        payload = {
            "format": BUNDLE_FORMAT,
            "version": BUNDLE_VERSION,
            "exported_at": self._now(),
            "reviews": rows,
            "public_keys": public_keys,
            "note": "Signed local reviews. Signatures prove a key signed the text, not who owns the key.",
        }
        target = _write_json_file(out_path, payload)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        self._log("action", "Exported signed field-pack reviews", str(target.name), reviews=len(rows))
        return {
            "ok": True,
            "path": str(target),
            "reviews": len(rows),
            "public_keys": len(public_keys),
            "sha256": digest,
            "message": f"Wrote {len(rows)} signed review(s) to {target}. Nothing was uploaded.",
            "limits": LIMITS,
        }

    def bundle_import(self, bundle_path: Any) -> Dict[str, Any]:
        raw_path = str(bundle_path or "").strip()
        if not raw_path:
            raise PackReviewError("name a review bundle with --bundle PATH")
        source = Path(raw_path).expanduser()
        if is_link_like(source) or not source.is_file():
            raise PackReviewError(f"review bundle was not found: {source}")
        if source.stat().st_size > MAX_BUNDLE_BYTES:
            raise PackReviewError("the review bundle is too large")
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError) as exc:
            raise PackReviewError(f"the review bundle could not be read: {exc}") from None
        if not isinstance(payload, Mapping) or payload.get("format") != BUNDLE_FORMAT:
            raise PackReviewError("that file is not an OffGrid field-pack review bundle")
        if payload.get("version") != BUNDLE_VERSION:
            raise PackReviewError("that review bundle uses a version OffGrid does not know")
        incoming = payload.get("reviews")
        if not isinstance(incoming, list) or len(incoming) > MAX_BUNDLE_REVIEWS:
            raise PackReviewError("the review bundle has too many or malformed reviews")
        state = self._load()
        existing = {str(row.get("id") or "") for row in state["reviews"]}
        imported = 0
        duplicates = 0
        invalid = 0
        overflow = 0
        added_keys: List[str] = []
        for raw in incoming:
            if not isinstance(raw, Mapping):
                invalid += 1
                continue
            candidate = dict(raw)
            check_self = self._verify_candidate(candidate)
            if not check_self["valid"]:
                invalid += 1
                continue
            ident = clean(candidate.get("id"), 60)
            if not ident or ident in existing:
                duplicates += 1
                continue
            if len(state["reviews"]) >= MAX_REVIEWS:
                overflow += 1
                continue
            row = {
                "id": ident,
                "version": 1,
                "reviewer": clean(candidate.get("reviewer"), MAX_REVIEWER) or "Unknown reviewer",
                "pack_name": clean(candidate.get("pack_name"), 160),
                "pack_version": clean(candidate.get("pack_version"), 80),
                "pack_platform": clean(candidate.get("pack_platform"), 60),
                "pack_hash": clean(candidate.get("pack_hash"), 64).lower(),
                "pack_signature_status": clean(candidate.get("pack_signature_status"), 40),
                "rating": int(candidate.get("rating") or 0),
                "title": clean(candidate.get("title"), MAX_TITLE),
                "body": clean(candidate.get("body"), MAX_BODY),
                "created_at": clean(candidate.get("created_at"), 40),
                "key_id": str(check_self["key_id"]),
                "public_key": str(check_self["public_key"]),
                "signature": str(candidate.get("signature") or ""),
            }
            if not row["pack_name"] or not row["title"] or row["rating"] < 1 or row["rating"] > 5:
                invalid += 1
                continue
            if not self._verify_candidate(row)["valid"]:
                invalid += 1
                continue
            key_id = row["key_id"]
            if key_id not in state["known_keys"]:
                state["known_keys"][key_id] = row["public_key"]
                added_keys.append(key_id)
            state["reviews"].append(row)
            existing.add(ident)
            imported += 1
        if imported or added_keys:
            self._save(state)
            self._log("action", "Imported signed field-pack reviews", source.name, imported=imported, invalid=invalid)
        return {
            "ok": True,
            "imported": imported,
            "duplicates": duplicates,
            "invalid_signatures": invalid,
            "overflow": overflow,
            "known_keys_added": sorted(added_keys),
            "message": (
                f"Imported {imported} valid signed review(s); skipped {duplicates} duplicate(s), "
                f"{invalid} invalid signature(s) and {overflow} over the review cap. "
                "A valid signature does not prove who owns the key."
            ),
            "limits": LIMITS,
        }

    @staticmethod
    def _verify_candidate(row: Mapping[str, Any]) -> Dict[str, Any]:
        try:
            public = bytes.fromhex(str(row.get("public_key") or ""))
            signature = bytes.fromhex(str(row.get("signature") or ""))
        except ValueError:
            return {"valid": False}
        if len(public) != 32 or len(signature) != 64:
            return {"valid": False}
        key_id = release.key_id_for_public_key(public)
        if str(row.get("key_id") or "") != key_id:
            return {"valid": False}
        try:
            valid = bool(_ed25519.verify(public, _message(row), signature))
        except (TypeError, ValueError):
            valid = False
        return {
            "valid": valid,
            "key_id": key_id,
            "public_key": public.hex() if valid else "",
        }

    def status(self) -> Dict[str, Any]:
        state = self._load()
        rows = [self._review_view(row) for row in state["reviews"]]
        key_info = self.key_info()
        return {
            "ok": True,
            "key": key_info,
            "review_count": len(rows),
            "valid_signature_count": sum(1 for row in rows if row.get("signature_valid")),
            "pack_count": len({row.get("pack_hash") for row in rows if row.get("pack_hash")}),
            "reviews": rows,
            "known_key_count": len(state["known_keys"]),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        key = data.get("key") or {}
        lines = [
            "Community Field-Pack Reviews (signed locally)",
            f"Local key: {key.get('key_id') or 'not created'}  Reviews: {data.get('review_count', 0)}  "
            f"Valid signatures: {data.get('valid_signature_count', 0)}",
        ]
        for row in data.get("reviews") or []:
            mark = "valid signature" if row.get("signature_valid") else "INVALID SIGNATURE"
            lines.append(
                f"- {row.get('id')}  {row.get('pack_name')} {row.get('pack_version', '')}  "
                f"{row.get('rating')}/5  {row.get('title')}  by {row.get('reviewer')}  [{mark}]"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "key-create",
            "review-add",
            "review-list",
            "review-show",
            "bundle-export",
            "bundle-import",
            "status",
            "safety",
            "sources",
        ],
        help="key-create, review-add, review-list, review-show, bundle-export, bundle-import, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="pack path or review id")
    parser.add_argument("--pack", default="", help="review-add: field pack folder or zip")
    parser.add_argument("--rating", default="", help="review-add: whole number from 1 to 5")
    parser.add_argument("--title", default="", help="review-add: short review title")
    parser.add_argument("--body", default="", help="review-add: review text")
    parser.add_argument("--reviewer", default="", help="review-add: reviewer label (default: Local reviewer)")
    parser.add_argument("--review", default="", help="review id")
    parser.add_argument("--pack-hash", dest="pack_hash", default="", help="review-list: filter by manifest hash")
    parser.add_argument("--out", default="", help="bundle-export: output JSON file")
    parser.add_argument("--bundle", default="", help="bundle-import: input JSON file")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    board = PackReviewBoard(workspace)
    try:
        if action == "key-create":
            result = board.key_create()
            if as_json:
                print_json(result)
            else:
                print(
                    f"Review key {result['key_id']} is ready."
                    if result.get("created")
                    else f"Review key {result['key_id']} already exists."
                )
                print("Public key: " + result["public_key"])
                print(str(result["note"]))
            return 0
        if action == "review-add":
            result = board.review_add(
                str(getattr(args, "pack", "") or "").strip() or value,
                rating=getattr(args, "rating", ""),
                title=getattr(args, "title", ""),
                body=getattr(args, "body", ""),
                reviewer=getattr(args, "reviewer", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["review"]
                print(
                    f"Signed review {row['id']}  {row['pack_name']}  {row['rating']}/5  "
                    f"{row['title']}  [signature valid]"
                )
                print(result["message"])
            return 0
        if action == "review-list":
            rows = board.review_list(pack_hash=getattr(args, "pack_hash", ""))
            if as_json:
                print_json({"ok": True, "reviews": rows})
            elif not rows:
                print("No signed pack reviews are saved.")
            else:
                for row in rows:
                    mark = "valid signature" if row.get("signature_valid") else "INVALID SIGNATURE"
                    print(
                        f"{row['id']}  {row['pack_name']} {row['pack_version']}  {row['rating']}/5  "
                        f"{row['title']}  by {row['reviewer']}  [{mark}]"
                    )
            return 0
        if action == "review-show":
            ident = str(getattr(args, "review", "") or "").strip() or value
            row = board.review_show(ident)
            if as_json:
                print_json({"ok": True, "review": row})
            else:
                print(f"{row['id']}  {row['pack_name']} {row['pack_version']}  {row['rating']}/5")
                print(f"Reviewer: {row['reviewer']}")
                print(f"Title: {row['title']}")
                if row.get("body"):
                    print(f"Body: {row['body']}")
                print(
                    f"Pack hash: {row['pack_hash']}  Pack signature: {row['pack_signature_status']}"
                )
                print(row["signature_note"])
            return 0
        if action == "bundle-export":
            result = board.bundle_export(str(getattr(args, "out", "") or "").strip() or value)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "bundle-import":
            result = board.bundle_import(str(getattr(args, "bundle", "") or "").strip() or value)
            if as_json:
                print_json(result)
            else:
                print(result["message"])
            return 0
        if action == "status":
            data = board.status()
            if as_json:
                print_json(data)
            else:
                print(board.format_status(data))
            return 0
        if action == "safety":
            block = board.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            rows = board.sources()
            if as_json:
                print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Field-Pack Reviews could not finish", "unknown action", as_json)
        return 2
    except PackReviewError as exc:
        fail("Field-Pack Reviews could not finish", str(exc), as_json, refused=isinstance(exc, PackReviewRefused))
        return 1 if isinstance(exc, PackReviewRefused) else 2
    except (FieldPackError, OSError, ValueError) as exc:
        fail("Field-Pack Reviews could not finish", str(exc), as_json)
        return 2


__all__ = [
    "BUNDLE_FORMAT",
    "BUNDLE_VERSION",
    "KEY_FILENAME",
    "LIMITS",
    "PRIVACY_NOTE",
    "PackReviewBoard",
    "PackReviewError",
    "PackReviewRefused",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "add_arguments",
    "handle_cli",
]
