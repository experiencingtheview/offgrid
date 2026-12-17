"""Command line entry point: run, chat, doctor, models, agents, config."""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import socket
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .agents import describe_roster
from .config import CANDIDATE_ENDPOINTS, Config, load_config
from .effort import resolve as resolve_effort
from .hardware import probe, recommend
from .homestead import PROFILE_KEYS
from .scale import adjust as adjust_effort, capacity_for, describe as describe_capacity
from .orchestrator import RunResult, Team
from .providers import LocalProvider, ProviderError, discover, open_provider
from .self_improve import IdleWatcher, ImproveError, ImprovementTerminal, SelfImprover
from .session import SessionLog
from .ui import UI
from .workspace import Workspace

HELP = """\
OffGrid - a free, offline, multi-agent coding team on your own machine.

  offgrid run "add a /health endpoint to app.py"    one-shot team run
  offgrid chat                                      interactive session
  offgrid voice [status|call|log]                   opt-in local wake-word voice call (simulated backend for tests/demos)
  offgrid demo                                      scripted demo, no model needed
  offgrid doctor                                    check the local model setup
  offgrid setup                                     guided first run: model, checks, shortcut
  offgrid models                                    list models on the server
  offgrid agents                                    show the team roster
  offgrid home [status|setup|welcome|menu|guide|pair|camera|record|incidents|pin|clear|unpin|clip|share|sharing|limits|prune|notices|survey|greenhouse]  home screen, guided tour, setup, pairing, camera motion, guides, notices and evidence ledger
  offgrid memory [list|search|add|forget|review|quarantine|scan|research|reject|forgive|rejected] what it remembers
  offgrid library [list|search|verify|index]        offline reference library
  offgrid council [members|ping|ask]                 independent advisors
  offgrid hardware                                   what this machine can do
  offgrid fleet [list|add|remove|ping|scan|serve]    use your other devices' power
  offgrid sync [status|peers|serve|push|pull|run|schedule|export|import]  share accepted learning, reviewed locally
  offgrid hub [status|serve|invite|join|peers|ping|discover|share|ask|inbox|show|answer|share-improve|review|channel|alert|drone|dm|flush]  secure mesh for friends and villages
  offgrid security [review|map|watch|history|plan|encrypt|decrypt|rotate|status|lockdown|unlock|unblock]  reviews, encryption, key rotation and lockdown
  offgrid trust                                     what it promises and what it may do
  offgrid protect [--kit|--check|--restore PATH]    whose side it is on, and a household kit
  offgrid lexicon [--json] [--strict]               the merged meaning vocabulary
  offgrid distribute [--wizard|--build|--list|--to|--check-drive]  build, check or copy a portable app
  offgrid desktop [install|remove|path]              put a shortcut on the desktop
  offgrid improve [terminal|list|propose|show|approve|reject|restore|undo]  gated self-improvement
  offgrid maintain [--once] [--interval SECONDS] [--improve] [--idle-only]  self-debug and housekeeping loop

Offline by default. `--council` consults other models when this one is stuck;
`--council-public` additionally allows keyless public ones, which sends your
question off this machine.

No account, no API key, no internet. Everything runs against a model server on
localhost (llama.cpp, Ollama, LM Studio, vLLM).

Add --speak to run or chat to hear the final response through a voice already
installed on this machine. Linux needs espeak-ng (or espeak/festival); macOS and
Windows use their built-in voices. This reads responses aloud; it does not listen.

`offgrid voice call --enable-voice` opts into a local wake-word voice call. The
simulated backend is deterministic and needs no microphone, so it runs in CI.
Real microphone capture needs local audio hardware and speech-to-text and is not
validated in this build.

The self-improvement workflow is gated: `improve propose` runs the team in a
copy and leaves a request for review. Nothing reaches the live files until
`improve approve ID`; each approval keeps a restorable snapshot, and failed
verification rolls it back. `chat --improve-when-idle` only creates pending
requests while you are away. For a server or a long-running process,
`offgrid maintain` checks its own health, prunes old terminal snapshots, and
can prepare pending requests without a chat session.
"""


# --------------------------------------------------------------------------
# parser
# --------------------------------------------------------------------------
def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--endpoint", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8080/v1")
    parser.add_argument("--model", help="model name to request (default: first the server reports)")
    parser.add_argument("--workspace", default=".", help="project directory to work in (default: .)")
    parser.add_argument("--auto", action="store_true", help="run shell commands without asking (still blocks the dangerous ones)")
    parser.add_argument("--no-shell", action="store_true", help="forbid the agents from running any shell command")
    parser.add_argument("--offline", action="store_true", help="hard offline: refuse network tools and package installs")
    parser.add_argument("--allow-remote", action="store_true", help="allow a model endpoint that is not on localhost")
    parser.add_argument("--parallel", type=int, help="run independent plan steps concurrently (default 1)")
    parser.add_argument(
        "--effort",
        choices=["best", "balanced", "fast"],
        help="how hard to work before answering: best (default) > balanced > fast",
    )
    parser.add_argument("--max-turns", type=int, help="max tool turns per agent (default 12)")
    parser.add_argument("--temperature", type=float, help="sampling temperature (default 0.2)")
    parser.add_argument("--verify", default="", help="command that proves the work (default: auto-detect)")
    parser.add_argument("--no-color", action="store_true", help="plain text output")
    parser.add_argument("-q", "--quiet", action="store_true", help="only errors")
    parser.add_argument("-v", "--verbose", action="store_true", help="show every tool call")
    parser.add_argument("--no-memory", action="store_true", help="do not read or write long-term memory")
    parser.add_argument("--council", action="store_true", help="consult a council of independent models when stuck")
    parser.add_argument(
        "--council-public",
        action="store_true",
        help="also allow keyless PUBLIC council members (your question leaves this machine)",
    )
    parser.add_argument(
        "--council-members",
        default="",
        help="comma list: local, local-model:NAME, pollinations, url:https://host/v1#model",
    )
    parser.add_argument(
        "--no-council-auto",
        action="store_true",
        help="do not consult the council automatically when an agent admits ignorance",
    )
    parser.add_argument("--library-dir", default="", help="offline library folder (default: ./offgrid-library)")
    parser.add_argument(
        "--fleet",
        action="store_true",
        help="also use other devices on this network running `offgrid fleet serve`",
    )
    parser.add_argument(
        "--fleet-exec",
        action="store_true",
        help=(
            "allow agents to run commands on registered peers; each peer must "
            "serve with --allow-exec"
        ),
    )
    parser.add_argument(
        "--no-scale",
        action="store_true",
        help="ignore measured hardware and use the effort profile exactly as written",
    )
    parser.add_argument(
        "--no-review",
        action="store_true",
        help="do not ask about new lessons at the end; they stay pending or quarantined",
    )
    parser.add_argument(
        "--no-security-review",
        action="store_true",
        help="skip the automatic security review of changed files",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="offgrid",
        description=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"offgrid {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    run = subparsers.add_parser("run", help="one-shot team run")
    run.add_argument("task", nargs="+", help="what you want built or fixed")
    run.add_argument("--json", action="store_true", help="machine-readable result on stdout")
    run.add_argument(
        "--speak",
        action="store_true",
        help="read the final response aloud with an offline system voice",
    )
    run.add_argument(
        "--voice",
        default="",
        metavar="NAME",
        help="system voice for --speak (default: the OS voice)",
    )
    add_common(run)

    chat = subparsers.add_parser("chat", help="interactive REPL")
    chat.add_argument(
        "--speak",
        action="store_true",
        help="read each final response aloud with an offline system voice",
    )
    chat.add_argument(
        "--voice",
        default="",
        metavar="NAME",
        help="system voice for --speak (default: the OS voice)",
    )
    chat.add_argument(
        "--no-companion",
        action="store_true",
        help="keep replies plain, without the warm, witty companion style",
    )
    chat.add_argument(
        "--improve-when-idle",
        action="store_true",
        help="after a quiet period, propose an improvement as a pending request (never apply it)",
    )
    chat.add_argument(
        "--idle-minutes",
        type=float,
        default=None,
        metavar="MINUTES",
        help="quiet minutes before the idle self-improvement pass (default: 15)",
    )
    add_common(chat)

    voice = subparsers.add_parser(
        "voice", help="opt-in local wake-word voice call with a deterministic simulated backend"
    )
    voice.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "call", "log"],
        help="status (default), call, or log",
    )
    voice.add_argument(
        "--enable-voice",
        action="store_true",
        help="explicit opt-in for voice mode (off by default)",
    )
    voice.add_argument(
        "--wake-word",
        default="",
        metavar="PHRASE",
        help="configurable wake phrase (default: config wake_word or 'hey offgrid')",
    )
    voice.add_argument(
        "--backend",
        choices=["local", "simulated"],
        default="",
        help=(
            "audio backend: local microphone (needs hardware; not validated) or "
            "simulated (deterministic scripted backend for tests and demos)"
        ),
    )
    voice.add_argument(
        "--script",
        default="",
        metavar="FILE",
        help="simulated backend script: one utterance per line or a JSON list",
    )
    voice.add_argument(
        "--utterance",
        action="append",
        default=[],
        metavar="TEXT",
        help="simulated backend utterance (repeatable)",
    )
    voice.add_argument(
        "--call-turns",
        type=int,
        default=4,
        help="max tasks or commands per voice call (default 4)",
    )
    voice.add_argument(
        "--max-calls",
        type=int,
        default=3,
        help="max calls per run before stopping (default 3)",
    )
    voice.add_argument(
        "--limit", type=int, default=10, help="log: recent calls to show (default 10)"
    )
    voice.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(voice)

    demo = subparsers.add_parser(
        "demo", help="run a scripted end-to-end demo with no model or network"
    )
    demo.add_argument("--no-color", action="store_true", help="plain text output")

    doctor = subparsers.add_parser("doctor", help="check the local environment and model server")
    doctor.add_argument(
        "--sign-key",
        default="",
        metavar="PATH",
        help="key file for verifying a signed backup manifest",
    )
    doctor.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 if the project lexicon has warnings",
    )
    doctor.add_argument(
        "--json",
        action="store_true",
        help="machine-readable report on stdout",
    )
    add_common(doctor)

    setup = subparsers.add_parser(
        "setup", help="guided first run: check the machine, find a model, add a shortcut"
    )
    setup.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    setup.add_argument(
        "--no-input",
        action="store_true",
        help="report only; never ask about the desktop shortcut",
    )
    setup.add_argument(
        "--desktop",
        default="",
        metavar="DIR",
        help="desktop folder for the shortcut the wizard offers",
    )
    add_common(setup)

    models = subparsers.add_parser("models", help="list models on the local server")
    add_common(models)

    agents = subparsers.add_parser("agents", help="show the team roster")
    add_common(agents)

    home = subparsers.add_parser(
        "home", help="simple home screen, menu and place setup for any size"
    )
    home.add_argument(
        "action",
        nargs="?",
        default=None,
        choices=[
            "status",
            "setup",
            "welcome",
            "menu",
            "incidents",
            "record",
            "pin",
            "clear",
            "unpin",
            "clip",
            "share",
            "sharing",
            "limits",
            "prune",
            "notices",
            "guide",
            "survey",
            "greenhouse",
            "pair",
            "camera",
        ],
        help=(
            "status (default), setup, welcome (guided tour), menu, guide [--html], "
            "pair [status|code|devices|revoke|dictation|serve], camera [check|watch], "
            "incidents [ID], record SOURCE KIND [TEXT], pin ID, clear/unpin ID, clip ID PATH, "
            "share ID DEST [--share-opt-in], sharing [on|off|status], limits, prune, "
            "notices [all|ack ID|ack-all], survey READINGS.json [--save] | list, "
            "greenhouse READINGS.json [--limits PATH]"
        ),
    )
    home.add_argument(
        "terms",
        nargs="*",
        help=(
            "record: SOURCE KIND [TEXT]; incidents: [ID]; pin/clear: ID; "
            "clip: ID PATH; share: ID DEST [--share-opt-in]; sharing: on|off|status; "
            "notices: [all|ack ID|ack-all]; survey: READINGS.json | list; "
            "greenhouse: READINGS.json; pair: [status|code NAME|devices|revoke ID|dictation [clear]|serve]; "
            "camera: [check|watch]"
        ),
    )
    home.add_argument("--profile", choices=list(PROFILE_KEYS), help="place type for setup")
    home.add_argument("--name", default="", help="name for this place")
    home.add_argument(
        "--storage-gb", type=int, default=None, help="setup: plan footage cycle limit in GB"
    )
    home.add_argument(
        "--keep-days", type=int, default=None, help="setup: plan days to keep saved event clips"
    )
    home.add_argument(
        "--severity",
        default="info",
        help="record: severity label (default info, e.g. info, warning, emergency)",
    )
    home.add_argument(
        "--clip",
        action="append",
        default=[],
        metavar="PATH",
        help="record: local clip/media file to copy into the ledger (repeatable)",
    )
    home.add_argument(
        "--share-opt-in",
        action="store_true",
        help=(
            "record: mark this incident okay to share; share: mark it okay to "
            "share before exporting (system opt-in and an explicit share still apply)"
        ),
    )
    home.add_argument(
        "--meta",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="record: incident metadata key=value (repeatable)",
    )
    home.add_argument(
        "--at",
        type=float,
        default=None,
        metavar="SECONDS",
        help="record: incident Unix timestamp (default now)",
    )
    home.add_argument(
        "--max-mb",
        type=float,
        default=None,
        metavar="MB",
        help="limits: local clip storage cap in MB (prunes oldest first)",
    )
    home.add_argument(
        "--max-age-days",
        type=float,
        default=None,
        metavar="DAYS",
        help="limits: maximum clip age in days (prunes oldest first)",
    )
    home.add_argument(
        "--limit", type=int, default=20, help="incidents: how many recent incidents to list"
    )
    home.add_argument(
        "--save",
        action="store_true",
        help="survey: save the report to the private local .offgrid/road_survey folder",
    )
    home.add_argument(
        "--html",
        action="store_true",
        help="guide: print the printable HTML quickstart instead of plain text",
    )
    home.add_argument(
        "--limits",
        default="",
        metavar="PATH",
        help="greenhouse: local limits JSON file (defaults are conservative starting advice)",
    )
    home.add_argument(
        "--ttl",
        type=float,
        default=None,
        metavar="SECONDS",
        help="pair code: how long the one-time code stays valid (default 300, max 3600)",
    )
    home.add_argument(
        "--port",
        type=int,
        default=None,
        metavar="N",
        help="pair serve: local port (0 picks a free port; default 8780)",
    )
    home.add_argument(
        "--share-footage",
        action="store_true",
        help=(
            "pair serve: allow paired devices to download incidents that are marked "
            "share-opt-in while system sharing is on (default off)"
        ),
    )
    home.add_argument(
        "--device",
        default="",
        metavar="DEVICE",
        help="camera watch: local camera device (default depends on the OS, e.g. /dev/video0)",
    )
    home.add_argument("--width", type=int, default=640, help="camera watch: frame width (default 640)")
    home.add_argument("--height", type=int, default=480, help="camera watch: frame height (default 480)")
    home.add_argument(
        "--interval", type=float, default=1.0, help="camera watch: seconds between frames (default 1.0)"
    )
    home.add_argument(
        "--seconds",
        type=float,
        default=300.0,
        help="camera watch: total watch time in seconds (default 300, max 86400)",
    )
    home.add_argument(
        "--max-events",
        type=int,
        default=20,
        help="camera watch: stop after this many motion incidents (default 20)",
    )
    home.add_argument(
        "--threshold",
        type=float,
        default=0.02,
        help="camera watch: fraction of changed pixels that counts as motion (default 0.02)",
    )
    home.add_argument(
        "--cooldown",
        type=float,
        default=10.0,
        help="camera watch: seconds to wait after a motion incident (default 10)",
    )
    home.add_argument(
        "--record-seconds",
        type=float,
        default=5.0,
        help="camera watch: clip length in seconds on motion (default 5; 0 records no clip)",
    )
    home.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(home)

    memory = subparsers.add_parser("memory", help="inspect or edit long-term memory")
    memory.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "search",
            "add",
            "forget",
            "stats",
            "review",
            "accept",
            "reject",
            "forgive",
            "edit",
            "rejected",
            "quarantine",
            "scan",
            "research",
        ],
    )
    memory.add_argument("terms", nargs="*")
    memory.add_argument(
        "--dry-run",
        action="store_true",
        help="forgive/forget: preview records without removing them",
    )
    memory.add_argument(
        "--online",
        action="store_true",
        help="research: also query Wikipedia, Crossref and PubMed over HTTPS",
    )
    add_common(memory)

    lexicon = subparsers.add_parser(
        "lexicon", help="show the merged concept vocabulary, its source and warnings"
    )
    lexicon.add_argument("--json", action="store_true", help="machine-readable output")
    lexicon.add_argument(
        "--strict", action="store_true", help="exit 1 if the project lexicon has warnings or conflicts"
    )
    add_common(lexicon)

    library = subparsers.add_parser("library", help="inspect the offline document library")
    library.add_argument(
        "action", nargs="?", default="list", choices=["list", "search", "verify", "index", "guides"]
    )
    library.add_argument("terms", nargs="*")
    library.add_argument(
        "--install",
        action="store_true",
        help="guides: install the bundled OffGrid starter guides into the local library",
    )
    add_common(library)

    council = subparsers.add_parser("council", help="inspect or query the council of advisors")
    council.add_argument("action", nargs="?", default="members", choices=["members", "ping", "ask"])
    council.add_argument("terms", nargs="*")
    add_common(council)

    config = subparsers.add_parser("config", help="print the resolved configuration")
    add_common(config)

    hardware = subparsers.add_parser("hardware", help="what this machine can do, and what it will run")
    hardware.add_argument("--refresh", action="store_true", help="re-measure instead of using the cached result")
    hardware.add_argument("--json", action="store_true", help="machine-readable report")
    add_common(hardware)

    fleet = subparsers.add_parser("fleet", help="borrow computing power from your other devices")
    fleet.add_argument("action", nargs="?", default="list", choices=["list", "add", "remove", "ping", "scan", "serve"])
    fleet.add_argument("terms", nargs="*", help="add/remove: NAME URL [TOKEN]")
    fleet.add_argument("--port", type=int, default=0, help="port to serve on (default 8776)")
    fleet.add_argument("--token", default="", help="shared token for add/scan/serve (serve defaults to a generated one)")
    fleet.add_argument("--yes", action="store_true", help="scan: register every discovered peer without prompting")
    fleet.add_argument(
        "--allow-exec",
        action="store_true",
        help="serve: allow token-authenticated peers to run shell commands here",
    )
    fleet.add_argument(
        "--json",
        action="store_true",
        help="list/ping/scan: machine-readable peers and outcomes",
    )
    add_common(fleet)

    sync = subparsers.add_parser(
        "sync", help="share accepted learning notes with other OffGrid systems"
    )
    sync.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "peers", "serve", "push", "pull", "run", "schedule", "export", "import"],
    )
    sync.add_argument(
        "terms",
        nargs="*",
        help=        "export/import: PATH; peers: add URL [URL ...], list, remove URL [URL ...]",
    )
    sync.add_argument(
        "--peer",
        action="append",
        default=[],
        help="peer URL (repeatable; default: sync_peers in config)",
    )
    sync.add_argument(
        "--token",
        default="",
        help="shared sync token (default: .offgrid/sync-token or OFFGRID_SYNC_TOKEN)",
    )
    sync.add_argument("--port", type=int, default=0, help="serve port (default 8778)")
    sync.add_argument(
        "--host", default="0.0.0.0", help="serve bind address (default 0.0.0.0)"
    )
    sync.add_argument(
        "--allow-http",
        action="store_true",
        help="allow plain HTTP to a non-loopback peer (only on a trusted network)",
    )
    sync.add_argument(
        "--interval",
        type=float,
        default=None,
        metavar="SECONDS",
        help="schedule: seconds between passes (default: sync_interval or 900)",
    )
    sync.add_argument(
        "--once",
        action="store_true",
        help="schedule: run one pass and exit (for cron or a systemd timer)",
    )
    sync.add_argument(
        "--strict",
        action="store_true",
        help="status: exit 1 if any configured peer is invalid",
    )
    sync.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(sync)

    hub = subparsers.add_parser(
        "hub",
        help="secure mesh with friends and villages: learning, help, channels, alerts, drones",
    )
    hub.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "status",
            "serve",
            "invite",
            "join",
            "peers",
            "ping",
            "discover",
            "share",
            "ask",
            "inbox",
            "show",
            "answer",
            "share-improve",
            "review",
            "channel",
            "alert",
            "drone",
            "dm",
            "flush",
        ],
    )
    hub.add_argument(
        "terms",
        nargs="*",
        help=(
            "invite: NAME; join: CODE; peers: remove NAME; ask: QUESTION; "
            "answer: INBOX_ID TEXT; share-improve: REQUEST_ID; review: INBOX_ID approve|reject; "
            "channel: list|create NAME|invite NAME|join CODE|leave NAME|send NAME TEXT|read NAME; "
            "alert: list|send TEXT|ack ID; drone: list|report --drone ID ...; dm: NAME TEXT"
        ),
    )
    hub.add_argument("--name", default="", help="node name friends see (default: hostname)")
    hub.add_argument("--url", default="", help="URL friends use to reach this hub")
    hub.add_argument("--port", type=int, default=0, help="serve port (default 8779)")
    hub.add_argument("--host", default="0.0.0.0", help="serve bind address (default 0.0.0.0)")
    hub.add_argument("--note", default="", help="review: note to send with your verdict")
    hub.add_argument(
        "--mesh",
        action="store_true",
        help="ping: send a mesh envelope instead of calling peers directly",
    )
    hub.add_argument(
        "--all", action="store_true", help="inbox: show up to 500 items instead of 50"
    )
    hub.add_argument(
        "--timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="discover: seconds to wait (default 1.5)",
    )
    hub.add_argument(
        "--allow-http",
        action="store_true",
        help="allow plain HTTP to non-loopback friends (trusted network only)",
    )
    hub.add_argument("--alert", action="store_true", help="channel create: make an alert channel with wardens")
    hub.add_argument(
        "--warden",
        action="append",
        default=[],
        metavar="NODE_ID",
        help="channel create/invite: extra warden node id for an alert channel",
    )
    hub.add_argument("--level", default="", help="alert send: info, warning or emergency (default warning)")
    hub.add_argument("--channel", default="", help="alert/drone: channel name")
    hub.add_argument(
        "--minutes", type=int, default=0, help="alert send: lifetime in minutes (default by level)"
    )
    hub.add_argument("--drone", default="", help="drone report: drone id")
    hub.add_argument(
        "--status",
        default="",
        help="drone report: ok, patrol, low_battery, alert, lost_link, offline",
    )
    hub.add_argument("--battery", type=int, default=None, help="drone report: battery percent 0-100")
    hub.add_argument("--lat", type=float, default=None, help="drone report: latitude -90..90")
    hub.add_argument("--lon", type=float, default=None, help="drone report: longitude -180..180")
    hub.add_argument("--alt", type=float, default=None, help="drone report: altitude in metres")
    hub.add_argument("--limit", type=int, default=50, help="channel read: number of messages")
    hub.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(hub)

    security = subparsers.add_parser(
        "security", help="security reviews, connection map, encryption, key rotation and lockdown"
    )
    security.add_argument(
        "action",
        nargs="?",
        default="review",
        choices=[
            "review",
            "map",
            "watch",
            "history",
            "plan",
            "encrypt",
            "decrypt",
            "rotate",
            "status",
            "lockdown",
            "unlock",
            "unblock",
        ],
    )
    security.add_argument("terms", nargs="*", help="path to encrypt/decrypt, or IP/all for unblock")
    security.add_argument(
        "--reason",
        default="",
        help="rotate/lockdown: short local reason (do not put a secret here)",
    )
    security.add_argument(
        "--backup-key",
        default="",
        metavar="PATH",
        help="rotate: also replace this backup signing key with a new one",
    )
    security.add_argument("--changed", action="store_true", help="review only changed files")
    security.add_argument("--save", action="store_true", help="with watch: accept the current view as the new baseline")
    security.add_argument(
        "--review",
        "--reviews",
        dest="watch_reviews",
        action="store_true",
        help="with watch: re-review the workspace instead of the connection table",
    )
    security.add_argument(
        "--interval",
        type=float,
        default=None,
        help="with watch --review: seconds between workspace reviews (default 300)",
    )
    security.add_argument(
        "--once",
        action="store_true",
        help="with watch --review: run one review and exit",
    )
    security.add_argument(
        "--install-timer",
        action="store_true",
        help="with watch --review: install and enable a systemd user timer",
    )
    security.add_argument(
        "--remove-timer",
        action="store_true",
        help="with watch: disable and remove the workspace's systemd user timer",
    )
    security.add_argument(
        "--install-service",
        action="store_true",
        help="with watch --review: install and start a continuous systemd user service",
    )
    security.add_argument(
        "--remove-service",
        action="store_true",
        help="with watch: disable and remove the workspace's continuous service",
    )
    security.add_argument(
        "--service-file",
        "--write-service",
        dest="service_file",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help=(
            "with watch --review: write a continuous service file (default: "
            "$XDG_CONFIG_HOME/systemd/user) without enabling it"
        ),
    )
    security.add_argument("--json", action="store_true", help="machine-readable output")
    security.add_argument("--out", default="", help="where to restore a decrypted file or folder")
    security.add_argument(
        "--passphrase-env",
        default="",
        help="read the passphrase from this environment variable (never pass it as an argument)",
    )
    add_common(security)

    trust = subparsers.add_parser("trust", help="what this software promises, and what it may do")
    add_common(trust)

    protect = subparsers.add_parser(
        "protect", help="whose side this software is on, and the protections in place"
    )
    protect_mode = protect.add_mutually_exclusive_group()
    protect_mode.add_argument(
        "--kit", action="store_true", help="write a household continuity checklist"
    )
    protect_mode.add_argument(
        "--check",
        action="store_true",
        help=(
            "check continuity readiness: kit, freshness, SHA-256 verified "
            "(and optionally signed) backups, and local model"
        ),
    )
    protect_mode.add_argument(
        "--restore",
        metavar="PATH",
        help="verify a backup directory and restore its kit and model",
    )
    protect.add_argument(
        "--out",
        default="",
        help=(
            "kit path to write, check, use as the backup source, or restore to "
            "(default: .offgrid/continuity.md)"
        ),
    )
    protect.add_argument(
        "--model-out",
        default="",
        metavar="PATH",
        help="with --restore: model destination (default: models/<name>.gguf)",
    )
    protect.add_argument(
        "--force", action="store_true", help="overwrite an existing kit or backup files"
    )
    protect.add_argument(
        "--backup",
        action="append",
        default=[],
        help=(
            "copy the kit and local model with a SHA256SUMS manifest to this existing "
            "off-workspace directory; with --check: verify this backup location instead "
            "(repeatable)"
        ),
    )
    protect.add_argument(
        "--sign-key",
        default="",
        metavar="PATH",
        help=(
            "HMAC-SHA256 key file for signing or verifying a backup manifest; "
            "created with mode 0600 if missing during backup, never during check"
        ),
    )
    protect.add_argument(
        "--max-age-days",
        type=float,
        default=30.0,
        help="with --check: maximum age of the continuity kit in days (default 30)",
    )
    protect.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(protect)

    distribute = subparsers.add_parser(
        "distribute", help="build a portable app, or install it on a mounted device"
    )
    distribute.add_argument(
        "--wizard", action="store_true", help="interactive build and install wizard"
    )
    distribute.add_argument(
        "--build",
        nargs="?",
        const="",
        default=None,
        help=f"build a portable zip and .pyz (default: dist/offgrid-{__version__}-portable.zip)",
    )
    distribute.add_argument("--with-tests", action="store_true", help="include the test suite in the bundle")
    distribute.add_argument(
        "--list",
        dest="list_devices",
        action="store_true",
        help="list mounted directories that may be removable devices",
    )
    distribute.add_argument(
        "--to",
        "--flash",
        dest="to",
        default="",
        help="install a zip, pyz, or full-bundle directory into this mounted device directory (not a raw block device)",
    )
    distribute.add_argument(
        "--bundle",
        default="",
        help="bundle zip, pyz, or full-bundle directory (default: build it, or find dist/)",
    )
    distribute.add_argument("--force", action="store_true", help="replace an existing build or install")
    distribute.add_argument("--yes", action="store_true", help="do not ask before copying to a device")
    distribute.add_argument("--dry-run", action="store_true", help="show what would be copied, without writing")
    distribute.add_argument(
        "--check-drive",
        dest="check_drive",
        default="",
        metavar="PATH",
        help="check a mounted drive before copying: exFAT, free space, model SHA-256",
    )
    distribute.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(distribute)

    desktop = subparsers.add_parser(
        "desktop", help="install, inspect or remove a desktop shortcut"
    )
    desktop.add_argument(
        "action",
        nargs="?",
        default="install",
        choices=["install", "remove", "path"],
    )
    desktop.add_argument(
        "--desktop",
        default="",
        metavar="DIR",
        help="desktop directory (default: the current user's desktop)",
    )
    desktop.add_argument(
        "--root",
        default="",
        metavar="DIR",
        help="OffGrid folder to link to (default: this checkout or installed copy)",
    )
    desktop.add_argument(
        "--force", action="store_true", help="replace or remove an existing shortcut"
    )
    desktop.add_argument("--json", action="store_true", help="machine-readable output")

    maintain = subparsers.add_parser(
        "maintain",
        help="self-debug, housekeeping, and optional gated improvement for a long-running server",
    )
    maintain.add_argument(
        "--once", action="store_true", help="run one pass and exit (for cron or a systemd timer)"
    )
    maintain.add_argument(
        "--interval",
        type=float,
        default=None,
        metavar="SECONDS",
        help="seconds between passes (default: 3600, or maintenance_interval)",
    )
    maintain.add_argument(
        "--improve",
        action="store_true",
        help="also prepare one pending self-improvement request; never apply it",
    )
    maintain.add_argument(
        "--idle-only",
        action="store_true",
        help=(
            "with --improve: prepare an improvement only when local user sessions are "
            "quiet and CPU load is low; health checks and housekeeping still run"
        ),
    )
    maintain.add_argument(
        "--retention-days",
        type=float,
        default=None,
        metavar="DAYS",
        help="prune terminal request snapshots older than this; 0 disables pruning",
    )
    maintain.add_argument(
        "--keep",
        type=int,
        default=None,
        metavar="N",
        help="always keep the newest N terminal requests (default: 20)",
    )
    maintain.add_argument("--json", action="store_true", help="one machine-readable report per pass")
    add_common(maintain)

    improve = subparsers.add_parser(
        "improve", help="propose, approve, or restore a gated self-improvement"
    )
    improve.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["terminal", "list", "pending", "propose", "show", "approve", "reject", "restore", "undo", "history"],
    )
    improve.add_argument("request_id", nargs="?", default="", help="request id")
    improve.add_argument(
        "--task",
        default="",
        help="with propose: an optional focus for the improvement",
    )
    improve.add_argument(
        "--yes", action="store_true", help="approve without the extra confirmation prompt"
    )
    improve.add_argument(
        "--force", action="store_true", help="apply or restore over files changed since the proposal"
    )
    improve.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(improve)

    return parser


