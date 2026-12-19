#!/usr/bin/env python3
"""Local owner tool for OffGrid hub pairing codes and paired devices.

This script reads and writes the hub's private state directly.  Run it on the
hub machine or phone in Termux; it never prints device tokens or hashes.  The
pairing code is printed once when it is created so the owner can type it on a
LAN client.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from offgrid.hub_access import HubAccessError, HubAccessStore


def _utc(seconds: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(float(seconds)))


def _qr_svg(value: str) -> str:
    from offgrid.phone import qr_svg

    return qr_svg(value)


def _cmd_create(args: argparse.Namespace) -> int:
    store = HubAccessStore(Path(args.root))
    meta = store.create_pairing_code(
        label_hint=args.label or "",
        ttl_seconds=args.ttl,
    )
    qr_file = ""
    if args.qr:
        svg = _qr_svg(meta["code"])
        if args.qr == "-":
            sys.stdout.write(svg + "\n")
            return 0
        target = Path(args.qr).expanduser()
        try:
            from offgrid.private import ensure_private_dir, write_private_text

            ensure_private_dir(target.parent)
            write_private_text(target, svg + "\n")
        except OSError as exc:
            print(f"could not write QR code: {exc}", file=sys.stderr)
            return 2
        qr_file = str(target)
    if args.json:
        payload = dict(meta)
        if qr_file:
            payload["qr_file"] = qr_file
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    print(f"Pairing code: {meta['code']}")
    if meta["label_hint"]:
        print(f"Label hint:   {meta['label_hint']}")
    print(f"Expires in:   {int(meta['expires_in'])} seconds")
    print(f"Expires at:   {_utc(meta['expires_at'])}")
    print("Use this code once on the LAN client. It cannot be used again.")
    if qr_file:
        print(f"QR code saved to: {qr_file}")
    return 0


def _cmd_devices(args: argparse.Namespace) -> int:
    store = HubAccessStore(Path(args.root))
    devices = store.list_devices()
    if args.json:
        print(json.dumps({"devices": devices}, indent=2, sort_keys=True))
        return 0
    if not devices:
        print("No paired devices.")
        return 0
    for device in devices:
        print(
            f"{device['id']}  {device['label']}  "
            f"created {_utc(device['created_at'])}  "
            f"last seen {_utc(device['last_seen_at'])}  "
            f"expires {_utc(device['expires_at'])}"
        )
    return 0


def _cmd_revoke(args: argparse.Namespace) -> int:
    store = HubAccessStore(Path(args.root))
    removed = store.revoke_device(args.device_id)
    if args.json:
        print(json.dumps({"revoked": removed, "device_id": args.device_id}))
    elif removed:
        print(f"Revoked device {args.device_id}.")
    else:
        print(f"No paired device has id {args.device_id}.", file=sys.stderr)
    return 0 if removed else 1


def _cmd_revoke_all(args: argparse.Namespace) -> int:
    store = HubAccessStore(Path(args.root))
    count = store.revoke_all_devices()
    if args.json:
        print(json.dumps({"revoked": count}))
    else:
        print(f"Revoked {count} paired device(s).")
    return 0


def _cmd_clear_codes(args: argparse.Namespace) -> int:
    store = HubAccessStore(Path(args.root))
    count = store.clear_pairing_codes()
    if args.json:
        print(json.dumps({"cleared": count}))
    else:
        print(f"Cleared {count} pending pairing code(s).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="termux_pair.py",
        description="Create pairing codes and manage paired hub devices.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="hub workspace root that contains .offgrid (default: current folder)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="create one short-lived pairing code")
    create.add_argument("--label", default="", help="optional device label hint")
    create.add_argument(
        "--ttl",
        type=float,
        default=None,
        help="code lifetime in seconds (default: 600, maximum: 86400)",
    )
    create.add_argument(
        "--qr",
        metavar="PATH",
        default="",
        help="write a QR SVG to PATH, or use - for stdout",
    )
    create.add_argument("--json", action="store_true", help="machine-readable output")
    create.set_defaults(handler=_cmd_create)

    devices = sub.add_parser("devices", help="list paired devices without tokens")
    devices.add_argument("--json", action="store_true", help="machine-readable output")
    devices.set_defaults(handler=_cmd_devices)

    revoke = sub.add_parser("revoke", help="revoke one paired device by id")
    revoke.add_argument("device_id")
    revoke.add_argument("--json", action="store_true", help="machine-readable output")
    revoke.set_defaults(handler=_cmd_revoke)

    revoke_all = sub.add_parser("revoke-all", help="revoke every paired device")
    revoke_all.add_argument("--json", action="store_true", help="machine-readable output")
    revoke_all.set_defaults(handler=_cmd_revoke_all)

    clear_codes = sub.add_parser("clear-codes", help="remove pending pairing codes")
    clear_codes.add_argument("--json", action="store_true", help="machine-readable output")
    clear_codes.set_defaults(handler=_cmd_clear_codes)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except HubAccessError as exc:
        print(f"pairing failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