def overrides_from(args: argparse.Namespace) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if getattr(args, "endpoint", None):
        out["endpoint"] = args.endpoint
    if getattr(args, "model", None):
        out["model"] = args.model
    if getattr(args, "workspace", None):
        out["workspace"] = args.workspace
    if getattr(args, "auto", False):
        out["command_policy"] = "auto"
    if getattr(args, "no_shell", False):
        out["command_policy"] = "deny"
    if getattr(args, "offline", False):
        out["offline"] = True
        out["network"] = "deny"
    if getattr(args, "allow_remote", False):
        out["allow_remote"] = True
    if getattr(args, "parallel", None) is not None:
        out["parallel"] = max(1, args.parallel)
    if getattr(args, "effort", None):
        out["effort"] = args.effort
    if getattr(args, "max_turns", None) is not None:
        out["max_turns"] = max(1, args.max_turns)
    if getattr(args, "temperature", None) is not None:
        out["temperature"] = args.temperature
    if getattr(args, "verify", ""):
        out["verify_command"] = args.verify
    if getattr(args, "no_color", False):
        out["color"] = False
    if getattr(args, "quiet", False):
        out["verbose"] = 0
    if getattr(args, "verbose", False):
        out["verbose"] = 2
    if getattr(args, "json", False):
        out["color"] = False
        out["verbose"] = 0
    if getattr(args, "no_memory", False):
        out["memory"] = False
    if getattr(args, "speak", False):
        out["speak"] = True
    if getattr(args, "voice", ""):
        out["voice"] = args.voice
    if getattr(args, "wake_word", ""):
        out["wake_word"] = args.wake_word
    if getattr(args, "enable_voice", False):
        out["voice_call"] = True
    if getattr(args, "no_companion", False):
        out["companion"] = False
    if getattr(args, "council", False):
        out["council"] = True
    if getattr(args, "council_public", False):
        out["allow_public_council"] = True
    if getattr(args, "council_members", ""):
        out["council_members"] = tuple(
            part.strip() for part in args.council_members.split(",") if part.strip()
        )
    if getattr(args, "no_council_auto", False):
        out["council_auto"] = False
    if getattr(args, "library_dir", ""):
        out["library_dir"] = args.library_dir
    if getattr(args, "fleet", False):
        out["fleet"] = True
    if getattr(args, "fleet_exec", False):
        out["fleet"] = True
        out["fleet_exec"] = True
    if getattr(args, "no_scale", False):
        out["scale"] = False
    if getattr(args, "no_review", False):
        out["review_lessons"] = False
    if getattr(args, "no_security_review", False):
        out["security_review"] = False
    if getattr(args, "improve_when_idle", False):
        out["self_improve_idle"] = True
    if getattr(args, "idle_minutes", None) is not None:
        out["self_improve_idle_minutes"] = max(0.05, float(args.idle_minutes))
    return out


# --------------------------------------------------------------------------
# setup helpers
# --------------------------------------------------------------------------
def prepare(args: argparse.Namespace) -> tuple:
    workspace_path = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not workspace_path.is_dir():
        raise SystemExit(f"workspace does not exist: {workspace_path}")
    config = load_config(workspace_path, overrides_from(args))
    config.workspace = str(workspace_path)
    ui = UI(config)
    for warning in config.config_warnings:
        ui.startup_warn(warning)
    workspace = Workspace(workspace_path)
    _cycle_existing_ledger(config, workspace)
    return config, ui, workspace


def _no_server_hint(ui: UI) -> None:
    """The three free local servers, and where to read more."""
    ui.info("start one of these, then try again:")
    ui.info("  llama.cpp:  llama-server -m models/model.gguf --port 8080 --jinja")
    ui.info("  ollama:     ollama serve   (then: ollama pull qwen2.5-coder:7b)")
    ui.info("  LM Studio:  start the local server on port 1234")
    ui.info("or run `offgrid doctor` for a full check")


def connect(config: Config, ui: UI, hint: bool = True) -> Optional[LocalProvider]:
    try:
        provider = open_provider(config)
    except ProviderError as exc:
        ui.error(str(exc))
        return None
    ok, message = provider.health()
    if not ok:
        ui.error(message)
        if hint:
            _no_server_hint(ui)
        return None
    ui.info(f"connected: {config.resolved_endpoint()} · model {provider.model}")

    if config.fleet:
        from .fleet import Fleet, FleetProvider

        fleet = Fleet(config).load()
        if not fleet.peers:
            ui.info("fleet is on, but no peers are registered yet")
            ui.info("  on the strong machine:  offgrid fleet serve")
            ui.info("  on this one:            offgrid fleet scan")
        else:
            answering = fleet.available(limit=3)
            if answering:
                ui.info(
                    "fleet: "
                    + ", ".join(f"{peer.name} ({peer.tier or '?'} tier)" for peer in answering)
                )
            else:
                ui.warn("fleet: no peer answered; everything runs on this machine")
        provider = FleetProvider(provider, fleet, config)
    return provider


def offer_setup(
    config: Config, ui: UI, workspace: Workspace
) -> Optional[LocalProvider]:
    """A failed start on a terminal offers the setup check instead of just exiting.

    Only the interactive chat does this. ``offgrid run`` keeps its plain exit
    code, so a script is never asked a question.
    """
    from .setup_wizard import run_wizard

    if not sys.stdin.isatty():
        _no_server_hint(ui)
        return None
    answer = ui.ask("  run the setup check first? [Y/n] ").strip().lower()
    if answer not in ("", "y", "yes"):
        _no_server_hint(ui)
        return None
    run_wizard(config, workspace=Path(workspace.root), interactive=True)
    # A server might have been started while the report was on screen.
    return connect(config, ui, hint=False)


def build_services(config: Config, workspace: Workspace) -> Dict[str, Any]:
    """Memory, offline library and council, shared by every agent in the run."""
    from .council import Council
    from .library import Library
    from .memory import MemoryStore
    from .semantics import load_lexicon

    lexicon = load_lexicon(Path(workspace.root) / config.lexicon_file)
    memory = None
    if config.memory:
        memory = MemoryStore(
            Path(workspace.root) / config.memory_dir / "memory.db",
            lexicon=lexicon,
        )
    library = Library(Path(workspace.root) / config.library_dir, lexicon=lexicon)
    return {"memory": memory, "library": library, "council": Council(config)}


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def _print_lesson(item: Any) -> None:
    """One lesson, with scan flags, cited sources and verification evidence."""
    print("  " + item.line())
    for line in item.evidence_lines():
        print(line)
    for line in getattr(item, "scan_lines", lambda: [])():
        print(line)


def _review_pending(ui: UI, memory: Any, pending: list) -> tuple:
    """One decision per lesson. Nothing is stored as knowledge until accepted."""
    accepted = edited = rejected = 0
    for item in pending:
        print()
        _print_lesson(item)
        choice = ui.ask("  [a]ccept / [e]dit / [r]eject / [s]kip (enter = accept): ").strip().lower()
        if choice in ("", "a", "accept", "y", "yes"):
            memory.accept([item.id])
            accepted += 1
        elif choice in ("e", "edit"):
            replacement = ui.ask("  new wording: ").strip()
            if replacement and memory.edit(item.id, replacement):
                edited += 1
            else:
                ui.warn(f"#{item.id} kept pending as it was")
        elif choice in ("r", "reject", "n", "no"):
            if memory.reject([item.id]):
                rejected += 1
        else:
            ui.info(f"#{item.id} kept pending")
    return accepted, edited, rejected


def review_new_lessons(config: Config, ui: UI, team: Team) -> None:
    """Show what this run learned, before it is allowed to influence the next one."""
    memory = getattr(team, "memory", None)
    if memory is None or not config.memory:
        return
    pending = memory.pending(limit=12)
    quarantined = memory.quarantined(limit=100)
    if pending:
        ui.rule()
        ui.info(f"{len(pending)} new lesson(s) from this run. None of it is used until you accept it.")
        if not config.review_lessons or not sys.stdin.isatty():
            for item in pending:
                _print_lesson(item)
            ui.info("review when you like: offgrid memory review")
        else:
            accepted, edited, rejected = _review_pending(ui, memory, pending)
            ui.ok(f"memory: {accepted} accepted, {edited} edited, {rejected} rejected")
            remaining = len(memory.pending(limit=100))
            if remaining:
                ui.info(f"{remaining} still pending: offgrid memory review")
    if quarantined:
        ui.warn(
            f"{len(quarantined)} lesson(s) are quarantined by the scan: offgrid memory quarantine"
        )


def cmd_run(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    provider = connect(config, ui)
    if provider is None:
        return 2

    task = " ".join(args.task).strip()
    if not task:
        ui.error("empty task")
        return 2

    as_json = bool(getattr(args, "json", False))
    session = SessionLog(workspace.root, config.session_dir)
    team = Team(provider, workspace, config, ui, **build_services(config, workspace))
    if not as_json:
        ui.banner(task, provider.model, config.resolved_endpoint())
        ui.info(f"effort: {team.effort.name} - {team.effort.description}")
        if team.capability is not None and team.capacity is not None:
            ui.info(
                f"this machine: {team.capability.tier}"
                + (f", {team.capability.vram_gb:g} GB VRAM" if team.capability.vram_gb else "")
                + f" - {team.capacity.note}"
            )
    team.session_source = session.session_id
    try:
        result = team.run(task, verify_override=config.verify_command)
    except ProviderError as exc:
        ui.error(str(exc))
        return 2
    except KeyboardInterrupt:
        ui.warn("interrupted")
        return 130

    session.record_run(result)
    if as_json:
        payload = result.as_dict()
        payload["session"] = str(session.path)
        if hasattr(provider, "summary"):
            payload["compute"] = provider.summary()
        print(json.dumps(payload, indent=2))
        return 0 if result.verify_ok is not False else 1

    ui.rule()
    print()
    for line in (result.summary or "").splitlines():
        print("  " + line)
    print()
    ui.speak(result.summary or "")
    if result.changed:
        ui.ok(f"{len(result.changed)} file(s) changed: {', '.join(result.changed[:8])}")
    if result.verify_ok is True:
        ui.ok(f"verified with `{result.verify_command}`")
    elif result.verify_ok is False:
        ui.error(f"verification failed: `{result.verify_command}`")
    else:
        ui.info("not verified: no test command found (pass --verify \"...\")")
    review_new_lessons(config, ui, team)
    for entry in result.council:
        first = str(entry.get("answer") or "").strip().splitlines()
        detail = next((line for line in first if line and not line.startswith("COUNCIL")), "")
        ui.info(f"council for {entry.get('agent')} ({', '.join(entry.get('members') or []) or 'no member'}): {detail[:140]}")
    for line in result.disclosures:
        ui.info(line)
    if hasattr(provider, "summary"):
        compute = provider.summary()
        if compute:
            ui.stats(compute)
    ui.stats(result.stats.summary() if result.stats else "")
    ui.stats(f"session log: {session.path}")
    return 0 if result.verify_ok is not False else 1


def cmd_improve(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    action = (getattr(args, "action", "list") or "list").lower()
    request_id = str(getattr(args, "request_id", "") or "").strip()
    as_json = bool(getattr(args, "json", False))
    improver = SelfImprover(workspace, config, None, ui)

    try:
        if action == "terminal":
            if as_json:
                ui.error("the interactive self-improvement terminal does not support --json")
                return 2
            provider = connect(config, ui)
            if provider is None:
                return 2
            improver.provider = provider
            return ImprovementTerminal(improver, ui).run()

        if action == "propose":
            provider = connect(config, ui)
            if provider is None:
                return 2
            improver.provider = provider
            request = improver.propose(
                hint=str(getattr(args, "task", "") or ""), source="manual"
            )
            if as_json:
                print(json.dumps({"request": request.data}, indent=2))
            else:
                print(SelfImprover.describe(request, include_diff=False))
                print()
                ui.info(f"review the diff: offgrid improve show {request.id}")
                ui.info(f"approve it:     offgrid improve approve {request.id}")
                ui.info(f"reject it:      offgrid improve reject {request.id}")
            return 0

        if action in ("list", "pending", "history"):
            requests = improver.all_requests()
            if action in ("list", "pending"):
                waiting = [item for item in requests if item.state == "pending"]
            else:
                waiting = []
            recent = [item for item in requests if item.state != "pending"]
            if action == "pending":
                recent = []
            if as_json:
                print(
                    json.dumps(
                        {
                            "pending": [item.data for item in waiting],
                            "requests": [item.data for item in recent[:25]],
                        },
                        indent=2,
                    )
                )
                return 0
            if not waiting and not recent:
                ui.info("no self-improvement requests yet")
                ui.info("create one: offgrid improve propose")
                return 0
            if waiting:
                print()
                print(ui.paint("  waiting for your approval", "\033[1m"))
                for item in waiting:
                    print(
                        f"  {item.id}  {str(item.data.get('summary') or '(no summary)').strip()[:120]}"
                    )
            if recent:
                print()
                print(ui.paint("  recent requests", "\033[1m"))
                for item in recent[:25]:
                    print(f"  {item.id}  [{item.state}]  {_request_files(item)}")
            if waiting:
                print()
                ui.info(f"review one: offgrid improve show {waiting[0].id}")
            return 0

        if action == "show":
            request = improver.get(request_id)
            from .hub import peer_reviews, printable as hub_printable

            reviews = peer_reviews(config, request.id)
            if as_json:
                payload = dict(request.data)
                if reviews:
                    payload["hub_reviews"] = reviews
                print(json.dumps(payload, indent=2))
            else:
                print(SelfImprover.describe(request))
                if reviews:
                    print()
                    print("  friend reviews (advisory; nothing was applied)")
                    for review in reviews:
                        note = hub_printable(review.get("note"), 300)
                        line = (
                            f"  {hub_printable(review.get('from'), 48)}: "
                            f"{review.get('verdict')}"
                        )
                        if note:
                            line += f" - {note}"
                        print(line)
            return 0

        if action == "reject":
            request = improver.reject(request_id)
            if as_json:
                print(json.dumps({"request": request.data}, indent=2))
            else:
                ui.ok(f"rejected {request.id}; the live workspace was not changed")
            return 0

        if action == "approve":
            request = improver.get(request_id)
            if not as_json:
                print(SelfImprover.describe(request))
            if not getattr(args, "yes", False):
                if not sys.stdin.isatty():
                    ui.error("refusing to apply without confirmation; pass --yes")
                    return 2
                print()
                answer = input("  type 'approve' to apply this request: ").strip().lower()
                if answer != "approve":
                    ui.info("cancelled; the live workspace was not changed")
                    return 0
            request = improver.approve(request_id, force=bool(getattr(args, "force", False)))
            if as_json:
                print(json.dumps({"request": request.data}, indent=2))
            elif request.state == "applied":
                ui.ok(
                    f"applied {request.id}; request files are snapshotted and can be restored with"
                    f" offgrid improve restore {request.id}"
                )
                if request.data.get("verify_ok") is True:
                    ui.ok("verification passed")
                else:
                    ui.warn("the change is applied but was not verified")
            else:
                ui.error(f"{request.id} was rolled back: {request.data.get('failure') or 'verification failed'}")
            return 0 if request.state == "applied" else 1

        if action in ("restore", "undo"):
            if action == "undo":
                request = improver.latest_applied()
                if request is None:
                    raise ImproveError("there is no applied self-improvement request to undo")
            else:
                request = improver.get(request_id)
            if not as_json:
                print(SelfImprover.describe(request, include_diff=False))
            request = improver.restore(request.id, force=bool(getattr(args, "force", False)))
            if as_json:
                print(json.dumps({"request": request.data}, indent=2))
            else:
                ui.ok(f"restored {request.id} to its pre-approval version")
            return 0

        raise ImproveError(f"unknown improve action: {action}")
    except ProviderError as exc:
        ui.error(str(exc))
        return 2
    except ImproveError as exc:
        ui.error(str(exc))
        return 1
    except KeyboardInterrupt:
        ui.warn("interrupted")
        return 130
    except OSError as exc:
        ui.error(str(exc))
        return 1


def cmd_maintain(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .maintenance import MaintenanceLoop, Maintainer

    interval = (
        config.maintenance_interval
        if getattr(args, "interval", None) is None
        else args.interval
    )
    if interval <= 0:
        ui.error("--interval must be greater than zero")
        return 2
    retention = (
        config.self_improve_retention_days
        if getattr(args, "retention_days", None) is None
        else args.retention_days
    )
    if retention < 0:
        ui.error("--retention-days cannot be negative")
        return 2
    keep = config.self_improve_keep if getattr(args, "keep", None) is None else args.keep
    if keep < 0:
        ui.error("--keep cannot be negative")
        return 2

    provider = None
    provider_error = ""
    try:
        provider = open_provider(config)
    except ProviderError as exc:
        provider_error = str(exc)

    improver = SelfImprover(workspace, config, provider, ui)
    maintainer = Maintainer(
        workspace,
        config,
        improver,
        provider=provider,
        provider_error=provider_error,
        ui=ui,
        retention_days=retention,
        keep=keep,
        idle_only=bool(getattr(args, "idle_only", False)),
    )
    loop = MaintenanceLoop(
        maintainer,
        interval=interval,
        improve=bool(getattr(args, "improve", False) or config.maintenance_improve),
        as_json=bool(getattr(args, "json", False)),
        ui=ui,
    )
    if getattr(args, "once", False):
        report = loop.run_once()
        return 0 if report.healthy else 1
    return loop.run_forever()


def _request_files(request) -> str:
    files = [str(item.get("path") or "") for item in (request.data.get("files") or [])]
    return ", ".join(files[:5]) or "no files"


def cmd_chat(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    provider = connect(config, ui, hint=False)
    if provider is None:
        provider = offer_setup(config, ui, workspace)
    if provider is None:
        return 2
    session = SessionLog(workspace.root, config.session_dir)
    team = Team(provider, workspace, config, ui, **build_services(config, workspace))
    team.session_source = session.session_id
    team.companion = bool(getattr(config, "companion", True))
    improver = SelfImprover(workspace, config, provider, ui)
    watcher = None
    if config.self_improve_idle:
        def _notify_idle(request) -> None:
            if config.verbose >= 1:
                print(
                    f"\n  self-improvement request {request.id} is waiting; "
                    f"review it with `offgrid improve show {request.id}`.\n",
                    flush=True,
                )

        watcher = IdleWatcher(
            improver,
            config.self_improve_idle_minutes,
            notify=_notify_idle,
        )
        watcher.start()
        ui.info(
            f"self-improvement: after {config.self_improve_idle_minutes:g} quiet minutes, "
            "a pending request may be prepared; it will never apply without your approval"
        )
    ui.info(
        f"effort: {team.effort.name}"
        + (
            f" | machine: {team.capacity.name} ({team.capability.tier})"
            if team.capacity is not None and team.capability is not None
            else ""
        )
    )
    if config.memory:
        remembered = team.memory.stats()["total"] if team.memory else 0
        if remembered:
            ui.info(f"carrying {remembered} remembered note(s) from earlier sessions")

    ui.rule()
    ui.info("describe what you want. /help for commands, /quit to leave.")
    ui.rule()
    while True:
        try:
            line = ui.ask(ui.paint("you> ", "\033[1m", "\033[36m"))
        except (EOFError, KeyboardInterrupt):
            print()
            if watcher:
                watcher.stop()
            break
        task = line.strip()
        if watcher:
            watcher.touch()
        if not task:
            continue
        if task.startswith("/"):
            command, _, rest = task[1:].partition(" ")
            if command in ("quit", "exit", "q"):
                if watcher:
                    watcher.stop()
                break
            if command == "help":
                ui.info("/diff           show what changed in this session")
                ui.info("/files          list files changed")
                ui.info("/verify [cmd]   run the verification command")
                ui.info("/agents         show the team")
                ui.info("/memory [q]     what the agent remembers")
                ui.info("/library        offline library contents")
                ui.info("/improve        pending self-improvement requests")
                ui.info("/status         model, endpoint, settings")
                ui.info("/quit           leave")
                continue
            if command == "diff":
                diff = workspace.diff()
                print(diff or "(no changes yet)")
                continue
            if command == "files":
                print("\n".join(workspace.changed_files()) or "(no changes yet)")
                continue
            if command == "memory":
                if team.memory is None:
                    ui.info("memory is off")
                else:
                    items = team.memory.recall(rest.strip(), limit=15) if rest.strip() else team.memory.all(limit=15)
                    print("\n".join(item.line() for item in items) or "(nothing remembered yet)")
                continue
            if command == "library":
                stats = team.library.stats() if team.library else {"files": 0, "categories": {}}
                ui.info(f"{stats['files']} document(s): {stats['categories'] or 'none'}")
                ui.info("fill it with: python3 scripts/fetch_library.py --get survival coding")
                continue
            if command == "improve":
                pending = improver.pending()
                if not pending:
                    ui.info("no self-improvement request is waiting for approval")
                    ui.info("create one: offgrid improve propose")
                else:
                    for item in pending:
                        print(
                            f"  {item.id}  {str(item.data.get('summary') or '(no summary)').strip()[:120]}"
                        )
                    ui.info(f"review/approve outside chat: offgrid improve show {pending[0].id}")
                continue
            if command == "verify":
                if rest.strip():
                    config.verify_command = rest.strip()
                command_text = config.verify_command or team.detect_verify_command()
                ok, output = team.verify(command_text)
                ui.info(output[:2000] if output else "nothing to verify")
                continue
            if command == "agents":
                print(describe_roster())
                continue
            if command == "status":
                print(config.describe())
                continue
            ui.warn(f"unknown command /{command}")
            continue

        with (watcher.busy() if watcher else nullcontext()):
            try:
                result = team.run(task, verify_override=config.verify_command)
            except ProviderError as exc:
                ui.error(str(exc))
                continue
            except KeyboardInterrupt:
                ui.warn("interrupted; workspace changes are kept")
                continue
            session.record_run(result)
            ui.rule()
            for line_text in (result.summary or "").splitlines():
                print("  " + line_text)
            if result.changed:
                ui.info("changed: " + ", ".join(result.changed[:8]))
            ui.speak(result.summary or "")
            for line in result.disclosures:
                ui.info(line)
            review_new_lessons(config, ui, team)
            ui.rule()

    if watcher:
        watcher.stop()
    ui.info(f"session log: {session.path}")
    return 0


def cmd_voice(args: argparse.Namespace) -> int:
    from .voice_call import (
        DEFAULT_WAKE_WORD,
        HARDWARE_NOTE,
        SIMULATED_NOTE,
        VOICE_CALL_NOTE,
        LocalMicrophoneBackend,
        SimulatedAudioBackend,
        VoiceCallError,
        VoiceCallLog,
        VoiceCallSession,
        VoiceOptInError,
        load_simulated_script,
        normalise_wake_word,
        voice_call_status,
    )

    config, ui, workspace = prepare(args)
    action = (getattr(args, "action", "status") or "status").lower()
    as_json = bool(getattr(args, "json", False))

    def clean(value: Any, limit: int = 240) -> str:
        text = "".join(
            ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in str(value or "")
        )
        return " ".join(text.split())[:limit]

    if action == "status":
        status = voice_call_status(config)
        if as_json:
            print(
                json.dumps(
                    {"action": "voice", "subaction": "status", **status}, indent=2
                )
            )
            return 0
        state = "on (opted in)" if status["enabled"] else "off (opt-in)"
        print("Local wake-word voice call:")
        print(f"  voice mode: {state}")
        print(f"  wake word:  \"{status['wake_word']}\"")
        print(
            "  simulated backend: ready for tests and demos (deterministic, no microphone)"
        )
        print("  real microphone:   not available in this build; needs microphone hardware,")
        print("                     a local speech-to-text engine and validation on real hardware")
        mic = status["backends"]["local_microphone"]
        if mic.get("tools_found"):
            print("  local tools found: " + ", ".join(mic["tools_found"]))
        print(
            f"  recorded calls: {status['recorded_calls']}  |  log: {status['log_path']}"
        )
        print(
            "  turn voice on: offgrid voice call --enable-voice --backend simulated --script FILE"
        )
        print("  " + VOICE_CALL_NOTE)
        return 0

    if action == "log":
        log = VoiceCallLog(config)
        try:
            limit = max(1, min(int(getattr(args, "limit", 10) or 10), 500))
        except (TypeError, ValueError):
            limit = 10
        calls = log.read(limit=limit)
        if as_json:
            print(
                json.dumps(
                    {
                        "action": "voice",
                        "subaction": "log",
                        "calls": calls,
                        "count": len(calls),
                        "log_path": str(log.path),
                    },
                    indent=2,
                )
            )
            return 0
        if not calls:
            ui.info("no voice calls recorded yet")
            return 0
        print("Recent local voice calls (newest last; stored privately on this machine):")
        for call in calls:
            exchanges = call.get("exchanges") or []
            print(
                f"  {clean(call.get('id'), 80)}  {clean(call.get('started_iso'), 40)}  "
                f"backend={clean(call.get('backend'), 40)}  "
                f"wake=\"{clean(call.get('wake_word'), 60)}\"  "
                f"exchanges={len(exchanges)}  end={clean(call.get('end_reason'), 40)}"
            )
            for exchange in exchanges:
                print(
                    f"    [{clean(exchange.get('kind'), 20)}] "
                    f"task: {clean(exchange.get('task'), 240)}"
                )
                print(f"      reply: {clean(exchange.get('reply'), 400)}")
                if exchange.get("error"):
                    print(f"      error: {clean(exchange.get('error'), 240)}")
        return 0

    if action == "call":
        if not config.voice_call:
            message = (
                "voice mode is off; enable it with --enable-voice, set voice_call: true "
                "in config, or set OFFGRID_VOICE_CALL=1"
            )
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "enabled": False,
                            "error": message,
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(message)
            return 2
        try:
            wake_word = normalise_wake_word(
                getattr(config, "wake_word", "") or DEFAULT_WAKE_WORD
            )
        except VoiceCallError as exc:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "error": str(exc),
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(f"voice: {exc}")
            return 2
        backend_name = str(getattr(args, "backend", "") or "").lower()
        utterance_cli = [str(item) for item in (getattr(args, "utterance", []) or [])]
        script_file = str(getattr(args, "script", "") or "").strip()
        if not backend_name:
            backend_name = "simulated" if (utterance_cli or script_file) else "local"
        try:
            if backend_name == "simulated":
                script: List[Any] = []
                if script_file:
                    script.extend(load_simulated_script(script_file))
                script.extend(utterance_cli)
                if not script:
                    raise VoiceCallError(
                        "simulated backend needs --script FILE or at least one --utterance TEXT"
                    )
                backend = SimulatedAudioBackend(script)
            else:
                backend = LocalMicrophoneBackend()
        except VoiceCallError as exc:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "error": str(exc),
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(f"voice: {exc}")
            return 2

        state: Dict[str, Any] = {"team": None, "provider": None, "session": None}

        def handle(task: str) -> Dict[str, Any]:
            if state["team"] is None:
                provider = connect(config, ui)
                if provider is None:
                    raise VoiceCallError(
                        "no local model is available for that task; start your model "
                        "server or run `offgrid doctor`"
                    )
                session = SessionLog(workspace.root, config.session_dir)
                team = Team(
                    provider,
                    workspace,
                    config,
                    ui,
                    **build_services(config, workspace),
                )
                team.session_source = session.session_id
                team.companion = bool(getattr(config, "companion", True))
                state.update(team=team, provider=provider, session=session)
            try:
                result = state["team"].run(task, verify_override=config.verify_command)
            except ProviderError as exc:
                raise VoiceCallError(str(exc)) from exc
            state["session"].record_run(result)
            reply = (result.summary or "").strip() or (
                "The task finished, but there is no summary."
            )
            return {
                "reply": reply,
                "changed": list(result.changed or []),
                "verify_ok": result.verify_ok,
                "verify_command": getattr(result, "verify_command", "") or "",
            }

        try:
            call_session = VoiceCallSession(
                config,
                workspace,
                backend,
                handle,
                wake_word=wake_word,
                max_turns=int(getattr(args, "call_turns", 4) or 4),
                max_calls=int(getattr(args, "max_calls", 3) or 3),
            )
        except VoiceCallError as exc:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "error": str(exc),
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(f"voice: {exc}")
            return 2
        if not as_json:
            print(
                f"voice call: backend={backend.name}  wake word=\"{call_session.wake_word}\""
            )
            print("  " + (SIMULATED_NOTE if backend.name == "simulated" else HARDWARE_NOTE))
            ui.info("voice mode is local only; no cloud audio, account or telemetry")
            ui.info("tasks follow the normal agent command policy; press Ctrl-C to stop")
        try:
            summary = call_session.run()
        except VoiceOptInError as exc:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "enabled": False,
                            "error": str(exc),
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(str(exc))
            return 2
        except VoiceCallError as exc:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "voice",
                            "subaction": "call",
                            "error": str(exc),
                        },
                        indent=2,
                    )
                )
            else:
                ui.error(f"voice: {exc}")
            return 1
        except KeyboardInterrupt:
            if not as_json:
                print()
                ui.info("voice call stopped")
            return 130
        if as_json:
            print(
                json.dumps(
                    {"action": "voice", "subaction": "call", **summary}, indent=2
                )
            )
        else:
            if summary.get("backend_error"):
                ui.error(summary["backend_error"])
            print(
                f"  heard {summary['utterances_heard']} utterance(s), ignored "
                f"{summary['wake_ignored']} without the wake word"
            )
            print(
                f"  {summary['call_count']} call(s), {summary['exchange_count']} "
                f"exchange(s), {summary['error_count']} error(s); stop: {summary['stop_reason']}"
            )
            for call in summary.get("calls") or []:
                print(
                    f"  [{clean(call.get('id'), 80)}] wake: "
                    f"\"{clean(call.get('wake_utterance'), 120)}\"  end: {clean(call.get('end_reason'), 40)}"
                )
                for exchange in call.get("exchanges") or []:
                    print(f"    you:     {clean(exchange.get('task'), 240)}")
                    print(f"    offgrid: {clean(exchange.get('reply'), 500)}")
                    result = exchange.get("result") or {}
                    if result.get("changed"):
                        print(
                            "    changed: "
                            + ", ".join(
                                clean(item, 120) for item in result["changed"][:8]
                            )
                        )
                    if exchange.get("error"):
                        print(f"    error:   {clean(exchange['error'], 240)}")
            if summary.get("log_written"):
                ui.ok(f"recorded: {summary['log_path']}")
            elif summary.get("log_error"):
                ui.error(f"could not record the call log: {summary['log_error']}")
        if (
            summary.get("backend_error")
            or summary.get("log_error")
            or summary.get("error_count")
        ):
            return 1
        return 0

    ui.error("usage: offgrid voice [status|call|log]")
    return 2


def _print_readiness(report: Any, ui: UI, heading: str = "") -> None:
    """Print the continuity checks used by both doctor and protect --check."""
    if heading:
        print()
        print(f"  {heading}")
    else:
        print()
    for check in report.checks:
        mark = "ok  " if check.ok else "FAIL"
        print(f"  {mark} {check.name}: {check.detail}")
        if not check.ok and check.fix:
            print(f"       fix: {check.fix}")
    print()
    if report.ready:
        ui.ok("ready for a continuity handoff")
    else:
        ui.warn("not ready; fix the failed check(s) above")


def cmd_doctor(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    as_json = bool(getattr(args, "json", False))
    git_repo = (workspace.root / ".git").exists()
    capability = probe(config.workspace)
    runs = recommend(capability)
    effort = resolve_effort(config)
    capacity = capacity_for(capability) if config.scale else None
    if capacity is not None:
        effort = adjust_effort(effort, capacity)
    from .fleet import Fleet

    fleet = Fleet(config).load()
    live = fleet.available(limit=9, timeout=1) if fleet.peers else []
    found = discover(config)
    endpoint_answering = bool(
        config.endpoint and any(endpoint == config.endpoint for endpoint, _ in found)
    )
    workspace_config = (workspace.root / ".offgrid.json").is_file()
    from .semantics import load_lexicon

    lexicon_path = Path(workspace.root) / config.lexicon_file
    lexicon = load_lexicon(lexicon_path)
    strict = bool(getattr(args, "strict", False))
    strict_failed = strict and bool(lexicon.warnings)
    from . import primary as primary_module

    signing_key_path = (
        Path(args.sign_key).expanduser() if getattr(args, "sign_key", "") else None
    )
    readiness = primary_module.readiness(
        config, workspace.root, signing_key_path=signing_key_path
    )
    exit_code = 0 if found or config.endpoint else 1
    if strict_failed:
        exit_code = 1

    if as_json:
        payload = {
            "version": __version__,
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "workspace": str(workspace.root),
            "git": git_repo,
            "config": {
                "endpoint": config.resolved_endpoint(),
                "model": config.model,
                "parallel": config.parallel,
                "max_turns": config.max_turns,
                "temperature": config.temperature,
                "command_policy": config.command_policy,
                "network": config.network,
                "offline": config.offline,
                "allow_remote": config.allow_remote,
                "effort": config.effort,
                "memory": config.memory,
                "scale": config.scale,
                "fleet": config.fleet,
                "council": config.council,
            },
            "hardware": capability.as_dict(),
            "runs": runs,
            "capacity": capacity.as_dict() if capacity is not None else None,
            "effort": effort.as_dict(),
            "fleet": {
                "configured": len(fleet.peers),
                "answering": len(live),
                "peers": [
                    {
                        "name": peer.name,
                        "url": peer.url,
                        "tier": peer.tier,
                        "reachable": peer.healthy,
                    }
                    for peer in fleet.peers
                ],
            },
            "servers": [
                {"endpoint": endpoint, "models": list(names)}
                for endpoint, names in found
            ],
            "configured_endpoint": config.endpoint,
            "configured_endpoint_answering": endpoint_answering,
            "workspace_config": workspace_config,
            "lexicon": {
                "path": str(lexicon_path),
                "source": lexicon.source,
                "found": lexicon_path.is_file(),
                "warnings": list(lexicon.warnings),
                "strict": strict,
                "strict_failed": strict_failed,
            },
            "lexicon_warnings": list(lexicon.warnings),
            "strict": strict,
            "strict_failed": strict_failed,
            "continuity": readiness.as_dict(),
            "exit_code": exit_code,
        }
        print(json.dumps(payload, indent=2))
        return exit_code

    print()
    print(ui.paint(f"  OffGrid {__version__} doctor", "\033[1m"))
    print()
    print(f"  python      {sys.version.split()[0]}")
    print(f"  platform    {sys.platform}")
    print(f"  workspace   {workspace.root}")
    print(f"  git         {'yes' if git_repo else 'no'}")
    print(f"  config      {config.describe()}")
    print(f"  hardware    {capability.tier}, {capability.cpu_count} cores, {capability.ram_gb:g} GB RAM, "
          + (", ".join(capability.accelerators) or "no GPU"))
    print(f"  runs        {runs}")
    if capacity is not None:
        print(f"  capacity    {describe_capacity(capacity, effort)}")
    print(f"  effort      {effort.name}: {effort.description}")
    if not fleet.peers:
        print("  fleet       off, no peers registered")
    else:
        print(f"  fleet       {len(live)}/{len(fleet.peers)} peer(s) answering: "
              + (", ".join(f"{peer.name} ({peer.tier or '?'})" for peer in live) or "none right now"))
    print()

    print("  scanning localhost for model servers...")
    if not found:
        ui.warn("no local model server found")
        ui.info("install one (all free):")
        ui.info("  Ollama            https://ollama.com/download  ->  ollama pull qwen2.5-coder:7b")
        ui.info("  llama.cpp         build it, then: llama-server -m model.gguf --port 8080 --jinja")
        ui.info("  LM Studio         https://lmstudio.ai")
        ui.info("or run: python3 scripts/setup_usb.py --dry-run")
    else:
        for endpoint, names in found:
            ui.ok(f"{endpoint}  models: {', '.join(names[:6]) or '(none)'}")

    if config.endpoint and not endpoint_answering:
        ui.warn(f"configured endpoint {config.endpoint} is not answering")

    print()
    print("  checks")
    if workspace_config:
        ui.ok("workspace config found")
    else:
        ui.info("no .offgrid.json in the workspace (optional)")
    if config.command_policy == "deny":
        ui.info("shell access disabled by configuration")
    if lexicon.warnings:
        ui.warn(f"project lexicon: {len(lexicon.warnings)} warning(s)")
        for warning in lexicon.warnings:
            ui.info(warning)
        ui.info("recommended: offgrid lexicon --strict")
    elif lexicon.source:
        ui.ok("project lexicon: no warnings")
    else:
        ui.info("no project lexicon in the workspace (optional)")

    _print_readiness(readiness, ui, heading="continuity")
    print()
    if strict_failed:
        ui.warn("strict mode: project lexicon warnings are a failure")
    return exit_code


def cmd_setup(args: argparse.Namespace) -> int:
    from .setup_wizard import run_wizard

    config, _ui, workspace = prepare(args)
    return run_wizard(
        config,
        workspace=workspace.root,
        desktop_dir=(
            Path(args.desktop).expanduser() if getattr(args, "desktop", "") else None
        ),
        as_json=bool(getattr(args, "json", False)),
        interactive=False if getattr(args, "no_input", False) else None,
    )


def cmd_models(args: argparse.Namespace) -> int:
    config, ui, _workspace = prepare(args)
    provider = connect(config, ui)
    if provider is None:
        return 2
    try:
        names = provider.models()
    except ProviderError as exc:
        ui.error(str(exc))
        return 2
    if not names:
        ui.warn("server reported no models")
        return 1
    for name in names:
        marker = "*" if name == provider.model else " "
        print(f" {marker} {name}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo

    return run_demo(color=not bool(getattr(args, "no_color", False)))


def cmd_agents(args: argparse.Namespace) -> int:
    print()
    print("  the team (each one is a separate prompt, tool set and turn budget)")
    print(describe_roster())
    print()
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    config, _ui, _workspace = prepare(args)
    print(json.dumps(config.redacted_dict(), indent=2))
    return 0


from .home_cli import (
    _cycle_existing_ledger,
    _evidence_defaults,
    _home_dashboard_lines,
    _home_evidence_command,
    _home_incident_lines,
    _home_menu,
    _home_plan_path,
    _home_setup_plan,
    _home_snapshot,
    _open_ledger,
    cmd_home,
)


def _memory_scan_items(ui: UI, store: Any, items: list) -> tuple:
    """Rescan selected pending or quarantined lessons against accepted memory."""
    from .lesson_scan import MAX_PENDING, LessonScanner, VERDICT_CLEAN

    scanner = LessonScanner(store)
    pending_count = int(store.stats().get("pending", 0))
    clean = flagged = 0
    for item in items:
        result = scanner.scan(
            item.text,
            kind=item.kind,
            source=item.source,
            confidence=item.confidence,
            verify_command=item.verify_command,
            verify_output=item.verify_output,
            ignore_id=item.id,
        )
        flags = result.flag_dicts()
        summary = result.summary
        target = "pending" if result.verdict == VERDICT_CLEAN else "quarantined"
        if target == "pending" and item.status == "quarantined":
            if pending_count >= MAX_PENDING:
                target = "quarantined"
                flags.append(
                    {
                        "code": "queue_full",
                        "severity": "warning",
                        "message": "pending review queue is full; accept or reject older lessons first",
                    }
                )
                summary = "quarantined: pending review queue is full"
            else:
                pending_count += 1
        elif target == "quarantined" and item.status == "pending":
            pending_count = max(0, pending_count - 1)
        store.update_scan(
            item.id,
            status=target,
            verdict=result.verdict,
            scan_flags=flags,
            scan_summary=summary,
            scanned_at=time.time(),
        )
        if result.verdict == VERDICT_CLEAN:
            clean += 1
        else:
            flagged += 1
        print(f"  #{item.id}  {result.verdict}  {summary}")
    return clean, flagged


def _memory_research_items(
    config: Config,
    ui: UI,
    workspace: Any,
    store: Any,
    items: list,
    online: bool,
) -> int:
    """Attach verifiable-source citations to the selected lessons."""
    from .lesson_research import LessonResearcher
    from .library import Library
    from .semantics import load_lexicon

    lexicon = load_lexicon(Path(workspace.root) / config.lexicon_file)
    library = Library(Path(workspace.root) / config.library_dir, lexicon=lexicon)
    researcher = LessonResearcher(library=library, online=online)
    added_total = 0
    for item in items:
        result = researcher.research(item.text, kind=item.kind)
        print(f"  #{item.id}  {item.kind}: {str(item.text)[:200]}")
        if result.queries:
            print("    query: " + ", ".join(result.queries))
        for line in result.lines():
            print("    " + line)
        merged = list(item.scan_sources)
        seen = {
            str(
                citation.get("identifier")
                or citation.get("url")
                or citation.get("title")
                or ""
            ).lower()
            for citation in merged
            if isinstance(citation, dict)
        }
        added = 0
        for citation in result.citations:
            if len(merged) >= 12:
                break
            data = citation.as_dict()
            key = str(
                data.get("identifier") or data.get("url") or data.get("title") or ""
            ).lower()
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            merged.append(data)
            added += 1
        added_total += added
        scope = "online sources" if online else "offline library only"
        if result.citations:
            summary = (
                f"researched ({scope}): {len(result.citations)} source(s) attached; "
                "still needs human review"
            )
        else:
            summary = f"researched ({scope}): no matching sources found"
        store.update_scan(
            item.id,
            verdict=item.verdict or "questionable",
            scan_sources=merged[:12],
            scan_summary=summary,
            scanned_at=time.time(),
        )
        print()
    if added_total:
        ui.info(
            "sources matched key terms; matching is not proof. Check each source before accepting."
        )
    return added_total


def cmd_memory(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .memory import MemoryStore
    from .semantics import load_lexicon

    lexicon = load_lexicon(Path(workspace.root) / config.lexicon_file)
    for warning in lexicon.warnings:
        ui.warn(warning)
    store = MemoryStore(
        Path(workspace.root) / config.memory_dir / "memory.db",
        lexicon=lexicon,
    )
    action = (args.action or "list").lower()
    terms = " ".join(getattr(args, "terms", []) or []).strip()
    dry_run = bool(getattr(args, "dry_run", False))
    if dry_run and action not in ("forgive", "forget"):
        ui.error(
            "--dry-run is only valid with `offgrid memory forgive` or "
            "`offgrid memory forget`"
        )
        return 2
    online = bool(getattr(args, "online", False))
    if online and action != "research":
        ui.error("--online is only valid with `offgrid memory research`")
        return 2

    if action == "stats":
        print(json.dumps(store.stats(), indent=2))
        return 0
    if action == "rejected":
        items = store.rejected(limit=100, query=terms)
        if not items:
            ui.info("no rejected lessons in the ledger")
            return 1 if terms else 0
        for item in items:
            print("  " + item.line())
        ui.info(
            "these never enter prompts; the archivist is told not to propose them again"
        )
        return 0
    if action == "quarantine":
        items = store.quarantined(limit=100)
        if not items:
            ui.info("nothing is quarantined by the scan")
            return 0
        for item in items:
            _print_lesson(item)
            print()
        ui.info(
            "quarantined lessons stay out of prompts and normal review; inspect them, then:"
        )
        ui.info("  offgrid memory research ID [--online] | accept ID | reject ID")
        return 0
    if action == "review":
        pending = store.pending(limit=40)
        quarantined_count = len(store.quarantined(limit=100))
        if not pending:
            if quarantined_count:
                ui.info(
                    f"nothing pending; {quarantined_count} lesson(s) are quarantined by the scan"
                )
                ui.info("inspect them with: offgrid memory quarantine")
            else:
                ui.info("nothing pending; new lessons appear after a run")
            return 0
        if not sys.stdin.isatty():
            for item in pending:
                _print_lesson(item)
            ui.info("then: offgrid memory accept ID / reject ID / forgive ID|TEXT / edit ID TEXT")
            if quarantined_count:
                ui.info(f"{quarantined_count} quarantined lesson(s): offgrid memory quarantine")
            return 0
        accepted, edited, rejected = _review_pending(ui, store, pending)
        ui.ok(f"memory: {accepted} accepted, {edited} edited, {rejected} rejected")
        if quarantined_count:
            ui.info(f"{quarantined_count} quarantined lesson(s): offgrid memory quarantine")
        return 0
    if action == "scan":
        raw_terms = terms.split()
        if raw_terms and not all(term.isdigit() for term in raw_terms):
            ui.error("usage: offgrid memory scan [ID ...]")
            return 2
        if raw_terms:
            items = []
            for term in raw_terms:
                item = store.get(int(term))
                if item is None:
                    ui.error(f"no lesson with id {term}")
                    return 1
                if item.status not in ("pending", "quarantined"):
                    ui.error(
                        f"lesson #{term} is {item.status}; only pending or quarantined lessons are scanned"
                    )
                    return 1
                items.append(item)
        else:
            items = store.pending(limit=1000) + store.quarantined(limit=1000)
        if not items:
            ui.info("nothing to scan")
            return 0
        clean, flagged = _memory_scan_items(ui, store, items)
        ui.ok(f"scanned {len(items)} lesson(s): {clean} clean, {flagged} needing attention")
        return 0
    if action == "research":
        raw_terms = terms.split()
        if not raw_terms or not all(term.isdigit() for term in raw_terms):
            ui.error("usage: offgrid memory research ID [ID...] [--online]")
            return 2
        if online:
            from .sync import network_allowed

            if not network_allowed(config):
                ui.error(
                    "online research needs networking; remove --offline or set network to allow"
                )
                return 1
        items = []
        for term in raw_terms:
            item = store.get(int(term))
            if item is None:
                ui.error(f"no lesson with id {term}")
                return 1
            if item.status not in ("pending", "quarantined"):
                ui.error(
                    f"lesson #{term} is {item.status}; only pending or quarantined lessons are researched"
                )
                return 1
            items.append(item)
        added = _memory_research_items(config, ui, workspace, store, items, online)
        ui.info(
            f"attached {added} new citation(s)" if added else "no new citations attached"
        )
        return 0
    if action in ("accept", "reject", "forgive"):
        if not terms:
            usage = (
                "offgrid memory forgive ID [ID...] | TEXT [QUERY] [--dry-run]"
                if action == "forgive"
                else f"offgrid memory {action} ID [ID...]"
            )
            ui.error(f"which lesson? usage: {usage}")
            return 2
        id_terms = terms.split()
        if action == "forgive" and not all(term.isdigit() for term in id_terms):
            matches = store.matching_rejections(terms)
            if not matches:
                ui.error(f"no rejection ledger entry matches: {terms}")
                return 1
            print(f"matched {len(matches)} rejection record(s) for {terms!r}:")
            for item in matches:
                print("  " + item.line())
            print()
            if dry_run:
                print(
                    f"dry run: would forgive {len(matches)} rejection record(s); "
                    "nothing was removed"
                )
                return 0
            changed = store.forgive([item.id for item in matches])
            if changed:
                print(
                    f"forgave {changed} rejection record(s) matching {terms!r}; "
                    "nothing was restored to active memory"
                )
                return 0
            ui.error(f"no rejection ledger entry matches: {terms}")
            return 1
        ids = [int(term) for term in id_terms if term.isdigit()]
        if not ids:
            ui.error(f"which lesson? usage: offgrid memory {action} ID [ID...]")
            return 2
        if action == "forgive" and dry_run:
            matches = store.rejections_by_id(ids)
            if not matches:
                ui.error(f"no rejection ledger entry matches: {terms}")
                return 1
            print(f"matched {len(matches)} rejection record(s) for {terms!r}:")
            for item in matches:
                print("  " + item.line())
            print()
            print(
                f"dry run: would forgive {len(matches)} rejection record(s); "
                "nothing was removed"
            )
            return 0
        if action == "accept":
            changed = store.accept(ids)
        elif action == "reject":
            changed = store.reject(ids)
        else:
            changed = store.forgive(ids)
        if action == "accept":
            print(f"accepted {changed} lesson(s)")
        elif action == "reject":
            print(f"rejected and recorded in the ledger {changed} lesson(s)")
        else:
            print(
                f"forgave {changed} rejection record(s); "
                "nothing was restored to active memory"
            )
        return 0 if changed else 1
    if action == "edit":
        parts = terms.split(None, 1)
        if len(parts) < 2 or not parts[0].isdigit():
            ui.error("usage: offgrid memory edit ID NEW WORDING")
            return 2
        item = store.edit(int(parts[0]), parts[1])
        if item is None:
            ui.error("no lesson with that id")
            return 1
        print("edited and accepted: " + item.text)
        return 0
    if action == "add":
        if not terms:
            ui.error("nothing to remember; say what to store")
            return 2
        try:
            terms.encode("utf-8")
        except UnicodeEncodeError:
            ui.error("that text contains invalid characters and was not saved")
            return 2
        new_id = store.remember(terms, source="user", confidence=0.9)
        print(f"remembered as #{new_id}" if new_id else "already remembered")
        return 0
    if action == "forget":
        ids = [int(term) for term in terms.split() if term.isdigit()]
        if dry_run:
            if not ids:
                ui.error("which entry? usage: offgrid memory forget ID [ID...]")
                return 2
            matches = []
            for ident in dict.fromkeys(ids):
                item = store.get(ident)
                if item is not None:
                    matches.append(item)
            if not matches:
                ui.error(f"no memory entry matches: {terms}")
                return 1
            print(f"matched {len(matches)} active memory record(s) for {terms!r}:")
            for item in matches:
                print("  " + item.line())
            print()
            print(
                f"dry run: would forget {len(matches)} active memory record(s); "
                "nothing was removed"
            )
            return 0
        removed = sum(1 for ident in ids if store.forget(ident))
        print(f"forgot {removed} entr{'y' if removed == 1 else 'ies'}")
        return 0 if removed else 1
    if action == "search":
        items = store.recall(terms, limit=20)
        if not items:
            print("nothing matches that")
            return 1
        for item in items:
            reason = f"  [{item.reason}]" if item.reason else ""
            print("  " + item.line() + reason)
        return 0

    items = store.all(limit=40)
    pending = store.pending(limit=100)
    if not items:
        ui.info("memory is empty; it fills up as you use OffGrid")
    for item in items:
        print("  " + item.line())
    if pending:
        ui.info(f"{len(pending)} lesson(s) pending review: offgrid memory review")
    quarantined = len(store.quarantined(limit=100))
    if quarantined:
        ui.info(f"{quarantined} lesson(s) quarantined by the scan: offgrid memory quarantine")
    stats = store.stats()
    if stats.get("rejected"):
        ui.info(
            f"{stats['rejected']} rejected lesson(s) kept in the ledger: "
            "offgrid memory rejected"
        )
    return 0


def cmd_lexicon(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .semantics import load_lexicon

    path = Path(workspace.root) / config.lexicon_file
    lexicon = load_lexicon(path)
    groups = {name: list(words) for name, words in sorted(lexicon.groups.items())}
    payload = {
        "path": str(path),
        "source": lexicon.source,
        "found": path.is_file(),
        "warnings": list(lexicon.warnings),
        "groups": groups,
    }
    strict_failed = bool(getattr(args, "strict", False)) and bool(lexicon.warnings)
    if args.json:
        print(json.dumps(payload, indent=2))
        return 1 if strict_failed else 0

    print()
    print(ui.paint("  merged meaning lexicon", "\033[1m"))
    if lexicon.source:
        print(f"  source file: {lexicon.source}")
    else:
        print(f"  source file: {path} (not found; built-in groups only)")
    print(f"  groups: {len(groups)}  words: {sum(len(words) for words in groups.values())}")
    print()
    for name, words in groups.items():
        print(f"  {name}: {', '.join(words)}")
    print()
    if lexicon.warnings:
        for warning in lexicon.warnings:
            ui.warn(warning)
    else:
        print("  warnings: none")
    print()
    return 1 if strict_failed else 0


def cmd_library(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .library import COLLECTIONS, STARTER_GUIDES_NOTE, Library
    from .semantics import load_lexicon

    lexicon = load_lexicon(Path(workspace.root) / config.lexicon_file)
    for warning in lexicon.warnings:
        ui.warn(warning)
    library = Library(Path(workspace.root) / config.library_dir, lexicon=lexicon)
    action = (args.action or "list").lower()
    terms = " ".join(getattr(args, "terms", []) or []).strip()

    if action == "search":
        hits = library.search(terms)
        print("\n".join(hits) or "no matches (is anything downloaded?)")
        return 0 if hits else 1
    if action == "index":
        data = library.index()
        print(f"indexed {len(data['entries'])} file(s) -> {library.index_path()}")
        return 0
    if action == "verify":
        failures = 0
        for entry in COLLECTIONS:
            ok, message = library.verify(entry)
            print(f"  {'ok  ' if ok else 'FAIL'} {entry.id:<14} {message}")
            failures += 0 if ok else 1
        return 0 if failures == 0 else 1
    if action == "guides":
        guides = library.starter_guides()
        if getattr(args, "install", False):
            try:
                outcome = library.install_starter_guides()
            except (ValueError, OSError) as exc:
                ui.error(f"could not install starter guides: {exc}")
                return 2
            print(
                f"starter guides offline: {len(outcome['installed'])} installed, "
                f"{len(outcome['updated'])} updated, {len(outcome['unchanged'])} unchanged"
            )
            print(f"  folder: {outcome['directory']}")
            print("  " + STARTER_GUIDES_NOTE)
            return 0
        print(f"  starter guides: {len(guides)} built-in (MIT, OffGrid project)")
        print(f"  library: {library.root}")
        for guide in guides:
            mark = "*" if guide.get("installed") else " "
            print(f" {mark} {guide['id']:<24} {guide['category']:<10} {guide['title']}")
            print(f"   {'':<24} {guide['description']}")
        print()
        print("  install offline: offgrid library guides --install")
        print("  " + STARTER_GUIDES_NOTE)
        return 0

    stats = library.stats()
    have = {item.get("collection") for item in library.downloaded()}
    print(f"  library: {stats['root']}")
    print(f"  {stats['files']} file(s) indexed, {stats['bytes'] / 1e6:.1f} MB")
    print()
    for entry in COLLECTIONS:
        mark = "*" if entry.id in have else " "
        print(f" {mark} {entry.id:<14} {entry.category:<10} ~{entry.approx_gb:>4.1f} GB  {entry.title}")
    print()
    print("  download: python3 scripts/fetch_library.py --get survival coding")
    print("  built-in starter guides: offgrid library guides --install")
    return 0


def cmd_council(args: argparse.Namespace) -> int:
    config, ui, _workspace = prepare(args)
    from .council import Council, CouncilUnavailable

    council = Council(config)
    action = (args.action or "members").lower()
    terms = " ".join(getattr(args, "terms", []) or []).strip()

    if action == "ask":
        if not terms:
            ui.error("ask what?")
            return 2
        if not config.council:
            ui.warn("the council is off; re-run with --council (add --council-public for public members)")
            return 2
        try:
            answer = council.ask(terms)
        except CouncilUnavailable as exc:
            ui.error(str(exc))
            return 1
        print(answer.render())
        return 0 if answer.usable else 1
    if action == "ping":
        results = council.ping()
        if not results:
            ui.info("no council members configured")
        for name, ok, note in results:
            print(f"  {'ok  ' if ok else 'FAIL'} {name:<28} {note}")
        return 0

    members, skipped = council.selected()
    if not members:
        ui.info("no members available; the default member is 'local', your running model")
    for member in members:
        scope = "public: prompts leave this machine" if member.public else "local"
        model = f" [model {member.model}]" if member.model else ""
        print(f"  {member.name:<28} {member.endpoint}{model}  ({scope})")
    for item in skipped:
        ui.info("skipped: " + item)
    ui.info("enable with --council, and --council-public for keyless public members")
    return 0


def cmd_hardware(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    capability = probe(config.workspace, refresh=bool(getattr(args, "refresh", False)))
    capacity = capacity_for(capability)
    profile = resolve_effort(config)
    effort = adjust_effort(profile, capacity) if config.scale else profile
    suggestion = recommend(capability)

    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "capability": capability.as_dict(),
                    "recommendation": suggestion,
                    "capacity": capacity.as_dict() if config.scale else None,
                    "effort": effort.as_dict(),
                },
                indent=2,
            )
        )
        return 0

    print()
    for line in capability.describe():
        print("  " + line)
    print()
    print(f"  model       {suggestion}")
    if config.scale:
        print(f"  capacity    {describe_capacity(capacity, effort)}")
    else:
        print("  capacity    scaling is off (--no-scale): the effort profile is used as written")
    print(f"  effort      {effort.name} - {effort.description}")
    print()
    return 0


def _fleet_peer_json(
    peer: Any, outcome: str, reason: str = "", **extra: Any
) -> Dict[str, Any]:
    """One peer in the token-free shape shared by scan, list and ping."""
    data: Dict[str, Any] = {
        "name": peer.name if peer is not None else str(extra.get("name") or "peer"),
        "url": peer.url if peer is not None else "",
        "tier": peer.tier if peer is not None else "",
        "ram_gb": peer.ram_gb if peer is not None else 0.0,
        "vram_gb": peer.vram_gb if peer is not None else 0.0,
        "accelerators": list(peer.accelerators) if peer is not None else [],
        "models": list(peer.models) if peer is not None else [],
        "outcome": outcome,
        "reason": reason,
        "reachable": bool(peer.healthy) if peer is not None else False,
        "latency_ms": peer.latency_ms if peer is not None else 0.0,
        "last_error": peer.last_error if peer is not None else "",
    }
    data.update(extra)
    return data


def cmd_fleet(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .fleet import (
        Fleet,
        FleetError,
        FleetServer,
        lan_address,
        load_or_create_token,
        peer_from_discovery,
    )

    fleet = Fleet(config).load()
    action = (args.action or "list").lower()
    terms = list(getattr(args, "terms", []) or [])
    as_json = bool(getattr(args, "json", False))

    if action == "add":
        if len(terms) < 2:
            ui.error("usage: offgrid fleet add NAME URL [TOKEN]")
            return 2
        token = terms[2] if len(terms) > 2 else config.fleet_token
        try:
            peer = fleet.add(terms[0], terms[1], token=token)
        except FleetError as exc:
            ui.error(str(exc))
            return 2
        if fleet.ping(peer):
            ui.ok(f"{peer.name} answers: {peer.tier or 'unknown'} tier, {peer.ram_gb:g} GB RAM")
        else:
            ui.warn(f"{peer.name} saved but not answering yet: {peer.last_error}")
        return 0

    if action == "remove":
        if not terms:
            ui.error("usage: offgrid fleet remove NAME")
            return 2
        return 0 if fleet.remove(terms[0]) else 1

    if action == "ping":
        if not fleet.peers:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "ping",
                            "counts": {"peers": 0, "reachable": 0},
                            "peers": [],
                        },
                        indent=2,
                    )
                )
            else:
                ui.info("no peers configured yet")
            return 1
        peers = fleet.ping_all()
        if as_json:
            results = [
                _fleet_peer_json(
                    peer,
                    "reachable" if peer.healthy else "unreachable",
                    "" if peer.healthy else (peer.last_error or "health check failed"),
                )
                for peer in peers
            ]
            print(
                json.dumps(
                    {
                        "action": "ping",
                        "counts": {
                            "peers": len(results),
                            "reachable": sum(1 for item in results if item["reachable"]),
                        },
                        "peers": results,
                    },
                    indent=2,
                )
            )
            return 0
        for peer in peers:
            state = "ok  " if peer.healthy else "FAIL"
            detail = f"{peer.latency_ms:.0f} ms" if peer.healthy else peer.last_error
            print(f"  {state} {peer.name:<12} {peer.url:<28} {detail}")
        return 0

    if action == "scan":
        found = fleet.discover()
        if not found:
            if as_json:
                print(
                    json.dumps(
                        {
                            "action": "scan",
                            "counts": {
                                "discovered": 0,
                                "registered": 0,
                                "known": 0,
                                "skipped": 0,
                            },
                            "peers": [],
                        },
                        indent=2,
                    )
                )
            else:
                ui.info("no OffGrid peers answered on this network")
                ui.info("on the other machine, start one with: offgrid fleet serve")
            return 1

        token = str(args.token or config.fleet_token or "")
        auto = bool(getattr(args, "yes", False))
        if as_json:
            interactive = False
        else:
            try:
                interactive = sys.stdin.isatty()
            except Exception:
                interactive = False
        registered = skipped = known = 0
        seen = set()
        results: List[Dict[str, Any]] = []

        scan_result = _fleet_peer_json

        if not as_json:
            print()
        for entry in found:
            try:
                candidate = peer_from_discovery(
                    entry, token=token, fallback_port=config.fleet_port
                )
            except (FleetError, TypeError, ValueError) as exc:
                if not as_json:
                    ui.warn(f"skipped a discovery reply: {exc}")
                results.append(
                    scan_result(
                        None,
                        "error",
                        str(exc),
                        name=str(entry.get("name") or "peer")[:80],
                    )
                )
                skipped += 1
                continue
            url = candidate.url
            if url in seen:
                continue
            seen.add(url)

            existing = next((peer for peer in fleet.peers if peer.url == url), None)
            if existing is not None:
                results.append(
                    scan_result(existing, "already_registered", "already registered")
                )
                if not as_json:
                    print(f"  {existing.name}  {url}  already registered")
                known += 1
                continue

            name = fleet.unique_name(candidate.name)
            detail = f"{entry.get('tier', '?')} tier"
            if entry.get("ram_gb"):
                detail += f", {entry.get('ram_gb')} GB RAM"
            if entry.get("vram_gb"):
                detail += f", {entry.get('vram_gb')} GB VRAM"
            if not as_json:
                print(f"  found: {name}  {url}  {detail}")

            if not auto:
                if as_json:
                    results.append(
                        scan_result(
                            candidate,
                            "skipped",
                            "confirmation required (pass --yes)",
                            name=name,
                        )
                    )
                    skipped += 1
                    continue
                if not interactive:
                    print(
                        "    not registered: no terminal for confirmation "
                        "(use --yes or `fleet add`)"
                    )
                    skipped += 1
                    continue
                answer = ui.ask(f"  register {name}? [Y/n]: ").strip().lower()
                if answer not in ("", "y", "yes"):
                    skipped += 1
                    continue

            if not token:
                if as_json:
                    results.append(
                        scan_result(
                            candidate,
                            "skipped",
                            "shared token required (pass --token)",
                            name=name,
                        )
                    )
                    skipped += 1
                    continue
                if not interactive:
                    print("    not registered: a shared token is required (use --token ...)")
                    skipped += 1
                    continue
                token = getpass.getpass(f"  shared token for {name} (hidden): ").strip()
                if not token:
                    ui.warn(f"{name} not registered: a shared token is required")
                    skipped += 1
                    continue

            candidate.name = name
            candidate.token = token
            try:
                fleet.register(candidate)
            except FleetError as exc:
                if not as_json:
                    ui.warn(f"{name} not registered: {exc}")
                results.append(scan_result(candidate, "error", str(exc)))
                skipped += 1
                continue
            registered += 1
            reachable = fleet.ping(candidate)
            if not as_json:
                if reachable:
                    ui.ok(
                        f"registered {candidate.name} ({candidate.tier or 'unknown'} tier, "
                        f"{candidate.ram_gb:g} GB RAM, {candidate.latency_ms:.0f} ms)"
                    )
                else:
                    ui.warn(
                        f"registered {candidate.name}; health check failed: "
                        f"{candidate.last_error}"
                    )
            results.append(
                scan_result(
                    candidate,
                    "registered",
                    "" if reachable else (candidate.last_error or "health check failed"),
                    reachable=reachable,
                )
            )
            fleet.save()

        if as_json:
            print(
                json.dumps(
                    {
                        "action": "scan",
                        "counts": {
                            "discovered": len(found),
                            "registered": registered,
                            "known": known,
                            "skipped": skipped,
                        },
                        "peers": results,
                    },
                    indent=2,
                )
            )
            return 0 if registered or known else 1

        print()
        if registered:
            ui.ok(f"scan: {registered} registered, {known} already known, {skipped} skipped")
            ui.info("use `offgrid run ... --fleet` to route work to them")
        elif known:
            ui.info(f"scan: {known} already known, {skipped} skipped")
        else:
            ui.info(f"scan: nothing registered, {skipped} skipped")
        return 0 if registered or known else 1

    if action == "serve":
        from .keyrotation import SecurityGuard

        guard = SecurityGuard(config)
        if guard.locked_down():
            ui.error(
                "security lockdown is active; run `offgrid security status`, then "
                "`offgrid security unlock` before serving"
            )
            return 1
        provider = connect(config, ui)
        if provider is None:
            return 2
        token = args.token or load_or_create_token(config)
        allow_exec = bool(getattr(args, "allow_exec", False))
        server = FleetServer(
            config,
            provider,
            token=token,
            port=args.port or config.fleet_port,
            allow_exec=allow_exec,
        )
        port = server.start()
        address = lan_address() or "this-host"
        print()
        ui.ok(f"serving this machine's model on port {port} (LAN only, token required)")
        ui.warn(
            "fleet traffic is cleartext HTTP, not TLS: use it only on a trusted private "
            "LAN, never expose the port to the internet, and keep the bearer token private"
        )
        if allow_exec:
            ui.warn(
                "remote command execution is enabled: peers with the token can run "
                "non-destructive shell commands in this workspace"
            )
        ui.info(f"  info:   http://{address}:{port}/fleet/info")
        ui.info(f"  add:    offgrid fleet add <name> http://{address}:{port} --token {token}")
        ui.info("  keys:   a local rotation is applied automatically; peers must re-add this machine")
        ui.info("  ctrl-c to stop")
        locked = False
        shown_token = token
        try:
            while not guard.locked_down():
                if server.token != shown_token:
                    shown_token = server.token
                    ui.info(
                        "keys rotated: the fleet server now uses the new token; "
                        "peers must be re-added with it"
                    )
                time.sleep(1)
            locked = guard.locked_down()
        except KeyboardInterrupt:
            ui.info("stopping")
        finally:
            server.stop()
        if locked:
            ui.warn(
                "security lockdown stopped the fleet server; check `offgrid security status`, "
                "then run `offgrid security unlock` before starting it again"
            )
        return 0

    if as_json:
        peers = [
            _fleet_peer_json(
                peer,
                "known",
                "" if peer.healthy else (peer.last_error or "not checked"),
            )
            for peer in sorted(fleet.peers, key=lambda item: item.score, reverse=True)
        ]
        print(
            json.dumps(
                {
                    "action": "list",
                    "counts": {"peers": len(peers)},
                    "peers": peers,
                },
                indent=2,
            )
        )
        return 0

    print()
    for line in fleet.describe():
        print("  " + line)
    print()
    if not fleet.peers:
        ui.info("on the strong machine:  offgrid fleet serve")
        ui.info("then discover it here:  offgrid fleet scan")
    return 0


def _security_review_watch(config: Config, ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    """Re-review the workspace on an interval, showing only newly appearing findings."""
    from . import audit

    interval = getattr(args, "interval", None)
    try:
        interval = 300.0 if interval is None else float(interval)
    except (TypeError, ValueError):
        ui.error("--interval must be a number of seconds")
        return 2
    if interval <= 0:
        ui.error("--interval must be greater than zero")
        return 2

    once = bool(getattr(args, "once", False))
    history_path = workspace.root / config.security_history
    try:
        while True:
            entries = audit.history(history_path, limit=1)
            previous = entries[-1] if entries else None
            current = audit.review_workspace(workspace.root, config=config)
            fresh = audit.new_findings((previous or {}).get("findings") or [], current)
            # Each pass becomes the baseline for the next one.
            audit.record(history_path, current, source="watch")

            payload = {
                "timestamp": round(time.time(), 3),
                "baseline": previous.get("t") if previous else None,
                "baseline_source": previous.get("source") if previous else None,
                "source": "watch",
                "findings": [finding.as_dict() for finding in fresh],
                "counts": audit.counts(fresh),
                "reviewed": len(current),
                "recorded": str(history_path),
            }
            if args.json:
                print(json.dumps(payload, indent=2 if once else None), flush=True)
            else:
                ui.rule()
                if previous is None:
                    ui.info("first workspace security review; no earlier review to compare against")
                else:
                    stamp = time.strftime(
                        "%Y-%m-%d %H:%M", time.localtime(float(previous.get("t") or 0))
                    )
                    ui.info(
                        f"workspace re-reviewed; findings new since {stamp} "
                        f"({previous.get('source', '?')})"
                    )
                if fresh:
                    for finding in fresh:
                        print("  " + finding.line_text())
                        if finding.remediation:
                            print(f"      fix: {finding.remediation}")
                else:
                    ui.ok("no new findings")
                counts = audit.counts(fresh)
                ui.info(
                    f"{counts['total']} new finding(s); {len(current)} total in this review "
                    f"- logged to {history_path}"
                )

            if once:
                return 2 if audit.verdict(fresh) == "critical" else 0
            time.sleep(interval)
    except KeyboardInterrupt:
        ui.info("security review watch stopped")
        return 130


def _security_timer_install(ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    from .timer import TimerError, install_timer

    interval = 300 if getattr(args, "interval", None) is None else args.interval
    try:
        info = install_timer(workspace.root, interval=interval)
    except (TimerError, ValueError) as exc:
        ui.error(str(exc))
        return 1
    if args.json:
        print(json.dumps(info.as_dict(), indent=2))
    else:
        ui.ok(f"systemd user timer installed: {info.timer_name}")
        ui.info(f"  runs every {info.interval}s in {info.workspace}")
        ui.info(f"  service: {info.service_name}")
        ui.info(f"  logs: journalctl --user -u {info.service_name}")
        ui.info("  remove: offgrid security watch --remove-timer")
    return 0


def _security_timer_remove(ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    from .timer import TimerError, remove_timer

    try:
        result = remove_timer(workspace.root)
    except TimerError as exc:
        ui.error(str(exc))
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        ui.ok(f"removed systemd user timer: {result['timer_name']}")
        if not result["systemctl"]:
            ui.info("systemctl was unavailable; run `systemctl --user daemon-reload` if needed")
    return 0


def _security_service_interval(args: argparse.Namespace) -> float:
    return 300 if getattr(args, "interval", None) is None else args.interval


def _security_service_file(ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    from .timer import TimerError, write_service

    try:
        info = write_service(
            workspace.root,
            interval=_security_service_interval(args),
            service_file=getattr(args, "service_file", None) or None,
        )
    except (TimerError, ValueError) as exc:
        ui.error(str(exc))
        return 1
    if args.json:
        print(json.dumps(info.as_dict(), indent=2))
    else:
        ui.ok(f"continuous security service file written: {info.service_path}")
        ui.info(f"  review loop every {info.interval}s in {info.workspace}")
        ui.info(f"  install it with: systemctl --user enable --now {info.service_name}")
    return 0


def _security_service_install(ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    from .timer import TimerError, install_service

    try:
        info = install_service(
            workspace.root,
            interval=_security_service_interval(args),
        )
    except (TimerError, ValueError) as exc:
        ui.error(str(exc))
        return 1
    if args.json:
        print(json.dumps(info.as_dict(), indent=2))
    else:
        ui.ok(f"systemd user service installed: {info.service_name}")
        ui.info(f"  continuously reviews {info.workspace} every {info.interval}s")
        ui.info(f"  service: {info.service_path}")
        ui.info(f"  logs: journalctl --user -u {info.service_name}")
        ui.info("  remove: offgrid security watch --remove-service")
    return 0


def _security_service_remove(ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    from .timer import TimerError, remove_service

    try:
        result = remove_service(workspace.root)
    except TimerError as exc:
        ui.error(str(exc))
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        ui.ok(f"removed systemd user service: {result['service_name']}")
        if not result["systemctl"]:
            ui.info("systemctl was unavailable; run `systemctl --user daemon-reload` if needed")
    return 0


def _security_status_lines(status: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    if not status.get("state_ok"):
        lines.append(
            "state error: "
            + str(status.get("state_error") or "security state is unreadable; failing closed")
        )
    rotated = str(status.get("rotated_iso") or "never")
    lines.append(
        f"keys        generation {status.get('generation', 0)}  |  rotations "
        f"{status.get('rotation_count', 0)}  |  last rotated {rotated}"
    )
    locked = bool(status.get("locked_down"))
    reason = str(status.get("lockdown_reason") or "")
    lines.append(
        "lockdown    "
        + ("ON" + (f" ({reason})" if reason else "") if locked else "off")
    )
    lines.append(f"blocked     {status.get('blocked_count', 0)} address(es)")
    decoys = status.get("decoys")
    if isinstance(decoys, dict):
        lines.append(
            f"decoys      {decoys.get('active', 0)} active, "
            f"{decoys.get('retired', 0)} retired"
        )
    else:
        lines.append(
            f"decoys      {status.get('decoys_active', 0)} active, "
            f"{status.get('decoys_retired', 0)} retired"
        )
    incidents = status.get("incidents") or []
    lines.append(f"incidents   {status.get('incident_count', len(incidents))} recorded")
    if status.get("restart_required"):
        lines.append(
            "keys reload  running hub, sync, fleet and pairing servers load current keys "
            "automatically; restart only a server that was stopped"
        )
    for incident in list(reversed(incidents))[:5]:
        lines.append(
            f"  - {incident.get('t_iso') or '?'}  {incident.get('kind')}  "
            f"from {incident.get('source') or '?'}  [{incident.get('action')}]"
        )
    return lines


def cmd_security(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from . import audit, netmap, vault

    action = (args.action or "review").lower()
    if action == "plan":
        print(vault.plan())
        return 0

    if action in ("rotate", "status", "lockdown", "unlock", "unblock"):
        from .keyrotation import KeyRotator, RotationError, SecurityGuard

        guard = SecurityGuard(config)
        terms = [str(term) for term in (getattr(args, "terms", []) or [])]
        if action == "rotate":
            backup_arg = str(getattr(args, "backup_key", "") or "").strip()
            backup_path = Path(backup_arg).expanduser() if backup_arg else None
            try:
                report = KeyRotator(config).rotate(
                    reason=str(getattr(args, "reason", "") or "button"),
                    unlock=True,
                    backup_key=backup_path,
                )
            except RotationError as exc:
                ui.error(str(exc))
                return 1
            if args.json:
                print(json.dumps(report, indent=2))
                return 0
            ui.ok(
                f"keys rotated and local security reset (generation {report['generation']})"
            )
            ui.info(f"  new node id: {report['node_id']}")
            ui.info(
                "  cleared: "
                f"{report['reset']['hub_peers_cleared']} peer link(s), "
                f"{report['reset']['hub_invites_cleared']} invite(s), hub channels/queues; "
                f"{report['reset']['fleet_peers_cleared']} fleet peer token(s); "
                f"{report['reset'].get('pairing_devices_cleared', 0)} paired device(s)/code(s)"
            )
            ui.info(
                "  rotated: hub identity keys, sync token, fleet token; "
                f"{report['reset']['decoys_created']} decoy key file(s) refreshed"
            )
            if report["reset"].get("backup_key_rotated"):
                ui.info("  rotated the supplied backup signing key")
            if not report["reset"].get("hub_state_reset", True):
                ui.warn("  hub state could not be fully cleared; stop servers and rotate again")
            for warning in report.get("warnings") or []:
                ui.warn("  " + str(warning))
            ui.info("  friends must re-link with fresh invite codes; paired devices must pair again")
            ui.info(
                "  running hub, sync, fleet and pairing servers load the new keys automatically; "
                "restart only a server that had stopped"
            )
            if report.get("lockdown"):
                ui.warn("  lockdown is still active; run `offgrid security unlock` after checking")
            return 0
        if action == "status":
            status = guard.status()
            if args.json:
                print(json.dumps(status, indent=2))
                return 0
            print()
            for line in _security_status_lines(status):
                print("  " + line)
            print()
            print("  " + str(status.get("note") or ""))
            return 0
        if action == "lockdown":
            status = guard.lockdown(
                reason=str(getattr(args, "reason", "") or "local operator")
            )
            if args.json:
                print(json.dumps(status, indent=2))
                return 0
            ui.warn("security lockdown is active: inbound OffGrid services fail closed")
            ui.info("  this stops service; it does not rotate keys. Use `offgrid security rotate` for new keys.")
            return 0
        if action == "unlock":
            try:
                status = guard.unlock()
            except RotationError as exc:
                ui.error(str(exc))
                return 1
            if args.json:
                print(json.dumps(status, indent=2))
                return 0
            ui.ok("security lockdown cleared")
            ui.info(
                "  running services load the current keys automatically; start any service "
                "that stopped during lockdown"
            )
            return 0
        target = terms[0] if terms else ""
        if not target:
            ui.error("usage: offgrid security unblock IP|all")
            return 2
        try:
            payload = guard.unblock(target)
        except RotationError as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(payload, indent=2))
            return 0
        ui.ok(f"removed {payload.get('unblocked', 0)} blocked address(es)")
        ui.info(f"  {payload.get('blocked_count', 0)} active block(s) remain")
        return 0

    if action == "watch":
        if getattr(args, "remove_service", False):
            return _security_service_remove(ui, workspace, args)
        if getattr(args, "remove_timer", False):
            return _security_timer_remove(ui, workspace, args)
        if getattr(args, "install_service", False):
            return _security_service_install(ui, workspace, args)
        if getattr(args, "service_file", None) is not None:
            return _security_service_file(ui, workspace, args)
        if getattr(args, "install_timer", False):
            return _security_timer_install(ui, workspace, args)
        if (
            getattr(args, "watch_reviews", False)
            or getattr(args, "interval", None) is not None
            or getattr(args, "once", False)
        ):
            return _security_review_watch(config, ui, workspace, args)

        from . import watch as watch_module

        path = workspace.root / config.watch_file
        current = watch_module.capture()
        previous = watch_module.load(path)
        if previous is None:
            watch_module.save(current, path)
            if args.json:
                print(
                    json.dumps(
                        {
                            "baseline": None,
                            "saved": str(path),
                            "current": current.as_dict(),
                            "note": watch_module.NOTE,
                        },
                        indent=2,
                    )
                )
            else:
                ui.info(f"baseline saved to {path} ({len(current.connections)} connection(s))")
                ui.info(watch_module.NOTE)
            return 0

        changes = watch_module.compare(previous, current)
        if getattr(args, "save", False):
            watch_module.save(current, path)
        if args.json:
            print(
                json.dumps(
                    {
                        "baseline": previous.as_dict(),
                        "current": current.as_dict(),
                        "changes": [change.as_dict() for change in changes],
                        "note": watch_module.NOTE,
                    },
                    indent=2,
                )
            )
            return watch_module.exit_code(changes)
        print()
        for line in watch_module.render(previous, current, changes):
            print(line)
        print()
        if getattr(args, "save", False):
            ui.info(f"baseline updated: {path}")
        high = [change for change in changes if change.severity == "high"]
        if high:
            ui.warn(f"{len(high)} new listener(s) reachable from your network")
        return watch_module.exit_code(changes)

    if action == "map":
        import socket

        connections, source = netmap.collect()
        host = socket.gethostname() or "this machine"
        lines = netmap.render_map(connections, host)
        if args.json:
            print(
                json.dumps(
                    {
                        "host": host,
                        "source": source,
                        "connections": [item.as_dict() for item in connections],
                        "map": lines,
                    },
                    indent=2,
                )
            )
            return 0
        print()
        for line in lines:
            print(line)
        print()
        for line in netmap.describe_sources(connections, source):
            print("  " + line)
        return 0

    if action == "history":
        entries = audit.history(workspace.root / config.security_history, limit=20)
        if args.json:
            print(json.dumps(entries, indent=2))
            return 0
        if not entries:
            ui.info("no reviews recorded yet; run `offgrid security review` or any agent run")
            return 0
        print()
        for entry in entries:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("t", 0)))
            summary = entry.get("counts") or {}
            print(
                f"  {stamp}  {entry.get('verdict', '?'):<8} "
                f"total={summary.get('total', 0)} critical={summary.get('critical', 0)}  "
                f"({entry.get('source', '?')})"
            )
        return 0

    if action in ("encrypt", "decrypt"):
        target = " ".join(getattr(args, "terms", []) or []).strip()
        if not target:
            ui.error(f"usage: offgrid security {action} PATH [--passphrase-env NAME]")
            return 2
        passphrase = os.environ.get(args.passphrase_env, "") if args.passphrase_env else ""
        if not passphrase:
            if sys.stdin.isatty():
                import getpass

                passphrase = getpass.getpass("passphrase: ")
                if action == "encrypt" and getpass.getpass("again: ") != passphrase:
                    ui.error("passphrases did not match")
                    return 2
            else:
                ui.error(
                    "no passphrase: set --passphrase-env NAME. A passphrase passed as an argument "
                    "would end up in your shell history."
                )
                return 2
        try:
            if action == "encrypt":
                output = vault.encrypt_path(Path(target), passphrase, workspace=workspace.root)
                ui.ok(f"encrypted to {output}")
                ui.info("the plaintext is still on disk: encryption does not erase it")
            else:
                destination = Path(args.out) if args.out else None
                output = vault.decrypt_path(Path(target), passphrase, out=destination)
                ui.ok(f"restored to {output}")
        except vault.VaultError as exc:
            ui.error(str(exc))
            return 1
        return 0

    changed = workspace.changed_files() if getattr(args, "changed", False) else None
    findings = audit.review_workspace(workspace.root, changed=changed, config=config)
    audit.record(workspace.root / config.security_history, findings, source="cli")
    if args.json:
        print(
            json.dumps(
                {
                    "verdict": audit.verdict(findings),
                    "counts": audit.counts(findings),
                    "findings": [item.as_dict() for item in findings],
                },
                indent=2,
            )
        )
        return 2 if audit.verdict(findings) == "critical" else 0
    print()
    if not findings:
        ui.ok("no findings")
    for finding in findings:
        print("  " + finding.line_text())
        if finding.remediation:
            print(f"      fix: {finding.remediation}")
    print()
    summary = audit.counts(findings)
    ui.info(
        f"{summary['total']} finding(s): {summary['critical']} critical, {summary['high']} high, "
        f"{summary['medium']} medium - logged to {workspace.root / config.security_history}"
    )
    return 2 if audit.verdict(findings) == "critical" else 0


def cmd_protect(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from . import primary as primary_module

    sign_key_arg = getattr(args, "sign_key", "") or ""
    signing_key_path = Path(sign_key_arg).expanduser() if sign_key_arg else None

    if (
        signing_key_path is not None
        and signing_key_path.is_file()
        and not signing_key_path.is_symlink()
    ):
        try:
            from .keyrotation import SecurityGuard

            raw_key = signing_key_path.read_bytes()[:4096]
            guard = SecurityGuard(config)
            if guard.is_decoy_bytes(raw_key):
                guard.tripwire(
                    "decoy_backup_key",
                    source="local",
                    detail="decoy signing key supplied to protect",
                )
                ui.error(
                    "that is a decoy signing key: lockdown is active and keys were rotated"
                )
                ui.info(
                    "check `offgrid security status`; after checking the machine, use "
                    "`offgrid security unlock` and re-sign backups with the real key"
                )
                return 1
        except Exception:
            pass

    if getattr(args, "check", False):
        max_age_days = getattr(args, "max_age_days", 30.0)
        if max_age_days <= 0:
            ui.error("--max-age-days must be greater than zero")
            return 2
        kit_path = (
            Path(args.out).expanduser()
            if args.out
            else workspace.root / config.session_dir / "continuity.md"
        )
        report = primary_module.readiness(
            config,
            workspace.root,
            kit_path=kit_path,
            backup_paths=getattr(args, "backup", []) or [],
            max_age_days=max_age_days,
            signing_key_path=signing_key_path,
        )
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
            return 0 if report.ready else 1
        _print_readiness(report, ui)
        return 0 if report.ready else 1

    backup_paths = getattr(args, "backup", []) or []
    restore_path = getattr(args, "restore", None)
    if restore_path:
        if backup_paths:
            ui.error("--restore cannot be combined with --backup; choose one source")
            return 2
        kit_dest = Path(args.out).expanduser() if args.out else None
        model_dest = Path(args.model_out).expanduser() if args.model_out else None
        try:
            restored = primary_module.restore_backup(
                config,
                workspace.root,
                Path(restore_path),
                kit_path=kit_dest,
                model_path=model_dest,
                force=bool(args.force),
                signing_key_path=signing_key_path,
            )
        except primary_module.BackupError as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(restored.as_dict(), indent=2))
        else:
            ui.ok(f"restored a verified backup from {restored.source}")
            ui.info(f"  kit: {restored.kit_path}")
            ui.info(f"  model: {restored.model_path}")
            ui.info(f"  manifest: {restored.manifest}")
            if restored.signed:
                ui.info("  the backup's manifest signature was verified")
        return 0

    if sign_key_arg and getattr(args, "kit", False):
        ui.error("--sign-key cannot be combined with --kit; use it with --backup or --check")
        return 2
    if sign_key_arg and not backup_paths and not getattr(args, "check", False):
        ui.error("--sign-key requires --backup or --check")
        return 2
    if backup_paths and getattr(args, "kit", False):
        ui.error("--backup cannot be combined with --kit; use it on its own or with --check")
        return 2
    if backup_paths and not getattr(args, "check", False):
        if len(backup_paths) != 1:
            ui.error("protect --backup takes exactly one destination directory")
            return 2
        kit_path = (
            Path(args.out).expanduser()
            if args.out
            else workspace.root / config.session_dir / "continuity.md"
        )
        try:
            report = primary_module.backup_files(
                config,
                workspace.root,
                Path(backup_paths[0]),
                kit_path=kit_path,
                force=bool(args.force),
                sign_key=signing_key_path,
            )
        except primary_module.BackupError as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            ui.ok(f"backed up the continuity kit and local model to {report.target}")
            ui.info(f"  kit: {report.kit_copy}")
            ui.info(f"  model: {report.model_copy}")
            ui.info(f"  manifest: {report.manifest} (SHA-256)")
            if report.signature:
                ui.info(f"  signature: {report.signature} (HMAC-SHA256)")
                if report.signing_key_created:
                    ui.warn(f"  signing key created: {report.signing_key}")
                    ui.info(
                        "  keep the signing key off the backup drive; without it the "
                        "signature cannot be verified."
                    )
                else:
                    ui.info(f"  signing key: {report.signing_key}")
                ui.info(
                    "  verify this copy with `offgrid protect --check --backup <same path> "
                    "--sign-key <key>`."
                )
            else:
                ui.info(
                    "  verify this copy with `offgrid protect --check --backup <same path>`."
                )
            ui.info(
                "  this path cannot prove it is off this machine; verify the drive "
                "is not the workspace disk and keep another copy elsewhere."
            )
        return 0

    if getattr(args, "kit", False):
        target = Path(args.out) if args.out else workspace.root / config.session_dir / "continuity.md"
        if target.exists() and not args.force:
            ui.error(f"{target} already exists; pass --force to replace it")
            return 1
        text = primary_module.continuity_kit(config, workspace.root)
        from .private import ensure_private_dir, write_private_text

        try:
            ensure_private_dir(target.parent)
            write_private_text(target, text)
        except OSError as exc:
            ui.error(f"could not write {target}: {exc}")
            return 1
        ui.ok(f"household continuity kit written to {target}")
        ui.info("fill in the blanks by hand. It contains personal details; keep it private.")
        ui.info("never write a passphrase in it, and keep a copy off this machine.")
        return 0

    posture = primary_module.protection(config, workspace.root)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "principal": config.principal,
                    "household": list(config.household),
                    "caretaker": config.caretaker,
                    "caretaker_household": list(config.caretaker_household),
                    "posture": posture,
                    "limits": [line for line in primary_module.LIMITS.splitlines() if line.strip()],
                },
                indent=2,
            )
        )
        return 0

    print()
    print(ui.paint("  whose side this software is on", "\033[1m"))
    for line in primary_module.primary_block(
        config.principal,
        config.household,
        config.caretaker,
        config.caretaker_household,
    ).splitlines():
        print("  " + line)
    print()
    print(ui.paint("  protections in place", "\033[1m"))
    for line in posture:
        print("  " + line)
    print()
    print(ui.paint("  limits", "\033[1m"))
    for line in primary_module.LIMITS.splitlines():
        print("  " + line)
    print()
    return 0


def _full_bundle_wizard(ui: UI, workspace_root: Optional[Path] = None) -> int:
    """Build the large, genuinely offline bundle on a chosen mounted device."""
    from . import fullbundle, portable

    print()
    print(ui.paint("  Full offline USB bundle", "\033[1m"))
    print("  This downloads portable Python, llama.cpp and a GGUF model once,")
    print("  then writes a complete bundle to the mounted device you choose.")
    devices = portable.connected_devices()
    if devices:
        print("  mounted device directories:")
        for index, device in enumerate(devices, 1):
            print(f"    {index}. {device.path}  ({device.label})")
    else:
        print("  no mounted device directories found; enter the mount path directly")
    raw = input("  device number or mounted USB directory: ").strip()
    if not raw:
        ui.error("no target given")
        return 2
    try:
        if raw.isdigit():
            index = int(raw)
            if not 1 <= index <= len(devices):
                ui.error(f"no device number {index}; choose 1-{len(devices)}")
                return 2
            device = portable._validate_target(devices[index - 1].path)
        else:
            device = portable._validate_target(Path(raw))
    except portable.PortableError as exc:
        ui.error(str(exc))
        return 1
    if workspace_root is not None:
        workspace = Path(workspace_root).expanduser().resolve()
        if device == workspace or workspace in device.parents:
            ui.error("refusing to write the full bundle inside this workspace")
            return 1
    folder = input("  folder on the device [offgrid-usb]: ").strip() or "offgrid-usb"
    if folder in (".", "..") or Path(folder).name != folder:
        ui.error("folder must be a single directory name on the selected device")
        return 2
    destination = device / folder
    if destination.exists():
        ui.error(f"{destination} already exists; choose another folder")
        return 1
    model = input("  model [7b] (3b/7b/14b/35b/80b): ").strip().lower() or "7b"
    if model not in fullbundle.MODELS:
        ui.error(f"unknown model '{model}'; choose from: {', '.join(fullbundle.MODELS)}")
        return 2
    warning = fullbundle.ram_warning(model)
    if warning:
        ui.warn(warning)
    needed = fullbundle.estimate_required_space_gb(model)
    try:
        fullbundle.ensure_free_space(device, needed)
    except fullbundle.FullBundleError as exc:
        ui.error(str(exc))
        return 1
    print()
    print(f"  build     {destination}")
    print(f"  model     {model} (~{fullbundle.MODELS[model]['gb']} GB download)")
    print(f"  space     about {needed:.1f} GB required (download plus safety margin)")
    print("  This writes into mounted storage. It is not a raw block-device flash.")
    try:
        answer = input("  type 'build' to continue: ").strip().lower()
    except EOFError:
        return 1
    if answer != "build":
        ui.info("cancelled")
        return 0
    try:
        result = fullbundle.build_full_bundle(destination, model=model)
    except (fullbundle.FullBundleError, OSError, SystemExit) as exc:
        ui.error(str(exc))
        return 1
    ui.ok(f"full bundle: {result.target}")
    ui.ok(f"model: {result.model_file}")
    print(f"  start it with: {result.target / 'launch' / 'offgrid.sh'} chat")
    return 0


def _distribution_wizard(ui: UI, workspace_root: Optional[Path] = None) -> int:
    from . import portable

    print()
    print(ui.paint("  OffGrid distribution wizard", "\033[1m"))
    print("  1  Build a portable zip and single-file .pyz")
    print("  2  Install a bundle on a mounted device")
    print("  3  List mounted device directories")
    print("  4  Build a full offline USB bundle (portable Python, llama.cpp, model)")
    print("  q  Quit")
    try:
        choice = input("  choice [1-4, q]: ").strip().lower()
    except EOFError:
        return 1
    if choice in ("q", "quit", ""):
        return 0

    if choice == "4":
        return _full_bundle_wizard(ui, workspace_root)

    if choice == "3":
        devices = portable.connected_devices()
        if not devices:
            ui.warn("no mounted device directories found; pass the mount path directly with --to")
        for device in devices:
            print(f"  {device.path}  ({device.label})")
        return 0

    if choice == "1":
        raw = input(f"  output zip [{portable.DEFAULT_BUNDLE}]: ").strip()
        destination = Path(raw) if raw else portable.DEFAULT_BUNDLE
        with_tests = input("  include tests? [y/N]: ").strip().lower() in ("y", "yes")
        try:
            zip_path, pyz_path = portable.build_distribution(
                destination, with_tests=with_tests, force=False
            )
        except (portable.PortableError, OSError) as exc:
            ui.error(str(exc))
            return 1
        ui.ok(f"portable zip: {zip_path}")
        ui.ok(f"single-file app: {pyz_path}")
        return 0

    if choice == "2":
        devices = portable.connected_devices()
        if devices:
            print("  mounted devices:")
            for index, device in enumerate(devices, 1):
                print(f"    {index}. {device.path}  ({device.label})")
        target = input("  mounted device directory: ").strip()
        if not target:
            ui.error("no target given")
            return 2
        default = portable.find_default_bundle() or portable.DEFAULT_BUNDLE
        raw_bundle = input(f"  bundle zip, pyz, or full-bundle directory [{default}]: ").strip()
        bundle = Path(raw_bundle) if raw_bundle else default
        print(f"  install {bundle} into {target}")
        print("  This copies files to mounted storage; it is not a raw disk flash.")
        try:
            answer = input("  type 'install' to continue: ").strip().lower()
        except EOFError:
            return 1
        if answer != "install":
            ui.info("cancelled")
            return 0
        target_path = Path(target)
        try:
            print(f"  checking drive {target_path}...")
            report = portable.check_usb_drive(
                target_path,
                bundle,
                require_exfat=portable.is_mount_point(target_path),
            )
            print(f"  drive check: {report.filesystem}, {report.free_gb:.1f} GB free")
            if report.model_files:
                print(f"  model SHA-256 verified: {', '.join(report.model_files)}")
            else:
                print("  model checksum: not applicable (no model in this bundle)")
            destination = portable.install_bundle(bundle, target_path)
        except (portable.PortableError, OSError) as exc:
            ui.error(str(exc))
            return 1
        ui.ok(f"installed to {destination}")
        return 0

    ui.error("unknown choice")
    return 2


def _print_drive_report(ui: UI, report: Any) -> None:
    ui.ok(f"drive ready: {report.target}")
    print(f"  filesystem  {report.filesystem}")
    print(f"  free        {report.free_gb:.1f} GB")
    print(f"  required    {report.required_gb:.1f} GB")
    if report.model_files:
        print(f"  model       {', '.join(report.model_files)} (SHA-256 verified)")
    else:
        print("  model       none in this bundle; checksum not applicable")


def cmd_distribute(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from . import portable

    del config
    if getattr(args, "wizard", False):
        return _distribution_wizard(ui, workspace.root)
    if not any(
        (
            getattr(args, "build", None) is not None,
            getattr(args, "list_devices", False),
            bool(getattr(args, "to", "")),
            bool(getattr(args, "check_drive", "")),
        )
    ):
        return _distribution_wizard(ui, workspace.root)

    payload: Dict[str, Any] = {}
    built_zip: Optional[Path] = None
    try:
        if getattr(args, "build", None) is not None:
            destination = Path(args.build) if args.build else portable.DEFAULT_BUNDLE
            zip_path, pyz_path = portable.build_distribution(
                destination, with_tests=args.with_tests, force=args.force
            )
            built_zip = zip_path
            payload["built"] = {"zip": str(zip_path), "pyz": str(pyz_path)}
            if not args.json:
                ui.ok(f"portable zip: {zip_path}")
                ui.ok(f"single-file app: {pyz_path}")

        if getattr(args, "check_drive", ""):
            check_bundle = (
                Path(args.bundle)
                if args.bundle
                else (built_zip or portable.find_default_bundle())
            )
            if check_bundle is None:
                ui.error("no bundle found; pass --bundle PATH or build one with --build")
                return 1
            if not args.json:
                print(f"  checking drive {args.check_drive}...")
            report = portable.check_usb_drive(Path(args.check_drive), check_bundle)
            payload["drive_check"] = report.as_dict()
            if not args.json:
                _print_drive_report(ui, report)
            if not getattr(args, "to", ""):
                if args.json:
                    print(json.dumps(payload, indent=2))
                return 0

        if getattr(args, "list_devices", False):
            devices = portable.connected_devices()
            payload["devices"] = [device.as_dict() for device in devices]
            if not args.json:
                if not devices:
                    ui.info("no mounted device directories found")
                for device in devices:
                    print(f"  {device.path}  ({device.label})")

        if getattr(args, "to", ""):
            bundle = Path(args.bundle) if args.bundle else (built_zip or portable.find_default_bundle())
            if bundle is None:
                ui.error("no bundle found; pass --bundle PATH or build one with --build")
                return 1
            if not args.dry_run and not args.yes:
                if not sys.stdin.isatty():
                    ui.error("refusing to install without confirmation; pass --yes")
                    return 2
                print(f"  copy {bundle} to {args.to}")
                print("  This writes into mounted storage. It is not a raw block-device flash.")
                answer = input("  type 'install' to continue: ").strip().lower()
                if answer != "install":
                    ui.info("cancelled")
                    return 0
            target = Path(args.to)
            if not args.json:
                print(f"  checking drive {target}...")
            report = portable.check_usb_drive(
                target,
                bundle,
                require_exfat=portable.is_mount_point(target),
            )
            if not args.json:
                print(
                    f"  drive check: {report.filesystem}, "
                    f"{report.free_gb:.1f} GB free"
                )
                if report.model_files:
                    print(f"  model SHA-256 verified: {', '.join(report.model_files)}")
                else:
                    print("  model checksum: not applicable (no model in this bundle)")
            destination = portable.install_bundle(
                bundle, target, force=args.force, dry_run=args.dry_run
            )
            payload["installed"] = str(destination)
            if not args.json:
                verb = "would install" if args.dry_run else "installed"
                ui.ok(f"{verb} to {destination}")
    except (portable.PortableError, OSError) as exc:
        ui.error(str(exc))
        return 1

    if args.json:
        print(json.dumps(payload, indent=2))
    return 0


def cmd_desktop(args: argparse.Namespace) -> int:
    from . import desktop as desktop_module

    action = (getattr(args, "action", "install") or "install").lower()
    desktop_dir = (
        Path(args.desktop).expanduser() if getattr(args, "desktop", "") else None
    )
    root = Path(args.root).expanduser() if getattr(args, "root", "") else None
    try:
        if action == "path":
            path = desktop_module.shortcut_path(desktop_dir=desktop_dir)
            payload = {"action": "path", "path": str(path), "exists": path.exists()}
        elif action == "remove":
            removed = desktop_module.remove(
                desktop_dir=desktop_dir, force=bool(getattr(args, "force", False))
            )
            payload = {
                "action": "remove",
                "path": str(removed) if removed is not None else "",
                "removed": removed is not None,
            }
        else:
            shortcut = desktop_module.install(
                desktop_dir=desktop_dir,
                root=root,
                force=bool(getattr(args, "force", False)),
            )
            payload = {"action": "install", **shortcut.as_dict()}
    except desktop_module.DesktopError as exc:
        if bool(getattr(args, "json", False)):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"OffGrid: {exc}", file=sys.stderr)
        return 1

    payload["ok"] = True
    if bool(getattr(args, "json", False)):
        print(json.dumps(payload, indent=2))
        return 0

    if action == "path":
        print(payload["path"])
    elif action == "remove":
        if payload["removed"]:
            print(f"removed desktop shortcut: {payload['path']}")
        else:
            print("no desktop shortcut found")
    else:
        print(f"desktop shortcut: {payload['path']}")
        target = payload["target"]
        if payload["arguments"]:
            target += " " + " ".join(payload["arguments"])
        print(f"  target: {target}")
        print("  double-click it to start OffGrid.")
    return 0


def cmd_trust(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .audit import history
    from .trust import TRUST, posture, summary_line

    print()
    print(ui.paint("  what this software promises", "\033[1m"))
    for line in TRUST.splitlines():
        print("  " + line)
    print()
    print(ui.paint("  what it may do right now", "\033[1m"))
    for line in posture(config):
        print("  " + line)
    entries = history(workspace.root / config.security_history, limit=1)
    if entries:
        entry = entries[0]
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("t", 0)))
        total = (entry.get("counts") or {}).get("total", 0)
        print(f"  last security review  {stamp} - {entry.get('verdict', '?')} ({total} finding(s))")
    else:
        print("  last security review  none recorded yet")
    print()
    for line in summary_line(config):
        print("  " + line)
    print()
    return 0


def _report_sync_results(
    ui: UI, action: str, results: List[Dict[str, Any]], as_json: bool
) -> int:
    failed = sum(1 for item in results if item.get("error"))
    if as_json:
        print(json.dumps({"action": action, "peers": results, "failed": failed}, indent=2))
    else:
        for item in results:
            if item.get("push") is not None:
                counts = item["push"]
                print(
                    f"  push {item['peer']}: {counts.get('new', 0)} new, "
                    f"{counts.get('duplicates', 0)} duplicate(s)"
                )
            if item.get("pull") is not None:
                counts = item["pull"]
                print(
                    f"  pull {item['peer']}: {counts.get('new', 0)} new pending, "
                    f"{counts.get('duplicates', 0)} duplicate(s)"
                )
            if item.get("error"):
                ui.error(f"  {item['peer']}: {item['error']}")
        if action in ("pull", "run", "schedule") and any(
            item.get("pull") and item["pull"].get("new") for item in results
        ):
            ui.info("incoming lessons are pending; review with: offgrid memory review")
    return 1 if failed else 0


def cmd_sync(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .memory import MemoryStore
    from .sync import (
        SyncError,
        SyncServer,
        add_configured_peers,
        configured_peer_file,
        configured_peers,
        exchange,
        import_bundle,
        load_or_create_token,
        network_allowed,
        peer_config_path,
        read_export,
        recent_events,
        record_event,
        remove_configured_peers,
        scheduled_once,
        token_ready,
        validate_peer_url,
        write_export,
    )

    action = (args.action or "status").lower()
    terms = list(getattr(args, "terms", []) or [])
    as_json = bool(getattr(args, "json", False))
    peers = configured_peers(config, getattr(args, "peer", ()) or ())
    store = MemoryStore(Path(workspace.root) / config.memory_dir / "memory.db")
    try:
        if action == "status":
            stats = store.stats()
            events = recent_events(config, limit=10)
            root = Path(workspace.root)
            peer_config = peer_config_path(root)
            allow_http = bool(
                getattr(args, "allow_http", False) or config.sync_allow_http
            )
            try:
                managed_peers = configured_peer_file(root)
                peer_config_error = ""
            except SyncError as exc:
                managed_peers = []
                peer_config_error = str(exc)
            validation_peers = list(managed_peers)
            for peer in peers:
                if peer not in validation_peers:
                    validation_peers.append(peer)
            peer_validation = []
            for peer in validation_peers:
                try:
                    validate_peer_url(peer, allow_http=allow_http)
                except SyncError as exc:
                    peer_validation.append(
                        {"peer": peer, "valid": False, "error": str(exc)}
                    )
                else:
                    peer_validation.append(
                        {"peer": peer, "valid": True, "error": ""}
                    )
            invalid_peers = [
                item["peer"] for item in peer_validation if not item["valid"]
            ]
            strict = bool(getattr(args, "strict", False))
            strict_failed = strict and (
                bool(invalid_peers) or bool(peer_config_error)
            )
            payload = {
                "action": "status",
                "accepted": stats.get("total", 0),
                "pending": stats.get("pending", 0),
                "rejected": stats.get("rejected", 0),
                "peers": peers,
                "peer_config": str(peer_config),
                "peer_config_error": peer_config_error,
                "managed_peers": managed_peers,
                "peer_validation": peer_validation,
                "strict": strict,
                "strict_failed": strict_failed,
                "network": "offline" if config.offline or config.network == "deny" else "allowed",
                "token_ready": token_ready(config),
                "events": events,
            }
            if as_json:
                print(json.dumps(payload, indent=2))
                return 1 if strict_failed else 0
            ui.info(
                f"learning  {payload['accepted']} accepted, {payload['pending']} pending, "
                f"{payload['rejected']} rejected"
            )
            ui.info(f"network   {payload['network']}; token {'ready' if payload['token_ready'] else 'not created yet'}")
            ui.info(f"peer file {peer_config}")
            if peer_config_error:
                ui.warn(peer_config_error)
            if peer_validation:
                for item in peer_validation:
                    if item["valid"]:
                        print(f"  peer {item['peer']}  valid")
                    else:
                        print(f"  peer {item['peer']}  INVALID")
                        print(f"       {item['error']}")
            else:
                ui.info(
                    "peers     none configured; use `offgrid sync peers add URL` "
                    "or pass --peer"
                )
            if payload["pending"]:
                ui.info("review pending notes with: offgrid memory review")
            if events:
                print()
                print(ui.paint("  recent sync events", "\033[1m"))
                for event in reversed(events[-8:]):
                    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(event.get("t", 0)))
                    counts = event.get("counts") or {}
                    detail = ", ".join(f"{key} {value}" for key, value in counts.items())
                    error = f" - {event['error']}" if event.get("error") else ""
                    print(
                        f"  {stamp}  {event.get('action', '?')}  "
                        f"{event.get('peer') or '-'}  {detail}{error}"
                    )
            if strict_failed:
                if peer_config_error:
                    ui.error("strict mode: peer config could not be read")
                if invalid_peers:
                    ui.error(
                        "strict mode: invalid peer(s): " + ", ".join(invalid_peers)
                    )
            return 1 if strict_failed else 0

        if action == "peers":
            subaction = terms[0].lower() if terms else "list"
            root = Path(workspace.root)
            path = peer_config_path(root)
            allow_http = bool(
                getattr(args, "allow_http", False) or config.sync_allow_http
            )
            if subaction == "list":
                configured = configured_peer_file(root)
                payload = {
                    "action": "peers",
                    "subaction": "list",
                    "peers": configured,
                    "config": str(path),
                }
                if as_json:
                    print(json.dumps(payload, indent=2))
                else:
                    if configured:
                        for peer in configured:
                            print(f"  peer {peer}")
                    else:
                        ui.info("no sync peers configured")
                    ui.info(f"config {path}")
                return 0

            if subaction == "add":
                if len(terms) < 2:
                    ui.error("usage: offgrid sync peers add URL [URL ...]")
                    return 2
                try:
                    configured, requested, added, already, path = add_configured_peers(
                        root, terms[1:], allow_http=allow_http
                    )
                except SyncError as exc:
                    ui.error(str(exc))
                    return 1
                payload = {
                    "action": "peers",
                    "subaction": "add",
                    "requested": requested,
                    "added": bool(added),
                    "added_peers": added,
                    "already_configured": already,
                    "peers": configured,
                    "config": str(path),
                }
                if len(requested) == 1:
                    payload["peer"] = requested[0]
                if as_json:
                    print(json.dumps(payload, indent=2))
                else:
                    for url in added:
                        ui.ok(f"added sync peer {url}")
                    for url in already:
                        ui.info(f"sync peer already configured: {url}")
                    ui.info(f"config {path}")
                return 0

            if subaction == "remove":
                if len(terms) < 2:
                    ui.error("usage: offgrid sync peers remove URL [URL ...]")
                    return 2
                try:
                    configured, requested, removed, missing, path = remove_configured_peers(
                        root, terms[1:]
                    )
                except SyncError as exc:
                    ui.error(str(exc))
                    return 1
                payload = {
                    "action": "peers",
                    "subaction": "remove",
                    "requested": requested,
                    "removed": bool(removed),
                    "removed_peers": removed,
                    "missing": missing,
                    "peers": configured,
                    "config": str(path),
                }
                if len(requested) == 1:
                    payload["peer"] = requested[0]
                if as_json:
                    print(json.dumps(payload, indent=2))
                else:
                    for url in removed:
                        ui.ok(f"removed sync peer {url}")
                    for url in missing:
                        ui.error(f"sync peer is not configured: {url}")
                    if removed:
                        ui.info(f"config {path}")
                return 0 if not missing else 1

            ui.error("usage: offgrid sync peers list | add URL [URL ...] | remove URL [URL ...]")
            return 2

        if action == "export":
            if not terms:
                ui.error("usage: offgrid sync export PATH")
                return 2
            target = Path(terms[0]).expanduser()
            bundle = write_export(store, target, source=socket.gethostname())
            counts = {"exported": len(bundle["lessons"])}
            record_event(config, "export", peer=str(target), counts=counts)
            if as_json:
                print(json.dumps({"action": "export", "path": str(target), "counts": counts}, indent=2))
            else:
                ui.ok(f"wrote {counts['exported']} accepted lesson(s) to {target}")
                ui.info("this file contains learning notes; it is private, so move it securely")
            return 0

        if action == "import":
            if not terms:
                ui.error("usage: offgrid sync import PATH")
                return 2
            source = Path(terms[0]).expanduser()
            bundle = read_export(source)
            counts = import_bundle(store, bundle, source=f"file:{source.name}")
            record_event(config, "import", peer=str(source), counts=counts)
            if as_json:
                print(json.dumps({"action": "import", "path": str(source), "counts": counts}, indent=2))
            else:
                ui.ok(
                    f"imported {counts['new']} new lesson(s) as pending; "
                    f"{counts['duplicates']} duplicate(s), {counts['skipped']} skipped"
                )
                if counts["new"]:
                    ui.info("nothing is active yet; review with: offgrid memory review")
            return 0

        if action == "serve":
            if config.offline or config.network == "deny":
                ui.error("sync serve needs networking; remove --offline or set network to allow")
                return 1
            from .keyrotation import SecurityGuard

            guard = SecurityGuard(config)
            if guard.locked_down():
                ui.error(
                    "security lockdown is active; run `offgrid security status`, then "
                    "`offgrid security unlock` before serving"
                )
                return 1
            token = str(getattr(args, "token", "") or "") or load_or_create_token(config)
            requested_port = int(getattr(args, "port", 0) or 0)
            server = SyncServer(
                config, store, token, port=requested_port or None
            )
            try:
                port = server.start(host=str(getattr(args, "host", "0.0.0.0") or "0.0.0.0"))
            except OSError as exc:
                ui.error(f"could not listen for sync peers: {exc}")
                return 1
            ui.ok(f"sync server listening on {args.host}:{port}")
            ui.info("peers must send the shared token; only accepted lessons are served")
            ui.info("incoming lessons are pending until you accept them with `offgrid memory review`")
            if args.host not in ("127.0.0.1", "localhost", "::1"):
                ui.warn("HTTP is not encrypted; put this behind a TLS reverse proxy before internet use")
            ui.info("keys: a local rotation is applied automatically; peers must use the new token")
            ui.info("press Ctrl-C to stop")
            locked = False
            shown_token = token
            try:
                while not guard.locked_down():
                    if server.token != shown_token:
                        shown_token = server.token
                        ui.info(
                            "keys rotated: the sync server now uses the rotated token; "
                            "update your peers"
                        )
                    time.sleep(1)
                locked = guard.locked_down()
            except KeyboardInterrupt:
                print()
                ui.info("sync server stopped")
            finally:
                server.stop()
            if locked:
                ui.warn(
                    "security lockdown stopped the sync server; check `offgrid security status`, "
                    "then run `offgrid security unlock` before starting it again"
                )
            return 0

        if action == "schedule":
            interval = float(
                config.sync_interval
                if getattr(args, "interval", None) is None
                else args.interval
            )
            if interval <= 0:
                ui.error("--interval must be greater than zero")
                return 2
            if not network_allowed(config):
                message = (
                    "scheduled sync needs networking; remove --offline or set network to allow"
                )
                record_event(config, "schedule", error=message)
                ui.error(message)
                return 1
            if not peers:
                message = (
                    "no sync peers configured; add one with `offgrid sync peers add URL` "
                    "or pass --peer URL"
                )
                record_event(config, "schedule", error=message)
                ui.error(message)
                return 2
            token = str(getattr(args, "token", "") or "") or None
            allow_http = bool(getattr(args, "allow_http", False) or config.sync_allow_http)
            if getattr(args, "once", False):
                try:
                    results = scheduled_once(
                        config, store, peers, token=token, allow_http=allow_http
                    )
                except SyncError as exc:
                    ui.error(str(exc))
                    return 1
                return _report_sync_results(ui, "schedule", results, as_json)
            ui.ok(f"scheduled sync every {interval:g}s; Ctrl-C to stop")
            ui.info("each pass requires networking and records every exchange")
            try:
                while True:
                    try:
                        results = scheduled_once(
                            config, store, peers, token=token, allow_http=allow_http
                        )
                    except SyncError as exc:
                        ui.error(str(exc))
                        return 1
                    _report_sync_results(ui, "schedule", results, as_json)
                    time.sleep(interval)
            except KeyboardInterrupt:
                print()
                ui.info("scheduled sync stopped")
            return 0

        if config.offline or config.network == "deny":
            ui.error("sync push/pull/run needs networking; remove --offline or set network to allow")
            return 1
        if not peers:
            ui.error(
                "no sync peers configured; add one with `offgrid sync peers add URL` "
                "or pass --peer URL"
            )
            return 2
        token = str(getattr(args, "token", "") or "") or load_or_create_token(config)
        allow_http = bool(getattr(args, "allow_http", False) or config.sync_allow_http)
        results = exchange(
            config, store, peers, action=action, token=token, allow_http=allow_http
        )
        return _report_sync_results(ui, action, results, as_json)
    except SyncError as exc:
        ui.error(str(exc))
        return 1
    finally:
        store.close()


def _hub_stamp(value: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(value or 0)))
    except (TypeError, ValueError, OSError):
        return "?"


def cmd_hub(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .hub import (
        HubError,
        HubNode,
        HubServer,
        discover_hubs,
        fine_print,
        printable,
        public_peer,
        recent_events,
        validate_hub_url,
    )
    from .sync import network_allowed

    action = (getattr(args, "action", "status") or "status").lower()
    terms = [str(term) for term in (getattr(args, "terms", []) or [])]
    as_json = bool(getattr(args, "json", False))
    if getattr(args, "allow_http", False):
        config.hub_allow_http = True
    allow_http = bool(getattr(args, "allow_http", False) or config.hub_allow_http)

    def network_ok() -> bool:
        if not network_allowed(config):
            ui.error("hub networking is off; remove --offline or set network to allow")
            return False
        return True

    def print_send_peers(outcome: Dict[str, Any]) -> None:
        for item in outcome.get("peers") or []:
            name = printable(item.get("name"), 48)
            if item.get("ok"):
                print(f"  sent to {name}  {printable(item.get('url'), 200)}")
            else:
                ui.error(f"  {name}: {printable(item.get('error'), 200)}")

    def drone_line(payload: Dict[str, Any]) -> str:
        parts = [str(payload.get("status") or "ok")]
        if payload.get("battery") is not None:
            parts.append(f"battery {payload.get('battery')}%")
        if payload.get("lat") is not None and payload.get("lon") is not None:
            parts.append(f"at {payload.get('lat')},{payload.get('lon')}")
        if payload.get("alt") is not None:
            parts.append(f"alt {payload.get('alt')} m")
        if payload.get("note"):
            parts.append(str(payload.get("note")))
        return "  ".join(parts)

    def item_lines(item: Dict[str, Any], compact: bool = True) -> List[str]:
        kind = item.get("kind", "?")
        direction = item.get("direction", "")
        payload = item.get("payload") or {}
        label = item.get("peer_name") or ("mesh" if direction == "out" else "friend")
        who = printable(label, 48)
        where = f"from {who}" if direction == "in" else f"to {who}"
        lines = [
            f"#{item.get('seq')}  {kind}  {where}  [{item.get('status')}]  "
            f"{_hub_stamp(item.get('created'))}"
        ]
        if kind == "help_request":
            lines.append("    " + printable(payload.get("question"), 400 if compact else 4000))
            if direction == "in" and item.get("status") != "answered":
                lines.append(f"    answer: offgrid hub answer {item.get('seq')} \"...\"")
        elif kind == "help_answer":
            lines.append("    " + printable(payload.get("answer"), 400 if compact else 8000))
        elif kind == "improve_share":
            summary = printable(payload.get("summary"), 300 if compact else 4000) or "(no summary)"
            lines.append("    request " + printable(payload.get("request_id"), 80) + ": " + summary)
            files = payload.get("files") or []
            if files:
                names = ", ".join(printable(f.get("path"), 80) for f in files[:6])
                more = f" (+{len(files) - 6} more)" if len(files) > 6 else ""
                lines.append("    files: " + names + more)
            if compact:
                if direction == "in":
                    lines.append(
                        f"    read: offgrid hub show {item.get('seq')}   "
                        f"review: offgrid hub review {item.get('seq')} approve|reject --note \"...\""
                    )
            else:
                diff = printable(payload.get("diff"), 30000)
                lines.append(diff if diff else "(no diff recorded)")
                if payload.get("diff_trimmed"):
                    lines.append("(the diff was trimmed when it was shared)")
        elif kind == "improve_review":
            note = printable(payload.get("note"), 300 if compact else 2000)
            lines.append(
                f"    request {printable(payload.get('request_id'), 80)}: {payload.get('verdict')}"
                + (f" - {note}" if note else "")
            )
        elif kind == "lesson_batch":
            counts = payload.get("counts") or {}
            lines.append("    " + ", ".join(f"{key} {value}" for key, value in counts.items()))
            if direction == "in" and counts.get("new"):
                lines.append("    new lessons are pending; review with: offgrid memory review")
            if direction == "in" and counts.get("quarantined"):
                lines.append("    questionable lessons are quarantined; inspect with: offgrid memory quarantine")
        elif kind == "pong":
            lines.append("    mesh reply from " + printable(payload.get("node"), 48))
        elif kind == "ping":
            lines.append("    mesh ping sent; replies land here while `offgrid hub serve` is running")
        elif kind == "direct_msg":
            lines.append("    " + printable(payload.get("text"), 400 if compact else 8000))
        elif kind == "channel_msg":
            lines.append(
                "    #" + printable(payload.get("channel"), 40) + ": "
                + printable(payload.get("text"), 400 if compact else 4000)
            )
        elif kind == "alert":
            level = printable(payload.get("level") or "warning", 16)
            expires = payload.get("expires")
            tail = f"  (ends {_hub_stamp(expires)})" if isinstance(expires, (int, float)) else ""
            lines.append("    [" + level + "] " + printable(payload.get("text"), 500) + tail)
            alert_id = str(payload.get("alert_id") or item.get("envelope_id") or "")
            if alert_id and direction == "in" and item.get("status") != "acked":
                lines.append(f"    acknowledge: offgrid hub alert ack {alert_id[:8]}")
        elif kind == "alert_ack":
            lines.append(
                "    alert " + printable(payload.get("alert"), 16)[:8]
                + " acknowledged by " + printable(payload.get("by"), 48)
            )
        elif kind == "drone_report":
            lines.append(
                "    drone " + printable(payload.get("drone"), 24) + ": " + printable(drone_line(payload), 500)
                + "  (channel " + printable(payload.get("channel"), 40) + ")"
            )
        return lines

    if action == "discover":
        if not network_ok():
            return 1
        wait = getattr(args, "timeout", None)
        discovery_base = int(getattr(args, "port", 0) or 0) or int(config.hub_port)
        nodes = discover_hubs(
            discovery_base + 1, timeout=float(wait if wait is not None else 1.5)
        )
        if as_json:
            print(json.dumps({"action": "discover", "nodes": nodes}, indent=2))
            return 0
        if not nodes:
            ui.info("no OffGrid hub answered on this LAN")
            ui.info("friends elsewhere can still link directly with an invite code")
            return 0
        for found in nodes:
            print(
                f"  {printable(found.get('name'), 48)}  {printable(found.get('url'), 200)}  "
                f"node {str(found.get('node_id'))[:8]}"
            )
        ui.info("discovery does not add or trust anyone; exchange invite codes to link hubs")
        return 0

    requested_port = int(getattr(args, "port", 0) or 0) or int(config.hub_port)
    node = None
    try:
        node = HubNode(config, name=str(getattr(args, "name", "") or ""), port=requested_port)

        if action == "status":
            stats = node.memory.stats()
            inbox_stats = node.store.stats()
            peers = [public_peer(peer) for peer in node.peers.peers()]
            security = node.security.summary()
            payload = {
                "action": "status",
                "node": {
                    "node_id": node.identity.node_id,
                    "name": node.identity.name,
                    "port": node.port,
                    "url": node.url or node.advertised_url(),
                    "hub_dir": str(node.directory),
                },
                "network": "allowed" if network_allowed(config) else "offline",
                "security": security,
                "peers": peers,
                "invites": [invite["name"] for invite in node.peers.invites()],
                "lessons": {
                    "accepted": int(stats.get("total", 0)),
                    "pending": int(stats.get("pending", 0)),
                },
                "inbox": inbox_stats,
                "channels": node.channels(),
                "alerts": {"active": len(node.alerts())},
                "outbox": node.store.outbox_count(),
                "crypto": fine_print(),
                "events": recent_events(node.directory, limit=10),
            }
            if as_json:
                print(json.dumps(payload, indent=2))
                return 0
            ui.info(f"node      {node.identity.name} ({node.identity.node_id})")
            ui.info(f"hub dir   {node.directory}")
            ui.info(
                f"network   {payload['network']}; friends reach you at "
                f"{printable(payload['node']['url'], 200)}"
            )
            if peers:
                for peer in peers:
                    state = "ok" if peer["last_seen"] else "not checked yet"
                    if peer["last_error"]:
                        state = "last error: " + printable(peer["last_error"], 80)
                    print(
                        f"  peer {printable(peer['name'], 24):<24} {printable(peer['url'], 200)}  "
                        f"node {peer['node_id'][:8]}  {state}"
                    )
            else:
                ui.info("peers     none yet; create an invite with `offgrid hub invite NAME`")
            if payload["invites"]:
                ui.info(
                    "invites   waiting to be used: "
                    + ", ".join(printable(name, 48) for name in payload["invites"])
                )
            ui.info(
                f"lessons   {payload['lessons']['accepted']} accepted, "
                f"{payload['lessons']['pending']} pending"
            )
            ui.info(
                f"inbox     {inbox_stats['total']} item(s), {inbox_stats['open']} open request(s), "
                f"{inbox_stats['new']} unread"
            )
            channel_names = ", ".join(printable(c["name"], 32) for c in payload["channels"])
            ui.info(
                f"channels  {len(payload['channels'])}"
                + (f" ({channel_names})" if channel_names else "")
                + f"; alerts active {payload['alerts']['active']}; outbox queued {payload['outbox']}"
            )
            ui.info(f"crypto    {fine_print()}")
            ui.info(
                "security  keys generation "
                f"{security.get('generation', 0)}; lockdown "
                + ("ON" if security.get("locked_down") else "off")
                + f"; decoys {security.get('decoys_active', 0)} active; blocked "
                f"{security.get('blocked_count', 0)}"
            )
            events = payload["events"]
            if events:
                print()
                print(ui.paint("  recent hub events", "\033[1m"))
                for event in reversed(events[-8:]):
                    counts = event.get("counts") or {}
                    detail = ", ".join(f"{key} {value}" for key, value in counts.items())
                    error = (
                        f" - {printable(event.get('error'), 120)}" if event.get("error") else ""
                    )
                    print(
                        f"  {_hub_stamp(event.get('t'))}  {event.get('action', '?')}  "
                        f"{printable(event.get('peer') or '-', 40)}  {detail}{error}"
                    )
            return 0

        if action == "invite":
            if not terms:
                ui.error("usage: offgrid hub invite NAME [--url URL]")
                return 2
            payload = node.create_invite(terms[0], url=str(getattr(args, "url", "") or ""))
            if as_json:
                print(json.dumps({"action": "invite", **payload}, indent=2))
                return 0
            ui.ok(f"invite for {payload['friend']} created (single use)")
            ui.info(f"it expires {_hub_stamp(payload['expires'])}")
            print()
            print(f"  {payload['invite']}")
            print()
            ui.info(f"this code points friends at: {printable(payload['url'], 200)}")
            ui.info('the friend runs: offgrid hub join "<code above>"')
            if payload["url"].startswith("http://"):
                ui.info(
                    "plain http:// links need --allow-http on both hubs (trusted LAN only)"
                )
            ui.warn("the code contains a one-time secret; send it privately, like a password")
            ui.info("your hub must be running for them to join: offgrid hub serve")
            return 0

        if action == "join":
            if not terms:
                ui.error("usage: offgrid hub join CODE [--url URL]")
                return 2
            if not network_ok():
                return 1
            result = node.join(
                terms[0],
                advertise_url=str(getattr(args, "url", "") or ""),
                allow_http=allow_http,
            )
            if as_json:
                print(json.dumps({"action": "join", **result}, indent=2))
                return 0
            ui.ok(
                f"joined the hub of {printable(result['peer']['name'], 48)} "
                f"at {printable(result['peer']['url'], 200)}"
            )
            ui.info(f"they will reach you at {printable(result['advertised_url'], 200)}")
            ui.info("both hubs must run `offgrid hub serve` to talk; check with `offgrid hub ping`")
            return 0

        if action == "peers":
            sub = terms[0].lower() if terms else "list"
            if sub == "list":
                peers = [public_peer(peer) for peer in node.peers.peers()]
                if as_json:
                    print(
                        json.dumps(
                            {"action": "peers", "subaction": "list", "peers": peers}, indent=2
                        )
                    )
                    return 0
                if not peers:
                    ui.info("no hub peers yet; create an invite with `offgrid hub invite NAME`")
                    return 0
                for peer in peers:
                    state = "ok" if peer["last_seen"] else "not checked yet"
                    if peer["last_error"]:
                        state = "last error: " + printable(peer["last_error"], 80)
                    print(
                        f"  {printable(peer['name'], 24):<24} {printable(peer['url'], 200)}  "
                        f"node {peer['node_id'][:8]}  {state}"
                    )
                return 0
            if sub == "remove":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub peers remove NAME [NAME ...]")
                    return 2
                removed: List[str] = []
                missing: List[str] = []
                for name in terms[1:]:
                    (removed if node.remove_peer(name) else missing).append(name)
                payload = {
                    "action": "peers",
                    "subaction": "remove",
                    "removed": removed,
                    "missing": missing,
                    "peers": [public_peer(peer) for peer in node.peers.peers()],
                }
                if as_json:
                    print(json.dumps(payload, indent=2))
                else:
                    for name in removed:
                        ui.ok(
                            f"removed hub peer {printable(name, 48)}; their token no longer works here"
                        )
                    for name in missing:
                        ui.error(f"hub peer is not configured: {printable(name, 48)}")
                return 0 if not missing else 1
            ui.error("usage: offgrid hub peers list | remove NAME [NAME ...]")
            return 2

        if action == "ping":
            if not network_ok():
                return 1
            if getattr(args, "mesh", False):
                outcome = node.mesh_ping()
                summary = {
                    "action": "ping",
                    "mesh": True,
                    "envelope_id": outcome["envelope"]["id"],
                    "inbox": outcome["inbox"],
                    "peers": outcome["peers"],
                    "sent": outcome["sent"],
                    "failed": outcome["failed"],
                }
                if as_json:
                    print(json.dumps(summary, indent=2))
                else:
                    print_send_peers(outcome)
                    if outcome["sent"]:
                        ui.ok(f"mesh ping sent to {outcome['sent']} peer(s)")
                        ui.info("replies land in your inbox while `offgrid hub serve` is running")
                    else:
                        ui.error("the mesh ping reached no peer")
                return 0 if outcome["sent"] else 1
            results = node.ping(terms)
            failed = sum(1 for item in results if not item["ok"])
            if as_json:
                print(
                    json.dumps(
                        {"action": "ping", "mesh": False, "peers": results, "failed": failed},
                        indent=2,
                    )
                )
            else:
                for item in results:
                    if item["ok"]:
                        ui.ok(
                            f"{printable(item['name'], 24):<24} "
                            f"{printable(item['url'], 200)}  {item['latency_ms']} ms"
                        )
                    else:
                        ui.error(
                            f"{printable(item['name'], 24):<24} "
                            f"{printable(item['url'], 200)}  {printable(item['error'], 160)}"
                        )
            return 1 if failed else 0

        if action == "share":
            if not network_ok():
                return 1
            outcome = node.share_lessons()
            summary = {
                "action": "share",
                "envelope_id": outcome["envelope"]["id"],
                "lessons": outcome["lessons"],
                "total": outcome["total"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"] or outcome["queued"]:
                    if outcome["sent"]:
                        ui.ok(f"shared {outcome['lessons']} accepted lesson(s) with the mesh")
                    else:
                        ui.ok(
                            f"queued {outcome['lessons']} accepted lesson(s) for "
                            f"{outcome['queued']} offline peer(s)"
                        )
                    if outcome["queued"]:
                        ui.info(
                            f"queued for {outcome['queued']} offline peer(s); retried while `offgrid hub serve` is running"
                        )
                    if outcome["total"] > outcome["lessons"]:
                        ui.warn(
                            f"{outcome['total'] - outcome['lessons']} older lesson(s) did not fit "
                            "in one envelope and were not sent"
                        )
                    if outcome["sent"]:
                        ui.info(
                            "friends relay it; every incoming lesson stays pending until that friend accepts it"
                        )
                else:
                    ui.error("no peer accepted the lessons")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "ask":
            question = " ".join(terms).strip()
            if not question:
                ui.error('usage: offgrid hub ask "what do you need help with?"')
                return 2
            if not network_ok():
                return 1
            outcome = node.ask(question)
            summary = {
                "action": "ask",
                "envelope_id": outcome["envelope"]["id"],
                "inbox": outcome["inbox"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"] or outcome["queued"]:
                    ui.ok(f"help request #{outcome['inbox']} sent to the mesh")
                    if outcome["queued"]:
                        ui.info(f"queued for {outcome['queued']} offline friend(s); it is delivered when they return")
                    ui.info(
                        "answers land in your inbox while `offgrid hub serve` is running: offgrid hub inbox"
                    )
                else:
                    ui.error("the help request reached no peer")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "inbox":
            items = node.inbox(limit=500 if getattr(args, "all", False) else 50)
            if as_json:
                print(json.dumps({"action": "inbox", "items": items}, indent=2))
                return 0
            if not items:
                ui.info("hub inbox is empty")
                return 0
            for item in items:
                for line in item_lines(item, compact=True):
                    for physical in line.splitlines() or [""]:
                        print("  " + physical)
            return 0

        if action == "show":
            if not terms or not terms[0].isdigit():
                ui.error("usage: offgrid hub show INBOX_ID")
                return 2
            item = node.get_inbox(int(terms[0]))
            if item is None:
                ui.error(f"no hub inbox item #{terms[0]}")
                return 1
            if as_json:
                print(json.dumps({"action": "show", "item": item}, indent=2))
                return 0
            for line in item_lines(item, compact=False):
                for physical in line.splitlines() or [""]:
                    print("  " + physical)
            return 0

        if action == "answer":
            if len(terms) < 2 or not terms[0].isdigit():
                ui.error('usage: offgrid hub answer INBOX_ID "your answer"')
                return 2
            if not network_ok():
                return 1
            outcome = node.answer(int(terms[0]), " ".join(terms[1:]).strip())
            summary = {
                "action": "answer",
                "inbox": int(terms[0]),
                "envelope_id": outcome["envelope"]["id"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"]:
                    ui.ok(f"answer sent for help request #{terms[0]}")
                elif outcome["queued"]:
                    ui.ok(
                        f"answer queued for help request #{terms[0]} ({outcome['queued']} offline friend(s))"
                    )
                if outcome["queued"] and outcome["sent"]:
                    ui.info(f"also queued for {outcome['queued']} offline friend(s)")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "share-improve":
            if len(terms) != 1:
                ui.error("usage: offgrid hub share-improve REQUEST_ID")
                return 2
            if not network_ok():
                return 1
            improver = SelfImprover(workspace, config, None, ui)
            outcome = node.share_improvement(terms[0], improver)
            summary = {
                "action": "share-improve",
                "request_id": outcome["request_id"],
                "envelope_id": outcome["envelope"]["id"],
                "inbox": outcome["inbox"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"] or outcome["queued"]:
                    if outcome["sent"]:
                        ui.ok(f"shared improvement {outcome['request_id']} with the mesh")
                    else:
                        ui.ok(
                            f"queued improvement {outcome['request_id']} for {outcome['queued']} offline friend(s)"
                        )
                    ui.info(
                        "the diff leaves this machine; friends' verdicts are advisory and never apply it"
                    )
                    ui.info(
                        "their reviews arrive in your inbox and show in: offgrid improve show "
                        + outcome["request_id"]
                    )
                else:
                    ui.error("no peer accepted the improvement request")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "review":
            if (
                len(terms) < 2
                or not terms[0].isdigit()
                or terms[1].lower() not in ("approve", "reject")
            ):
                ui.error("usage: offgrid hub review INBOX_ID approve|reject [--note TEXT]")
                return 2
            if not network_ok():
                return 1
            verdict = terms[1].lower()
            outcome = node.review_improvement(
                int(terms[0]), verdict, note=str(getattr(args, "note", "") or "")
            )
            summary = {
                "action": "review",
                "inbox": int(terms[0]),
                "verdict": verdict,
                "envelope_id": outcome["envelope"]["id"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"]:
                    ui.ok(f"review sent for inbox item #{terms[0]}: {verdict}")
                elif outcome["queued"]:
                    ui.ok(f"review queued for inbox item #{terms[0]}: {verdict}")
                ui.info("your verdict is advice; only the owner of that hub can apply the change")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "channel":
            sub = terms[0].lower() if terms else "list"
            if sub == "list":
                channels = node.channels()
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "list", "channels": channels}, indent=2))
                    return 0
                if not channels:
                    ui.info("no channels yet; create one with `offgrid hub channel create NAME`")
                    return 0
                for channel in channels:
                    extra = f"  wardens {len(channel['wardens'])}" if channel["kind"] == "alert" else ""
                    print(
                        f"  {printable(channel['name'], 24):<24} {channel['kind']:<6} "
                        f"{channel['channel_id']}{extra}"
                    )
                return 0
            if sub == "create":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub channel create NAME [--alert] [--warden NODE_ID ...]")
                    return 2
                channel = node.create_channel(
                    " ".join(terms[1:]),
                    kind="alert" if getattr(args, "alert", False) else "chat",
                    wardens=list(getattr(args, "warden", []) or []),
                )
                public = {key: value for key, value in channel.items() if key != "key"}
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "create", **public}, indent=2))
                    return 0
                ui.ok(f"channel {printable(channel['name'], 48)} created ({channel['kind']})")
                if channel["kind"] == "alert":
                    ui.info("you are a warden; only wardens can send alerts on this channel")
                ui.info(f"make an invite code: offgrid hub channel invite {printable(channel['name'], 48)}")
                return 0
            if sub == "invite":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub channel invite NAME [--warden NODE_ID ...]")
                    return 2
                payload = node.channel_invite(
                    terms[1], extra_wardens=list(getattr(args, "warden", []) or [])
                )
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "invite", **payload}, indent=2))
                    return 0
                ui.ok(f"channel invite for {printable(payload['name'], 48)} created ({payload['kind']})")
                ui.info(f"it expires {_hub_stamp(payload['expires'])}")
                print()
                print(f"  {payload['invite']}")
                print()
                ui.info('the friend runs: offgrid hub channel join "<code above>"')
                ui.warn("the code contains the channel key; send it privately, like a password")
                return 0
            if sub == "join":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub channel join CODE")
                    return 2
                channel = node.join_channel(terms[1])
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "join", "channel": channel}, indent=2))
                    return 0
                ui.ok(f"joined channel {printable(channel['name'], 48)} ({channel['kind']})")
                ui.info(
                    f"read it with: offgrid hub channel read {printable(channel['name'], 48)}"
                )
                return 0
            if sub == "leave":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub channel leave NAME")
                    return 2
                removed = node.leave_channel(terms[1])
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "leave", "channel": terms[1], "removed": removed}, indent=2))
                    return 0
                if removed:
                    ui.ok(f"left channel {printable(terms[1], 48)}")
                    return 0
                ui.error(f"no channel named {printable(terms[1], 48)}")
                return 1
            if sub == "send":
                if len(terms) < 3:
                    ui.error('usage: offgrid hub channel send NAME "message"')
                    return 2
                if not network_ok():
                    return 1
                outcome = node.channel_send(terms[1], " ".join(terms[2:]).strip())
                summary = {
                    "action": "channel",
                    "subaction": "send",
                    "channel": outcome["channel"],
                    "envelope_id": outcome["envelope"]["id"],
                    "peers": outcome["peers"],
                    "sent": outcome["sent"],
                    "queued": outcome["queued"],
                    "failed": outcome["failed"],
                }
                if as_json:
                    print(json.dumps(summary, indent=2))
                else:
                    print_send_peers(outcome)
                    if outcome["sent"] or outcome["queued"]:
                        ui.ok(f"message sent to channel {printable(outcome['channel'], 48)}")
                        if outcome["queued"]:
                            ui.info(f"queued for {outcome['queued']} offline friend(s); retried while serving")
                    else:
                        ui.error("no peer accepted the message")
                return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1
            if sub == "read":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub channel read NAME [--limit N]")
                    return 2
                limit = int(getattr(args, "limit", 50) or 50)
                messages = list(reversed(node.channel_read(terms[1], limit=limit)))
                if as_json:
                    print(json.dumps({"action": "channel", "subaction": "read", "channel": terms[1], "messages": messages}, indent=2))
                    return 0
                if not messages:
                    ui.info("no messages in this channel yet")
                    return 0
                for message in messages:
                    payload = message.get("payload") or {}
                    who = printable(payload.get("node") or message.get("origin_name"), 64)
                    if message.get("kind") == "drone":
                        print(
                            f"  {_hub_stamp(message.get('created'))}  [drone "
                            f"{printable(payload.get('drone'), 24)}] {who}: {printable(drone_line(payload), 400)}"
                        )
                    else:
                        print(
                            f"  {_hub_stamp(message.get('created'))}  {who}: "
                            f"{printable(payload.get('text'), 2000)}"
                        )
                return 0
            ui.error(
                "usage: offgrid hub channel list | create NAME | invite NAME | join CODE | "
                "leave NAME | send NAME TEXT | read NAME"
            )
            return 2

        if action == "alert":
            sub = terms[0].lower() if terms else "list"
            if sub == "list":
                show_all = bool(getattr(args, "all", False))
                alerts = node.alerts(include_expired=show_all, limit=500 if show_all else 100)
                if as_json:
                    print(json.dumps({"action": "alert", "subaction": "list", "alerts": alerts}, indent=2))
                    return 0
                if not alerts:
                    ui.info("no active alerts" if not show_all else "no alerts recorded")
                    return 0
                for alert in alerts:
                    acks = ", ".join(printable(a.get("name"), 56) for a in alert["acks"])
                    direction = "sent" if alert["direction"] == "out" else "received"
                    state = "expired" if alert["expired"] else "active"
                    print(
                        f"  {alert['alert_id'][:8]}  [{printable(alert['level'], 12)}]  "
                        f"{printable(alert['origin_name'], 64)}  {_hub_stamp(alert['created'])}  "
                        f"{direction}  {state}  ends {_hub_stamp(alert['expires'])}"
                    )
                    print("      " + printable(alert["text"], 500))
                    if alert["acks"]:
                        print("      acknowledged by: " + acks)
                    elif alert["direction"] == "in" and not alert["expired"]:
                        print(f"      acknowledge: offgrid hub alert ack {alert['alert_id'][:8]}")
                return 0
            if sub == "send":
                text = " ".join(terms[1:]).strip()
                if not text:
                    ui.error('usage: offgrid hub alert send [--level warning|info|emergency] [--channel NAME] [--minutes N] "text"')
                    return 2
                if not network_ok():
                    return 1
                outcome = node.send_alert(
                    text,
                    level=str(getattr(args, "level", "") or "warning"),
                    channel=str(getattr(args, "channel", "") or ""),
                    minutes=int(getattr(args, "minutes", 0) or 0),
                )
                summary = {
                    "action": "alert",
                    "subaction": "send",
                    "alert_id": outcome["alert_id"],
                    "level": outcome["level"],
                    "channel": outcome["channel"],
                    "expires": outcome["expires"],
                    "envelope_id": outcome["envelope"]["id"],
                    "peers": outcome["peers"],
                    "sent": outcome["sent"],
                    "queued": outcome["queued"],
                    "failed": outcome["failed"],
                }
                if as_json:
                    print(json.dumps(summary, indent=2))
                else:
                    print_send_peers(outcome)
                    if outcome["sent"] or outcome["queued"]:
                        ui.ok(
                            f"alert sent ({outcome['level']}) on channel "
                            f"{printable(outcome['channel'], 48)}; id {outcome['alert_id'][:8]}"
                        )
                        if outcome["queued"]:
                            ui.info(f"queued for {outcome['queued']} offline friend(s); retried while serving")
                    else:
                        ui.error("the alert reached no peer")
                return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1
            if sub == "ack":
                if len(terms) < 2:
                    ui.error("usage: offgrid hub alert ack ALERT_ID")
                    return 2
                if not network_ok():
                    return 1
                outcome = node.ack_alert(terms[1])
                summary = {
                    "action": "alert",
                    "subaction": "ack",
                    "alert": terms[1],
                    "envelope_id": outcome["envelope"]["id"],
                    "peers": outcome["peers"],
                    "sent": outcome["sent"],
                    "queued": outcome["queued"],
                }
                if as_json:
                    print(json.dumps(summary, indent=2))
                else:
                    print_send_peers(outcome)
                    ui.ok(f"acknowledged alert {printable(terms[1], 32)}")
                return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1
            ui.error("usage: offgrid hub alert list [--all] | send TEXT | ack ALERT_ID")
            return 2

        if action == "drone":
            sub = terms[0].lower() if terms else "list"
            if sub == "list":
                reports = node.drone_reports(limit=100)
                if as_json:
                    print(json.dumps({"action": "drone", "subaction": "list", "drones": reports}, indent=2))
                    return 0
                if not reports:
                    ui.info("no drone reports yet")
                    return 0
                for report in reports:
                    print(
                        f"  {printable(report.get('drone'), 24):<12} "
                        f"{printable(report.get('status'), 16):<12} {_hub_stamp(report.get('created'))}  "
                        f"{printable(drone_line(report), 400)}"
                    )
                    print(
                        f"      from {printable(report.get('origin_name'), 32)}  "
                        f"channel {printable(report.get('channel_name'), 32)}"
                    )
                return 0
            if sub == "report":
                if not str(getattr(args, "drone", "") or "").strip():
                    ui.error(
                        'usage: offgrid hub drone report --drone ID [--status STATUS] [--battery N] '
                        '[--lat X --lon Y] [--note TEXT] [--channel NAME]'
                    )
                    return 2
                if not network_ok():
                    return 1
                outcome = node.report_drone(
                    str(getattr(args, "drone", "") or ""),
                    status=str(getattr(args, "status", "") or "ok"),
                    battery=getattr(args, "battery", None),
                    lat=getattr(args, "lat", None),
                    lon=getattr(args, "lon", None),
                    alt=getattr(args, "alt", None),
                    note=" ".join(terms[1:]).strip() if len(terms) > 1 else "",
                    channel=str(getattr(args, "channel", "") or ""),
                )
                summary = {
                    "action": "drone",
                    "subaction": "report",
                    "drone": outcome["report"]["drone"],
                    "status": outcome["report"]["status"],
                    "channel": outcome["channel"],
                    "envelope_id": outcome["envelope"]["id"],
                    "report": outcome["report"],
                    "peers": outcome["peers"],
                    "sent": outcome["sent"],
                    "queued": outcome["queued"],
                    "failed": outcome["failed"],
                }
                if as_json:
                    print(json.dumps(summary, indent=2))
                else:
                    print_send_peers(outcome)
                    if outcome["sent"] or outcome["queued"]:
                        ui.ok(
                            f"drone report for {printable(outcome['report']['drone'], 24)} "
                            f"sent to {printable(outcome['channel'], 48)}"
                        )
                        if outcome["queued"]:
                            ui.info(f"queued for {outcome['queued']} offline friend(s); retried while serving")
                    else:
                        ui.error("the drone report reached no peer")
                return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1
            ui.error("usage: offgrid hub drone list | report --drone ID [--status STATUS] ...")
            return 2

        if action == "dm":
            if len(terms) < 2:
                ui.error('usage: offgrid hub dm NAME "message"')
                return 2
            if not network_ok():
                return 1
            outcome = node.send_direct(terms[0], " ".join(terms[1:]).strip())
            summary = {
                "action": "dm",
                "envelope_id": outcome["envelope"]["id"],
                "inbox": outcome["inbox"],
                "peers": outcome["peers"],
                "sent": outcome["sent"],
                "queued": outcome["queued"],
                "failed": outcome["failed"],
            }
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                print_send_peers(outcome)
                if outcome["sent"] or outcome["queued"]:
                    ui.ok(f"direct message sent to {printable(terms[0], 48)}")
                    if outcome["queued"]:
                        ui.info(
                            f"queued for {outcome['queued']} offline friend(s); it is delivered when they return"
                        )
                else:
                    ui.error("the message reached no peer")
            return 0 if (outcome["sent"] + outcome["queued"]) > 0 else 1

        if action == "flush":
            if not network_ok():
                return 1
            summary = {"action": "flush", **node.flush_outbox()}
            if as_json:
                print(json.dumps(summary, indent=2))
            else:
                ui.info(
                    f"outbox retry: tried {summary['tried']}, delivered {summary['delivered']}, "
                    f"kept {summary['kept']}, dropped {summary['dropped']}"
                )
            return 0

        if action == "serve":
            if not network_ok():
                return 1
            if node.security.locked_down():
                ui.error(
                    "security lockdown is active; run `offgrid security status`, then "
                    "`offgrid security unlock` before serving"
                )
                return 1
            if getattr(args, "url", ""):
                node.url = validate_hub_url(str(args.url).strip().rstrip("/"), allow_http=True)
            host = str(getattr(args, "host", "0.0.0.0") or "0.0.0.0")
            server = HubServer(node, host=host, port=requested_port)
            try:
                port = server.start(host=host)
            except OSError as exc:
                ui.error(f"could not listen for hub peers: {exc}")
                return 1
            node.port = port
            if not node.url and host in ("127.0.0.1", "localhost", "::1"):
                node.url = f"http://127.0.0.1:{port}"
            ui.ok(f"hub server listening on {host}:{port}")
            ui.info(f"node      {node.identity.name} ({node.identity.node_id})")
            ui.info(f"reachable at {printable(node.advertised_url(), 200)}")
            ui.info(
                f"peers     {len(node.peers.peers())} linked; "
                f"{len(node.peers.invites())} invite(s) waiting"
            )
            ui.info(
                f"crypto    {fine_print()}; {len(node.channels())} channel(s)"
            )
            ui.info("invite a friend: offgrid hub invite NAME --url URL")
            ui.info(
                "incoming lessons are scanned and stay pending or quarantined; alerts, channel messages, direct messages and drone reports print here"
            )
            if host not in ("127.0.0.1", "localhost", "::1"):
                ui.warn(
                    "HTTP does not encrypt link tokens or public broadcasts; sealed payloads stay encrypted"
                )
                ui.info(
                    f"use https (a reverse proxy) or a trusted LAN/VPN; allow TCP port {port} "
                    f"and UDP port {port + 1} through the firewall"
                )
            ui.info("keys: a local rotation is applied automatically; friends must re-link")
            ui.info("press Ctrl-C to stop")
            locked = False
            shown_node = node.identity.node_id
            try:
                while True:
                    current = server.refresh()
                    if current is None:
                        time.sleep(1)
                        continue
                    if current.security.locked_down():
                        locked = True
                        break
                    if current.identity.node_id != shown_node:
                        shown_node = current.identity.node_id
                        print()
                        ui.info(
                            "keys rotated: the hub now serves a new identity; "
                            "friends must re-link with a fresh invite"
                        )
                    for notice in current.drain_notices():
                        kind = notice.get("kind")
                        if kind == "alert":
                            alert_id = printable(notice.get("id"), 64)[:8]
                            print()
                            print(
                                f"  !!! {printable(notice.get('level'), 12).upper()} ALERT from "
                                f"{printable(notice.get('from'), 64)}: {printable(notice.get('text'), 500)}"
                            )
                            print(
                                f"      id {alert_id}  channel {printable(notice.get('channel'), 40)}  "
                                f"(acknowledge: offgrid hub alert ack {alert_id})"
                            )
                            sys.stdout.flush()
                        elif kind == "channel_msg":
                            print(
                                f"  [{printable(notice.get('channel'), 32)}] "
                                f"{printable(notice.get('from'), 64)}: {printable(notice.get('text'), 1000)}"
                            )
                        elif kind == "direct_msg":
                            print(
                                f"  [direct] {printable(notice.get('from'), 64)}: "
                                f"{printable(notice.get('text'), 1000)}"
                            )
                        elif kind == "drone_report":
                            print(
                                f"  [drone {printable(notice.get('drone'), 24)}] "
                                f"{printable(notice.get('status'), 24)} from "
                                f"{printable(notice.get('from'), 64)}"
                            )
                    time.sleep(1)
            except KeyboardInterrupt:
                print()
                ui.info("hub server stopped")
            finally:
                server.stop()
            if locked:
                ui.warn(
                    "security lockdown stopped the hub server; inbound services fail closed"
                )
                ui.info(
                    "inspect `offgrid security status`, then run `offgrid security unlock` "
                    "and start `offgrid hub serve` again; rotated keys load automatically"
                )
            return 0

        ui.error(f"unknown hub action: {action}")
        return 2
    except (HubError, ImproveError) as exc:
        ui.error(str(exc))
        return 1
    except KeyboardInterrupt:
        ui.warn("interrupted")
        return 130
    finally:
        if node is not None:
            node.close()


COMMANDS = {
    "run": cmd_run,
    "chat": cmd_chat,
    "voice": cmd_voice,
    "improve": cmd_improve,
    "maintain": cmd_maintain,
    "demo": cmd_demo,
    "doctor": cmd_doctor,
    "setup": cmd_setup,
    "models": cmd_models,
    "agents": cmd_agents,
    "config": cmd_config,
    "memory": cmd_memory,
    "lexicon": cmd_lexicon,
    "library": cmd_library,
    "council": cmd_council,
    "hardware": cmd_hardware,
    "fleet": cmd_fleet,
    "sync": cmd_sync,
    "hub": cmd_hub,
    "security": cmd_security,
    "home": cmd_home,
    "trust": cmd_trust,
    "protect": cmd_protect,
    "distribute": cmd_distribute,
    "desktop": cmd_desktop,
}


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        print(HELP)
        return 0
    handler = COMMANDS.get(args.command)
    if handler is None:
        parser.print_help()
        return 2
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
