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
from .config import Config, load_config
from .effort import resolve as resolve_effort
from .hardware import probe, recommend
from .scale import adjust as adjust_effort, capacity_for, describe as describe_capacity
from .orchestrator import Team
from .providers import LocalProvider, ProviderError, discover, open_provider
from .self_improve import IdleWatcher, ImproveError, ImprovementTerminal, SelfImprover
from .session import SessionLog
from .ui import UI
from .voice import (
    NO_INPUT_MESSAGE,
    NO_MODEL_MESSAGE,
    find_input_engine,
    find_recorder,
    model_engine_compatible,
    recognizer_for_model,
    stt_model_setup_message,
)
from .workspace import Workspace, WorkspaceError

HELP = """\
OffGrid - a free, offline, multi-agent coding team on your own machine.

  offgrid run "add a /health endpoint to app.py"    one-shot team run
  offgrid chat                                      interactive session
  offgrid demo                                      scripted demo, no model needed
  offgrid doctor                                    check the local model setup
  offgrid setup                                     guided first run: model, checks, shortcut
  offgrid first-run                                 plain-language first run: fit, model pick, protected status
  offgrid fit [--power-budget-wh WH] [--load-w W]     hardware fit checker: kit tier, models that fit, honest limits
  offgrid data-safety [backup|drill|pack] PATH       plain safe / not-safe verdict for backups, drills, and signed packs
  offgrid power-plan --panel-w W --load NAME:W:HR    solar balance, battery runtime, and what to shed first
  offgrid meshtastic [status|setup-channel|test|send]  real hub alerts over a private Meshtastic channel (test mode default)
  offgrid teach [topics|plan|handout|class-create|progress|class-show]  lesson plans, printable handouts, local class progress
  offgrid content-pack [list|build|verify] ...       signed offline lesson/manual packs per topic
  offgrid security-report [--json] [--output PATH]   one-page plain-language security report, audited against code
  offgrid demo-mode [--tour] [--port N]              one-click isolated demo: fake RV, fake sensors, guided tour
  offgrid update [check|download|apply|rollback] [PACK]  release update manager or signed update pack check, install, and rollback
  offgrid health [check|record-tests] [--hub-url URL]  local 0-100 health score, or one-screen hub check with --hub-url
  offgrid explain [--hub-url URL] [--record]         why did it do that? plain reasons for alerts, with a local record
  offgrid sensor-wiring guide|check SENSOR            plain wiring steps, diagrams, safety, and reading check
  offgrid map-pack list|fetch|verify ...              offline map packs: fetch online, verify, use offline, no tracking
  offgrid alerts summary|add-recipient|route|ack     household alert routing, quiet hours, escalation
  offgrid export [OUTPUT] [--verify DIR]             one-click export of your data in CSV, JSON, and Markdown
  offgrid accessibility                               static accessibility audit and keyboard-only checklist
  offgrid hub-sync info|serve|join|requests|approve|deny|peers|unpair|revoke|rotate-code|status
                                                     two-hub local-network sync with random code and local approval
  offgrid maintenance status|done|snooze|history      local seasonal checklists with gentle reminders
  offgrid kit-graduation start|status|complete|graduate  first-week kit checks and graduation record
  offgrid scavenger-route add|plan|map|passport       legal salvage sources, seasonal finds, fuel plan, offline map sketch
  offgrid rig-twin status|add|service|name            rig parts, age, service history, scavenged vs new, predicted wear
  offgrid doctor-bag build|verify|run                 read-only USB diagnostic folder for another OffGrid computer
  offgrid neighborhood-watch ...                      opt-in alert pattern sharing over mesh; never camera feeds
  offgrid fuel-prophet add-tank|reading|estimate      learned burn rate, run-out date, best town-run timing
  offgrid apprentice-exchange ...                     learner-mentor pairing over mesh, lesson plans, sign-offs, swap credit
  offgrid blackout-radio status|enable|outage|add-item|bulletin  scheduled outage bulletin for roads, water, help, morale
  offgrid water-harvest plan ...                      roof, rainfall, first-flush, filter, tank, and barrel math
  offgrid legacy status|configure|show|export         owner-configured incapacity, data inheritance, transfer, stories
  offgrid safety-card list|show ID                    hazard why, signs, safe steps, stop line, and checked sources
  offgrid vehicle-dwelling assess|status|checklist     vehicle CO, ventilation, and legal-awareness check
  offgrid evac-drills templates|plan|start|step|complete|status|script  flood and fire evacuation drills
  offgrid solar-cooking --food ... --cooker ... --sun-hours ...  solar cooking plan with food-safety minimums
  offgrid mesh-health-map ...                          opt-in blurred mesh grid counts, never exact coordinates
  offgrid seed-stories list|add|show|story|note|card|export  heritage seed provenance, stories, and cards
  offgrid workshop-planner list|create|add-material|add-step|have|need|done|reopen|plan  salvage-first project materials and steps
  offgrid radio-station-kit status|plan|licence|law-check  community radio licence plan and current-law checks
  offgrid water-rules topics|explain|plan|record-check|status  water rules explainer and checking current law
  offgrid machine-first-aid symptoms|triage|labels|label|check|retire  machine triage and temporary-repair risk labels
  offgrid decade-archive baseline|verify|add-copy|status  preservation checksums, read-only verify, copy tracking
  offgrid house-narrator [narrate|status]             Talk to Your House plain-speech status, stop-now items first
  offgrid phone-hub configure|status|npu-schedule|npu-read|battery-watch|record-test|zigbee|gate  phone hub local Wi-Fi, NPU heat, UPS watch, model tests
  offgrid unboxing plan|start|status|step|intro|qr     ten-minute guided discovery, QR pairing, voice intro, model test
  offgrid pocket-apprentice start|acknowledge|photo|check|confirm|close|status  camera repair coach with confidence caps and safety gates
  offgrid salvage-scanner assess|price-add|prices|price-range|plan|history  AR salvage labels, guided checks, sourced dated price ranges
  offgrid rig-watcher configure|status|stage|law-check|consent|revoke|event  staged rig watch with two-camera person confirmation
  offgrid river-watch configure|record|watch|status|history  local flash-flood trend watch from your readings, not an official warning
  offgrid fermentation-coach plan|log|batches|status  strict sourced preservation safety gates, no invented times or recipes
  offgrid elder-translator translate|topics|page      big-button plain-language and voice-first tech help
  offgrid solar-panel-doctor check|history|status     safe panel diagnostics from readings you enter
  offgrid pest-response list|identify|respond|history|status  pest trait shortlist and safe response steps
  offgrid tool-library add-tool|sign-off|checkout|return|repair|list|status  heavy tool skill sign-off and loans
  offgrid vehicle-seasons plan|start|done|status    winterizing and desertizing checklists with safety cards
  offgrid memory-lane add-place|add-story|list|show|export|status  private local places and stories
  offgrid solar-array-builder new|add-panel|build|list|show  mismatched panel grouping with cold Voc checks
  offgrid offgrid-census status|enable|revoke|submit|report|export  anonymous opt-in local-only coarse census
  offgrid elder-fall-watch configure|revoke|check-in|event|resolve|watch|status|history  privacy-first fall watch, no private-space cameras
  offgrid microgrid-fairness new|add-member|record|statement|status|list  shared solar metering and fair allocation
  offgrid annual-audit start|done|status|history  annual backups, batteries, sensors, skills, and legacy checks
  offgrid dust-storm configure|record|watch|status|history  local dust-storm trend warning from your readings
  offgrid seed-vault add-lot|test|withdraw|list|status  local seed lots, viability tests, and safe sharing checks
  offgrid rainwater-quality assess|history|status  local roof rainwater test screen, never certifies drinking water
  offgrid workshop-air assess|history|status  workshop dust and fume ventilation and PPE screen
  offgrid fishing-foraging check-rules|log|list|status  local harvest log with local-rules awareness
  offgrid vehicle-escape plan|history|status  safe winch and jacking recovery steps
  offgrid story-lesson draft|review|list|show|export|status  story lesson drafts with a named safety review
  offgrid user-clone configure|add-recording|ask|revoke|recordings|status  local AI clone from one person's recordings, with citations and consent
  offgrid predict-breakdown add-equipment|record|predict|status  rule-based equipment risk from your local records
  offgrid drone-delivery configure|law-check|plan|record-flight|status  staged pad-to-pad drone delivery plan with legal gate, no flight control
  offgrid camp-pack plan|next|pack|verify|status  packing sequencer, verification, and interlocks; packs no items
  offgrid rig-spotter configure|plan|clearance|status|history  guidance-first spotting steps and clearance check, no autonomous driving
  offgrid shutoff-map record|label|status|card    local gas, electric, and water shutoff map and printable card
  offgrid family-plan start|member|contact|meeting|checkin|revoke|status|show|card  household emergency communication plan with consent
  offgrid tow-plan check ...                      payload, GCWR, and tongue-weight check from ratings you enter
  offgrid wood-heat setup|sweep|wood|status|checklist  wood stove, chimney, dry wood, and alarm safety planner
  offgrid pantry-rotation household|add|use|status  deep pantry food and water rotation, no prices or uploads
  offgrid salvage-passport add|check|list|show|card  local safety record for salvaged items, not a certification
  offgrid second-life-battery grade|history|show  conservative second-life battery grades from your tests
  offgrid rig-clearance rig|add|check|list       low-clearance check from your own route records
  offgrid caregiver-checkin start|contact|log|status|show|revoke|card  consent-based local check-in plan and log
  offgrid solar-shed add|list|plan               plan-only solar load priorities and shed order
  offgrid water-quality-log record|history|status  local water readings and review flags, never a safety verdict
  offgrid pantry-brain household|add|use|status  use-first rotation plan in a separate local pantry store
  offgrid fire-ready setup|status|checklist      local home fire-readiness self-check record
  offgrid quiet-guardian start|log|status|script|revoke  consent-based quiet-hours noise notes and calm scripts
  offgrid barter-board start|add|list|match|close|status|revoke  consent-based local barter listings, no payments
  offgrid models [list|names|add|remove|rename]      list or name local models
  offgrid agents                                    show the team roster
  offgrid devices [list|read|set|diagnose]            sensors, gauges, lights and relays
  offgrid mechanic [list|add|show|diagnose|remove|recalls|sources|knowledge|train]    saved equipment and safe repair plans
  offgrid guide [plan|list] --file TRANSCRIPT        draft a build checklist from a tutorial
  offgrid signals [status|info|read|scan|ir-send]     Flipper Zero signals, read-only except IR send
  offgrid easy                                      one-click setup in your browser (start here)
  offgrid studio                                    the team in one local browser app
  offgrid command [--check-loopback]                local control terminal: limits, learning, hub, security, drones, library, coding
  offgrid kiosk [setup-phone|setup-home|status|guide|exit-set|exit|guard|home-install|recover|rollback|uninstall-plan]  boot-into-OffGrid kiosk mode for phones and home hubs
  offgrid mailbox [configure|agent-add|grant|grants|grant-revoke|send|flush|receive|outbox|inbox|hand-up|hand-down|audit|audit-verify|status]  offline agent mailbox with owner grants and store-and-forward
  offgrid model-proof [--model KEY] [--allow-download] [--json]  prove the embedded model works and save a fit card
  offgrid field-pack [build|verify|describe|list|install|update|sign|keygen|rollback]  build, sign, update, roll back or install a USB field pack
  offgrid command-backup [create|inspect|preview|restore|drill|cleanup-drills]  encrypted Command Center backup, restore, restore drill and drill cleanup
  offgrid runtime [status|check|rollback|install|download|combined]  inspect, download, check, replace, combine or roll back a private runtime
  offgrid digest [show|review|record]               what OffGrid did while you were gone, with a reviewable record
  offgrid guardian [status|setup|run|override|thresholds|on|off]  freeze and water leak alerts with optional valve shutoff
  offgrid power [add|list|log|status|service|config|autostart|manual-stop]  generator run hours, fuel trend and safe autostart
  offgrid voice [status|enable|disable|listen|command|say]  offline voice control with a local wake word and five commands
  offgrid convoy [create|invite|join|status|share|send|inbox|revoke|leave]  share alerts and location with paired rigs over Meshtastic
  offgrid parts [add|list|show|search|remove|export|export-all|import|recycling]  scavenger's parts library with photos, safety flags and recycling guidance
  offgrid repair [start|answer|show|list|close]     guided offline repair from a description or photo, with manual citations
  offgrid translator [list|show|search|translate|categories|say|listen]  offline Spanish/English phrasebook and local speech
  offgrid tools [add|list|show|lend|return|condition|overdue|mesh|status]  tool library ledger with due dates, condition photos and consent-based mesh
  offgrid weather [setup|record|sample|run|forecast|alerts|history|sources|status]  local weather history, trend estimate and frost/wind/arroyo cues
  offgrid greenhouse [setup|reading|sample|evaluate|status|autopilot|override|crop-add|crop-list|crop-done|sources]  local greenhouse vent/fan/water plan, frost alarm and crop calendar
  offgrid medical [init|add|show|status|set-directive|share|sources]  encrypted local medical vault with owner-only QR share
  offgrid livestock [setup|fence|trough|movement|coyote|heat|check|status|patterns|sources]  fence, trough, movement, coyote and heat alerts for animals
  offgrid seeds [planting-add|planting-list|germination|yield-add|yield-list|lot-add|lot-list|viability|swap-add|swap-list|swap-done|summary|sources]  seed, germination, yield, viability and swap ledger
  offgrid workshop [check|setup|camera|sources]  workshop safety spotter with why, safe setup and get-help lines
  offgrid camp [create|add-rig|set-spot|reserve|quiet|perimeter-add|status|plan|sources]  convoy camp resource, layout, quiet-hours and perimeter planner
  offgrid story [add|list|show|search|transcribe|backup|verify|restore|backups|status]  local oral history keeper with owner backups
  offgrid sky [setup|stars|planets|iss|catalog|safety|sources]  offline star, planet and ISS guide
  offgrid soil [test-add|test-list|photo-add|show|interpret|amendments|amendment-check|sources]  soil tests, photo reference and scavenged amendment safety
  offgrid sound [enable|disable|status|record|import|list|show|search|play]  consent-based local sound library of place
  offgrid water [add-source|list|plan|treatment|guidance|citations]  offline emergency water source notes and treatment
  offgrid survival [assess|heat|cold|sources]  sourced heat index, wind chill and cold survival coach
  offgrid market [item-add|item-list|item-show|price-set|quantity-set|label|labels|sale|sales|summary|rules|sources]  owner-priced market inventory, labels and sales ledger
  offgrid interchange [add|list|show|search|fit|safety|summary|sources]  salvage vehicle parts cross-reference with safety warnings
  offgrid quiet [enable|disable|schedule|override|clear-override|status|check|sources]  quiet hours for non-urgent OffGrid notices only
  offgrid first-aid [list|start|next|previous|repeat|stop|status|listen|sources]  hands-free sourced first aid voice coach
  offgrid sleep [dream-add|dream-list|dream-show|dream-search|sleep-add|sleep-list|summary|coach|habits|sources]  local dream journal and sleep coach
  offgrid angel [setup|enable|disable|add-signal|signals|observe|checks|check|acknowledge|alerts|status|safety|sources]  consent-based baseline monitor with multi-signal check before escalation
  offgrid land-time [enable|disable|capture|list|show|search|voice-search|cycle|status|sources]  local NPU-tagged land events with routine cycling and metadata voice search
  offgrid telepathy [share|position|send-status|send-pin|send-town|receive|peers|pins|flush|inbox|outbox|status|sources]  mesh positions, status and pins with store-and-forward and honest last-heard times
  offgrid blackout [share|press|resolve|post|board|receive|flush|drill-start|drill-end|drill-status|peers|status|safety|sources]  neighborhood blackout board over the same mesh kit, with drills
  offgrid house-heal [detect|reroute|guide|step-done|swap-add|verify|show|list|status|safety|sources]  detect-reroute-guide-verify home recovery with photo-verified swaps
  offgrid shelter [create|material-add|plan|check|verify|show|list|status|safety|sources]  scavenged emergency shelter planner with structural safety checks
  offgrid shade [sun|shadow|design|list|show|status|safety|sources]  sun-path and passive cooling shade designer
  offgrid graywater [source-add|source-list|source-show|use-add|use-list|use-show|status|rules|safety|sources]  safe gray water reuse planner with local rule notes
  offgrid tracks [identify|catalog|show|photo-add|observations|safety|sources]  animal track and sign possible-match guide
  offgrid meds [add|list|show|take|forecast|storage|status|safety|sources]  local medication schedule, supply forecast and storage warnings
  offgrid commons [unit-add|unit-list|unit-show|temp|power-out|power-back|item-add|item-list|item-show|take|status|safety|sources]  community fridge/freezer inventory and food-safety log
  offgrid roof [start|observe|photo-add|check|verify|show|list|status|safety|sources]  roof and leak inspection log with fall and electrical safety
  offgrid water-witch [site-add|site-list|site-show|assess|dowsing-note|status|safety|sources]  honest groundwater clues without dowsing claims
  offgrid explorer [setup-child|enable-child|disable-child|children|child-show|child-view|quest-add|quest-start|quest-list|quest-show|quest-tick|quest-approve|parent-note|parent-log|status|safety|sources]  parent-visible kid-safe quest log
  offgrid town-run [home-set|stop-add|stop-list|stop-show|stop-done|plan|status|safety|sources]  local errand stop planner with a nearest-neighbor heuristic
  offgrid mesh-internet [configure|status|key-create|key-list|key-verify|key-revoke|peer-add|peer-list|peer-show|peer-revoke|peer-reconsent|peer-block|peer-unblock|quota-set|quota-report|route-add|route-list|route-disable|failover|bundle-publish|bundle-list|bundle-show|relay-bundle|receipt-add|bundle-quarantine|bundle-unquarantine|report-add|reports|safety|sources]  local mesh keys, routes, bundles and abuse controls
  offgrid garden [add-planting|planting-list|planting-show|forecast|succession-plan|succession-apply|harvest-add|harvest-list|harvest-summary|preserve-plan|preserve-list|preserve-show|status|safety|sources]  harvest forecast and preservation safety planner
  offgrid swarm [map-create|map-list|map-show|brief|cell-mark|marker-add|unit-add|unit-list|unit-show|unit-brief|unit-revoke|unit-reconsent|task-add|task-list|task-show|plan-sequential|plan-coordinated|task-complete|task-release|status|safety|sources]  local team mapping, sequential and coordinated task planner
  offgrid overwatch [person-add|person-list|person-show|person-revoke|person-reconsent|beacon|beacon-history|check|review|drill|last-known|contact-set|contact-plan|status|drone-note|drone-command|safety|sources]  consent-based check-in, inactivity and last-known log with drone legal notes
  offgrid wifi-sensing [study-enable|study-disable|study-reconsent|study-list|study-show|calibrate|calibration-status|event-log|event-list|event-show|feedback|summary|needs-review|drift-check|report|claims-check|research-note|status|safety|sources]  Wi-Fi sensing research notebook with calibration and false-alarm honesty
  offgrid ice-load [site-add|reading-add|acknowledge|list|show|status|safety|sources]  roof snow load log from owner water-equivalent readings and stop lines
  offgrid laundry [machine-add|machine-list|reserve|reserve-cancel|reserve-done|reserve-revoke|reservation-list|status|safety|sources]  community laundry machines, slots and hygiene notes
  offgrid road-report [share|stale-set|report|receive|flush|board|status|safety|sources]  trail and road condition reports with mesh times and confidence
  offgrid heritage [elder-add|elder-list|elder-revoke|elder-reconsent|demo-add|demo-list|demo-show|demo-withdraw|status|safety|sources]  consent-based elder skills demonstration archive
  offgrid battery-watch [pack-add|pack-list|reading-add|acknowledge|history|status|safety|sources]  battery thermal log with fire and failure stop lines
  offgrid tank-coach [tank-add|tank-list|plan|history|status|safety|sources]  guarded cistern sanitizer coach from CDC guidance
  offgrid neighbor-skills [neighbor-add|neighbor-list|neighbor-revoke|neighbor-reconsent|map|status|safety|sources]  opt-in local neighbor skill map with revocable consent
  offgrid migration [plan-add|plan-list|plan-show|checklist-set|plan-close|status|safety|sources]  seasonal migration dates and checklist planner
  offgrid scrap-metal [item-add|item-list|identify|cut-plan|status|safety|sources]  scrap metal possible-match sorter with cutting stop lines
  offgrid night-power [load-add|load-list|load-disable|mode-enable|mode-disable|plan|status|safety|sources]  quiet power night mode load priority planner with no hardware control
  offgrid whats-new [--version V] [--limit N]               show recent changes from the local changelog
  offgrid safety-eval [--json] [--endpoint URL]     safety and hidden-instruction checks
  offgrid memory [list|search|insights|add|forget|review|reject|forgive|rejected] what it remembers
  offgrid library [list|search|verify|index|import|manuals|manual-search|manual-read|manual-remove]  offline library and local manuals
  offgrid images [compress]                         lossless PNG / JPEG metadata optimization
  offgrid research "topic" --online                 deep research, human-approved offline saves
  offgrid council [members|ping|ask]                 independent advisors
  offgrid hardware                                   what this machine can do
  offgrid fleet [list|add|remove|ping|scan|serve|doctor|wake|set-mac]    use your other devices' power
  offgrid sync [status|peers|serve|push|pull|run|schedule|export|import]  share accepted learning, reviewed locally
  offgrid security [review|map|watch|history|plan|sentinel|encrypt|decrypt]   reviews, runtime defence, encryption
  offgrid trust                                     what it promises and what it may do
  offgrid protect [--kit|--check|--restore PATH|--verify PATH|--recover PATH|--recovery-status PATH|--recover-latest PATH|--journal-status PATH|--quarantine-journal PATH|--quarantine-status PATH|--quarantine-cleanup PATH|--cleanup PATH]  continuity and recovery archives
  offgrid lexicon [--json] [--strict]               the merged meaning vocabulary
  offgrid distribute [--wizard|--build|--list|--to|--check-drive]  build, check or copy a portable app
  offgrid desktop [install|remove|path]              put a shortcut on the desktop
  offgrid improve [terminal|list|propose|show|approve|reject|restore|undo]  gated self-improvement
  offgrid maintain [--once] [--interval SECONDS] [--improve]  self-debug and housekeeping loop
  offgrid training [setup|status|diagnose|run|history]  local software and hardware training

Offline by default. `--council` consults other models when this one is stuck;
`--council-public` additionally allows keyless public ones, which sends your
question off this machine.

No account, no API key, no internet. Everything runs against a model server on
localhost (llama.cpp, Ollama, LM Studio, vLLM).

Add --speak to run or chat to hear the final response through a voice already
installed on this machine. Linux needs espeak-ng (or espeak/festival); macOS and
Windows use their built-in voices. For a hands-free conversation, run
`offgrid chat --voice-chat`: it speaks each reply and listens through a local
microphone recognizer. Windows uses built-in SAPI; Linux and macOS can use a
local Whisper CLI, whisper.cpp, or --stt-command. The built-in paths keep audio
on this machine; a custom command is your own program.

The self-improvement workflow is gated: `improve propose` runs the team in a
copy and leaves a request for review. Nothing reaches the live files until
`improve approve ID`; each approval keeps a restorable snapshot, and failed
verification rolls it back. `chat --improve-when-idle` only creates pending
requests while you are away. For a server or a long-running process,
`offgrid maintain` checks its own health, prunes old terminal snapshots, and
can prepare pending requests without a chat session.

`offgrid training` measures selected source trees and this machine, runs an
optional test command, and turns the evidence into reviewed memory lessons. It
is off until you set it up with `offgrid training setup`; `run` is the opt-in
repeat loop, and `diagnose` writes one full report without learning.
"""


# --------------------------------------------------------------------------
# parser
# --------------------------------------------------------------------------
def add_common(
    parser: argparse.ArgumentParser, *, include_verify: bool = True
) -> None:
    parser.add_argument("--endpoint", help="OpenAI-compatible base URL, e.g. http://127.0.0.1:8080/v1")
    parser.add_argument(
        "--endpoints",
        action="append",
        default=[],
        metavar="URL[,URL...]",
        help="balance model calls across these OpenAI-compatible base URLs (round-robin)",
    )
    parser.add_argument("--model", help="model name to request (default: first the server reports)")
    parser.add_argument("--workspace", default=".", help="project directory to work in (default: .)")
    parser.add_argument("--auto", action="store_true", help="run shell commands without asking (still blocks the dangerous ones)")
    parser.add_argument("--no-shell", action="store_true", help="forbid the agents from running any shell command")
    parser.add_argument("--offline", action="store_true", help="hard offline: refuse network tools and package installs")
    parser.add_argument(
        "--online",
        action="store_true",
        help="allow online deep research from open-licensed sources (off by default)",
    )
    parser.add_argument(
        "--research-timeout",
        type=float,
        help="seconds to wait for a research source (default: 20)",
    )
    parser.add_argument(
        "--research-cache",
        default="",
        help="private research API cache (default: .offgrid/research-cache)",
    )
    parser.add_argument(
        "--research-cache-ttl",
        type=float,
        help="seconds a cached API response stays fresh (default: 3600; 0 disables)",
    )
    parser.add_argument(
        "--refresh-research",
        action="store_true",
        help="ignore cached research responses and fetch fresh ones",
    )
    parser.add_argument("--allow-remote", action="store_true", help="allow a model endpoint that is not on localhost")
    parser.add_argument("--parallel", type=int, help="run independent plan steps concurrently (default 1)")
    parser.add_argument(
        "--effort",
        choices=["best", "balanced", "fast"],
        help="how hard to work before answering: best (default) > balanced > fast",
    )
    parser.add_argument("--max-turns", type=int, help="max tool turns per agent (default 12)")
    parser.add_argument("--temperature", type=float, help="sampling temperature (default 0.2)")
    if include_verify:
        parser.add_argument(
            "--verify",
            default="",
            help="command that proves the work (default: auto-detect)",
        )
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
        "--devices-file",
        default="",
        help="device registry (default: .offgrid/devices.json)",
    )
    parser.add_argument(
        "--device-policy",
        choices=["read-only", "ask", "auto"],
        help="override the registry's write policy",
    )
    parser.add_argument(
        "--device-timeout",
        type=float,
        help="seconds to wait for a device (default: 5)",
    )
    parser.add_argument(
        "--allow-dangerous-devices",
        action="store_true",
        help="allow writes to points marked dangerous (locks, covers, heaters); fit physical interlocks first",
    )
    parser.add_argument(
        "--signal-policy",
        choices=["read-only", "ask", "auto"],
        help="Flipper signal policy (default: read-only; only IR transmit is a write)",
    )
    parser.add_argument(
        "--signals-port",
        default="",
        help="Flipper serial port (default: auto-detect USB serial)",
    )
    parser.add_argument(
        "--signal-timeout",
        type=float,
        help="seconds to wait for a signal operation (default: 8)",
    )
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
        help="do not ask about new lessons at the end; they stay pending",
    )
    parser.add_argument(
        "--no-security-review",
        action="store_true",
        help="skip the automatic security review of changed files",
    )


_DOUBLE_DASH_SENTINEL = "\x00offgrid-positional-double-dash\x00"


def _argparse_accepts_mixed_positionals() -> bool:
    """Return True when this Python's argparse keeps open positionals open."""
    probe = argparse.ArgumentParser(add_help=False)
    subparsers = probe.add_subparsers(dest="command")
    command = subparsers.add_parser("probe", add_help=False)
    command.add_argument("--flag", action="store_true")
    command.add_argument("action", choices=["record"])
    command.add_argument("args", nargs="*")
    try:
        parsed, extras = probe.parse_known_args(
            ["probe", "record", "--flag", "value"]
        )
    except (Exception, SystemExit):
        return False
    return parsed.args == ["value"] and not extras


_STOCK_ARGPARSE_ACCEPTS_MIXED = _argparse_accepts_mixed_positionals()


def _subparser_for(parser: argparse.ArgumentParser, command: Any) -> Optional[argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action.choices, dict) and command in action.choices:
            return action.choices[command]
    return None


def _open_positional_dest(parser: argparse.ArgumentParser, command: Any) -> Optional[str]:
    target = _subparser_for(parser, command) or parser
    positionals = [action for action in target._actions if not action.option_strings]
    if positionals and positionals[-1].nargs in ("*", "+"):
        return positionals[-1].dest
    return None


def _restore_double_dash(value: Any) -> Any:
    if isinstance(value, str) and value == _DOUBLE_DASH_SENTINEL:
        return "--"
    if isinstance(value, list) and any(
        isinstance(item, str) and item == _DOUBLE_DASH_SENTINEL for item in value
    ):
        return [
            "--" if isinstance(item, str) and item == _DOUBLE_DASH_SENTINEL else item
            for item in value
        ]
    return value


class _OffGridArgumentParser(argparse.ArgumentParser):
    """Accept mixed positionals and options on older argparse releases.

    Some argparse releases close an open-ended positional when an option
    follows it (``shutoff-map record --system water Basement``) and report
    trailing words as unrecognized.  Newer releases keep that positional
    open; detect that at import and use the stock parser unchanged when it
    already handles mixed positionals.
    """

    def parse_args(
        self, args: Optional[List[str]] = None, namespace: Optional[argparse.Namespace] = None
    ) -> argparse.Namespace:
        if _STOCK_ARGPARSE_ACCEPTS_MIXED:
            return super().parse_args(args, namespace)
        raw_args = list(sys.argv[1:] if args is None else args)
        has_separator = "--" in raw_args
        tail: List[str] = []
        args_to_parse = raw_args
        if has_separator:
            separator = raw_args.index("--")
            tail = raw_args[separator + 1 :]
            # Older argparse treats every "--" after the first separator as
            # another separator.  Protect literal "--" positional values so
            # only the first one ends option parsing.
            args_to_parse = raw_args[: separator + 1] + [
                _DOUBLE_DASH_SENTINEL if token == "--" else token for token in tail
            ]
        parsed, extras = self.parse_known_args(args_to_parse, namespace)
        for name, value in list(vars(parsed).items()):
            restored = _restore_double_dash(value)
            if restored is not value:
                setattr(parsed, name, restored)
        extras = [_restore_double_dash(token) for token in extras]
        if has_separator and "--" in extras:
            # An explicit separator that argparse could not consume before an
            # option closed the positional stays in the extras list.
            extras.remove("--")
        if not extras:
            return parsed
        if has_separator:
            # Tokens after the explicit "--" may start with "-" and are valid
            # positional data.  Unknown options before the separator are not.
            allowed = True
            remaining_tail = list(tail)
            for token in extras:
                if token.startswith("-") and token != "-":
                    if token not in remaining_tail:
                        allowed = False
                        break
                    remaining_tail.remove(token)
        else:
            allowed = all(not token.startswith("-") or token == "-" for token in extras)
        if not allowed:
            self.error("unrecognized arguments: %s" % " ".join(extras))
        dest = _open_positional_dest(self, getattr(parsed, "command", None))
        if dest is None:
            self.error("unrecognized arguments: %s" % " ".join(extras))
        setattr(parsed, dest, list(getattr(parsed, dest, None) or []) + extras)
        return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = _OffGridArgumentParser(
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
        "--voice-chat",
        action="store_true",
        help="speak each reply and listen to the microphone for the next turn",
    )
    chat.add_argument(
        "--listen",
        action="store_true",
        help="transcribe one local microphone utterance per turn (without speech output)",
    )
    chat.add_argument(
        "--stt-command",
        default="",
        metavar="COMMAND",
        help="local speech-to-text command; {audio} is replaced with a recorded WAV path",
    )
    chat.add_argument(
        "--stt-model",
        default="",
        metavar="PATH",
        help="local model: .pt for openai-whisper, .bin or .gguf for whisper.cpp",
    )
    chat.add_argument(
        "--stt-language",
        default="",
        metavar="CODE",
        help="optional language code for Whisper, e.g. en",
    )
    chat.add_argument(
        "--listen-seconds",
        type=float,
        default=None,
        metavar="N",
        help="maximum length of one spoken turn (default: 8); a pause ends it sooner",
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

    first_run = subparsers.add_parser(
        "first-run",
        help="plain-language first run: check hardware, pick a model, show protected status",
    )
    first_run.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    first_run.add_argument(
        "--power-budget-wh",
        type=float,
        default=None,
        help="your usable daily energy budget in watt-hours (not measured)",
    )
    first_run.add_argument(
        "--load-w",
        type=float,
        default=None,
        help="the computer's power draw in watts (entered by you, not measured)",
    )
    add_common(first_run)

    fit = subparsers.add_parser(
        "fit", help="hardware fit checker: kit tier, models that fit, honest limits"
    )
    fit.add_argument("--json", action="store_true", help="machine-readable report on stdout")
    fit.add_argument(
        "--power-budget-wh",
        type=float,
        default=None,
        help="your usable daily energy budget in watt-hours (not measured)",
    )
    fit.add_argument(
        "--load-w",
        type=float,
        default=None,
        help="the computer's power draw in watts (entered by you, not measured)",
    )
    fit.add_argument("--refresh", action="store_true", help="re-measure instead of using cached values")
    add_common(fit)

    models = subparsers.add_parser(
        "models", help="list models or give local models friendly names"
    )
    models.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "names", "add", "remove", "rename"],
        help="list live models, list names, or edit the named-model registry",
    )
    models.add_argument("name", nargs="?", default="", help="name to add, remove or rename")
    models.add_argument("new_name", nargs="?", default="", help="new name for rename")
    models.add_argument(
        "--url",
        dest="model_url",
        default="",
        help="endpoint for a named model (default: current endpoint)",
    )
    models.add_argument(
        "--model-id",
        dest="model_id",
        default="",
        help="model identifier on that endpoint (default: first the server reports)",
    )
    models.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(models)

    agents = subparsers.add_parser("agents", help="show the team roster")
    add_common(agents)

    devices = subparsers.add_parser(
        "devices", help="read, diagnose or control local sensors, lights and relays"
    )
    devices.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "read", "set", "diagnose"],
    )
    devices.add_argument("device", nargs="?", default="", help="device name")
    devices.add_argument("point", nargs="?", default="", help="point name")
    devices.add_argument("value", nargs="?", default="", help="new value for set")
    devices.add_argument(
        "--yes", action="store_true", help="approve a write without the interactive prompt"
    )
    devices.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(devices)

    mechanic = subparsers.add_parser(
        "mechanic", help="save equipment and get safe first-step repair plans"
    )
    mechanic.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "add",
            "show",
            "diagnose",
            "remove",
            "recalls",
            "sources",
            "knowledge",
            "train",
        ],
    )
    mechanic.add_argument(
        "name",
        nargs="?",
        default="",
        help="equipment name for add, or an id or name for show, diagnose or remove",
    )
    mechanic.add_argument(
        "--kind",
        default="",
        help="vehicle, generator, electrical, appliance or other (default: other)",
    )
    mechanic.add_argument("--make", default="", help="manufacturer or brand")
    mechanic.add_argument(
        "--model-number", dest="model_number", default="", help="model number"
    )
    mechanic.add_argument("--vin", default="", help="vehicle identification number")
    mechanic.add_argument("--serial", default="", help="serial number")
    mechanic.add_argument("--year", default="", help="model year")
    mechanic.add_argument("--manual", default="", help="http(s) link to the official manual")
    mechanic.add_argument("--notes", default="", help="short private note")
    mechanic.add_argument(
        "--symptom", default="", help="what the equipment is doing wrong"
    )
    mechanic.add_argument(
        "--check",
        action="store_true",
        help="send a one-time official recall check after a consent prompt",
    )
    mechanic.add_argument(
        "--yes",
        action="store_true",
        help="approve the one-time recall check without a prompt",
    )
    mechanic.add_argument(
        "--accept",
        dest="accept_training",
        action="store_true",
        help="accept the verified mechanic lessons without the Training review step",
    )
    mechanic.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(mechanic)

    guide = subparsers.add_parser(
        "guide", help="turn a saved tutorial transcript into a review checklist"
    )
    guide.add_argument(
        "action",
        nargs="?",
        default="plan",
        choices=["plan", "list"],
        help="plan: draft a checklist; list: show saved guides",
    )
    guide.add_argument(
        "--file", default="", help="workspace text file with the tutorial transcript"
    )
    guide.add_argument("--text", default="", help="transcript text instead of --file")
    guide.add_argument("--name", default="", help="short guide name")
    guide.add_argument(
        "--out", default="", help="output path inside the workspace (optional)"
    )
    guide.add_argument(
        "--force", action="store_true", help="replace an existing guide"
    )
    guide.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(guide)

    signals = subparsers.add_parser(
        "signals", help="use a connected Flipper Zero for read-only signals and authorized IR"
    )
    signals.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "info", "read", "scan", "ir-send"],
    )
    signals.add_argument("target", nargs="?", default="", help="read kind, frequency, or IR protocol")
    signals.add_argument("address", nargs="?", default="", help="IR hexadecimal address")
    signals.add_argument("ir_command", nargs="?", default="", help="IR hexadecimal command")
    signals.add_argument("--seconds", type=float, default=8, help="receive/read window (1-30s)")
    signals.add_argument("--yes", action="store_true", help="approve an IR transmission without prompting")
    signals.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(signals)

    easy = subparsers.add_parser(
        "easy", help="one-click setup and browser app for first-time users"
    )
    easy.add_argument(
        "--host",
        default="127.0.0.1",
        help="interface to bind (default: 127.0.0.1)",
    )
    easy.add_argument("--port", type=int, default=8099, help="setup page port (default: 8099)")
    easy.add_argument(
        "--no-open", action="store_true", help="do not open the browser automatically"
    )
    easy.add_argument(
        "--allow-disk-model",
        action="store_true",
        help=(
            "allow a local GGUF larger than RAM to stream from disk; "
            "expect very slow output"
        ),
    )
    add_common(easy)

    studio = subparsers.add_parser(
        "studio", help="browser app: chat with the team in one local page"
    )
    studio.add_argument(
        "--host",
        default="127.0.0.1",
        help="interface to bind (default: 127.0.0.1; use 0.0.0.0 only with an access key)",
    )
    studio.add_argument("--port", type=int, default=8099, help="port (default: 8099)")
    studio.add_argument(
        "--https",
        action="store_true",
        help=(
            "serve Studio over HTTPS with a private self-signed local certificate; "
            "also enabled by OFFGRID_STUDIO_HTTPS=1"
        ),
    )
    studio.add_argument(
        "--tls-address",
        default="",
        help=(
            "private LAN or loopback IP address for the HTTPS certificate "
            "(default: detect the LAN address)"
        ),
    )
    studio.add_argument(
        "--access-key",
        default="",
        help=(
            "require this key for Studio (prefer --access-key-file); "
            "also read from OFFGRID_STUDIO_KEY"
        ),
    )
    studio.add_argument(
        "--access-key-file",
        default="",
        help=(
            "read the Studio access key from a private file (0600 on POSIX); "
            "also read from OFFGRID_STUDIO_KEY_FILE"
        ),
    )
    studio.add_argument(
        "--no-open", action="store_true", help="do not open the browser automatically"
    )
    studio.add_argument(
        "--chat-only",
        action="store_true",
        help=(
            "serve only chat with the local model; no coding agents, tools, file "
            "edits, commands, Home, Training or Phone access"
        ),
    )
    studio.add_argument(
        "--session-file",
        default="",
        help="keep Studio sign-ins in this private file across restarts",
    )
    studio.add_argument(
        "--session-idle-seconds",
        type=float,
        default=None,
        help="end an idle Studio session after this many seconds",
    )
    studio.add_argument(
        "--session-ttl-seconds",
        type=float,
        default=None,
        help="absolute Studio session lifetime in seconds",
    )
    add_common(studio)

    command = subparsers.add_parser(
        "command", help="local laptop control terminal for limits, learning, hub, security, drones, library and coding"
    )
    command.add_argument(
        "--host",
        default="127.0.0.1",
        help="loopback address to bind (default: 127.0.0.1; non-loopback hosts are refused)",
    )
    command.add_argument("--port", type=int, default=8098, help="local port (default: 8098)")
    command.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    command.add_argument(
        "--check-loopback",
        action="store_true",
        help="check the saved or given loopback local-model endpoint and exit",
    )
    command.add_argument(
        "--local-endpoint-url",
        default=None,
        metavar="URL",
        help="loopback base URL for --check-loopback (default: saved settings)",
    )
    command.add_argument(
        "--local-endpoint-model",
        default=None,
        metavar="MODEL",
        help="model name for --check-loopback (default: saved settings)",
    )
    command.add_argument(
        "--json",
        action="store_true",
        help="machine-readable result for --check-loopback",
    )
    add_common(command)

    model_proof = subparsers.add_parser(
        "model-proof",
        help="prove the embedded local model works on this laptop and save a fit card",
    )
    model_proof.add_argument(
        "--model",
        default="",
        metavar="KEY",
        help="model key such as 0.5b, 3b or 7b (default: installed model, or 0.5b)",
    )
    model_proof.add_argument(
        "--allow-download",
        action="store_true",
        help="allow one explicit pinned download if the engine or model is missing",
    )
    model_proof.add_argument(
        "--workspace", default=".", help="workspace folder for the fit card (default: .)"
    )
    model_proof.add_argument(
        "--json", action="store_true", help="machine-readable fit card on stdout"
    )

    field_pack = subparsers.add_parser(
        "field-pack",
        help="build, verify, sign, update, roll back or install an offline USB field pack",
    )
    field_pack.add_argument(
        "action",
        choices=[
            "build",
            "verify",
            "describe",
            "list",
            "install",
            "update",
            "sign",
            "keygen",
            "rollback",
        ],
        help="field pack action",
    )
    field_pack.add_argument(
        "path",
        nargs="?",
        default="",
        help="pack zip/folder (verify/describe/install/update), folder to list, or output path for build",
    )
    field_pack.add_argument(
        "--source",
        default="",
        metavar="DIR",
        help="build/update: OffGrid app folder with runtime/ and models/ (required for update; build defaults to workspace or .)",
    )
    field_pack.add_argument(
        "--workspace",
        default="",
        metavar="DIR",
        help="workspace folder with the library (build/update) or target workspace (install)",
    )
    field_pack.add_argument("--version", default="", help="build/update: version label for the pack")
    field_pack.add_argument(
        "--platform",
        default="",
        help="build/verify/update: platform tag such as windows-x64, linux-x64 or any (update keeps the old platform unless given)",
    )
    field_pack.add_argument(
        "--model",
        action="append",
        default=[],
        metavar="NAME",
        help="build/update: model .gguf name or key to include (repeatable; update replaces the model set)",
    )
    field_pack.add_argument(
        "--all-models",
        action="store_true",
        help="build/update: include every .gguf in models/ (build default when --model is omitted)",
    )
    field_pack.add_argument(
        "--no-models",
        action="store_true",
        help="build: include no model files; update: remove model files from the pack",
    )
    field_pack.add_argument(
        "--library",
        action="append",
        default=[],
        metavar="PATH",
        help="build/update: library-relative file or folder to include (repeatable; update replaces the library selection)",
    )
    field_pack.add_argument(
        "--no-library",
        action="store_true",
        help="update: remove library files from the pack (cannot be combined with --library)",
    )
    field_pack.add_argument(
        "--library-dir", default="", help="library folder name (default: offgrid-library)"
    )
    field_pack.add_argument(
        "--no-runtime",
        action="store_true",
        help="build: leave out the llama.cpp engine files; update: keep the existing engine files",
    )
    field_pack.add_argument(
        "--no-readme",
        action="store_true",
        help="build: leave out README.txt; update: keep the existing README.txt",
    )
    field_pack.add_argument(
        "--force", action="store_true", help="build: replace an existing output"
    )
    field_pack.add_argument(
        "--app",
        default="",
        metavar="DIR",
        help="install: target OffGrid app folder with runtime/ and models/",
    )
    field_pack.add_argument(
        "--backup-dir",
        default="",
        metavar="DIR",
        help="install: folder for backups of replaced files",
    )
    field_pack.add_argument(
        "--dry-run",
        action="store_true",
        help="install/update: verify and show what would change without writing",
    )
    field_pack.add_argument(
        "--allow-platform-mismatch",
        action="store_true",
        help="install: allow a pack built for another platform (use with care)",
    )
    field_pack.add_argument(
        "--yes", action="store_true", help="install: do not ask before installing"
    )
    field_pack.add_argument(
        "--sign-key",
        "--key",
        dest="sign_key",
        default="",
        metavar="PATH",
        help="build/update/sign: Ed25519 signing key file (--key is an alias)",
    )
    field_pack.add_argument(
        "--trust-key",
        action="append",
        default=[],
        metavar="KEY_ID=PUBLIC_KEY_HEX",
        help="verify/describe/update/sign/rollback: add a trusted public key (repeatable)",
    )
    field_pack.add_argument(
        "--require-signature",
        action="store_true",
        help="verify/describe/update/rollback: refuse a pack without a valid signature",
    )
    field_pack.add_argument(
        "--allow-unsigned",
        action="store_true",
        help="update: drop the signature when no signing key is given",
    )
    field_pack.add_argument(
        "--no-previous",
        action="store_true",
        help="update: do not keep the previous generation for rollback",
    )
    field_pack.add_argument(
        "--keep-previous",
        type=int,
        default=None,
        metavar="COUNT",
        help="update: number of previous generations to keep for rollback (0-5; default 1)",
    )
    field_pack.add_argument(
        "--generation",
        type=int,
        default=1,
        metavar="N",
        help="rollback: retained generation to restore (1 is newest; default 1)",
    )
    field_pack.add_argument(
        "--replace",
        action="store_true",
        help="sign: replace an existing signature",
    )
    field_pack.add_argument(
        "--allow-locked",
        action="store_true",
        help="build/install/update: allow reading or changing private files while the Command Center lock is locked",
    )
    field_pack.add_argument(
        "--verify", action="store_true", help="list: verify every pack fully"
    )
    field_pack.add_argument("--json", action="store_true", help="machine-readable output")

    command_backup = subparsers.add_parser(
        "command-backup",
        help="create, inspect, preview, restore or drill an encrypted Command Center backup",
    )
    command_backup.add_argument(
        "action",
        choices=[
            "create",
            "inspect",
            "preview",
            "restore",
            "drill",
            "cleanup-drills",
        ],
        help="backup action",
    )
    command_backup.add_argument("path", nargs="?", default="", help="backup file path")
    command_backup.add_argument(
        "--workspace",
        default=".",
        metavar="DIR",
        help="workspace to back up, or the target workspace to restore into (default: .)",
    )
    passphrase_group = command_backup.add_mutually_exclusive_group()
    passphrase_group.add_argument(
        "--passphrase-file",
        default="",
        metavar="PATH",
        help="read the passphrase from a private one-line file",
    )
    passphrase_group.add_argument(
        "--passphrase-env",
        default="",
        metavar="NAME",
        help="read the passphrase from this environment variable",
    )
    command_backup.add_argument(
        "--overwrite",
        action="store_true",
        help="create: replace an existing backup file",
    )
    command_backup.add_argument(
        "--replace",
        action="store_true",
        help="preview/restore: allow replacing existing files",
    )
    command_backup.add_argument(
        "--keep",
        action="store_true",
        help="drill: keep the temporary restored workspace for inspection",
    )
    command_backup.add_argument(
        "--temp-root",
        default="",
        metavar="DIR",
        help="cleanup-drills: temporary folder to clean (default: the system temp folder)",
    )
    command_backup.add_argument(
        "--max-age-days",
        type=int,
        default=7,
        metavar="N",
        help="cleanup-drills: remove kept drill folders older than this many days (1-3650; default 7)",
    )
    command_backup.add_argument(
        "--keep-drills",
        type=int,
        default=3,
        metavar="N",
        help="cleanup-drills: newest drill folders to keep (0-1000; default 3)",
    )
    command_backup.add_argument(
        "--yes",
        action="store_true",
        help="restore: confirm the restore without a prompt",
    )
    command_backup.add_argument(
        "--allow-locked",
        action="store_true",
        help="create/restore: allow reading or changing private files while the Command Center lock is locked",
    )
    command_backup.add_argument("--json", action="store_true", help="machine-readable output")

    runtime = subparsers.add_parser(
        "runtime",
        help="inspect, check, replace or roll back the private Python or llama.cpp runtime",
    )
    runtime.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "status",
            "check",
            "rollback",
            "install",
            "download",
            "combined",
        ],
        help="runtime action (default: status)",
    )
    runtime.add_argument(
        "kind",
        nargs="?",
        default="",
        help="runtime kind (python or llama) for status/check/install/download/rollback; app candidate folder for combined",
    )
    runtime.add_argument(
        "candidate",
        nargs="?",
        default="",
        help="check/install: candidate runtime folder; download: archive URL",
    )
    runtime.add_argument(
        "--root",
        default="",
        metavar="DIR",
        help="OffGrid app folder (default: find this app or the workspace)",
    )
    runtime.add_argument(
        "--workspace",
        default=".",
        metavar="DIR",
        help="workspace folder used to find the app (default: .)",
    )
    runtime.add_argument(
        "--allow-downgrade",
        action="store_true",
        help="check/install: allow a candidate older than the current runtime",
    )
    runtime.add_argument(
        "--allow-prerelease",
        action="store_true",
        help="check/install: allow a prerelease candidate",
    )
    runtime.add_argument(
        "--apply",
        action="store_true",
        help="install/download/combined: change files after the checks pass (default: dry run)",
    )
    runtime.add_argument(
        "--dry-run",
        action="store_true",
        help="combined: show the plan without changing files (default unless --apply)",
    )
    runtime.add_argument(
        "--sha256",
        default="",
        metavar="HEX",
        help="download: required SHA-256 checksum of the runtime archive",
    )
    runtime.add_argument(
        "--destination",
        default="",
        metavar="DIR",
        help="download: folder for the downloaded candidate runtime",
    )
    runtime.add_argument(
        "--version",
        default="",
        metavar="VERSION",
        help="download: version label for the downloaded runtime",
    )
    runtime.add_argument(
        "--archive-name",
        default="",
        metavar="NAME",
        help="download: archive file name (default: from the URL)",
    )
    runtime.add_argument(
        "--platform",
        default="",
        metavar="KEY",
        help="download/combined: platform tag such as windows-x64 or linux-x64",
    )
    runtime.add_argument(
        "--release",
        default="",
        help="download: source release label recorded in the fingerprint",
    )
    runtime.add_argument(
        "--source-asset",
        default="",
        help="download: source asset label recorded in the fingerprint",
    )
    runtime.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="download: timeout in seconds (default: 120)",
    )
    runtime.add_argument(
        "--runtime",
        action="append",
        default=[],
        metavar="KIND=CANDIDATE",
        help="combined: runtime candidate to update too (repeatable; KIND is python or llama)",
    )
    runtime.add_argument("--json", action="store_true", help="machine-readable output")

    whats_new = subparsers.add_parser(
        "whats-new", help="show recent changes from the local changelog"
    )
    whats_new.add_argument(
        "--version", default="", help="show one version section, for example 0.1.0 or v0.1.0"
    )
    whats_new.add_argument(
        "--limit", type=int, default=3, help="number of version sections to show (1-10; default 3)"
    )
    whats_new.add_argument(
        "--root", default="", metavar="DIR", help="app, bundle, or changelog file"
    )
    whats_new.add_argument("--json", action="store_true", help="machine-readable output")

    safety_eval = subparsers.add_parser(
        "safety-eval",
        help="run the offline safety and hidden-instruction evaluation suite",
    )
    safety_eval.add_argument(
        "--json", action="store_true", help="machine-readable report on stdout"
    )
    safety_eval.add_argument(
        "--endpoint",
        default="",
        help="optional loopback OpenAI-compatible model endpoint to test too",
    )
    safety_eval.add_argument(
        "--model", default="", help="optional model name for --endpoint"
    )

    memory = subparsers.add_parser("memory", help="inspect or edit long-term memory")
    memory.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "search",
            "insights",
            "add",
            "forget",
            "stats",
            "review",
            "accept",
            "reject",
            "forgive",
            "edit",
            "rejected",
        ],
    )
    memory.add_argument("terms", nargs="*")
    memory.add_argument(
        "--dry-run",
        action="store_true",
        help="forgive/forget: preview records without removing them",
    )
    memory.add_argument(
        "--json", action="store_true", help="machine-readable output for insights"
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

    library = subparsers.add_parser("library", help="inspect the offline document library and local manuals")
    library.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[
            "list",
            "search",
            "verify",
            "index",
            "import",
            "manuals",
            "manual-search",
            "manual-read",
            "manual-remove",
        ],
    )
    library.add_argument("terms", nargs="*")
    library.add_argument("--title", default="", help="import: optional title for the manual")
    library.add_argument(
        "--offset", type=int, default=1, help="manual-read: first line number (default: 1)"
    )
    library.add_argument(
        "--limit",
        type=int,
        default=0,
        help="manual-search: result count; manual-read: line count",
    )
    library.add_argument(
        "--yes", action="store_true", help="manual-remove: confirm removal without a prompt"
    )
    library.add_argument(
        "--json", action="store_true", help="machine-readable output for My manuals actions"
    )
    add_common(library)

    images = subparsers.add_parser(
        "images", help="losslessly recompress PNGs and strip JPEG metadata"
    )
    images.add_argument(
        "action",
        nargs="?",
        default="compress",
        help="optional 'compress' verb; plain paths are accepted too",
    )
    images.add_argument("paths", nargs="*", help="image files or directories inside the workspace")
    images.add_argument(
        "--in-place",
        action="store_true",
        help="replace source images atomically instead of writing .compressed copies",
    )
    images.add_argument(
        "--output",
        default="",
        help="write optimized copies below this directory (never overwrites files)",
    )
    images.add_argument(
        "--strip-metadata",
        action="store_true",
        help="JPEG only: remove APPn/COM metadata, including EXIF orientation",
    )
    images.add_argument("--json", action="store_true", help="machine-readable result")
    add_common(images)

    research = subparsers.add_parser(
        "research", help="deep research from open-licensed sources, with human-approved offline saves"
    )
    research.add_argument("query", nargs="*", help="topic or question to research")
    research.add_argument("--limit", type=int, default=6, help="maximum sources to fetch (1-8)")
    research.add_argument(
        "--source",
        action="append",
        choices=["wikipedia", "wikibooks", "wikiversity"],
        help="limit to one open-licensed source; repeat for several",
    )
    research.add_argument(
        "--save",
        nargs="+",
        default=[],
        help="explicitly save these result numbers or ids (no prompt)",
    )
    research.add_argument("--category", default="research", help="library category (default: research)")
    research.add_argument("--json", action="store_true", help="machine-readable report")
    add_common(research)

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
    fleet.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "add", "remove", "ping", "scan", "serve", "doctor", "wake", "set-mac"],
    )
    fleet.add_argument(
        "terms",
        nargs="*",
        help="add: NAME URL [TOKEN]; set-mac: NAME MAC; wake: NAME",
    )
    fleet.add_argument(
        "--mac",
        default="",
        help="add: save this Wake-on-LAN MAC address for the peer",
    )
    fleet.add_argument("--port", type=int, default=0, help="port to serve on (default 8776)")
    fleet.add_argument("--token", default="", help="shared token for add/scan/serve (serve defaults to a generated one)")
    fleet.add_argument("--yes", action="store_true", help="scan: register every discovered peer without prompting")
    fleet.add_argument(
        "--allow-exec",
        action="store_true",
        help="serve: allow token-authenticated peers to run shell commands here",
    )
    fleet.add_argument(
        "--no-token-hint",
        action="store_true",
        help="serve: do not print the shared token (for background startup logs)",
    )
    fleet.add_argument(
        "--json",
        action="store_true",
        help="list/ping/scan: machine-readable peers and outcomes",
    )
    fleet.add_argument(
        "--awake",
        action="store_true",
        help="ping: exit 0 when any peer answers; print nothing",
    )
    fleet.add_argument(
        "--no-chat",
        action="store_true",
        help="doctor: skip the small chat test (only check firewall, token and models)",
    )
    fleet.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        metavar="SECONDS",
        help="ping: seconds to wait for each peer (default 3)",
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

    security = subparsers.add_parser("security", help="security reviews, connection map, encryption")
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
            "sentinel",
            "encrypt",
            "decrypt",
        ],
    )
    security.add_argument("terms", nargs="*", help="path to encrypt or decrypt")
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
    security.add_argument(
        "--block",
        default="",
        metavar="IP",
        help="with sentinel: block this source address for one hour",
    )
    security.add_argument(
        "--unblock",
        default="",
        metavar="IP",
        help="with sentinel: remove an automatic or manual block",
    )
    security.add_argument(
        "--export",
        default="",
        metavar="PATH",
        help="with sentinel: write the evidence report to a private JSON file",
    )
    security.add_argument(
        "--limit",
        type=int,
        default=20,
        help="with sentinel: number of recent events and offenders to show",
    )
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
    protect_mode.add_argument(
        "--verify",
        dest="verify_archive",
        metavar="PATH",
        help="verify a recovery archive without changing anything",
    )
    protect_mode.add_argument(
        "--recover",
        dest="recover_archive",
        metavar="PATH",
        help=(
            "verify a recovery archive and restore it over its captured "
            "destination (or --out); add --dry-run to preview"
        ),
    )
    protect_mode.add_argument(
        "--recovery-status",
        dest="recovery_status",
        metavar="DESTINATION",
        help=(
            "list retained recovery generations, verify them, and report "
            "whether the latest valid archive can restore this install"
        ),
    )
    protect_mode.add_argument(
        "--recover-latest",
        dest="recover_latest",
        metavar="DESTINATION",
        help="restore the latest valid retained recovery archive for DESTINATION",
    )
    protect_mode.add_argument(
        "--quarantine-status",
        dest="quarantine_status",
        metavar="DESTINATION",
        help=(
            "show retained corrupt install quarantines with metadata, age and "
            "retention state"
        ),
    )
    protect_mode.add_argument(
        "--quarantine-cleanup",
        dest="quarantine_cleanup",
        metavar="DESTINATION",
        help=(
            "plan age-based quarantine retention; with --apply remove old "
            "quarantine trees while retaining their metadata"
        ),
    )
    protect_mode.add_argument(
        "--journal-status",
        dest="journal_status",
        metavar="DESTINATION",
        help=(
            "show a pending install journal's validity, generation, lock "
            "state and recent recovery audit events"
        ),
    )
    protect_mode.add_argument(
        "--quarantine-journal",
        dest="quarantine_journal",
        metavar="DESTINATION",
        help=(
            "plan preserving a malformed pending journal; with --apply and "
            "--confirm move the journal and its fallback files aside"
        ),
    )
    protect.add_argument(
        "--journal-reason",
        default="",
        help="with --quarantine-journal: note stored in the quarantine metadata",
    )
    protect.add_argument(
        "--apply",
        action="store_true",
        help=(
            "with --quarantine-cleanup: actually remove selected old "
            "quarantines; with --quarantine-journal: move the journal aside"
        ),
    )
    protect_mode.add_argument(
        "--cleanup",
        "--storage-cleanup",
        dest="storage_cleanup",
        metavar="DESTINATION",
        help=(
            "show old abandoned transaction, quarantine and archive temporaries "
            "that could be removed; this is always a dry run"
        ),
    )
    protect.add_argument(
        "--out",
        default="",
        help=(
            "kit path to write, check, use as the backup source, or restore to; "
            "with --recover: the install destination (default: captured path)"
        ),
    )
    protect.add_argument(
        "--model-out",
        default="",
        metavar="PATH",
        help="with --restore: model destination (default: models/<name>.gguf)",
    )
    protect.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing kit, backup files, or recovery destination",
    )
    protect.add_argument(
        "--asset-source",
        "--assets",
        dest="asset_source",
        default="",
        metavar="PATH",
        help=(
            "with --recover or --recover-latest: reuse models and runtimes "
            "from PATH after verifying them against the archive"
        ),
    )
    protect.add_argument(
        "--confirm",
        "--yes",
        dest="confirm",
        action="store_true",
        help=(
            "with --recovery-status, --recover or --recover-latest: "
            "confirm an unmanaged destination, or a newer, older or "
            "different-lineage one"
        ),
    )
    protect.add_argument(
        "--expect-plan",
        default="",
        metavar="ID",
        help=(
            "with --recover or --recover-latest: apply only if the current "
            "restore plan matches the ID printed by --dry-run"
        ),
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
        help=(
            "with --check: maximum age of the continuity kit in days; "
            "with --cleanup: minimum age of removable temporaries (default 30)"
        ),
    )
    protect.add_argument(
        "--max-size-mb",
        type=float,
        default=1024.0,
        help="with --cleanup: maximum MiB to select for removal (default 1024)",
    )
    protect.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "with --recover or --recover-latest: show a read-only restore plan; "
            "with --cleanup: keep the default read-only cleanup plan"
        ),
    )
    protect.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(protect, include_verify=False)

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

    training = subparsers.add_parser(
        "training",
        help="set up and run local software/hardware training with diagnostics",
    )
    training.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["setup", "status", "diagnose", "run", "history"],
        help="setup, status, diagnose, run, or history (default: status)",
    )
    training.add_argument(
        "--software",
        action="append",
        default=[],
        metavar="PATH",
        help="software file or directory to learn from during setup (repeatable; default: .)",
    )
    training.add_argument(
        "--hardware",
        dest="hardware",
        action="store_true",
        default=None,
        help="include this machine's hardware in training (default)",
    )
    training.add_argument(
        "--no-hardware",
        dest="hardware",
        action="store_false",
        default=None,
        help="do not include this machine's hardware in training",
    )
    training.add_argument(
        "--tests",
        dest="run_tests",
        action="store_true",
        default=None,
        help="run the configured/detected test command during diagnostics",
    )
    training.add_argument(
        "--no-tests",
        dest="run_tests",
        action="store_false",
        default=None,
        help="do not run a test command",
    )
    training.add_argument(
        "--test-command",
        default="",
        help="test command to save/use, e.g. 'python3 -m pytest -q'",
    )
    training.add_argument(
        "--no-model-summary",
        dest="model_summary",
        action="store_false",
        default=None,
        help="do not ask the local model for reflective training notes",
    )
    training.add_argument(
        "--accept-diagnostics",
        action="store_true",
        default=None,
        help="accept measured diagnostic lessons immediately; model notes still wait for review",
    )
    training.add_argument(
        "--interval",
        type=float,
        default=None,
        help="seconds between training cycles (default: 3600)",
    )
    training.add_argument(
        "--cycles",
        type=int,
        default=None,
        help="run this many cycles; 0 means keep running until Ctrl-C",
    )
    training.add_argument(
        "--once", action="store_true", help="run exactly one training cycle"
    )
    training.add_argument(
        "--refresh", action="store_true", help="ignore the hardware probe cache"
    )
    training.add_argument(
        "--force", action="store_true", help="with setup: overwrite an existing training config"
    )
    training.add_argument(
        "--max-files",
        type=int,
        default=None,
        help="maximum source files to inventory (default: 4000)",
    )
    training.add_argument(
        "--keep-reports",
        type=int,
        default=None,
        metavar="N",
        help="keep only the newest N reports and prune older ones (default: 50)",
    )
    training.add_argument(
        "--test-timeout",
        type=int,
        default=None,
        metavar="SECONDS",
        help="stop a test command after this many seconds (default: 300)",
    )
    training.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(training)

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

    data_safety = subparsers.add_parser(
        "data-safety",
        help="plain safe / not-safe verdict for backups, restore drills, and signed packs",
    )
    data_safety.add_argument("action", choices=["backup", "drill", "pack"])
    data_safety.add_argument("path", nargs="?", default="")
    data_safety.add_argument("--json", action="store_true", help="machine-readable output")
    data_safety.add_argument("--overwrite", action="store_true", help="replace an existing backup file")
    data_safety.add_argument("--keep", action="store_true", help="keep the temporary drill folder")
    data_safety.add_argument(
        "--require-signature", action="store_true", help="for pack: refuse an unsigned pack"
    )
    data_safety.add_argument(
        "--trust-key",
        action="append",
        default=[],
        metavar="KEY_ID=PUBLIC_KEY_HEX",
        help="trust a local field-pack signing key (repeatable)",
    )
    passphrase_group = data_safety.add_mutually_exclusive_group()
    passphrase_group.add_argument(
        "--passphrase-file",
        default="",
        metavar="PATH",
        help="read the backup passphrase from a private one-line file",
    )
    passphrase_group.add_argument(
        "--passphrase-env",
        default="",
        metavar="NAME",
        help="read the backup passphrase from this environment variable",
    )
    add_common(data_safety, include_verify=False)

    power_plan = subparsers.add_parser(
        "power-plan", help="estimates solar balance, battery runtime, and what to shed first"
    )
    power_plan.add_argument("--panel-w", type=float, default=0.0, help="watts per solar panel (you enter)")
    power_plan.add_argument("--panels", type=int, default=1, help="number of panels (default 1)")
    power_plan.add_argument("--sun-hours", type=float, default=None, help="full-sun hours per day (default is a labelled 3.5)")
    power_plan.add_argument("--battery-wh", type=float, default=None, help="battery capacity in watt-hours (you enter)")
    power_plan.add_argument("--battery-ah", type=float, default=None, help="battery capacity in amp-hours (you enter)")
    power_plan.add_argument("--battery-v", type=float, default=None, help="battery voltage (you enter)")
    power_plan.add_argument("--dod", type=float, default=None, help="depth of discharge percent (default is a labelled 50%%)")
    power_plan.add_argument("--loss", type=float, default=None, help="system loss percent (default is a labelled 15%%)")
    power_plan.add_argument(
        "--load",
        action="append",
        default=[],
        metavar="NAME:WATTS:HOURS[:PRIORITY]",
        help="a load; priority 1=keep, 2=normal, 3=shed first (repeatable)",
    )
    power_plan.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(power_plan, include_verify=False)

    meshtastic = subparsers.add_parser(
        "meshtastic", help="send real hub alerts over a private Meshtastic channel (test mode by default)"
    )
    meshtastic.add_argument("action", choices=["status", "setup-channel", "test", "send"])
    meshtastic.add_argument("--channel-name", default="", help="private channel name for alerts")
    meshtastic.add_argument("--key-file", default="", metavar="PATH", help="private file with the channel key")
    meshtastic.add_argument(
        "--public-longfast", action="store_true", help="allow the public LongFast channel only as an explicit bonus"
    )
    meshtastic.add_argument("--message", default="", help="alert text for test/send")
    meshtastic.add_argument("--from-hub", action="store_true", help="read real alerts from the local RV Hub")
    meshtastic.add_argument("--hub-url", default="", help="local RV Hub URL (default http://127.0.0.1:8787)")
    meshtastic.add_argument("--hub-token-env", default="", metavar="NAME", help="env var with the RV Hub token")
    meshtastic.add_argument("--gateway", default="", help="local Meshtastic gateway URL for send")
    meshtastic.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(meshtastic, include_verify=False)

    teach = subparsers.add_parser(
        "teach", help="instructor lesson plans, printable handouts, and local class progress"
    )
    teach.add_argument(
        "action", choices=["topics", "plan", "handout", "class-create", "progress", "class-show"]
    )
    teach.add_argument("args", nargs="*", help="action arguments (see help)")
    teach.add_argument("--topic", action="append", default=[], help="learning topic id (repeatable for plan)")
    teach.add_argument("--domain", default="", help="filter topics by domain")
    teach.add_argument("--class-name", default="", help="class name shown on the plan")
    teach.add_argument("--experience", default="beginner", help="beginner, intermediate, or advanced")
    teach.add_argument("--format", choices=["md", "html"], default="md", help="handout format")
    teach.add_argument("--output", default="", metavar="PATH", help="write a handout to this new file")
    teach.add_argument("--status", default="", help="progress status: not_started, practicing, or confident")
    teach.add_argument("--note", default="", help="short progress note")
    teach.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(teach, include_verify=False)

    content_pack = subparsers.add_parser(
        "content-pack", help="signed offline lesson/manual packs per topic (survival, rv, radio)"
    )
    content_pack.add_argument("action", choices=["list", "build", "verify"])
    content_pack.add_argument("args", nargs="*", help="build: TOPIC OUTPUT; verify: PACK")
    content_pack.add_argument("--version", default="", help="optional pack version label")
    content_pack.add_argument("--sign-key", default="", metavar="PATH", help="private Ed25519 signing key file")
    content_pack.add_argument("--force", action="store_true", help="replace an existing output pack")
    content_pack.add_argument("--require-signature", action="store_true", help="refuse an unsigned pack")
    content_pack.add_argument("--trust-key", action="append", default=[], metavar="KEY_ID=PUBLIC_KEY_HEX")
    content_pack.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(content_pack, include_verify=False)

    security_report = subparsers.add_parser(
        "security-report", help="one-page plain-language security report, audited against the code"
    )
    security_report.add_argument("--json", action="store_true", help="machine-readable output")
    security_report.add_argument("--output", default="", metavar="PATH", help="save the report to a file")
    add_common(security_report, include_verify=False)

    demo_mode = subparsers.add_parser(
        "demo-mode", help="one-click isolated demo with a fake RV, fake sensors, and a guided tour"
    )
    demo_mode.add_argument("--port", type=int, default=8799, help="local port for the demo (default 8799)")
    demo_mode.add_argument("--no-open", action="store_true", help="do not open the browser")
    demo_mode.add_argument("--tour", action="store_true", help="print the guided tour and exit")
    demo_mode.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(demo_mode, include_verify=False)

    update = subparsers.add_parser(
        "update",
        help="low-bandwidth release update manager, or check, verify, install, and roll back a signed update pack",
    )
    update.add_argument(
        "action",
        nargs="?",
        default="",
        choices=["check", "download", "apply", "rollback"],
        help="release manager: check, download, apply, or rollback; update pack: check, apply, or rollback",
    )
    update.add_argument("pack", nargs="?", default="", help="path to the update pack")
    update.add_argument(
        "--source",
        default="",
        help="release folder or https base URL, or the folder with the new files for an update pack",
    )
    update.add_argument("--install-dir", default="", help="release manager: app folder to update or roll back")
    update.add_argument(
        "--trust-key",
        action="append",
        default=[],
        metavar="KEY_ID=PUBLIC_KEY_HEX",
        help="trust a release signing key (repeatable); pinned keys are used by default",
    )
    update.add_argument(
        "--key",
        action="append",
        default=[],
        metavar="KEYID=HEX",
        help="update pack: trusted signing key (repeat for more than one)",
    )
    update.add_argument(
        "--allow-unsigned",
        action="store_true",
        help="update pack: accept an update that has no signature (only if you trust where it came from)",
    )
    update.add_argument(
        "--dry-run",
        action="store_true",
        help="update pack apply: show what would happen without changing anything",
    )
    update.add_argument(
        "--yes", action="store_true", help="update pack apply: approve the update without a prompt"
    )
    update.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(update, include_verify=False)
    # An empty workspace means unset for the update pack path, and "." for the
    # rest of the CLI through prepare().
    update.set_defaults(workspace="")

    health = subparsers.add_parser(
        "health",
        help="one honest 0-100 health score, or a one-screen hub health check with --hub-url",
    )
    health.add_argument(
        "action",
        nargs="?",
        default=None,
        choices=["check", "record-tests"],
        help="check: show the score; record-tests: save a test run result",
    )
    health.add_argument("--passed", type=int, default=0, help="record-tests: passed count")
    health.add_argument("--failed", type=int, default=0, help="record-tests: failed count")
    health.add_argument("--note", default="", help="record-tests: short note")
    health.add_argument("--hub-url", default="", help="local RV Hub URL to check (for example http://127.0.0.1:8787)")
    health.add_argument("--auto-hub", action="store_true", help="try the default local hub URL http://127.0.0.1:8787")
    health.add_argument("--hub-token-env", default="", metavar="NAME", help="environment variable with the RV Hub token")
    health.add_argument("--gateway", default="", help="local Meshtastic gateway URL to check")
    health.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(health, include_verify=False)

    explain = subparsers.add_parser(
        "explain", help="why did it do that? plain reasons for hub alerts and actions, with a local record"
    )
    explain.add_argument("--hub-url", default="", help="local RV Hub URL to read alerts from")
    explain.add_argument("--hub-token-env", default="", metavar="NAME", help="environment variable with the RV Hub token")
    explain.add_argument("--alert", default="", metavar="KEY", help="explain one known alert rule key")
    explain.add_argument("--record", action="store_true", help="append the explanations to the local review record")
    explain.add_argument("--records", type=int, default=0, metavar="N", help="show the newest N local record entries")
    explain.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(explain, include_verify=False)

    sensor_wiring = subparsers.add_parser(
        "sensor-wiring", help="plain sensor wiring guide with diagrams, safety lines, and a reading check"
    )
    sensor_wiring.add_argument("action", choices=["guide", "check"])
    sensor_wiring.add_argument("sensor", help="temperature, water_level, battery_solar, motion, or tank")
    sensor_wiring.add_argument("--hub-url", default="", help="local RV Hub URL for the reading check")
    sensor_wiring.add_argument("--hub-token-env", default="", metavar="NAME", help="environment variable with the RV Hub token")
    sensor_wiring.add_argument("--scenario", default="typical-day", help="simulator scenario for comparison")
    sensor_wiring.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(sensor_wiring, include_verify=False)

    map_pack = subparsers.add_parser(
        "map-pack", help="offline map pack manager: fetch when online, verify integrity, use offline"
    )
    map_pack.add_argument("action", choices=["list", "fetch", "verify"])
    map_pack.add_argument("args", nargs="*", help="fetch: SOURCE; verify: PACK")
    map_pack.add_argument("--trust-key", action="append", default=[], metavar="KEY_ID=PUBLIC_KEY_HEX")
    map_pack.add_argument("--require-signature", action="store_true", help="refuse a map pack not signed by a trusted key")
    map_pack.add_argument("--sha256", default="", help="expected SHA-256 for a fetched pack")
    map_pack.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(map_pack, include_verify=False)

    alerts = subparsers.add_parser(
        "alerts", help="household alert routing: who gets what, quiet hours, and escalation"
    )
    alerts.add_argument(
        "action", choices=["summary", "add-recipient", "quiet-hours", "route", "record", "ack", "escalations"]
    )
    alerts.add_argument("args", nargs="*", help="action arguments (see help)")
    alerts.add_argument("--channels", default="", help="comma list: in_app,meshtastic,local_network")
    alerts.add_argument("--min-severity", choices=["info", "warning", "critical"], default="info")
    alerts.add_argument("--start", default="22:00", help="quiet hours start HH:MM")
    alerts.add_argument("--end", default="07:00", help="quiet hours end HH:MM")
    alerts.add_argument("--alert-key", default="", help="alert key to route")
    alerts.add_argument("--severity", choices=["info", "warning", "critical"], default="warning")
    alerts.add_argument("--member", default="", help="member acknowledging an alert")
    alerts.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(alerts, include_verify=False)

    export = subparsers.add_parser(
        "export", help="one-click export of your data in open CSV, JSON, and Markdown formats"
    )
    export.add_argument("output", nargs="?", default="", help="new export folder (default: offgrid-export-TIMESTAMP in workspace)")
    export.add_argument("--rv-hub-data", default="", help="RV Hub data folder (default: WORKSPACE/rv-hub/data)")
    export.add_argument("--verify", default="", metavar="DIR", help="verify an existing export folder against its manifest")
    export.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(export, include_verify=False)

    accessibility = subparsers.add_parser(
        "accessibility", help="accessibility audit and manual keyboard-only checklist for the RV Hub UI"
    )
    accessibility.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(accessibility, include_verify=False)

    hub_sync = subparsers.add_parser(
        "hub-sync", help="multi-hub household sync on the local network with short-code pairing and TLS"
    )
    hub_sync.add_argument(
        "action",
        choices=["info", "serve", "join", "requests", "approve", "deny", "peers", "unpair", "revoke", "rotate-code", "status"],
    )
    hub_sync.add_argument("args", nargs="*", help="join: URL CODE; approve/deny: REQUEST_ID; unpair/revoke: PEER_ID")
    hub_sync.add_argument("--address", default="127.0.0.1", help="local LAN IP address for pairing code/URL")
    hub_sync.add_argument("--bind", default="127.0.0.1", help="address to listen on for serve")
    hub_sync.add_argument("--port", type=int, default=8792, help="local port (default 8792)")
    hub_sync.add_argument("--name", default="", help="this hub's display name")
    hub_sync.add_argument("--hub-url", default="", help="local RV Hub URL for status")
    hub_sync.add_argument("--hub-token-env", default="", metavar="NAME")
    hub_sync.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(hub_sync, include_verify=False)

    maintenance = subparsers.add_parser(
        "maintenance", help="local seasonal maintenance checklists with gentle reminders, snooze, and history"
    )
    maintenance.add_argument("action", choices=["status", "done", "snooze", "history"])
    maintenance.add_argument("task", nargs="?", default="", help="battery-check, sensor-calibration, backup-drill, map-pack-refresh")
    maintenance.add_argument("--note", default="", help="short completion note")
    maintenance.add_argument("--days", type=int, default=7, help="snooze days from 1 to 90")
    maintenance.add_argument("--limit", type=int, default=20, help="history entry limit")
    maintenance.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(maintenance, include_verify=False)

    from . import round6_cli
    from . import round10_cli
    from . import round12_cli
    from . import round14_cli
    from . import round15_cli
    from . import kiosk_cli
    from . import round16_cli
    from . import round4_cli
    from . import wow_cli

    round6_cli.add_parsers(subparsers, add_common)
    round10_cli.add_parsers(subparsers, add_common)
    round12_cli.add_parsers(subparsers, add_common)
    round14_cli.add_parsers(subparsers, add_common)
    round15_cli.add_parsers(subparsers, add_common)
    round16_cli.add_parsers(subparsers, add_common)
    kiosk_cli.add_parsers(subparsers, add_common)
    round4_cli.add_parsers(subparsers, add_common)
    wow_cli.add_parsers(subparsers, add_common)
    # Round-two field follow-ups (items 1-9).  Each module owns its arguments
    # and output so the features stay in separate files.
    from . import field_convoy as _field_convoy
    from . import field_digest as _field_digest
    from . import field_guardian as _field_guardian
    from . import field_parts as _field_parts
    from . import field_power as _field_power
    from . import field_repair as _field_repair
    from . import field_voice as _field_voice

    digest = subparsers.add_parser(
        "digest", help="what OffGrid did while you were gone, with a reviewable record"
    )
    _field_digest.add_arguments(digest)
    add_common(digest)

    guardian = subparsers.add_parser(
        "guardian", help="freeze and water leak alerts with optional valve shutoff"
    )
    _field_guardian.add_arguments(guardian)
    add_common(guardian)

    power = subparsers.add_parser(
        "power", help="generator run hours, fuel trend, service reminders and safe autostart"
    )
    _field_power.add_arguments(power)

    voice = subparsers.add_parser(
        "voice", help="offline voice control with a local wake word and five commands"
    )
    _field_voice.add_arguments(voice)
    add_common(voice)

    convoy = subparsers.add_parser(
        "convoy", help="share alerts and location with paired rigs over Meshtastic"
    )
    _field_convoy.add_arguments(convoy)
    add_common(convoy)

    parts = subparsers.add_parser(
        "parts", help="catalog salvaged parts with photos, specs, uses, safety flags and recycling guidance"
    )
    _field_parts.add_arguments(parts)
    add_common(parts)

    repair = subparsers.add_parser(
        "repair", help="guided offline repair with safety stops and saved manual citations"
    )
    _field_repair.add_arguments(repair)
    add_common(repair)

    # Round-five field follow-ups (items 1-10).  Each module owns its own
    # arguments, including --workspace and --json, so add_common is not used.
    from . import field_camp as _field_camp
    from . import field_greenhouse as _field_greenhouse
    from . import field_livestock as _field_livestock
    from . import field_medical as _field_medical
    from . import field_seed as _field_seed
    from . import field_story as _field_story
    from . import field_tool_ledger as _field_tool_ledger
    from . import field_translator as _field_translator
    from . import field_weather as _field_weather
    from . import field_workshop as _field_workshop

    translator = subparsers.add_parser(
        "translator", help="offline Spanish/English phrasebook with local speech only"
    )
    _field_translator.add_arguments(translator)

    tools = subparsers.add_parser(
        "tools", help="tool library ledger with due dates, condition photos and consent-based mesh sharing"
    )
    _field_tool_ledger.add_arguments(tools)

    weather = subparsers.add_parser(
        "weather", help="local weather history, trend estimate and frost/wind/arroyo cues"
    )
    _field_weather.add_arguments(weather)

    greenhouse = subparsers.add_parser(
        "greenhouse", help="local greenhouse vent/fan/water plan, frost alarm and crop calendar"
    )
    _field_greenhouse.add_arguments(greenhouse)

    medical = subparsers.add_parser(
        "medical", help="encrypted local medical vault with owner-only QR share"
    )
    _field_medical.add_arguments(medical)

    livestock = subparsers.add_parser(
        "livestock", help="fence, trough, movement, coyote and heat alerts for animals"
    )
    _field_livestock.add_arguments(livestock)

    seeds = subparsers.add_parser(
        "seeds", help="seed, germination, yield, viability and swap ledger"
    )
    _field_seed.add_arguments(seeds)

    workshop = subparsers.add_parser(
        "workshop", help="workshop safety spotter with why, safe setup and get-help lines"
    )
    _field_workshop.add_arguments(workshop)

    camp = subparsers.add_parser(
        "camp", help="convoy camp resource, layout, quiet-hours and perimeter planner"
    )
    _field_camp.add_arguments(camp)

    story = subparsers.add_parser(
        "story", help="local oral history keeper with local transcription and owner backups"
    )
    _field_story.add_arguments(story)

    # Round-seven field follow-ups (items 1-10).  Each module owns its own
    # arguments, including --workspace and --json, so add_common is not used.
    from . import field_first_aid as _field_first_aid
    from . import field_interchange as _field_interchange
    from . import field_market as _field_market
    from . import field_quiet as _field_quiet
    from . import field_sky as _field_sky
    from . import field_sleep as _field_sleep
    from . import field_soil as _field_soil
    from . import field_sound as _field_sound
    from . import field_survival as _field_survival
    from . import field_water as _field_water

    sky = subparsers.add_parser(
        "sky", help="offline star, planet and ISS guide"
    )
    _field_sky.add_arguments(sky)

    soil = subparsers.add_parser(
        "soil", help="soil tests, photo reference and scavenged amendment safety"
    )
    _field_soil.add_arguments(soil)

    sound = subparsers.add_parser(
        "sound", help="consent-based local sound library of place"
    )
    _field_sound.add_arguments(sound)

    water = subparsers.add_parser(
        "water", help="offline emergency water source notes and treatment"
    )
    _field_water.add_arguments(water)

    survival = subparsers.add_parser(
        "survival", help="sourced heat index, wind chill and cold survival coach"
    )
    _field_survival.add_arguments(survival)

    market = subparsers.add_parser(
        "market", help="owner-priced market inventory, labels and sales ledger"
    )
    _field_market.add_arguments(market)

    interchange = subparsers.add_parser(
        "interchange", help="salvage vehicle parts cross-reference with safety warnings"
    )
    _field_interchange.add_arguments(interchange)

    quiet = subparsers.add_parser(
        "quiet", help="quiet hours for non-urgent OffGrid notices only"
    )
    _field_quiet.add_arguments(quiet)

    first_aid = subparsers.add_parser(
        "first-aid", help="hands-free sourced first aid voice coach"
    )
    _field_first_aid.add_arguments(first_aid)

    sleep = subparsers.add_parser(
        "sleep", help="local dream journal and sleep coach"
    )
    _field_sleep.add_arguments(sleep)

    # Round-eight phone-hub follow-ups (items 6, 8, 4, 7, 5).  Each module
    # owns its own --workspace and --json arguments.
    from . import field_angel as _field_angel
    from . import field_blackout as _field_blackout
    from . import field_househeal as _field_househeal
    from . import field_landtime as _field_landtime
    from . import field_telepathy as _field_telepathy

    angel = subparsers.add_parser(
        "angel", help="consent-based baseline monitor with multi-signal check before escalation"
    )
    _field_angel.add_arguments(angel)

    land_time = subparsers.add_parser(
        "land-time", help="local NPU-tagged land events with routine cycling and metadata voice search"
    )
    _field_landtime.add_arguments(land_time)

    telepathy = subparsers.add_parser(
        "telepathy", help="mesh positions, status and pins with store-and-forward and honest last-heard times"
    )
    _field_telepathy.add_arguments(telepathy)

    blackout = subparsers.add_parser(
        "blackout", help="neighborhood blackout board over the same mesh kit, with drills"
    )
    _field_blackout.add_arguments(blackout)

    house_heal = subparsers.add_parser(
        "house-heal", help="detect-reroute-guide-verify home recovery with photo-verified swaps"
    )
    _field_househeal.add_arguments(house_heal)

    # Round-nine follow-ups (items 1-10).  Each module owns its own
    # --workspace and --json arguments.
    from . import field_commons as _field_commons
    from . import field_dowsing as _field_dowsing
    from . import field_explorer as _field_explorer
    from . import field_graywater as _field_graywater
    from . import field_meds as _field_meds
    from . import field_roof as _field_roof
    from . import field_shade as _field_shade
    from . import field_shelter as _field_shelter
    from . import field_townrun as _field_townrun
    from . import field_tracks as _field_tracks

    shelter = subparsers.add_parser(
        "shelter", help="scavenged emergency shelter planner with structural safety checks"
    )
    _field_shelter.add_arguments(shelter)

    shade = subparsers.add_parser(
        "shade", help="sun-path and passive cooling shade designer"
    )
    _field_shade.add_arguments(shade)

    graywater = subparsers.add_parser(
        "graywater", help="safe gray water reuse planner with local rule notes"
    )
    _field_graywater.add_arguments(graywater)

    tracks = subparsers.add_parser(
        "tracks", help="animal track and sign possible-match guide"
    )
    _field_tracks.add_arguments(tracks)

    meds = subparsers.add_parser(
        "meds", help="local medication schedule, supply forecast and storage warnings"
    )
    _field_meds.add_arguments(meds)

    commons = subparsers.add_parser(
        "commons", help="community fridge/freezer inventory and food-safety log"
    )
    _field_commons.add_arguments(commons)

    roof = subparsers.add_parser(
        "roof", help="roof and leak inspection log with fall and electrical safety"
    )
    _field_roof.add_arguments(roof)

    water_witch = subparsers.add_parser(
        "water-witch", help="honest groundwater clues without dowsing claims"
    )
    _field_dowsing.add_arguments(water_witch)

    explorer = subparsers.add_parser(
        "explorer", help="parent-visible kid-safe quest log"
    )
    _field_explorer.add_arguments(explorer)

    town_run = subparsers.add_parser(
        "town-run", help="local errand stop planner with a nearest-neighbor heuristic"
    )
    _field_townrun.add_arguments(town_run)

    # Round-ten Tier 2 phone-hub follow-ups.  Each module owns its own
    # --workspace and --json arguments.
    from . import field_garden as _field_garden
    from . import field_meshnet as _field_meshnet
    from . import field_overwatch as _field_overwatch
    from . import field_swarm as _field_swarm
    from . import field_wifisense as _field_wifisense

    mesh_internet = subparsers.add_parser(
        "mesh-internet", help="local mesh keys, routes, bundles and abuse controls"
    )
    _field_meshnet.add_arguments(mesh_internet)

    garden = subparsers.add_parser(
        "garden", help="harvest forecast and preservation safety planner"
    )
    _field_garden.add_arguments(garden)

    swarm = subparsers.add_parser(
        "swarm", help="local team mapping, sequential and coordinated task planner"
    )
    _field_swarm.add_arguments(swarm)

    overwatch = subparsers.add_parser(
        "overwatch", help="consent-based check-in, inactivity and last-known log with drone legal notes"
    )
    _field_overwatch.add_arguments(overwatch)

    wifi_sensing = subparsers.add_parser(
        "wifi-sensing", help="Wi-Fi sensing research notebook with calibration and false-alarm honesty"
    )
    _field_wifisense.add_arguments(wifi_sensing)

    # Round-eleven priority-five follow-ups (items 1-10).  Each module owns its
    # own --workspace and --json arguments and uses local state only.
    from . import field_batterywatch as _field_batterywatch
    from . import field_heritage as _field_heritage
    from . import field_iceload as _field_iceload
    from . import field_laundry as _field_laundry
    from . import field_migration as _field_migration
    from . import field_nightpower as _field_nightpower
    from . import field_roadreport as _field_roadreport
    from . import field_scrapmetal as _field_scrapmetal
    from . import field_skillmap as _field_skillmap
    from . import field_tankcoach as _field_tankcoach

    ice_load = subparsers.add_parser(
        "ice-load", help="roof snow load log from owner water-equivalent readings and stop lines"
    )
    _field_iceload.add_arguments(ice_load)

    laundry = subparsers.add_parser(
        "laundry", help="community laundry machines, slots and hygiene notes"
    )
    _field_laundry.add_arguments(laundry)

    road_report = subparsers.add_parser(
        "road-report", help="trail and road condition reports with mesh times and confidence"
    )
    _field_roadreport.add_arguments(road_report)

    heritage = subparsers.add_parser(
        "heritage", help="consent-based elder skills demonstration archive"
    )
    _field_heritage.add_arguments(heritage)

    battery_watch = subparsers.add_parser(
        "battery-watch", help="battery thermal log with fire and failure stop lines"
    )
    _field_batterywatch.add_arguments(battery_watch)

    tank_coach = subparsers.add_parser(
        "tank-coach", help="guarded cistern sanitizer coach from CDC guidance"
    )
    _field_tankcoach.add_arguments(tank_coach)

    neighbor_skills = subparsers.add_parser(
        "neighbor-skills", help="opt-in local neighbor skill map with revocable consent"
    )
    _field_skillmap.add_arguments(neighbor_skills)

    migration = subparsers.add_parser(
        "migration", help="seasonal migration dates and checklist planner"
    )
    _field_migration.add_arguments(migration)

    scrap_metal = subparsers.add_parser(
        "scrap-metal", help="scrap metal possible-match sorter with cutting stop lines"
    )
    _field_scrapmetal.add_arguments(scrap_metal)

    night_power = subparsers.add_parser(
        "night-power", help="quiet power night mode load priority planner with no hardware control"
    )
    _field_nightpower.add_arguments(night_power)

    from . import agent_mailbox as _agent_mailbox

    mailbox = subparsers.add_parser(
        "mailbox", help="offline agent mailbox with owner grants and store-and-forward"
    )
    _agent_mailbox.add_arguments(mailbox)

    return parser


def overrides_from(args: argparse.Namespace) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if getattr(args, "endpoint", None):
        out["endpoint"] = args.endpoint
    if getattr(args, "endpoints", None):
        endpoints = []
        for chunk in args.endpoints:
            endpoints.extend(
                part.strip().rstrip("/")
                for part in str(chunk).split(",")
                if part.strip()
            )
        if endpoints:
            out["endpoints"] = tuple(dict.fromkeys(endpoints))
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
    if getattr(args, "online", False):
        out["research_online"] = True
    if getattr(args, "research_timeout", None) is not None:
        out["research_timeout"] = max(5.0, min(float(args.research_timeout), 60.0))
    if getattr(args, "research_cache", ""):
        out["research_cache"] = args.research_cache
    if getattr(args, "research_cache_ttl", None) is not None:
        out["research_cache_ttl"] = max(0.0, min(float(args.research_cache_ttl), 604800.0))
    if getattr(args, "refresh_research", False):
        out["research_refresh"] = True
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
    if getattr(args, "voice_chat", False):
        out["speak"] = True
        out["listen"] = True
    if getattr(args, "listen", False):
        out["listen"] = True
    if getattr(args, "stt_command", ""):
        out["stt_command"] = args.stt_command
    if getattr(args, "stt_model", ""):
        out["stt_model"] = args.stt_model
    if getattr(args, "stt_language", ""):
        out["stt_language"] = args.stt_language
    if getattr(args, "listen_seconds", None) is not None:
        out["listen_seconds"] = max(1.0, min(float(args.listen_seconds), 60.0))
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
    if getattr(args, "devices_file", ""):
        out["devices_file"] = args.devices_file
    if getattr(args, "device_policy", None):
        out["device_policy"] = args.device_policy
    if getattr(args, "device_timeout", None) is not None:
        out["device_timeout"] = max(1.0, min(float(args.device_timeout), 30.0))
    if getattr(args, "allow_dangerous_devices", False):
        out["allow_dangerous_devices"] = True
    if getattr(args, "signal_policy", None):
        out["signals_policy"] = args.signal_policy
    if getattr(args, "signals_port", ""):
        out["signals_port"] = args.signals_port
    if getattr(args, "signal_timeout", None) is not None:
        out["signals_timeout"] = max(1.0, min(float(args.signal_timeout), 30.0))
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
    ui.info(
        f"connected: {getattr(provider, 'label', provider.endpoint)} · model {provider.model}"
    )
    if getattr(provider, "label", ""):
        ui.info(f"balance: {message}")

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
    """One pending lesson, with the verification evidence behind it if any."""
    print("  " + item.line())
    for line in item.evidence_lines():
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
    if not pending:
        return
    ui.rule()
    ui.info(f"{len(pending)} new lesson(s) from this run. None of it is used until you accept it.")
    if not config.review_lessons or not sys.stdin.isatty():
        for item in pending:
            _print_lesson(item)
        ui.info("review when you like: offgrid memory review")
        return
    accepted, edited, rejected = _review_pending(ui, memory, pending)
    ui.ok(f"memory: {accepted} accepted, {edited} edited, {rejected} rejected")
    remaining = len(memory.pending(limit=100))
    if remaining:
        ui.info(f"{remaining} still pending: offgrid memory review")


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
        ui.banner(task, provider.model, getattr(provider, "label", provider.endpoint))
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
            if as_json:
                print(json.dumps(request.data, indent=2))
            else:
                print(SelfImprover.describe(request))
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


def _training_seconds(value: Any) -> str:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return ""
    return f"{float(value):.2f}s"


def _training_delta(value: Any, unit: str = "") -> str:
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return ""
    number = float(value)
    if number == 0:
        return ""
    return f"{'+' if number > 0 else ''}{number:g}{unit}"


def _print_training_comparison(
    comparison: Any, label: str = "since last"
) -> None:
    """Print a saved training comparison."""
    if not isinstance(comparison, dict) or not comparison:
        return
    if not comparison.get("available"):
        print(f"  {label}  no previous training report to compare")
        return
    previous_id = str(comparison.get("previous_id") or "previous run")
    stamp = comparison.get("previous_timestamp")
    when = ""
    if isinstance(stamp, (int, float)) and math.isfinite(float(stamp)):
        when = " · " + time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(float(stamp))
        )
    print(f"  {label}  {previous_id}{when}")

    alerts = comparison.get("alerts")
    if isinstance(alerts, list):
        for alert in alerts[:6]:
            if not isinstance(alert, dict):
                continue
            print(
                f"  alert       [{alert.get('severity', 'warning')}] "
                f"{str(alert.get('title') or 'alert')}: "
                f"{str(alert.get('detail') or '')[:180]}"
            )
        if len(alerts) > 6:
            print(f"  alert       …and {len(alerts) - 6} more")

    failures = comparison.get("failures") or {}
    previous_failed = failures.get("previous")
    current_failed = failures.get("current")
    if isinstance(previous_failed, int) and isinstance(current_failed, int):
        print(
            f"  failures    {previous_failed} -> {current_failed} "
            f"({failures.get('new', 0)} new, {failures.get('fixed', 0)} fixed) "
            "(required)"
        )
    warnings = comparison.get("warnings") or {}
    previous_warnings = warnings.get("previous")
    current_warnings = warnings.get("current")
    if isinstance(previous_warnings, int) and isinstance(current_warnings, int):
        if (
            previous_warnings
            or current_warnings
            or warnings.get("new")
            or warnings.get("fixed")
        ):
            print(
                f"  warnings    {previous_warnings} -> {current_warnings} "
                f"({warnings.get('new', 0)} new, {warnings.get('fixed', 0)} fixed) "
                "(optional)"
            )
    for label, key in (
        ("new failure", "new_failures"),
        ("fixed failure", "fixed_failures"),
        ("new warning", "new_warnings"),
        ("fixed warning", "fixed_warnings"),
    ):
        changes = comparison.get(key)
        if not isinstance(changes, list):
            continue
        for item in changes[:6]:
            if not isinstance(item, dict):
                continue
            name = " · ".join(
                part
                for part in (
                    str(item.get("category") or "").strip(),
                    str(item.get("name") or "").strip(),
                )
                if part
            )
            detail = str(item.get("detail") or "").strip()
            print(f"    {label:<11} {name}: {detail[:160]}")
        if len(changes) > 6:
            print(f"    {label:<11} …and {len(changes) - 6} more")

    test_failures = comparison.get("test_failures") or {}
    previous_tests = test_failures.get("previous")
    current_tests = test_failures.get("current")
    duration = comparison.get("test_duration") or {}
    tests_ran = (
        duration.get("previous_ran") is True
        or duration.get("current_ran") is True
    )
    if tests_ran and isinstance(previous_tests, int) and isinstance(current_tests, int):
        print(
            f"  test cases  {previous_tests} -> {current_tests} "
            f"({test_failures.get('new', 0)} new, "
            f"{test_failures.get('fixed', 0)} fixed)"
        )
    for label, key in (
        ("new test", "new_test_failures"),
        ("fixed test", "fixed_test_failures"),
    ):
        changes = comparison.get(key)
        if not isinstance(changes, list):
            continue
        for item in changes[:6]:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "?")
            case = str(item.get("case") or "")
            identity = path + (("::" + case) if case else "")
            message = str(item.get("message") or "").strip()
            print(f"    {label:<11} {identity}: {message[:160]}")
        if len(changes) > 6:
            print(f"    {label:<11} …and {len(changes) - 6} more")

    previous_duration = duration.get("previous")
    current_duration = duration.get("current")
    previous_seconds = _training_seconds(previous_duration)
    current_seconds = _training_seconds(current_duration)
    previous_ran = duration.get("previous_ran") is True
    current_ran = duration.get("current_ran") is True
    if previous_seconds and current_seconds:
        change = _training_delta(duration.get("delta"), "s")
        print(
            f"  duration    {previous_seconds} -> {current_seconds} "
            f"({change or 'no change'})"
        )
    elif current_seconds:
        print(
            f"  duration    {current_seconds} (previous "
            f"{'run did not report a duration' if previous_ran else 'run did not run tests'})"
        )
    elif previous_seconds:
        print(
            f"  duration    {previous_seconds} previous; "
            f"{'current run did not report a duration' if current_ran else 'no test ran this time'}"
        )

    files = comparison.get("files") or {}
    if isinstance(files.get("previous"), int) and isinstance(files.get("current"), int):
        print(
            f"  files       {files['previous']} -> {files['current']} "
            f"({_training_delta(files.get('delta')) or 'no change'})"
        )
    lessons = comparison.get("lessons") or {}
    if isinstance(lessons.get("previous"), int) and isinstance(
        lessons.get("current"), int
    ):
        print(
            f"  lessons     {lessons['previous']} -> {lessons['current']} "
            f"({_training_delta(lessons.get('delta')) or 'no change'})"
        )

    syntax = comparison.get("syntax_errors") or {}
    if isinstance(syntax.get("previous"), int) and isinstance(
        syntax.get("current"), int
    ):
        print(
            f"  syntax      {syntax['previous']} -> {syntax['current']} "
            f"({_training_delta(syntax.get('delta')) or 'no change'})"
        )
    for label, key in (("new", "new"), ("fixed", "fixed")):
        changes = syntax.get(key)
        if not isinstance(changes, list):
            continue
        for item in changes[:5]:
            if not isinstance(item, dict):
                continue
            print(
                f"    {label:<9} {item.get('path', '?')}:{item.get('line', 0)} "
                f"{str(item.get('message') or '')[:160]}"
            )
        if len(changes) > 5:
            print(f"    {label:<9} …and {len(changes) - 5} more")


def _print_training_report(ui: UI, report: Any) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(report.timestamp))
    status = "healthy" if report.healthy else "attention needed"
    print()
    print(ui.paint(f"  training {report.id} · {stamp} · {status}", "\033[1m"))
    pruned = int(getattr(report, "pruned_reports", 0) or 0)
    if pruned:
        print(
            f"  retention   removed {pruned} old report(s); "
            f"keep_reports={report.config.keep_reports}"
        )
    _print_training_comparison(getattr(report, "comparison", None))
    baseline = getattr(report, "healthy_baseline", None)
    if isinstance(baseline, dict) and baseline:
        _print_training_comparison(baseline, "since healthy")
    for check in report.checks:
        mark = "ok  " if check.ok else ("warn" if not check.required else "FAIL")
        print(f"  {mark} {check.category:<9} {check.name}: {check.detail}")
        if not check.ok and check.fix:
            print(f"       fix: {check.fix}")
    if report.software.targets:
        print("  software")
        for target in report.software.targets:
            if target.error:
                print(f"    {target.path}: {target.error}")
            else:
                print(
                    f"    {target.path}: {target.files} file(s), "
                    f"{', '.join(f'{name} {count}' for name, count in sorted(target.languages.items())[:4]) or 'no recognised languages'}"
                )
    if report.software.tests is not None and report.software.tests.ran:
        test = report.software.tests
        print(
            f"  tests       `{test.command}` -> exit {test.exit_code} "
            f"({'passed' if test.ok else 'FAILED'})"
        )
        if not test.ok and test.output:
            for line in test.output.splitlines()[-12:]:
                print(f"    | {line[:180]}")
    if report.lessons:
        print(f"  learned     {len(report.lessons)} lesson(s)")
        for lesson in report.lessons[:6]:
            print(
                f"    [{lesson.get('status', 'pending')}] {lesson.get('kind', 'lesson')}: "
                f"{str(lesson.get('text') or '')[:160]}"
            )
    if report.lesson_skipped:
        print(f"  learning    {report.lesson_skipped}")
    if any(item.get("status") == "pending" for item in report.lessons):
        print("  review      offgrid memory review")
    print(f"  report      {report.id}.json")
    print()


def cmd_training(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from dataclasses import replace

    from .training import (
        DEFAULT_MAX_FILES,
        TrainingBusy,
        TrainingConfig,
        TrainingError,
        TrainingSuite,
        load_training_config,
        normalize_training_paths,
        save_training_config,
        training_paths,
    )

    action = str(getattr(args, "action", "status") or "status").lower()
    as_json = bool(getattr(args, "json", False))
    try:
        paths = training_paths(workspace.root, config)
    except TrainingError as exc:
        ui.error(str(exc))
        return 2
    if paths.config.is_symlink():
        ui.error(f"training config is a symlink: {paths.config}")
        return 2
    setup, warnings = load_training_config(paths.config)
    # JSON callers get the warnings in the payload; keep their stdout parseable.
    if paths.config.is_file() and not as_json:
        for warning in warnings:
            ui.warn(warning)

    if action == "setup":
        if paths.config.exists() and not bool(getattr(args, "force", False)):
            ui.error(
                f"training is already set up at {paths.config}; pass --force to replace it"
            )
            return 2
        raw_paths = list(getattr(args, "software", []) or []) or list(setup.software_paths)
        try:
            software_paths = normalize_training_paths(workspace.root, raw_paths)
        except TrainingError as exc:
            ui.error(str(exc))
            return 2
        hardware = True if getattr(args, "hardware", None) is None else bool(args.hardware)
        run_tests = False if getattr(args, "run_tests", None) is None else bool(args.run_tests)
        test_command = str(getattr(args, "test_command", "") or setup.test_command).strip()
        if "\x00" in test_command:
            ui.error("test command contains a NUL byte")
            return 2
        model_summary = (
            True if getattr(args, "model_summary", None) is None else bool(args.model_summary)
        )
        accept_diagnostics = (
            False
            if getattr(args, "accept_diagnostics", None) is None
            else bool(args.accept_diagnostics)
        )
        interval = setup.interval if getattr(args, "interval", None) is None else float(args.interval)
        max_files = (
            DEFAULT_MAX_FILES
            if getattr(args, "max_files", None) is None
            else int(args.max_files)
        )
        keep_reports = (
            setup.keep_reports
            if getattr(args, "keep_reports", None) is None
            else int(args.keep_reports)
        )
        test_timeout = (
            setup.test_timeout
            if getattr(args, "test_timeout", None) is None
            else int(args.test_timeout)
        )
        try:
            chosen = TrainingConfig(
                software_paths=software_paths,
                hardware=hardware,
                run_tests=run_tests,
                test_command=test_command,
                model_summary=model_summary,
                accept_diagnostics=accept_diagnostics,
                interval=interval,
                max_files=max_files,
                keep_reports=keep_reports,
                test_timeout=test_timeout,
            ).normalized()
            chosen = save_training_config(paths.config, chosen)
        except (OSError, ValueError, TrainingError) as exc:
            ui.error(f"could not save training setup: {exc}")
            return 2
        if as_json:
            print(
                json.dumps(
                    {
                        "config_path": str(paths.config),
                        "config": chosen.as_dict(),
                    },
                    indent=2,
                )
            )
            return 0
        ui.ok(f"training setup saved: {paths.config}")
        print(f"  software    {', '.join(chosen.software_paths)}")
        print(f"  hardware    {'on' if chosen.hardware else 'off'}")
        print(f"  tests       {'run' if chosen.run_tests else 'diagnose only'} "
              f"{('· ' + chosen.test_command) if chosen.test_command else ''}")
        print(f"  model notes {'on' if chosen.model_summary else 'off'}")
        print(
            "  lessons     "
            + ("measured diagnostics accepted immediately; model notes wait for review"
               if chosen.accept_diagnostics
               else "all lessons wait for review")
        )
        ui.info(f"run one full check:  offgrid training diagnose --workspace {workspace.root}")
        ui.info(f"train continuously:  offgrid training run --cycles 0 --interval {chosen.interval:g}")
        if not chosen.accept_diagnostics:
            ui.info("review learned lessons: offgrid memory review")
        print()
        return 0

    if action == "status":
        suite = TrainingSuite(workspace, config, training=setup)
        payload = suite.status()
        if as_json:
            print(json.dumps(payload, indent=2))
            return 0
        print()
        print(ui.paint("  OffGrid training status", "\033[1m"))
        print(f"  config      {payload['config_path']}")
        lock = payload.get("lock") or {}
        owner = lock.get("owner") or {}
        if lock.get("running"):
            details = []
            if owner.get("pid"):
                details.append(f"pid {owner['pid']}")
            if owner.get("started_at"):
                details.append(f"started {owner['started_at']}")
            print(
                "  run         running"
                + (f" ({', '.join(details)})" if details else "")
            )
        elif lock.get("stale"):
            print("  run         idle; a stale lock will be reclaimed")
        else:
            print("  run         idle")
        print(f"  software    {', '.join(setup.software_paths)}")
        print(f"  hardware    {'on' if setup.hardware else 'off'}")
        print(f"  tests       {'run' if setup.run_tests else 'diagnose only'}")
        print(f"  model notes {'on' if setup.model_summary else 'off'}")
        print(f"  interval    {setup.interval:g}s")
        print(
            f"  retention   keep_reports={setup.keep_reports} "
            f"test_timeout={setup.test_timeout}s"
        )
        print(
            "  lessons     "
            + ("measured diagnostics accepted immediately" if setup.accept_diagnostics else "pending review")
        )
        memory = payload.get("memory") or {}
        print(
            f"  memory      {memory.get('total', 0)} accepted, "
            f"{memory.get('pending', 0)} pending"
        )
        last = payload.get("last_report")
        if last:
            print(
                f"  last        {last.get('id')} "
                f"({'healthy' if last.get('healthy') else 'attention needed'})"
            )
            if last.get("failed"):
                print("              failed: " + ", ".join(last["failed"]))
        else:
            print("  last        no training cycle has run yet")
        _print_training_comparison(payload.get("comparison"))
        _print_training_comparison(payload.get("healthy_baseline"), "since healthy")
        if not paths.config.is_file():
            ui.info("set it up: offgrid training setup")
        print()
        return 0

    if action == "history":
        suite = TrainingSuite(workspace, config, training=setup)
        rows = suite.history(limit=20)
        if as_json:
            print(json.dumps({"reports": rows}, indent=2))
            return 0
        print()
        if not rows:
            ui.info("no training reports yet")
            return 0
        for row in rows:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(row["timestamp"] or 0)))
            state = "healthy" if row["healthy"] else "attention needed"
            failed = ", ".join(row["failed"]) or "none"
            print(
                f"  {row['id']}  {stamp}  {state}  "
                f"{row['software_files']} files, {row['lessons']} lesson(s), failed: {failed}"
            )
        print()
        return 0

    if action not in ("diagnose", "run"):
        ui.error(f"unknown training action: {action}")
        return 2
    if getattr(args, "software", []):
        ui.error("use --software with `offgrid training setup`, not diagnose/run")
        return 2

    changes: Dict[str, Any] = {}
    if getattr(args, "hardware", None) is not None:
        changes["hardware"] = bool(args.hardware)
    if getattr(args, "run_tests", None) is not None:
        changes["run_tests"] = bool(args.run_tests)
    if getattr(args, "test_command", ""):
        changes["test_command"] = str(args.test_command)
        if getattr(args, "run_tests", None) is None:
            changes["run_tests"] = True
    if getattr(args, "model_summary", None) is not None:
        changes["model_summary"] = bool(args.model_summary)
    if getattr(args, "accept_diagnostics", None) is not None:
        changes["accept_diagnostics"] = bool(args.accept_diagnostics)
    if getattr(args, "interval", None) is not None:
        changes["interval"] = float(args.interval)
    if getattr(args, "max_files", None) is not None:
        changes["max_files"] = int(args.max_files)
    if getattr(args, "keep_reports", None) is not None:
        changes["keep_reports"] = int(args.keep_reports)
    if getattr(args, "test_timeout", None) is not None:
        changes["test_timeout"] = int(args.test_timeout)
    try:
        active = replace(setup, **changes).normalized()
    except (TypeError, ValueError) as exc:
        ui.error(f"invalid training override: {exc}")
        return 2

    suite = TrainingSuite(workspace, config, training=active, approve=ui.approve)
    if action == "diagnose":
        try:
            report = suite.run_once(
                learn=False,
                refresh=bool(getattr(args, "refresh", False)),
                run_tests=active.run_tests,
            )
        except TrainingBusy as exc:
            ui.error(str(exc))
            return 2
        except (TrainingError, OSError) as exc:
            ui.error(f"training diagnostics failed: {exc}")
            return 2
        if as_json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            _print_training_report(ui, report)
        return 0 if report.healthy else 1

    cycles = 1
    if getattr(args, "cycles", None) is not None:
        cycles = int(args.cycles)
    if bool(getattr(args, "once", False)):
        cycles = 1
    if cycles < 0:
        ui.error("cycles must be 0 (forever) or a positive number")
        return 2
    completed = 0
    overall_ok = True
    try:
        while True:
            try:
                report = suite.run_once(
                    learn=True,
                    refresh=bool(getattr(args, "refresh", False)) and completed == 0,
                    run_tests=active.run_tests,
                    accept_diagnostics=active.accept_diagnostics,
                )
            except TrainingBusy as exc:
                ui.error(str(exc))
                return 2
            except (TrainingError, OSError) as exc:
                ui.error(f"training cycle failed: {exc}")
                return 2
            completed += 1
            overall_ok = overall_ok and report.healthy
            if as_json:
                print(json.dumps(report.as_dict(), indent=2), flush=True)
            else:
                _print_training_report(ui, report)
            if cycles and completed >= cycles:
                break
            time.sleep(active.interval)
    except KeyboardInterrupt:
        print()
        ui.info(f"training stopped after {completed} cycle(s)")
        return 130
    return 0 if overall_ok else 1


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
    from .model_names import (
        ModelNameError,
        config_for_model,
        load_registry,
        parse_wake_phrase,
    )

    registry = load_registry(config, workspace.root)
    for warning in registry.warnings:
        ui.warn(warning)
    teams = {"": team}
    active_team = team
    active_config = config
    active_name = ""

    def switch_model(name: str) -> bool:
        nonlocal active_team, active_config, active_name
        if name.strip().casefold() == "offgrid":
            active_team = team
            active_config = config
            active_name = ""
            ui.info("model: default OffGrid team")
            return True
        entry = registry.resolve(name)
        if entry is None:
            ui.error(f"no model named '{name}' is configured; use offgrid for the default")
            return False
        key = entry.name.casefold()
        target = teams.get(key)
        if target is None:
            target_config = config_for_model(config, entry)
            try:
                target_provider = open_provider(target_config)
                ok, message = target_provider.health()
            except ProviderError as exc:
                ui.error(str(exc))
                return False
            if not ok:
                ui.error(message)
                return False
            try:
                target = Team(
                    target_provider,
                    workspace,
                    target_config,
                    ui,
                    **build_services(target_config, workspace),
                )
            except Exception as exc:  # noqa: BLE001 - keep the chat usable
                ui.error(f"could not start '{entry.name}': {exc}")
                return False
            target.session_source = session.session_id
            teams[key] = target
        active_team = target
        active_config = config_for_model(config, entry)
        active_name = entry.name
        ui.info(f"model: {entry.name} ({entry.model or 'automatic'} @ {entry.endpoint})")
        return True

    if registry.entries:
        ui.info(f"named models: {registry.describe()} (say 'hey NAME' or /model NAME)")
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
    if config.listen:
        engine = find_input_engine(command=config.stt_command, model=config.stt_model)
        if engine is None:
            if recognizer_for_model(config.stt_model):
                ui.warn(
                    stt_model_setup_message(config.stt_model)
                    + "; using the keyboard"
                )
            else:
                ui.warn(NO_INPUT_MESSAGE + "; using the keyboard")
            config.listen = False
        elif (
            engine.kind in ("whisper", "whisper_cpp")
            and not model_engine_compatible(config.stt_model, engine.kind)
        ):
            ui.warn(
                stt_model_setup_message(config.stt_model, engine.kind)
                + "; using the keyboard"
            )
            config.listen = False
        elif (
            engine.kind in ("whisper", "whisper_cpp")
            and not config.stt_model.strip()
        ):
            ui.warn(NO_MODEL_MESSAGE + "; using the keyboard")
            config.listen = False
        elif engine.kind in ("whisper", "whisper_cpp") and find_recorder() is None:
            ui.warn(
                "no local microphone recorder found; install arecord, ffmpeg or SoX; "
                "using the keyboard"
            )
            config.listen = False
        else:
            ui.info(
                f"voice input: {engine.name}; speak after the listening cue "
                f"(a pause ends the turn; up to {config.listen_seconds:g}s)"
            )

    ui.rule()
    if config.listen:
        ui.info("speak your request. /help for commands, /voice to toggle input, /quit to leave.")
    else:
        ui.info("describe what you want. /help for commands, /quit to leave.")
    ui.rule()
    while True:
        try:
            if config.listen:
                ui.info(
                    f"listening (pause to finish; up to {config.listen_seconds:g}s)..."
                )
                ok, heard, _ = ui.listen()
                if not ok:
                    ui.info("continuing with the keyboard for this turn.")
                    line = ui.ask(ui.paint("you> ", "\033[1m", "\033[36m"))
                elif not heard.strip():
                    ui.info("(no speech heard)")
                    continue
                else:
                    print(
                        "  " + ui.paint("you (voice)> ", "\033[1m", "\033[36m") + heard,
                        flush=True,
                    )
                    line = heard
            else:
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
        wake_entry, wake_task = parse_wake_phrase(task, registry)
        if wake_entry is not None:
            if not switch_model(wake_entry.name):
                continue
            task = wake_task
            if not task:
                ui.info("say or type what you want after the model name.")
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
                ui.info("/model NAME     switch to a named model (offgrid = default)")
                ui.info("/models         list named models")
                ui.info("/voice          turn microphone input on or off")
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
                if active_team.memory is None:
                    ui.info("memory is off")
                else:
                    items = (
                        active_team.memory.recall(rest.strip(), limit=15)
                        if rest.strip()
                        else active_team.memory.all(limit=15)
                    )
                    print("\n".join(item.line() for item in items) or "(nothing remembered yet)")
                continue
            if command == "library":
                stats = (
                    active_team.library.stats()
                    if active_team.library
                    else {"files": 0, "categories": {}}
                )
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
                    active_config.verify_command = rest.strip()
                    config.verify_command = rest.strip()
                command_text = (
                    active_config.verify_command or active_team.detect_verify_command()
                )
                ok, output = active_team.verify(command_text)
                ui.info(output[:2000] if output else "nothing to verify")
                continue
            if command == "agents":
                print(describe_roster(active_team.custom_agents))
                continue
            if command == "status":
                label = active_name or "default"
                print(f"model name: {label}")
                print(active_config.describe())
                continue
            if command == "models":
                if not registry.entries:
                    ui.info("no named models; add one with: offgrid models add NAME --url URL")
                else:
                    for entry in registry.entries:
                        marker = "*" if entry.name == active_name else " "
                        print(
                            f" {marker} {entry.name:<20} "
                            f"{entry.model or 'automatic'} @ {entry.endpoint}"
                        )
                continue
            if command == "model":
                if not rest.strip():
                    ui.info(f"current model: {active_name or 'default'}")
                    ui.info("switch with: /model NAME")
                else:
                    switch_model(rest.strip())
                continue
            if command == "voice":
                config.listen = not config.listen
                ui.info(f"voice input {'on' if config.listen else 'off'}")
                continue
            ui.warn(f"unknown command /{command}")
            continue

        with (watcher.busy() if watcher else nullcontext()):
            try:
                result = active_team.run(
                    task, verify_override=active_config.verify_command
                )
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
            review_new_lessons(active_config, ui, active_team)
            ui.rule()

    if watcher:
        watcher.stop()
    ui.info(f"session log: {session.path}")
    return 0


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


def _recovery_latest_selection(inventory: Any) -> dict:
    """Explain which retained archive was selected for latest recovery."""
    archives = list(inventory.archives)
    selected = next(
        (
            archive
            for archive in archives
            if inventory.latest_valid is not None
            and archive.path == inventory.latest_valid
        ),
        None,
    )
    selected_index = (
        archives.index(selected) if selected is not None else len(archives)
    )
    skipped = []
    for archive in archives[:selected_index]:
        skipped.append(
            {
                "generation": archive.generation,
                "path": str(archive.path),
                "valid": archive.valid,
                "ready": archive.ready,
                "reason": archive.readiness.reason,
            }
        )
    return {
        "archive": str(inventory.latest_valid or ""),
        "generation": selected.generation if selected is not None else 0,
        "skipped": skipped,
    }


def _print_restored_recovery(restored: Any, ui: UI, message: str) -> None:
    """Print restore details with a path-only undo snapshot."""
    ui.ok(f"{message} {restored.destination}")
    ui.info(f"  install: {restored.install_id}")
    ui.info(f"  version: {restored.version}")
    ui.info(f"  archive: {restored.archive}")
    if restored.asset_source:
        ui.info(f"  assets reused from: {restored.asset_source}")
    if getattr(restored, "lineage", ""):
        ui.info(f"  lineage: {restored.lineage}")
    if restored.safety_snapshot:
        ui.info(f"  undo snapshot: {restored.safety_snapshot}")
    else:
        ui.warn(
            "  undo snapshot: none (no reusable previous install was available)"
        )
    ui.info("  models and runtimes were left in place")


def _print_restore_plan(plan: Any, ui: UI) -> None:
    """Print a read-only recovery restore plan."""
    ui.info(f"restore plan for {plan.destination}")
    ui.info(f"  archive: {plan.archive}")
    if getattr(plan, "plan_id", ""):
        ui.info(f"  plan id: {plan.plan_id}")
    if plan.asset_source:
        ui.info(f"  asset source: {plan.asset_source}")
    if getattr(plan, "lineage", ""):
        ui.info(f"  lineage: {plan.lineage}")
        if getattr(plan, "lineage_reason", ""):
            ui.info(f"    {plan.lineage_reason}")
    ui.info(
        f"  mode: {'single-file pyz' if plan.file_restore else 'directory'}"
    )
    ui.info(f"  overwrite: {'yes' if plan.overwrite else 'no'}")
    if getattr(plan, "safety_snapshot", ""):
        ui.info(
            f"  undo snapshot: {plan.safety_snapshot} "
            f"(generation {plan.safety_generation}, created during restore)"
        )
        undo_command = getattr(plan, "undo_command", "")
        if undo_command:
            ui.info(f"  undo: {undo_command}")
        else:
            ui.info(
                "  undo: not available; restore the snapshot above with "
                "offgrid protect --recover"
            )
    else:
        reason = (
            "current destination is not reusable"
            if getattr(plan, "overwrite", False)
            else "destination does not exist yet"
        )
        ui.warn(f"  undo snapshot: none ({reason})")
        ui.info("  undo: not available; no safety snapshot will be created")
    blockers = list(getattr(plan, "blockers", ()))
    for blocker in blockers:
        ui.error(f"  blocker: {blocker}")
    warnings = list(getattr(plan, "warnings", ()))
    for warning in warnings:
        ui.warn(f"  warning: {warning}")
    if getattr(plan, "required_bytes", 0):
        ui.info(
            "  estimated space: "
            f"{plan.required_bytes} bytes; available: "
            f"{getattr(plan, 'available_bytes', 0)} bytes"
        )
    drift = list(plan.drift)
    ui.info(f"  drift: {'none' if not drift else f'{len(drift)} item(s)'}")
    for item in drift:
        ui.warn(f"    {item}")

    files = list(plan.affected_files)
    if files:
        ui.info(f"  affected files ({len(files)}):")
        for item in files:
            suffix = " (executable)" if item.executable else ""
            ui.info(
                f"    {item.action}: {item.path} "
                f"[{item.kind}, {item.size} bytes]{suffix}"
            )
    else:
        ui.info("  affected files: none")

    preserved = list(plan.preserved_state)
    ui.info(
        "  preserved state: "
        + (", ".join(preserved) if preserved else "none")
    )
    assets = list(plan.required_assets)
    if assets:
        ui.info("  required assets:")
        for item in assets:
            mark = "ok" if item.status == "ready" else "FAIL"
            required = "required" if item.required else "optional"
            ui.info(f"    {mark} {item.path} [{required}]: {item.status}")
    else:
        ui.info("  required assets: none")

    if getattr(plan, "confirmation_required", False) and not getattr(
        plan, "confirmation_supplied", False
    ):
        ui.warn(
            "  explicit confirmation required; pass --confirm (or --yes)"
        )
    if plan.ready:
        ui.ok("  plan is ready; nothing was changed")
    else:
        ui.error(f"  not ready: {plan.reason}")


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
    configured_endpoints = config.resolved_endpoints()
    found = discover(config, configured_endpoints) if config.endpoints else discover(config)
    found_endpoints = {endpoint for endpoint, _names in found}
    endpoint_answering = bool(
        (config.endpoint or config.endpoints)
        and any(endpoint in found_endpoints for endpoint in configured_endpoints)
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
    from . import runtime_identity

    runtime_report = runtime_identity.inspect_app(workspace.root)
    from . import runtime_update

    workspace_path = Path(workspace.root)
    resolved_root_text = str(runtime_report.get("root") or "").strip()
    has_workspace_layout = (workspace_path / "runtime").is_dir() or (
        workspace_path / "install-manifest.json"
    ).is_file()
    if resolved_root_text:
        runtime_health_root: Optional[Path] = Path(resolved_root_text)
    elif has_workspace_layout:
        runtime_health_root = workspace_path
    else:
        runtime_health_root = None
    if runtime_health_root is not None:
        try:
            runtime_update_report = runtime_update.runtime_status(
                root=runtime_health_root
            )
        except Exception as exc:  # noqa: BLE001 - doctor must report, not crash
            runtime_update_report = {
                "ok": False,
                "error": str(exc) or exc.__class__.__name__,
            }
    else:
        runtime_update_report = {
            "ok": True,
            "pending_swaps": [],
            "runtimes": {},
            "transaction": {"journal_present": False},
        }
    runtime_update_health = runtime_update.runtime_health(runtime_update_report)
    if runtime_health_root is None:
        runtime_update_health = dict(
            runtime_update_health,
            status="not_present",
            ok=True,
            problems=[],
            warnings=[],
        )
    runtime_update_problem = runtime_update_health.get("status") == "fail"
    exit_code = 0 if found or (config.endpoint and not config.endpoints) else 1
    if strict_failed or runtime_update_problem:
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
                "endpoints": list(config.resolved_endpoints()),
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
            "configured_endpoints": list(config.resolved_endpoints()),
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
            "runtime_identity": runtime_report,
            "runtime_update": runtime_update_report,
            "runtime_update_health": runtime_update_health,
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
    for kind in ("python", "llama"):
        report = runtime_report["runtimes"][kind]
        print(f"  runtime {kind:<7} {report['summary']}")
    if runtime_report["identity_id"]:
        print(f"  identity    {runtime_report['identity_id']}")
    else:
        print("  identity    incomplete (both runtimes must be verified)")
    if runtime_health_root is None:
        print("  runtime update: no private runtime folder was found for this app")
    elif runtime_update_health.get("status") == "fail":
        ui.warn(
            "runtime update: "
            + "; ".join(
                str(item) for item in (runtime_update_health.get("problems") or [])
            )
        )
    elif runtime_update_health.get("status") == "warn":
        ui.warn(
            "runtime update: "
            + "; ".join(
                str(item) for item in (runtime_update_health.get("warnings") or [])
            )
        )
    else:
        print("  runtime update healthy")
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


def cmd_first_run(args: argparse.Namespace) -> int:
    from .first_run import run_first_run

    config, _ui, workspace = prepare(args)
    power = {}
    if getattr(args, "power_budget_wh", None) is not None:
        power["budget_wh"] = args.power_budget_wh
    if getattr(args, "load_w", None) is not None:
        power["load_w"] = args.load_w
    return run_first_run(
        config,
        workspace=workspace.root,
        power=power or None,
        as_json=bool(getattr(args, "json", False)),
    )


def cmd_fit(args: argparse.Namespace) -> int:
    from .fit_check import detect_fit, format_fit_report

    _config, _ui, workspace = prepare(args)
    power = {}
    if getattr(args, "power_budget_wh", None) is not None:
        power["budget_wh"] = args.power_budget_wh
    if getattr(args, "load_w", None) is not None:
        power["load_w"] = args.load_w
    report = detect_fit(
        str(workspace.root),
        refresh=bool(getattr(args, "refresh", False)),
        power=power or None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
        return 0
    for line in format_fit_report(report):
        print("  " + line if line else "")
    print()
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .model_names import ModelNameError, load_registry

    registry = load_registry(config, workspace.root)
    for warning in registry.warnings:
        ui.warn(warning)
    action = str(getattr(args, "action", "list") or "list").strip().lower()
    as_json = bool(getattr(args, "json", False))
    if action == "names":
        payload = [entry.as_dict() for entry in registry.entries]
        if as_json:
            print(json.dumps({"models": payload}, indent=2))
            return 0
        if not payload:
            ui.info("no named models yet; add one with: offgrid models add NAME --url URL")
            return 0
        for entry in registry.entries:
            detail = entry.model or "automatic"
            print(f"  {entry.name:<20} {detail} @ {entry.endpoint}")
        return 0
    if action == "add":
        if not str(getattr(args, "name", "") or "").strip():
            ui.error("give the model a name: offgrid models add NAME --url URL")
            return 2
        endpoint = str(getattr(args, "model_url", "") or "").strip()
        if not endpoint:
            endpoint = config.resolved_endpoint()
        try:
            entry = registry.add(
                args.name, endpoint, str(getattr(args, "model_id", "") or "")
            )
        except ModelNameError as exc:
            ui.error(str(exc))
            return 2
        if as_json:
            print(json.dumps(entry.as_dict(), indent=2))
        else:
            ui.ok(f"named '{entry.name}' -> {entry.endpoint}")
        return 0
    if action == "remove":
        if not str(getattr(args, "name", "") or "").strip():
            ui.error("give the model name to remove")
            return 2
        try:
            removed = registry.remove(args.name)
        except ModelNameError as exc:
            ui.error(str(exc))
            return 2
        if not removed:
            ui.error(f"no model named '{args.name}'")
            return 1
        ui.ok(f"removed '{args.name}'")
        return 0
    if action == "rename":
        new_name = str(getattr(args, "new_name", "") or "").strip()
        if not str(getattr(args, "name", "") or "").strip() or not new_name:
            ui.error("give the old and new names: offgrid models rename OLD NEW")
            return 2
        try:
            entry = registry.rename(args.name, new_name)
        except ModelNameError as exc:
            ui.error(str(exc))
            return 2
        if as_json:
            print(json.dumps(entry.as_dict(), indent=2))
        else:
            ui.ok(f"renamed to '{entry.name}'")
        return 0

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
    config, ui, workspace = prepare(args)
    from .agents import load_custom_agents

    extra, warnings = load_custom_agents(Path(workspace.root) / config.agents_file)
    for warning in warnings:
        ui.warn(warning)
    print()
    print("  the team (each one is a separate prompt, tool set and turn budget)")
    print(describe_roster(extra))
    if extra:
        print()
        print(f"  {len(extra)} custom agent(s) from {config.agents_file}")
    print()
    return 0


def cmd_devices(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .devices import DeviceError, DeviceManager

    manager = DeviceManager(workspace.root, config, log=ui.info)
    for warning in manager.warnings:
        ui.warn(warning)
    action = (args.action or "list").lower()
    as_json = bool(getattr(args, "json", False))

    def confirm(message: str) -> bool:
        if getattr(args, "yes", False):
            return True
        if not sys.stdin.isatty():
            ui.error("this write needs approval; rerun with --yes in a non-interactive shell")
            return False
        return ui.ask(f"  {message} [y/N] ").strip().lower() in ("", "y", "yes")

    try:
        if action == "list":
            if as_json:
                print(json.dumps(manager.list_data(), indent=2))
            else:
                print(manager.list_text())
            return 0
        if action == "read":
            readings = manager.read(args.device, args.point)
            if as_json:
                print(json.dumps([item.as_dict() for item in readings], indent=2))
            else:
                print(manager.readings_text(readings))
            return 0 if all(item.ok for item in readings) else 1
        if action == "diagnose":
            report = manager.diagnose(args.device)
            if as_json:
                print(json.dumps(report, indent=2))
            else:
                print(report["text"])
            return 0 if report["ok"] else 1
        if action == "set":
            if not args.device or not args.point or args.value == "":
                ui.error("usage: offgrid devices set DEVICE POINT VALUE [--yes]")
                return 2
            result = manager.set(
                args.device,
                args.point,
                args.value,
                source="cli",
                confirm=confirm,
            )
            if as_json:
                print(json.dumps(result.as_dict(), indent=2))
            else:
                print(result.text())
            return 0 if result.ok else 1
        ui.error(f"unknown device action {action!r}")
        return 2
    except DeviceError as exc:
        ui.error(str(exc))
        return 1
    finally:
        manager.close()


def cmd_mechanic(args: argparse.Namespace) -> int:
    from .mechanic import (
        Mechanic,
        MechanicError,
        format_equipment,
        format_plan,
        format_recall,
        manual_sources,
        recall_info,
        recheck_info,
    )
    from .mechanic_knowledge import KnowledgeError, source_rows, train

    config, ui, workspace = prepare(args)
    mechanic = Mechanic(workspace.root)
    action = (args.action or "list").lower()
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "list":
            snapshot = mechanic.snapshot()
            if as_json:
                print(json.dumps(snapshot, indent=2))
                return 0
            if not snapshot["equipment"]:
                ui.info("no equipment saved yet")
            for item in snapshot["equipment"]:
                print(format_equipment(item))
                print()
            ui.info(f"{snapshot['count']} saved · {snapshot['path']}")
            return 0
        if action == "add":
            if not args.name:
                ui.error('usage: offgrid mechanic add "NAME" --kind KIND --model-number MODEL')
                return 2
            item = mechanic.add(
                {
                    "name": args.name,
                    "kind": args.kind or "other",
                    "make": args.make,
                    "model": args.model_number,
                    "vin": args.vin,
                    "serial": args.serial,
                    "year": args.year,
                    "manual": args.manual,
                    "notes": args.notes,
                }
            )
            if as_json:
                print(json.dumps(dict(item, recheck=recheck_info(item)), indent=2))
            else:
                ui.ok(f"saved {item['name']} ({item['id']})")
                print(format_equipment(item))
                if not item["manual"]:
                    ui.info("Add the exact manual link with --manual when you have it.")
            return 0
        if action == "show":
            if not args.name:
                ui.error("usage: offgrid mechanic show ID_OR_NAME")
                return 2
            item = mechanic.find(args.name)
            if as_json:
                print(json.dumps(dict(item, recheck=recheck_info(item)), indent=2))
            else:
                print(format_equipment(item))
            return 0
        if action == "diagnose":
            if not args.name:
                ui.error('usage: offgrid mechanic diagnose ID_OR_NAME --symptom "what is wrong"')
                return 2
            plan = mechanic.diagnose(args.name, args.symptom)
            if as_json:
                print(json.dumps(plan, indent=2))
            else:
                print(format_plan(plan))
            return 0
        if action == "remove":
            if not args.name:
                ui.error("usage: offgrid mechanic remove ID_OR_NAME")
                return 2
            item = mechanic.remove(args.name)
            if as_json:
                print(json.dumps(item, indent=2))
            else:
                ui.ok(f"removed {item['name']} ({item['id']})")
            return 0
        if action == "recalls":
            if not args.name:
                ui.error("usage: offgrid mechanic recalls ID_OR_NAME [--check [--yes]]")
                return 2
            info = recall_info(mechanic.find(args.name))
            if as_json and getattr(args, "check", False):
                print(
                    "recall consent: agency="
                    + info["agency"]
                    + "; fields="
                    + (", ".join(info["fields"]) or "none")
                    + "; summary="
                    + (info["summary"] or "not ready")
                    + "; "
                    + info["consent_note"]
                    + "; a check sends only the listed fields; serial, notes "
                    "and the manual link are not sent; only the local check "
                    "date is saved; results are not saved",
                    file=sys.stderr,
                )
            if not as_json:
                print(f"  {info['agency']} check: {info['summary'] or 'not ready'}")
                print(
                    f"  Fields a check would send: "
                    f"{', '.join(info['fields']) or 'none'}"
                )
                print(f"  {info['consent_note']}")
                print(
                    "  A check sends only these fields; the serial number, "
                    "notes and manual link are not sent. Only the local check "
                    "date is saved; results are not saved."
                )
            if not getattr(args, "check", False):
                result = mechanic.recall_preview(
                    args.name,
                    "Online check not requested. No data was sent. Use --check for a one-time check.",
                )
            elif getattr(config, "offline", False):
                result = mechanic.recall_preview(
                    args.name, "Offline mode is on. No data was sent."
                )
            elif getattr(config, "network", "allow") == "deny":
                result = mechanic.recall_preview(
                    args.name, "Network access is denied. No data was sent."
                )
            elif not info["ready"]:
                result = mechanic.recall_preview(args.name, info["reason"])
            else:
                if not getattr(args, "yes", False):
                    if as_json or not sys.stdin.isatty():
                        ui.error(
                            "the online recall check needs approval; rerun with --yes "
                            "in a non-interactive shell"
                        )
                        return 2
                    approved = ui.ask(
                        "  Send this one-time check to "
                        + info["agency"]
                        + "? Only the local check date is saved; results are "
                        "not saved. [y/N] "
                    ).strip().lower() in ("y", "yes")
                    if not approved:
                        ui.info("No data was sent.")
                        return 0
                result = mechanic.check_recalls(
                    args.name, consent=True, allow_network=True
                )
            if as_json:
                print(json.dumps(result, indent=2))
            else:
                print(format_recall(result))
            return 0
        if action == "sources":
            rows = manual_sources(args.kind, args.make) if args.kind else manual_sources()
            if as_json:
                print(json.dumps(rows, indent=2))
                return 0
            if not rows:
                ui.info("no manual lookup sources for that kind")
            for row in rows:
                print(f"  {row['label']}: {row['url']}")
            return 0
        if action == "knowledge":
            rows = source_rows()
            payload = {
                "count": len(rows),
                "publishers": sorted({row["publisher"] for row in rows}),
                "sources": rows,
            }
            if as_json:
                print(json.dumps(payload, indent=2))
                return 0
            for row in rows:
                print(f"  {row['publisher']} — {row['title']}: {row['url']}")
            ui.info(f"{len(rows)} verified source(s); review before accepting lessons")
            return 0
        if action == "train":
            if not getattr(config, "memory", True):
                ui.error("memory is disabled; enable memory before training")
                return 1
            memory_dir = str(getattr(config, "memory_dir", ".offgrid") or ".offgrid")
            result = train(
                workspace.root / memory_dir / "memory.db",
                accept=bool(getattr(args, "accept_training", False)),
            )
            if as_json:
                print(json.dumps(result, indent=2))
                return 0
            ui.ok(
                f"added {result['stored']} new mechanic lesson(s); "
                f"{result['pending']} pending from {result['sources']} verified source(s)"
            )
            if result["accepted"]:
                ui.warn("the lessons were accepted without review")
            else:
                ui.info(
                    f"{result['pending']} pending lesson(s) in Training; "
                    "review and accept them before they enter recall"
                )
            return 0
        ui.error(f"unknown mechanic action {action!r}")
        return 2
    except (KnowledgeError, MechanicError, OSError) as exc:
        ui.error(str(exc))
        return 1


def cmd_signals(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .signals import SignalBridge

    bridge = SignalBridge(workspace.root, config, log=ui.info)
    action = (args.action or "status").lower()
    as_json = bool(getattr(args, "json", False))

    def confirm(message: str) -> bool:
        if getattr(args, "yes", False):
            return True
        if not sys.stdin.isatty():
            ui.error("this IR transmission needs approval; rerun with --yes in a non-interactive shell")
            return False
        return ui.ask(f"  {message} [y/N] ").strip().lower() in ("", "y", "yes")

    if action == "status":
        if as_json:
            print(json.dumps(bridge.status_data(), indent=2))
        else:
            print(bridge.status_text())
        return 0
    if action == "info":
        result = bridge.info()
    elif action == "read":
        result = bridge.read(args.target, args.seconds)
    elif action == "scan":
        try:
            frequency = int(args.target)
        except (TypeError, ValueError):
            ui.error("usage: offgrid signals scan FREQUENCY_HZ [--seconds N]")
            return 2
        result = bridge.scan_subghz(frequency, args.seconds)
    elif action == "ir-send":
        if not args.target or not args.address or not args.ir_command:
            ui.error("usage: offgrid signals ir-send PROTOCOL ADDRESS COMMAND [--yes]")
            return 2
        result = bridge.send_ir(
            args.target,
            args.address,
            args.ir_command,
            confirm=confirm,
        )
    else:
        ui.error(f"unknown signal action {action!r}")
        return 2
    if as_json:
        print(json.dumps(result.as_dict(), indent=2))
    else:
        print(result.text or result.detail or "(no output)")
    return 0 if result.ok else 1


def cmd_config(args: argparse.Namespace) -> int:
    config, _ui, _workspace = prepare(args)
    print(json.dumps(config.as_dict(), indent=2))
    return 0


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

    if action == "stats":
        print(json.dumps(store.stats(), indent=2))
        return 0
    if action == "insights":
        report = store.insights(limit=8)
        if getattr(args, "json", False):
            print(json.dumps(report, indent=2))
            return 0
        scan_note = (
            f"{report['scanned']} most recent scanned"
            if report.get("truncated")
            else f"{report['scanned']} scanned"
        )
        print(
            f"  memory insights  {report['accepted']} accepted, "
            f"{report['pending']} pending, {report['rejected']} rejected "
            f"({scan_note})"
        )
        if not report["top_terms"]:
            print(
                "  not enough repeated lessons yet; insights need two lessons "
                "that share a word"
            )
        else:
            print("  repeated words")
            for row in report["top_terms"]:
                print(f"    {row['term']}  ({row['lessons']} lessons)")
        if report["top_phrases"]:
            print("  repeated phrases")
            for row in report["top_phrases"]:
                print(f"    {row['phrase']}  ({row['lessons']} lessons)")
        if report["flagged"]:
            print("  warnings and corrections")
            for row in report["flagged"]:
                status = "" if row["status"] == "accepted" else f" [{row['status']}]"
                print(
                    f"    #{row['id']} {row['kind']}{status} "
                    f"{row['text'][:140]}"
                )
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
    if action == "review":
        pending = store.pending(limit=40)
        if not pending:
            ui.info("nothing pending; new lessons appear after a run")
            return 0
        if not sys.stdin.isatty():
            for item in pending:
                _print_lesson(item)
            ui.info("then: offgrid memory accept ID / reject ID / forgive ID|TEXT / edit ID TEXT")
            return 0
        accepted, edited, rejected = _review_pending(ui, store, pending)
        ui.ok(f"memory: {accepted} accepted, {edited} edited, {rejected} rejected")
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


def cmd_guide(args: argparse.Namespace) -> int:
    _config, ui, workspace = prepare(args)
    from .guide import (
        MAX_INPUT_CHARS,
        GuideError,
        default_path,
        extract_guide,
        list_guides,
        read_transcript,
        write_guide,
    )

    action = (getattr(args, "action", None) or "plan").lower()
    as_json = bool(getattr(args, "json", False))
    root = Path(workspace.root)

    if action == "list":
        rows = list_guides(root)
        if as_json:
            print(json.dumps(rows, indent=2))
            return 0
        if not rows:
            ui.info("no build guides saved yet")
            return 0
        for row in rows:
            print(f"  {row['title']}  [{row['path']}]")
        return 0

    file_arg = str(getattr(args, "file", "") or "").strip()
    text_arg = str(getattr(args, "text", "") or "")
    if file_arg and text_arg:
        ui.error("give one of --file or --text, not both")
        return 2

    source = "pasted text"
    if file_arg:
        try:
            path = workspace.resolve(file_arg)
            if not path.is_file():
                ui.error(f"transcript not found: {file_arg}")
                return 2
            text = read_transcript(path)
        except (WorkspaceError, GuideError) as exc:
            ui.error(str(exc))
            return 2
        source = path.name
    elif text_arg:
        text = text_arg
    elif not sys.stdin.isatty():
        text = sys.stdin.read(MAX_INPUT_CHARS + 1)
        if not text.strip():
            ui.error("no transcript on stdin")
            return 2
        if len(text) > MAX_INPUT_CHARS:
            ui.error(
                f"transcript is too long; keep it under {MAX_INPUT_CHARS:,} "
                "characters"
            )
            return 2
    else:
        ui.error("give a transcript with --file, --text or stdin")
        return 2

    title = str(getattr(args, "name", "") or "").strip()
    if not title and file_arg:
        title = Path(file_arg).stem.replace("_", " ").replace("-", " ").title()
    title = title or "Build guide"
    try:
        guide = extract_guide(text, title=title, source=source)
    except GuideError as exc:
        ui.error(str(exc))
        return 1

    output = str(getattr(args, "out", "") or "").strip()
    raw_target = output or str(default_path(root, guide.title))
    try:
        target = workspace.resolve(raw_target)
    except WorkspaceError as exc:
        ui.error(str(exc))
        return 2
    try:
        target = write_guide(
            guide, target, force=bool(getattr(args, "force", False))
        )
    except (GuideError, OSError) as exc:
        ui.error(str(exc))
        return 1

    payload = guide.as_dict()
    payload["path"] = str(target)
    try:
        payload["relative_path"] = target.relative_to(root).as_posix()
    except ValueError:
        payload["relative_path"] = str(target)
    if as_json:
        print(json.dumps(payload, indent=2))
        return 0
    ui.ok(f"draft guide: {payload['relative_path']}")
    ui.info(
        f"  {len(guide.steps)} step(s), {len(guide.parts)} part(s), "
        f"{len(guide.tools)} tool(s), {len(guide.warnings)} warning(s)"
    )
    if guide.unsafe:
        ui.warn(
            f"{len(guide.unsafe)} unsafe instruction(s) were moved to a "
            "do-not-follow section"
        )
    if guide.safety:
        ui.warn("check before you act: " + ", ".join(guide.safety))
    ui.info(
        "This is a draft from a transcript. Check the official manual and ask a "
        "qualified person before you act."
    )
    return 0


def cmd_library(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .library import COLLECTIONS, Library
    from .semantics import load_lexicon

    lexicon = load_lexicon(Path(workspace.root) / config.lexicon_file)
    for warning in lexicon.warnings:
        ui.warn(warning)
    library = Library(Path(workspace.root) / config.library_dir, lexicon=lexicon)
    action = (args.action or "list").lower()
    terms_list = list(getattr(args, "terms", []) or [])
    terms = " ".join(terms_list).strip()
    json_out = bool(getattr(args, "json", False))

    if action in (
        "import",
        "manuals",
        "manual-search",
        "manual-read",
        "manual-remove",
    ):
        from .manuals import ManualError

        def manual_error(message: str, code: int = 1) -> int:
            if json_out:
                print(
                    json.dumps(
                        {"ok": False, "error": str(message)},
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                ui.error(str(message))
            return code

        try:
            if action == "import":
                if not terms:
                    return manual_error("usage: offgrid library import PATH [--title TITLE]", 2)
                result = library.import_manual(
                    terms, title=(getattr(args, "title", "") or None)
                )
                if json_out:
                    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    ui.ok(f"imported manual {result.get('id', '')}: {result.get('title', '')}")
                    ui.info(
                        f"  {result.get('source_type', '')} · {result.get('lines', 0)} lines · "
                        f"{result.get('chunks', 0)} chunks · {result.get('bytes', 0)} bytes"
                    )
                return 0
            if action == "manuals":
                items = library.list_manuals()
                if json_out:
                    print(json.dumps(items, ensure_ascii=False, indent=2, sort_keys=True))
                elif not items:
                    ui.info("no imported manuals yet; use `offgrid library import PATH`")
                else:
                    print()
                    for item in items:
                        print(
                            f"  {item.get('id', ''):<16} {item.get('title', '')}  "
                            f"({item.get('source_type', '')}, {item.get('lines', 0)} lines)"
                        )
                    print()
                return 0
            if action == "manual-search":
                if not terms:
                    return manual_error("usage: offgrid library manual-search QUERY", 2)
                limit = int(getattr(args, "limit", 0) or 0) or 8
                hits = library.search_manuals(terms, limit=limit)
                if json_out:
                    print(json.dumps(hits, ensure_ascii=False, indent=2, sort_keys=True))
                elif not hits:
                    print("no manual matches")
                else:
                    for hit in hits:
                        print(f"  [{hit.get('id', '')}] {hit.get('citation', '')}")
                        print(f"      {hit.get('snippet', '')}")
                return 0 if hits else 1
            if action == "manual-read":
                if not terms:
                    return manual_error("usage: offgrid library manual-read ID [--offset N] [--limit N]", 2)
                offset = max(1, int(getattr(args, "offset", 1) or 1))
                limit = int(getattr(args, "limit", 0) or 0) or 200
                result = library.read_manual(terms, offset=offset, limit=limit)
                if json_out:
                    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    print(result.get("text", ""))
                    print()
                    ui.info(
                        f"{result.get('title', '')} · lines {result.get('offset', 1)}+{len(result.get('lines') or [])} "
                        f"of {result.get('total_lines', 0)}"
                    )
                return 0
            if action == "manual-remove":
                if not terms:
                    return manual_error("usage: offgrid library manual-remove ID [--yes]", 2)
                if not getattr(args, "yes", False):
                    if not sys.stdin.isatty():
                        return manual_error("removing a manual needs --yes", 2)
                    answer = ui.ask(f"  remove manual {terms}? [y/N] ").strip().lower()
                    if answer not in ("y", "yes"):
                        ui.info("not removed")
                        return 1
                result = library.remove_manual(terms)
                if json_out:
                    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    ui.ok(f"removed manual {result.get('id', '')}: {result.get('title', '')}")
                return 0
        except (ManualError, OSError, ValueError) as exc:
            return manual_error(str(exc), 1)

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
    return 0


def cmd_images(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .imagecli import run_images

    return run_images(args, ui, workspace)


def cmd_research(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from .research import ResearchError, ResearchService

    query = " ".join(getattr(args, "query", []) or []).strip()
    if not query:
        ui.error("research what? give a topic, e.g. offgrid research \"solar panel maintenance\" --online")
        return 2
    if not config.research_online:
        ui.error("online research is disabled; pass --online (or set research_online in the config)")
        return 2
    service = ResearchService(workspace.root, config, log=ui.info)
    try:
        report = service.investigate(query, limit=args.limit, source_ids=args.source)
    except ResearchError as exc:
        ui.error(str(exc))
        return 2
    if not report.items:
        if getattr(args, "json", False):
            print(json.dumps(report.as_dict(), indent=2))
        else:
            print(report.render())
        return 1

    if getattr(args, "json", False) and not args.save:
        print(json.dumps(report.as_dict(), indent=2))
        return 0

    if not getattr(args, "json", False):
        print(report.render())

    selected = list(getattr(args, "save", []) or [])
    if not selected:
        if not sys.stdin.isatty():
            ui.info("nothing saved; rerun with --save 1 3 or --save <id> to choose offline copies")
            return 0
        print()
        answer = ui.ask("  save which? [a]ll / [n]one / numbers or ids: ").strip()
        if answer.lower() in ("", "n", "none", "no", "/quit"):
            ui.info("nothing saved")
            return 0
        selected = [answer]

    result = service.save(
        report,
        selected,
        confirm=lambda _message: True,
        category=args.category,
    )
    if getattr(args, "json", False):
        print(json.dumps({"report": report.as_dict(), "save": result.as_dict()}, indent=2))
    else:
        if result.ok:
            ui.ok(f"saved {len(result.saved)} research source(s) for offline use")
            print(result.text())
        else:
            ui.error(result.text())
    return 0 if result.ok else 1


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
        mac = str(getattr(args, "mac", "") or "").strip()
        try:
            peer = fleet.add(terms[0], terms[1], token=token, mac=mac)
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

    if action == "set-mac":
        if len(terms) < 2:
            ui.error("usage: offgrid fleet set-mac NAME MAC")
            return 2
        try:
            peer = fleet.set_mac(terms[0], terms[1])
        except FleetError as exc:
            ui.error(str(exc))
            return 2
        if as_json:
            print(json.dumps({"action": "set-mac", "name": peer.name, "mac": peer.mac}, indent=2))
        else:
            ui.ok(f"saved wake MAC {peer.mac} for {peer.name}")
        return 0

    if action == "wake":
        if not terms:
            ui.error("usage: offgrid fleet wake NAME")
            return 2
        wait = getattr(args, "timeout", 3.0)
        try:
            wait = max(0.1, float(wait if wait is not None else 1.0))
        except (TypeError, ValueError):
            wait = 1.0
        try:
            result = fleet.wake_peer(terms[0], timeout=wait)
        except FleetError as exc:
            ui.error(str(exc))
            return 1
        if as_json:
            print(json.dumps({"action": "wake", **result}, indent=2))
        elif result.get("ok"):
            ui.ok(
                f"sent {result.get('sent', 0)} Wake-on-LAN packet(s) to "
                f"{result.get('name', terms[0])} ({result.get('mac', '')}) "
                f"via {result.get('target', '')}:{result.get('port', 9)}"
            )
        else:
            ui.warn(
                f"could not wake {result.get('name', terms[0])}: "
                f"{result.get('error') or 'the magic packet was not sent'}"
            )
        return 0 if result.get("ok") else 1

    if action == "doctor":
        from .fleet_doctor import format_report, run_fleet_doctor

        wait = getattr(args, "timeout", 3.0)
        try:
            wait = max(0.1, float(wait if wait is not None else 10.0))
        except (TypeError, ValueError):
            wait = 10.0
        try:
            report = run_fleet_doctor(
                config,
                fleet,
                small_chat=not bool(getattr(args, "no_chat", False)),
                timeout=wait,
            )
        except FleetError as exc:
            ui.error(str(exc))
            return 1
        if as_json:
            print(json.dumps(report, indent=2))
        else:
            print(format_report(report, ui))
        return 0 if report.get("ok") else 1

    if action == "ping":
        if getattr(args, "awake", False):
            if not fleet.peers:
                return 1
            wait = float(getattr(args, "timeout", 1.0) or 1.0)
            return 0 if fleet.any_awake(timeout=max(0.1, wait)) else 1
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
        try:
            wait = max(0.1, float(getattr(args, "timeout", 3.0) or 3.0))
        except (TypeError, ValueError):
            wait = 3.0
        peers = fleet.ping_all(timeout=wait)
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
        if getattr(args, "no_token_hint", False):
            ui.info(
                "  token:  kept in .offgrid/fleet-token (not printed; the phone already has it)"
            )
        else:
            ui.info(
                f"  add:    offgrid fleet add <name> http://{address}:{port} --token {token}"
            )
        ui.info("  ctrl-c to stop")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            ui.info("stopping")
        finally:
            server.stop()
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


def _security_sentinel(config: Config, ui: UI, workspace: Workspace, args: argparse.Namespace) -> int:
    """Show or administer the runtime immune system."""
    from . import immune, private

    sentinel = immune.sentinel_for(workspace.root)
    block = str(getattr(args, "block", "") or "").strip()
    unblock = str(getattr(args, "unblock", "") or "").strip()
    if block and unblock:
        ui.error("--block and --unblock cannot be used together")
        return 2
    if block:
        try:
            result = sentinel.block(block, seconds=3600, reason="manual block")
        except ValueError as exc:
            ui.error(str(exc))
            return 2
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            ui.ok(
                f"blocked {result['source']} until {result['until']} "
                f"({result['seconds']}s, application layer)"
            )
        return 0
    if unblock:
        try:
            removed = sentinel.unblock(unblock)
        except ValueError as exc:
            ui.error(str(exc))
            return 2
        if args.json:
            print(json.dumps({"source": unblock, "removed": removed}, indent=2))
        elif removed:
            ui.ok(f"unblocked {unblock}")
        else:
            ui.info(f"no active block for {unblock}")
        return 0

    try:
        limit = max(1, min(int(getattr(args, "limit", 20) or 20), 500))
    except (TypeError, ValueError):
        limit = 20
    report = sentinel.snapshot(limit=limit)
    export = str(getattr(args, "export", "") or "").strip()
    if export:
        path = Path(export).expanduser()
        try:
            payload = sentinel.export_report()
            private.write_private_text(
                path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
            )
        except OSError as exc:
            ui.error(f"could not write {path}: {exc}")
            return 1
        if not args.json:
            ui.ok(f"evidence report written to {path}")
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print()
    print(
        f"  runtime immunity  {report['events_recorded']} event(s), "
        f"{report['alerts_recorded']} alert(s)"
    )
    print(f"  evidence          {report['state_dir'] or '(in-memory only)'}")
    blocks = report["active_blocks"]
    print(f"  active blocks     {len(blocks)}")
    for item in blocks[:limit]:
        print(
            f"    {item['source']:<24} until {item['blocked_until']}  "
            f"risk={item.get('risk', 0)}  {item.get('reason', '')}"
        )
    alerts = report["alerts"]
    if alerts:
        print("  recent alerts")
        for item in reversed(alerts[-min(limit, 10) :]):
            print(
                f"    {item.get('ts', '?')}  {item.get('severity', '?'):<7} "
                f"{item.get('reason', '?'):<26} {item.get('source', '?')} "
                f"({item.get('service', '?')}, {item.get('action', '?')})"
            )
    offenders = report["offenders"]
    if offenders:
        print("  tracked sources")
        for item in offenders[:min(limit, 10)]:
            print(
                f"    {item.get('source', '?'):<24} risk={item.get('risk', 0):>3} "
                f"events={item.get('events', 0):<4} "
                f"auth={item.get('auth_failures', 0):<3} "
                f"probes={item.get('probes', 0):<3} "
                f"blocks={item.get('blocks', 0)}"
            )
    if not alerts and not offenders:
        ui.info("no runtime events yet; Studio, phone, fleet, sync and setup feed this log")
    print()
    return 0


def cmd_security(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    from . import audit, netmap, vault

    action = (args.action or "review").lower()
    if action == "sentinel":
        return _security_sentinel(config, ui, workspace, args)
    if action == "plan":
        print(vault.plan())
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
    from . import install_transaction as install_transaction_module
    from . import primary as primary_module
    from . import recovery as recovery_module

    sign_key_arg = getattr(args, "sign_key", "") or ""
    signing_key_path = Path(sign_key_arg).expanduser() if sign_key_arg else None
    asset_source_arg = getattr(args, "asset_source", "") or ""
    asset_source = (
        Path(asset_source_arg).expanduser() if asset_source_arg else None
    )
    confirm = bool(getattr(args, "confirm", False))
    expect_plan = str(getattr(args, "expect_plan", "") or "").strip()
    verify_archive = getattr(args, "verify_archive", None)
    recover_archive = getattr(args, "recover_archive", None)
    recovery_status = getattr(args, "recovery_status", None)
    recover_latest = getattr(args, "recover_latest", None)
    quarantine_status = getattr(args, "quarantine_status", None)
    quarantine_cleanup = getattr(args, "quarantine_cleanup", None)
    journal_status = getattr(args, "journal_status", None)
    quarantine_journal = getattr(args, "quarantine_journal", None)
    storage_cleanup = getattr(args, "storage_cleanup", None)

    if verify_archive is not None:
        if not str(verify_archive).strip():
            ui.error("--verify requires a recovery archive path")
            return 2
        # Keep verification read-only. --backup and --out could write if the
        # verification branch ever fell through, so reject them. --sign-key and
        # --model-out cannot write without --backup/--restore, so leave them
        # ignored rather than making every harmless combination an error.
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if conflicts:
            ui.error(
                "--verify cannot be combined with "
                + " or ".join(conflicts)
                + "; verification is read-only"
            )
            return 2
        try:
            report = recovery_module.verify_recovery_archive(
                Path(verify_archive).expanduser()
            )
        except (recovery_module.RecoveryError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            ui.ok(f"recovery archive verified: {report.path}")
            ui.info(f"  version: {report.version}")
            ui.info(f"  install: {report.install_id}")
            ui.info(f"  files: {report.files} ({report.bytes} bytes)")
            if report.config_sanitized:
                ui.info("  config.json is present and sanitized")
        return 0

    if journal_status is not None:
        if not str(journal_status).strip():
            ui.error("--journal-status requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if conflicts:
            ui.error(
                "--journal-status cannot be combined with "
                + " or ".join(conflicts)
                + "; journal inspection is read-only"
            )
            return 2
        try:
            status = install_transaction_module.recovery_journal_status(
                Path(journal_status).expanduser()
            )
        except (install_transaction_module.InstallError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(status, indent=2))
        else:
            ui.info(f"install journal for {status['destination']}")
            if not status["present"]:
                ui.info("  no pending journal")
            elif status["valid"]:
                ui.ok(
                    f"  valid {status['kind']} journal, status "
                    f"{status['status']}, generation {status['generation']}"
                )
                ui.info(f"  source: {status['source']}")
                if status.get("action"):
                    ui.info(f"  next recovery action: {status['action']}")
            else:
                ui.error(f"  journal cannot be reconciled: {status['error']}")
            if status["active"]:
                ui.warn("  another install currently holds the destination lock")
            for event in status["audit"]:
                ui.info(
                    f"  audit {event.get('at', '')}: {event.get('event', '')} "
                    f"{event.get('status', '')} {event.get('detail', '')}".rstrip()
                )
        return 0 if status["valid"] or not status["present"] else 1

    if quarantine_journal is not None:
        if not str(quarantine_journal).strip():
            ui.error("--quarantine-journal requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if sign_key_arg:
            conflicts.append("--sign-key")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if getattr(args, "model_out", ""):
            conflicts.append("--model-out")
        if conflicts:
            ui.error(
                "--quarantine-journal cannot be combined with "
                + " or ".join(conflicts)
            )
            return 2
        apply_journal = bool(getattr(args, "apply", False)) and not bool(
            getattr(args, "dry_run", False)
        )
        if apply_journal and not confirm:
            ui.error(
                "--quarantine-journal --apply requires --confirm; this moves "
                "the journal aside and unblocks the next install"
            )
            return 2
        try:
            report = install_transaction_module.quarantine_recovery_journal(
                Path(quarantine_journal).expanduser(),
                apply=apply_journal,
                reason=str(getattr(args, "journal_reason", "") or ""),
            )
        except (install_transaction_module.InstallError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            action = "quarantined" if report["quarantined"] else "would quarantine"
            ui.info(f"{action} {report['journal']} for {report['destination']}")
            ui.info(f"  target: {report['quarantine']}")
            ui.info(f"  files: {len(report['files'])}, bytes: {report['bytes']}")
            if report["error"]:
                ui.warn(f"  journal issue: {report['error']}")
            if not report["quarantined"]:
                ui.info("  nothing was changed; add --apply --confirm to move it")
        return 0

    if recovery_status is not None:
        if not str(recovery_status).strip():
            ui.error("--recovery-status requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if conflicts:
            ui.error(
                "--recovery-status cannot be combined with "
                + " or ".join(conflicts)
                + "; inventory is read-only"
            )
            return 2
        try:
            inventory = install_transaction_module.recovery_inventory(
                Path(recovery_status).expanduser(), confirm=confirm
            )
        except (install_transaction_module.InstallError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(inventory.as_dict(), indent=2))
        else:
            ui.info(f"recovery archive inventory for {inventory.destination}")
            for archive in inventory.archives:
                label = (
                    "legacy archive"
                    if archive.generation == 0
                    else f"generation {archive.generation}"
                )
                if archive.ready:
                    ui.ok(f"  {label}: restore-ready")
                elif archive.valid:
                    ui.warn(
                        f"  {label}: valid, not restore-ready: "
                        f"{archive.readiness.reason}"
                    )
                else:
                    ui.error(
                        f"  {label}: invalid: {archive.readiness.reason}"
                    )
                ui.info(f"    path: {archive.path}")
            if inventory.latest_valid:
                ui.info(f"  latest valid: {inventory.latest_valid}")
            if inventory.ready:
                ui.ok(f"  restore-ready: yes ({inventory.reason})")
            else:
                ui.error(f"  restore-ready: no ({inventory.reason})")
        return 0 if inventory.ready else 1

    if recover_latest is not None:
        if not str(recover_latest).strip():
            ui.error("--recover-latest requires an install destination")
            return 2
        if (
            getattr(args, "backup", [])
            or sign_key_arg
            or getattr(args, "model_out", "")
            or getattr(args, "out", "")
        ):
            ui.error(
                "--recover-latest cannot be combined with --backup, "
                "--sign-key, --model-out or --out"
            )
            return 2
        if getattr(args, "dry_run", False):
            try:
                inventory = install_transaction_module.recovery_inventory(
                    Path(recover_latest).expanduser()
                )
            except (install_transaction_module.InstallError, OSError) as exc:
                ui.error(str(exc))
                return 1
            if inventory.latest_valid is None:
                ui.error(
                    f"no valid recovery archive for {inventory.destination}: "
                    f"{inventory.reason}"
                )
                return 1
            plan = recovery_module.recovery_restore_plan(
                inventory.latest_valid,
                inventory.destination,
                asset_source=asset_source,
                confirm=confirm,
            )
            selection = _recovery_latest_selection(inventory)
            if args.json:
                payload = plan.as_dict()
                payload["selection"] = selection
                print(json.dumps(payload, indent=2))
            else:
                _print_restore_plan(plan, ui)
                ui.info(
                    "  selected latest valid generation: "
                    f"{selection['generation']} ({selection['archive']})"
                )
                for skipped in selection["skipped"]:
                    ui.warn(
                        f"    skipped generation {skipped['generation']}: "
                        f"{skipped['reason']}"
                    )
            return 0 if plan.ready else 1
        try:
            restored = install_transaction_module.restore_latest_recovery_archive(
                Path(recover_latest).expanduser(),
                force=bool(args.force),
                asset_source=asset_source,
                confirm=confirm,
                expect_plan=expect_plan or None,
            )
        except (
            install_transaction_module.InstallError,
            recovery_module.RecoveryError,
            OSError,
        ) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(restored.as_dict(), indent=2))
        else:
            _print_restored_recovery(
                restored,
                ui,
                "restored the latest valid recovery archive to",
            )
        return 0

    if quarantine_status is not None:
        if not str(quarantine_status).strip():
            ui.error("--quarantine-status requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if conflicts:
            ui.error(
                "--quarantine-status cannot be combined with "
                + " or ".join(conflicts)
                + "; inventory is read-only"
            )
            return 2
        try:
            inventory = install_transaction_module.quarantine_inventory(
                Path(quarantine_status).expanduser()
            )
        except (install_transaction_module.InstallError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(inventory.as_dict(), indent=2))
        else:
            ui.info(f"quarantine inventory for {inventory.destination}")
            if not inventory.quarantines:
                ui.info("  no quarantines retained")
            for record in inventory.quarantines:
                label = "latest" if record.latest else record.retention
                ui.info(
                    f"  {record.transaction_id}: {label}, "
                    f"{record.age_days:.1f} days old, {record.bytes} bytes"
                )
                ui.info(f"    reason: {record.reason}")
                if record.path:
                    ui.info(f"    tree: {record.path}")
                if record.state_dir:
                    ui.info(f"    state: {record.state_dir}")
                if record.metadata_path:
                    ui.info(f"    metadata: {record.metadata_path}")
                if record.error:
                    ui.warn(f"    warning: {record.error}")
            for error in inventory.errors:
                ui.error(f"  warning: {error}")
        return 0 if inventory.ok else 1

    if quarantine_cleanup is not None:
        if not str(quarantine_cleanup).strip():
            ui.error("--quarantine-cleanup requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if sign_key_arg:
            conflicts.append("--sign-key")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if getattr(args, "model_out", ""):
            conflicts.append("--model-out")
        if conflicts:
            ui.error(
                "--quarantine-cleanup cannot be combined with "
                + " or ".join(conflicts)
            )
            return 2
        max_age_days = getattr(args, "max_age_days", 30.0)
        if max_age_days <= 0:
            ui.error("--max-age-days must be greater than zero")
            return 2
        dry_run = not bool(getattr(args, "apply", False)) or bool(
            getattr(args, "dry_run", False)
        )
        try:
            report = install_transaction_module.prune_quarantines(
                Path(quarantine_cleanup).expanduser(),
                max_age_days=max_age_days,
                dry_run=dry_run,
            )
        except (install_transaction_module.InstallError, ValueError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            action = "planned" if report.dry_run else "applied"
            ui.info(f"quarantine cleanup {action} for {report.destination}")
            ui.info(
                f"  keep newest {report.keep}; age limit "
                f"{report.max_age_days:g} day(s)"
            )
            for path in report.pruned:
                ui.info(f"  {'would remove' if report.dry_run else 'removed'}: {path}")
            for path in report.kept:
                ui.info(f"  keep: {path}")
            for path in report.metadata_retained:
                ui.info(f"  metadata retained: {path}")
            if not report.pruned:
                ui.info("  nothing to prune")
            for error in report.errors:
                ui.error(f"  warning: {error}")
        return 0 if report.ok else 1

    if storage_cleanup is not None:
        if not str(storage_cleanup).strip():
            ui.error("--cleanup requires an install destination")
            return 2
        conflicts = []
        if getattr(args, "backup", []):
            conflicts.append("--backup")
        if sign_key_arg:
            conflicts.append("--sign-key")
        if getattr(args, "out", ""):
            conflicts.append("--out")
        if getattr(args, "model_out", ""):
            conflicts.append("--model-out")
        if getattr(args, "force", False):
            conflicts.append("--force")
        if conflicts:
            ui.error(
                "--cleanup cannot be combined with "
                + " or ".join(conflicts)
                + "; cleanup is read-only"
            )
            return 2
        max_age_days = getattr(args, "max_age_days", 30.0)
        if max_age_days <= 0:
            ui.error("--max-age-days must be greater than zero")
            return 2
        max_size_mb = getattr(args, "max_size_mb", 1024.0)
        if max_size_mb <= 0:
            ui.error("--max-size-mb must be greater than zero")
            return 2
        max_size_bytes = int(max_size_mb * 1024 * 1024)
        if max_size_bytes < 1:
            ui.error("--max-size-mb is too small")
            return 2
        try:
            report = install_transaction_module.storage_cleanup(
                Path(storage_cleanup).expanduser(),
                max_age_days=max_age_days,
                max_size_bytes=max_size_bytes,
            )
        except (
            install_transaction_module.InstallError,
            ValueError,
            OSError,
        ) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            ui.info(f"storage cleanup dry run for {report.destination}")
            ui.info(
                f"  limits: older than {report.max_age_days:g} day(s); "
                f"at most {report.max_size_bytes} bytes selected"
            )
            for item in report.candidates:
                ui.info(
                    f"  would remove ({item.kind}, {item.bytes} bytes): "
                    f"{item.path}"
                )
            for item in report.preserved:
                ui.info(
                    f"  keep ({item.kind}, {item.reason}): {item.path}"
                )
            if report.candidates:
                ui.ok(
                    f"  reclaimable: {report.reclaimable_bytes} bytes; "
                    "nothing was changed"
                )
            else:
                ui.info("  nothing to remove; nothing was changed")
            for error in report.errors:
                ui.error(f"  warning: {error}")
        return 0 if report.ok else 1

    if recover_archive is not None:
        if not str(recover_archive).strip():
            ui.error("--recover requires a recovery archive path")
            return 2
        if getattr(args, "backup", []) or sign_key_arg or getattr(args, "model_out", ""):
            ui.error("--recover cannot be combined with --backup, --sign-key or --model-out")
            return 2
        destination = Path(args.out).expanduser() if args.out else None
        if getattr(args, "dry_run", False):
            plan = recovery_module.recovery_restore_plan(
                Path(recover_archive).expanduser(),
                destination,
                asset_source=asset_source,
                confirm=confirm,
            )
            if args.json:
                print(json.dumps(plan.as_dict(), indent=2))
            else:
                _print_restore_plan(plan, ui)
            return 0 if plan.ready else 1
        try:
            restored = recovery_module.restore_recovery_archive(
                Path(recover_archive).expanduser(),
                destination,
                force=bool(args.force),
                asset_source=asset_source,
                confirm=confirm,
                expect_plan=expect_plan or None,
            )
        except (recovery_module.RecoveryError, OSError) as exc:
            ui.error(str(exc))
            return 1
        if args.json:
            print(json.dumps(restored.as_dict(), indent=2))
        else:
            _print_restored_recovery(
                restored, ui, "restored a verified recovery archive to"
            )
        return 0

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
    model = input("  model [7b] (3b/7b/12b/14b/35b/80b): ").strip().lower() or "7b"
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


def cmd_easy(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    host = str(getattr(args, "host", "127.0.0.1") or "127.0.0.1")
    if host.lower() not in ("127.0.0.1", "localhost", "::1"):
        ui.error("setup must stay on this computer; use 127.0.0.1")
        return 2
    try:
        port = int(getattr(args, "port", 8099))
    except (TypeError, ValueError):
        ui.error("port must be a whole number")
        return 2
    if not 0 <= port <= 65535:
        ui.error("port must be between 0 and 65535")
        return 2
    config.color = False
    config.speak = False
    from .easy import run_easy

    return run_easy(
        config,
        workspace.root,
        host=host,
        port=port,
        open_browser=not bool(getattr(args, "no_open", False)),
        allow_disk_model=bool(getattr(args, "allow_disk_model", False)),
    )


def cmd_studio(args: argparse.Namespace) -> int:
    config, ui, workspace = prepare(args)
    host = str(getattr(args, "host", "127.0.0.1") or "127.0.0.1")
    access_key = (
        str(getattr(args, "access_key", "") or "")
        or str(os.environ.get("OFFGRID_STUDIO_KEY", ""))
    ).strip()
    access_key_file = (
        str(getattr(args, "access_key_file", "") or "")
        or str(os.environ.get("OFFGRID_STUDIO_KEY_FILE", ""))
    ).strip()
    if access_key and access_key_file:
        ui.error("use either --access-key or --access-key-file, not both")
        return 2
    loopback = host.lower() in ("127.0.0.1", "localhost", "::1")
    from .studio import (
        StudioChatRunner,
        StudioError,
        StudioRunner,
        StudioServer,
        load_access_key_file,
    )
    from .studio_tls import CERTIFICATE_WARNING_GUIDANCE, StudioTlsError

    if access_key_file:
        try:
            access_key = load_access_key_file(access_key_file)
        except StudioError as exc:
            ui.error(str(exc))
            return 2
    if not loopback and not access_key:
        if sys.stdin is not None and sys.stdin.isatty():
            try:
                access_key = getpass.getpass("Studio access key (hidden): ").strip()
            except (EOFError, KeyboardInterrupt, OSError):
                access_key = ""
            if not access_key:
                ui.error(
                    "an access key is required for a non-loopback Studio; use "
                    "--access-key-file or enter one at the prompt"
                )
                return 2
        else:
            ui.error(
                "refusing to bind Studio on a non-loopback interface without "
                "--access-key or --access-key-file"
            )
            return 2
    try:
        port = int(getattr(args, "port", 8099))
    except (TypeError, ValueError):
        ui.error("port must be a whole number")
        return 2
    if not 0 <= port <= 65535:
        ui.error("port must be between 0 and 65535")
        return 2

    session_file = str(getattr(args, "session_file", "") or "").strip()
    session_path = None
    if session_file:
        candidate = Path(session_file).expanduser()
        if not candidate.is_absolute():
            candidate = Path(workspace.root) / candidate
        session_path = candidate
    session_options: Dict[str, float] = {}
    session_idle = getattr(args, "session_idle_seconds", None)
    if session_idle is not None:
        if not math.isfinite(session_idle) or session_idle <= 0:
            ui.error("session idle seconds must be a positive number")
            return 2
        session_options["session_idle_seconds"] = float(session_idle)
    session_ttl = getattr(args, "session_ttl_seconds", None)
    if session_ttl is not None:
        if not math.isfinite(session_ttl) or session_ttl <= 0:
            ui.error("session TTL seconds must be a positive number")
            return 2
        session_options["session_ttl_seconds"] = float(session_ttl)
    if (
        "session_idle_seconds" in session_options
        and "session_ttl_seconds" in session_options
        and session_options["session_ttl_seconds"]
        < session_options["session_idle_seconds"]
    ):
        ui.error("session TTL seconds must be at least the idle seconds")
        return 2

    config.color = False
    config.speak = False
    if not getattr(args, "verbose", False) and not getattr(args, "quiet", False):
        config.verbose = 1
    ui.color = False

    runner_class = (
        StudioChatRunner if getattr(args, "chat_only", False) else StudioRunner
    )
    runner = runner_class(config, workspace)
    use_https = bool(getattr(args, "https", False)) or os.environ.get(
        "OFFGRID_STUDIO_HTTPS", ""
    ).strip().lower() in ("1", "true", "yes", "on")
    tls_address = str(getattr(args, "tls_address", "") or "").strip()
    server_kwargs: Dict[str, Any] = {
        "api_key": access_key,
        "session_file": session_path,
        **session_options,
    }
    if use_https or tls_address:
        server_kwargs["https"] = use_https
        server_kwargs["tls_address"] = tls_address
    try:
        server = StudioServer(
            host,
            port,
            runner,
            **server_kwargs,
        )
    except (OSError, StudioError, StudioTlsError) as exc:
        ui.error(f"cannot start Studio on {host}:{port}: {exc}")
        return 1

    info = runner.info()
    print()
    print(ui.paint("  OffGrid Studio", "\033[1m", "\033[35m"))
    ui.info(f"workspace: {info['workspace']}")
    ui.info(f"model: {info['model']} @ {info['endpoint']}")
    if getattr(args, "chat_only", False):
        ui.info("mode: chat only (hub and AI; no code tools)")
    else:
        ui.info(f"team: {len(info['agents'])} agent(s)")
    print(f"  open: {server.url}")
    tls = getattr(server, "tls", None)
    if tls is not None:
        fingerprint = str(getattr(tls, "fingerprint", "") or "")
        ui.info(f"https: on · certificate SHA-256 {fingerprint}".rstrip())
        ui.info(CERTIFICATE_WARNING_GUIDANCE)
    if access_key:
        ui.info("access key required: enter it on the Studio sign-in page")
    ui.info("Ctrl+C stops Studio; the model server keeps running")

    opened = False
    if not getattr(args, "no_open", False) and sys.stdin.isatty():
        try:
            import webbrowser

            opened = webbrowser.open(server.url)
        except Exception:
            opened = False
    if opened:
        ui.info("opened the browser")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
        ui.info("stopped Studio")
    finally:
        server.stop()
    return 0


def _terminal_safe(value: Any, limit: int = 200) -> str:
    """Strip terminal control characters and bound untrusted output text."""
    text = str(value or "")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    return cleaned[:limit]


def _check_loopback_lines(result: Dict[str, Any]) -> List[str]:
    reachable = bool(result.get("reachable"))
    lines = [
        "Loopback endpoint: " + _terminal_safe(result.get("endpoint_safe")),
        "Reachable: " + ("yes" if reachable else "no"),
    ]
    if result.get("model_checked"):
        lines.append(
            "Model: "
            + _terminal_safe(result.get("model"))
            + (" (listed)" if result.get("model_found") else " (not listed)")
        )
    elif not reachable and result.get("model"):
        lines.append(
            "Model: "
            + _terminal_safe(result.get("model"))
            + " (not checked: endpoint unreachable)"
        )
    else:
        lines.append("Model: not checked")
    suggestions = result.get("suggestions")
    if reachable and isinstance(suggestions, list) and suggestions:
        lines.append(
            "Close matches: "
            + ", ".join(_terminal_safe(item) for item in suggestions[:5])
        )
    models = result.get("models")
    if reachable and isinstance(models, list) and models:
        shown = [_terminal_safe(item) for item in models[:10]]
        suffix = " ..." if int(result.get("model_count") or 0) > len(shown) else ""
        lines.append("Models: " + ", ".join(shown) + suffix)
    if result.get("error"):
        lines.append("Error: " + _terminal_safe(result["error"], 400))
    if result.get("checked_at"):
        lines.append("Last checked: " + _terminal_safe(result["checked_at"], 80))
    return lines


def _command_check_loopback(args: argparse.Namespace) -> int:
    from .control_local_model import (
        load_saved_local_endpoint,
        local_endpoint_failure_result,
        normalize_local_endpoint_check_result,
    )
    from .local_endpoint import LocalEndpointError, check_loopback_endpoint

    as_json = bool(getattr(args, "json", False))
    model = str(getattr(args, "local_endpoint_model", None) or "")

    def fail(message: str, code: int = 2) -> int:
        if as_json:
            print(
                json.dumps(
                    local_endpoint_failure_result(message, model),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print("error: " + message, file=sys.stderr)
        return code

    workspace_path = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not workspace_path.is_dir():
        return fail(f"workspace does not exist: {workspace_path}")
    saved = load_saved_local_endpoint(workspace_path)
    url = getattr(args, "local_endpoint_url", None)
    if url is None:
        url = str(saved.get("local_endpoint_url") or "")
    model = getattr(args, "local_endpoint_model", None)
    if model is None:
        model = str(saved.get("local_endpoint_model") or "")
    if not str(url).strip():
        return fail(
            "no loopback endpoint URL was given or saved; pass "
            "--local-endpoint-url or save the endpoint card first"
        )

    try:
        result = normalize_local_endpoint_check_result(
            check_loopback_endpoint(url, model or "", timeout=5.0)
        )
    except LocalEndpointError as exc:
        return fail(str(exc))
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for line in _check_loopback_lines(result):
            print(line)
    return 0 if result.get("ok") else 1


def cmd_command(args: argparse.Namespace) -> int:
    if getattr(args, "check_loopback", False):
        return _command_check_loopback(args)
    if (
        getattr(args, "local_endpoint_url", None) is not None
        or getattr(args, "local_endpoint_model", None) is not None
        or getattr(args, "json", False)
    ):
        print(
            "error: --local-endpoint-url, --local-endpoint-model and --json "
            "require --check-loopback",
            file=sys.stderr,
        )
        return 2
    config, ui, workspace = prepare(args)
    host = str(getattr(args, "host", "127.0.0.1") or "127.0.0.1").strip()
    try:
        port = int(getattr(args, "port", 8098))
    except (TypeError, ValueError):
        ui.error("port must be a whole number")
        return 2
    if not 0 <= port <= 65535:
        ui.error("port must be between 0 and 65535")
        return 2
    from .control_center import make_server

    config.color = False
    config.speak = False
    ui.color = False
    try:
        server = make_server(workspace.root, host=host, port=port, config=config)
    except (OSError, ValueError) as exc:
        ui.error(f"cannot start Command Center on {host}:{port}: {exc}")
        return 1
    print()
    print(ui.paint("  OffGrid Command Center", "\033[1m", "\033[35m"))
    ui.info(f"workspace: {workspace.root}")
    print(f"  open: {server.url}")
    ui.info("local-only: loopback address; the model loads on demand and never downloads by itself")
    ui.info("Ctrl+C stops the Command Center")
    opened = False
    if not getattr(args, "no_open", False) and sys.stdin is not None and sys.stdin.isatty():
        try:
            import webbrowser

            opened = webbrowser.open(server.url)
        except Exception:
            opened = False
    if opened:
        ui.info("opened the browser")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
        ui.info("stopped Command Center")
    finally:
        server.stop()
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
            ui.info("press Ctrl-C to stop")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print()
                ui.info("sync server stopped")
            finally:
                server.stop()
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


def _followup_error(message: str, as_json: bool, code: int = 1) -> int:
    if as_json:
        print(
            json.dumps(
                {"ok": False, "error": str(message)},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(f"OffGrid: {message}", file=sys.stderr)
    return code


def cmd_model_proof(args: argparse.Namespace) -> int:
    from .embedded_runtime import EmbeddedRuntime
    from .model_proof import fit_card_summary, run_model_proof

    as_json = bool(getattr(args, "json", False))
    workspace_path = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not workspace_path.is_dir():
        return _followup_error(f"workspace does not exist: {workspace_path}", as_json, 2)
    try:
        try:
            config = load_config(workspace_path)
        except Exception:  # noqa: BLE001 - a broken config must not stop the proof
            config = Config(workspace=str(workspace_path))
        config.workspace = str(workspace_path)
        runtime = EmbeddedRuntime(workspace_path, config=config)
        card = run_model_proof(
            runtime,
            model_key=(str(getattr(args, "model", "") or "").strip().lower() or None),
            allow_download=bool(getattr(args, "allow_download", False)),
        )
    except Exception as exc:  # noqa: BLE001 - report a failed proof, never crash
        return _followup_error(str(exc) or exc.__class__.__name__, as_json, 1)
    if not isinstance(card, dict):
        return _followup_error("the model proof returned no result", as_json, 1)
    if as_json:
        print(json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        summary = fit_card_summary(card) or {}
        if card.get("ok"):
            print(f"model proof: PASS - {summary.get('label') or 'Fits this laptop'}")
        else:
            print(f"model proof: FAIL - {summary.get('label') or 'Proof did not finish'}")
            print(f"  reason: {card.get('reason') or 'unknown'}")
            detail = str(card.get("message") or card.get("error") or "").strip()
            if detail:
                print(f"  {detail}")
        if summary.get("headline"):
            print(f"  {summary['headline']}")
        model_label = (
            summary.get("model_label")
            or summary.get("model_key")
            or card.get("model_label")
            or card.get("model_key")
            or ""
        )
        if model_label:
            print(f"  model: {model_label}")
        if summary.get("answered_seconds") is not None:
            print(f"  reply time: {summary['answered_seconds']} s")
        if summary.get("observed_rss_gb") is not None:
            print(f"  observed memory: {summary['observed_rss_gb']} GB")
        if summary.get("ram_limit_gb") is not None:
            print(f"  saved RAM limit: {summary['ram_limit_gb']} GB")
        for line in summary.get("advice") or []:
            print(f"  - {line}")
        if summary.get("card_path"):
            print(f"  fit card: {summary['card_path']}")
    return 0 if card.get("ok") else 1


def _locked_cli_refusal(
    action: str, workspace: Path, as_json: bool, allow_locked: bool
) -> Optional[int]:
    if allow_locked:
        return None
    from .control_lock import workspace_is_locked

    if not workspace_is_locked(workspace):
        return None
    return _followup_error(
        f"{action} is blocked because the Command Center private lock is locked for {workspace}; unlock it in Command Center first, or rerun with --allow-locked to confirm reading or changing private files while they are encrypted",
        as_json,
        1,
    )


def _parse_field_pack_trust_keys(raw_values: Any) -> Optional[Dict[str, str]]:
    values = list(raw_values or [])
    if not values:
        return None
    keys: Dict[str, str] = {}
    for raw in values:
        text = str(raw or "").strip()
        if "=" not in text:
            raise ValueError(
                "--trust-key must look like KEY_ID=PUBLIC_KEY_HEX"
            )
        key_id, public_key = text.split("=", 1)
        key_id = key_id.strip()
        public_key = public_key.strip()
        if not key_id or not public_key:
            raise ValueError(
                "--trust-key must look like KEY_ID=PUBLIC_KEY_HEX"
            )
        keys[key_id] = public_key
    return keys or None


def cmd_field_pack(args: argparse.Namespace) -> int:
    from .field_pack import (
        KEEP_UNCHANGED,
        FieldPackError,
        build_pack,
        describe_pack,
        generate_signing_key,
        install_pack,
        list_packs,
        rollback_pack,
        sign_pack,
        update_pack,
        verify_pack,
    )

    action = str(getattr(args, "action", "") or "").lower()
    as_json = bool(getattr(args, "json", False))
    raw_path = str(getattr(args, "path", "") or "").strip()
    workspace_arg = str(getattr(args, "workspace", "") or "").strip()
    workspace_path = Path(workspace_arg).expanduser() if workspace_arg else None
    platform_value = str(getattr(args, "platform", "") or "").strip() or None
    try:
        trusted_keys = _parse_field_pack_trust_keys(
            getattr(args, "trust_key", [])
        )
    except ValueError as exc:
        return _followup_error(str(exc), as_json, 2)
    signing_key = str(getattr(args, "sign_key", "") or "").strip() or None
    require_signature = bool(getattr(args, "require_signature", False))
    allow_unsigned = bool(getattr(args, "allow_unsigned", False))
    keep_previous = not bool(getattr(args, "no_previous", False))
    keep_previous_arg = getattr(args, "keep_previous", None)
    if keep_previous_arg is not None and not keep_previous:
        return _followup_error(
            "--no-previous and --keep-previous cannot be combined", as_json, 2
        )
    replace_signature = bool(getattr(args, "replace", False))

    if action == "keygen":
        if not raw_path:
            return _followup_error(
                "usage: offgrid field-pack keygen KEYFILE [--force] [--json]",
                as_json,
                2,
            )
        try:
            result = generate_signing_key(
                Path(raw_path).expanduser(),
                force=bool(getattr(args, "force", False)),
            )
        except (FieldPackError, OSError, ValueError) as exc:
            return _followup_error(str(exc), as_json, 1)
        if as_json:
            print(
                json.dumps(
                    result.as_dict(),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
        else:
            print(f"signing key created: {result.path}")
            print(f"  key id: {result.key_id}")
            print(f"  public key: {result.public_key}")
            print(f"  trusted key: {result.key_id}={result.public_key}")
            print("  keep this key file private; share only the trusted key")
        return 0

    if action == "build":
        if not raw_path:
            return _followup_error(
                "usage: offgrid field-pack build OUTPUT.zip [--source APP] [--workspace WS] [--model NAME] [--library PATH]",
                as_json,
                2,
            )
        if getattr(args, "no_models", False) and getattr(args, "all_models", False):
            return _followup_error("--all-models and --no-models cannot be combined", as_json, 2)
        source_arg = str(getattr(args, "source", "") or "").strip()
        source_root = Path(source_arg).expanduser() if source_arg else (workspace_path or Path.cwd())
        if not source_root.is_dir():
            return _followup_error(f"source app folder was not found: {source_root}", as_json, 1)
        build_workspace = workspace_path or source_root
        locked_error = _locked_cli_refusal(
            "field-pack build",
            build_workspace,
            as_json,
            bool(getattr(args, "allow_locked", False)),
        )
        if locked_error is not None:
            return locked_error
        selected_models = list(getattr(args, "model", []) or [])
        if getattr(args, "no_models", False):
            models: Any = []
        elif selected_models:
            models = selected_models
        else:
            models = None
        if getattr(args, "no_library", False):
            return _followup_error(
                "--no-library is only for update; build leaves out the library "
                "unless --library is given",
                as_json,
                2,
            )
        library_files = list(getattr(args, "library", []) or [])
        try:
            result = build_pack(
                source_root,
                Path(raw_path).expanduser(),
                version=(str(getattr(args, "version", "") or "").strip() or None),
                platform=platform_value,
                workspace=build_workspace,
                library_dir=(str(getattr(args, "library_dir", "") or "").strip() or None),
                include_runtime=not getattr(args, "no_runtime", False),
                models=models,
                library_files=library_files or None,
                include_readme=not getattr(args, "no_readme", False),
                force=bool(getattr(args, "force", False)),
                signing_key=signing_key,
            )
        except (FieldPackError, OSError, ValueError) as exc:
            return _followup_error(str(exc), as_json, 1)
        if as_json:
            print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"built field pack: {result.output}")
            print(
                f"  version {result.manifest.get('version', '')} · platform {result.manifest.get('platform', '')} · "
                f"{result.files} file(s) · {result.bytes} bytes"
            )
        return 0

    if action == "update":
        if not raw_path:
            return _followup_error(
                "usage: offgrid field-pack update PACK --source APP [--version LABEL] [--dry-run] [--no-library]",
                as_json,
                2,
            )
        source_arg = str(getattr(args, "source", "") or "").strip()
        if not source_arg:
            return _followup_error(
                "update needs --source APP for the new runtime or model files",
                as_json,
                2,
            )
        if getattr(args, "no_models", False) and getattr(args, "all_models", False):
            return _followup_error(
                "--all-models and --no-models cannot be combined", as_json, 2
            )
        source_root = Path(source_arg).expanduser()
        update_workspace = workspace_path or source_root
        dry_run = bool(getattr(args, "dry_run", False))
        if not dry_run:
            locked_error = _locked_cli_refusal(
                "field-pack update",
                update_workspace,
                as_json,
                bool(getattr(args, "allow_locked", False)),
            )
            if locked_error is not None:
                return locked_error
        selected_models = list(getattr(args, "model", []) or [])
        if getattr(args, "no_models", False):
            models: Any = []
        elif selected_models:
            models = selected_models
        elif getattr(args, "all_models", False):
            models = None
        else:
            models = KEEP_UNCHANGED
        selected_library = list(getattr(args, "library", []) or [])
        if getattr(args, "no_library", False) and selected_library:
            return _followup_error(
                "--no-library and --library cannot be combined", as_json, 2
            )
        if getattr(args, "no_library", False):
            library_arg: Any = []
        elif selected_library:
            library_arg = selected_library
        else:
            library_arg = KEEP_UNCHANGED
        try:
            result = update_pack(
                Path(raw_path).expanduser(),
                source_root,
                version=(str(getattr(args, "version", "") or "").strip() or None),
                platform=platform_value,
                workspace=workspace_path,
                library_dir=(str(getattr(args, "library_dir", "") or "").strip() or None),
                include_runtime=not getattr(args, "no_runtime", False),
                models=models,
                library_files=library_arg,
                include_readme=not getattr(args, "no_readme", False),
                dry_run=dry_run,
                trusted_keys=trusted_keys,
                require_signature=require_signature,
                signing_key=signing_key,
                allow_unsigned=allow_unsigned,
                keep_previous=keep_previous,
                keep_previous_count=keep_previous_arg,
            )
        except (FieldPackError, OSError, ValueError) as exc:
            return _followup_error(str(exc), as_json, 1)
        if as_json:
            print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        else:
            if result.dry_run:
                print(f"dry run: would update field pack: {result.pack}")
            else:
                print(f"updated field pack: {result.pack}")
            print(
                f"  version {result.manifest.get('version', '')} · platform {result.manifest.get('platform', '')} · "
                f"{result.files} file(s) · {result.bytes} bytes"
            )
            print(
                f"  changed {len(result.changed)} file(s) ({result.bytes_written} bytes) · "
                f"reused {len(result.reused)} file(s) ({result.bytes_reused} bytes) · "
                f"removed {len(result.removed)} file(s)"
            )
            if result.dry_run:
                for label, paths in (
                    ("change", result.changed),
                    ("remove", result.removed),
                ):
                    for path_text in paths[:12]:
                        print(f"  {label}: {path_text}")
                    if len(paths) > 12:
                        print(
                            f"  ... {len(paths) - 12} more {label} file(s)"
                        )
        return 0

    if not raw_path:
        return _followup_error(f"usage: offgrid field-pack {action} PATH", as_json, 2)

    try:
        if action == "sign":
            if not signing_key:
                return _followup_error(
                    "sign needs --key PATH or --sign-key PATH", as_json, 2
                )
            report = sign_pack(
                Path(raw_path).expanduser(),
                signing_key,
                trusted_keys=trusted_keys,
                replace=replace_signature,
            )
            if as_json:
                print(
                    json.dumps(
                        report.as_dict(),
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                print(
                    f"signed field pack: {report.path} · key {report.signature_key_id}"
                )
            return 0
        if action == "rollback":
            result = rollback_pack(
                Path(raw_path).expanduser(),
                trusted_keys=trusted_keys,
                require_signature=require_signature,
                generation=(
                    1
                    if getattr(args, "generation", 1) is None
                    else int(getattr(args, "generation", 1))
                ),
            )
            if as_json:
                print(
                    json.dumps(
                        result.as_dict(),
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                print(
                    f"rolled back field pack: {result.pack} · "
                    f"version {result.version} · platform {result.platform}"
                )
                print(f"  generation: {getattr(result, 'generation', 1)}")
                print(f"  restored from: {result.restored_from}")
                if result.failed_copy:
                    print(f"  failed copy kept at: {result.failed_copy}")
            return 0
        if action == "verify":
            report = verify_pack(
                Path(raw_path).expanduser(),
                platform=platform_value,
                trusted_keys=trusted_keys,
                require_signature=require_signature,
            )
            if as_json:
                print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(
                    f"field pack OK: {report.version} · platform {report.platform} · "
                    f"{report.files} file(s) · {report.bytes} bytes"
                )
                if report.signed:
                    print(
                        f"  signature: verified with key {report.signature_key_id}"
                    )
            return 0
        if action == "describe":
            description = describe_pack(
                Path(raw_path).expanduser(),
                verify=True,
                platform=platform_value,
                trusted_keys=trusted_keys,
                require_signature=require_signature,
            )
            if as_json:
                print(json.dumps(description, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"field pack: {description.get('path', '')}")
                print(
                    f"  version {description.get('version', '')} · platform {description.get('platform', '')} · "
                    f"{description.get('files', 0)} file(s) · {description.get('bytes', 0)} bytes"
                )
                print(
                    f"  runtime files: {description.get('runtime_files', 0)} · "
                    f"library files: {description.get('library_files', 0)}"
                )
                models = description.get("models") or []
                if models:
                    print("  models: " + ", ".join(str(item) for item in models))
            return 0
        if action == "list":
            items = list_packs(
                Path(raw_path).expanduser(), verify=bool(getattr(args, "verify", False))
            )
            if as_json:
                print(json.dumps(items, ensure_ascii=False, indent=2, sort_keys=True))
            elif not items:
                print(f"no field packs found in {Path(raw_path).expanduser()}")
            else:
                for item in items:
                    if item.get("valid"):
                        print(
                            f"  ok   {item.get('name', '')}  v{item.get('version', '')}  "
                            f"{item.get('platform', '')}  {item.get('files', 0)} file(s) · {item.get('bytes', 0)} bytes"
                        )
                    else:
                        print(f"  FAIL {item.get('name', '')}: {item.get('error', 'invalid pack')}")
            return 0
        if action == "install":
            app_arg = str(getattr(args, "app", "") or "").strip()
            if not app_arg:
                return _followup_error(
                    "install needs --app DIR for the target OffGrid app folder", as_json, 2
                )
            app_root = Path(app_arg).expanduser()
            install_workspace = workspace_path or app_root
            dry_run = bool(getattr(args, "dry_run", False))
            if not dry_run:
                locked_error = _locked_cli_refusal(
                    "field-pack install",
                    install_workspace,
                    as_json,
                    bool(getattr(args, "allow_locked", False)),
                )
                if locked_error is not None:
                    return locked_error
            if not dry_run and not getattr(args, "yes", False):
                if not sys.stdin.isatty():
                    return _followup_error(
                        "installing a field pack changes files; rerun with --yes (or add --dry-run to preview)",
                        as_json,
                        2,
                    )
                answer = input(f"  install field pack into {app_root}? [y/N] ").strip().lower()
                if answer not in ("y", "yes"):
                    print("not installed")
                    return 1
            backup_arg = str(getattr(args, "backup_dir", "") or "").strip()
            result = install_pack(
                Path(raw_path).expanduser(),
                app_root,
                workspace=install_workspace,
                library_dir=(str(getattr(args, "library_dir", "") or "").strip() or None),
                backup_dir=(Path(backup_arg).expanduser() if backup_arg else None),
                dry_run=dry_run,
                allow_platform_mismatch=bool(getattr(args, "allow_platform_mismatch", False)),
            )
            if as_json:
                print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
            elif result.dry_run:
                print(
                    f"dry run: would install {result.version} into {result.app_root} "
                    f"({result.files_written} file(s), {result.bytes_written} bytes)"
                )
            else:
                print(
                    f"installed field pack into {result.app_root}: {result.files_written} file(s), "
                    f"{result.bytes_written} bytes"
                )
                if result.backup_dir:
                    print(f"  old files backed up at: {result.backup_dir}")
                print("  user state (.offgrid) was not changed")
            return 0
    except (FieldPackError, OSError, ValueError) as exc:
        return _followup_error(str(exc), as_json, 1)
    return _followup_error(f"unknown field-pack action: {action}", as_json, 2)


def _read_command_backup_passphrase(args: argparse.Namespace, *, confirm: bool = False) -> str:
    file_arg = str(getattr(args, "passphrase_file", "") or "").strip()
    env_name = str(getattr(args, "passphrase_env", "") or "").strip()
    if file_arg:
        path = Path(file_arg).expanduser()
        if path.is_symlink() or not path.is_file():
            raise ValueError("passphrase file must be a regular file")
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"could not read passphrase file: {exc}") from None
        if len(data) > 4096:
            raise ValueError("passphrase file is too large")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("passphrase file must be UTF-8 text") from None
        lines = text.splitlines()
        if len(lines) != 1 or not lines[0]:
            raise ValueError("passphrase file must contain exactly one non-empty line")
        return lines[0]
    if env_name:
        value = os.environ.get(env_name, "")
        if not value:
            raise ValueError(f"environment variable {env_name} is empty or not set")
        return value
    if not sys.stdin.isatty():
        raise ValueError(
            "no passphrase: use --passphrase-file PATH or --passphrase-env NAME; "
            "a passphrase in an argument would leak into shell history"
        )
    value = getpass.getpass("passphrase: ")
    if confirm and getpass.getpass("again: ") != value:
        raise ValueError("passphrases did not match")
    if not value:
        raise ValueError("passphrase cannot be empty")
    return value


def cmd_command_backup(args: argparse.Namespace) -> int:
    from .command_backup import (
        BackupError,
        create_backup,
        inspect_backup,
        cleanup_drill_folders,
        preview_restore,
        restore_backup,
        restore_drill,
    )

    action = str(getattr(args, "action", "") or "").lower()
    as_json = bool(getattr(args, "json", False))
    raw_path = str(getattr(args, "path", "") or "").strip()
    if action == "cleanup-drills":
        temp_arg = str(getattr(args, "temp_root", "") or "").strip()
        ws_arg = str(getattr(args, "workspace", ".") or ".").strip() or "."
        try:
            report = cleanup_drill_folders(
                temp_root=(Path(temp_arg).expanduser() if temp_arg else None),
                max_age_days=int(getattr(args, "max_age_days", 7)),
                keep=int(getattr(args, "keep_drills", 3)),
                workspace_root=Path(ws_arg).expanduser(),
            )
        except (BackupError, OSError, ValueError) as exc:
            return _followup_error(str(exc), as_json, 1)
        if as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            if report.get("ok"):
                print(f"drill cleanup: {report.get('temp_root', '')}")
            else:
                print(f"drill cleanup failed: {report.get('temp_root', '')}")
            print(
                f"  removed {len(report.get('removed') or [])} folder(s) · "
                f"kept {len(report.get('kept') or [])} · "
                f"skipped {len(report.get('skipped') or [])} · "
                f"freed {report.get('freed_bytes', 0)} bytes"
            )
            for error in report.get("errors") or []:
                print(f"  error: {error}")
        return 0 if report.get("ok") else 1
    if not raw_path:
        return _followup_error(f"usage: offgrid command-backup {action} PATH", as_json, 2)
    backup_path = Path(raw_path).expanduser()
    workspace_path = Path(str(getattr(args, "workspace", ".") or ".")).expanduser()
    if action == "restore" and not getattr(args, "yes", False):
        return _followup_error(
            "restore changes workspace files; preview it first, then rerun with --yes",
            as_json,
            2,
        )
    if action in ("create", "restore"):
        locked_error = _locked_cli_refusal(
            "command-backup " + action,
            workspace_path,
            as_json,
            bool(getattr(args, "allow_locked", False)),
        )
        if locked_error is not None:
            return locked_error
    try:
        passphrase = _read_command_backup_passphrase(
            args, confirm=(action == "create")
        )
    except ValueError as exc:
        return _followup_error(str(exc), as_json, 2)
    try:
        if action == "create":
            output = create_backup(
                workspace_path,
                backup_path,
                passphrase,
                overwrite=bool(getattr(args, "overwrite", False)),
            )
            size = output.stat().st_size if output.is_file() else 0
            if as_json:
                print(
                    json.dumps(
                        {"ok": True, "action": "create", "path": str(output), "bytes": size},
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                print(f"backup created: {output} ({size} bytes)")
                print("  keep the passphrase separate from the backup file")
            return 0
        if action == "inspect":
            metadata = inspect_backup(backup_path, passphrase)
            if as_json:
                print(json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"backup verified: {backup_path}")
                print(f"  created: {metadata.get('created_at', '')}")
                print(
                    f"  files: {metadata.get('file_count', 0)} · bytes: {metadata.get('total_bytes', 0)}"
                )
                sections = metadata.get("sections") or {}
                if isinstance(sections, dict):
                    print(
                        "  sections: "
                        + ", ".join(f"{name}={count}" for name, count in sorted(sections.items()))
                    )
            return 0
        if action == "drill":
            report = restore_drill(
                backup_path,
                passphrase,
                keep=bool(getattr(args, "keep", False)),
                workspace_root=workspace_path,
            )
            if as_json:
                print(
                    json.dumps(
                        report,
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                if report.get("ok"):
                    print(f"restore drill passed: {backup_path}")
                else:
                    print(f"restore drill failed: {backup_path}")
                print(
                    f"  files: {report.get('files', 0)} · "
                    f"bytes: {report.get('bytes', 0)}"
                )
                checks = report.get("checks") or {}
                for name, check in checks.items():
                    if not (isinstance(check, dict) and check.get("ok")):
                        detail = (
                            check.get("detail")
                            if isinstance(check, dict)
                            else check
                        )
                        print(f"  failed {name}: {detail}")
                if report.get("kept") and report.get("temp_dir"):
                    print(
                        "  temporary copy kept at: "
                        + str(report.get("temp_dir"))
                        + " (remove it after inspection)"
                    )
            return 0 if report.get("ok") else 1
        if action == "preview":
            plan = preview_restore(
                backup_path,
                workspace_path,
                passphrase,
                replace=bool(getattr(args, "replace", False)),
            )
            if as_json:
                print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(
                    f"restore preview: {plan.get('files', 0)} file(s), "
                    f"{plan.get('total_bytes', 0)} bytes -> {plan.get('destination', workspace_path)}"
                )
                conflicts = list(plan.get("conflicts") or [])
                for conflict in conflicts[:20]:
                    print(f"  conflict: {conflict}")
                if len(conflicts) > 20:
                    print(f"  ... and {len(conflicts) - 20} more conflict(s)")
                if not plan.get("can_restore"):
                    print("  existing files conflict; rerun with --replace to allow replacing them")
                print("  no files were written")
            return 0
        if action == "restore":
            result = restore_backup(
                backup_path,
                workspace_path,
                passphrase,
                replace=bool(getattr(args, "replace", False)),
            )
            if as_json:
                print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(
                    f"restored {result.get('files', 0)} file(s) into {result.get('workspace', workspace_path)}: "
                    f"{result.get('state_files', 0)} state, {result.get('guide_files', 0)} guide, "
                    f"{result.get('project_files', 0)} project, {result.get('library_files', 0)} library"
                )
                if result.get("replaced"):
                    print(f"  replaced {result.get('replaced')} existing file(s)")
                print("  restart the Command Center or Studio to load the restored state")
            return 0
    except (BackupError, OSError) as exc:
        return _followup_error(str(exc), as_json, 1)
    return _followup_error(f"unknown backup action: {action}", as_json, 2)


def _runtime_cli_server_busy(workspace: Path) -> bool:
    """Return true when a local Studio, Control Center or model server answers."""
    from urllib.parse import urlsplit

    from .config import load_config
    from .easy import _probe

    endpoints: List[str] = []
    try:
        endpoints.extend(load_config(workspace).resolved_endpoints())
    except Exception:  # noqa: BLE001 - a broken config must not hide a server
        pass
    endpoints.extend(
        [
            "http://127.0.0.1:8080/v1",
            "http://127.0.0.1:8089/v1",
            "http://127.0.0.1:8090/v1",
            "http://127.0.0.1:8091/v1",
            "http://127.0.0.1:8092/v1",
        ]
    )
    seen = set()
    for endpoint in endpoints:
        if endpoint in seen:
            continue
        seen.add(endpoint)
        try:
            host = (urlsplit(endpoint).hostname or "").lower()
        except ValueError:
            continue
        if host not in ("127.0.0.1", "localhost", "::1"):
            continue
        if _probe(endpoint, timeout=0.5)[0]:
            return True
    for port in (8098, 8099):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            pass
    return False


def cmd_runtime(args: argparse.Namespace) -> int:
    from . import runtime_update

    as_json = bool(getattr(args, "json", False))
    action = str(getattr(args, "action", "status") or "status").lower()
    raw_kind = str(getattr(args, "kind", "") or "").strip()
    kind = raw_kind.lower() if action != "combined" else raw_kind
    candidate_arg = str(getattr(args, "candidate", "") or "").strip()
    root_arg = str(getattr(args, "root", "") or "").strip()
    workspace_path = Path(str(getattr(args, "workspace", ".") or ".")).expanduser()
    if not workspace_path.is_dir():
        return _followup_error(
            f"workspace does not exist: {workspace_path}", as_json, 2
        )
    root = Path(root_arg).expanduser() if root_arg else None
    if action not in ("combined",) and kind and kind not in runtime_update.KINDS:
        return _followup_error(
            "runtime kind must be 'python' or 'llama'", as_json, 2
        )
    if action in ("check", "install") and (not kind or not candidate_arg):
        return _followup_error(
            f"usage: offgrid runtime {action} KIND CANDIDATE [--root DIR]",
            as_json,
            2,
        )
    if action == "rollback" and not kind:
        return _followup_error(
            "usage: offgrid runtime rollback KIND [--root DIR]", as_json, 2
        )
    if action == "download":
        sha256_arg = str(getattr(args, "sha256", "") or "").strip()
        destination_arg = str(getattr(args, "destination", "") or "").strip()
        version_arg = str(getattr(args, "version", "") or "").strip()
        if (
            not kind
            or kind not in runtime_update.KINDS
            or not candidate_arg
            or not sha256_arg
            or not destination_arg
            or not version_arg
        ):
            return _followup_error(
                "usage: offgrid runtime download KIND URL --sha256 HEX --destination DIR --version VERSION [--archive-name NAME] [--platform KEY] [--apply] [--allow-downgrade] [--allow-prerelease] [--json]",
                as_json,
                2,
            )
    if action == "combined" and not kind:
        return _followup_error(
            "usage: offgrid runtime combined APP_CANDIDATE [--runtime KIND=CANDIDATE] [--apply] [--dry-run] [--root DIR]",
            as_json,
            2,
        )
    candidate = Path(candidate_arg).expanduser() if candidate_arg else None
    try:
        if action == "combined":
            app_candidate = Path(kind).expanduser()
            runtimes: Dict[str, Path] = {}
            for entry in getattr(args, "runtime", []) or []:
                text = str(entry or "").strip()
                if "=" not in text:
                    return _followup_error(
                        "--runtime must look like KIND=CANDIDATE", as_json, 2
                    )
                runtime_kind, runtime_path = text.split("=", 1)
                runtime_kind = runtime_kind.strip().lower()
                runtime_path = runtime_path.strip()
                if runtime_kind not in runtime_update.KINDS or not runtime_path:
                    return _followup_error(
                        "--runtime must look like KIND=CANDIDATE with KIND python or llama",
                        as_json,
                        2,
                    )
                if runtime_kind in runtimes:
                    return _followup_error(
                        f"--runtime repeats kind {runtime_kind}", as_json, 2
                    )
                runtimes[runtime_kind] = Path(runtime_path).expanduser()
            apply_flag = bool(getattr(args, "apply", False))
            dry_run_flag = bool(getattr(args, "dry_run", False))
            if apply_flag and dry_run_flag:
                return _followup_error(
                    "--apply and --dry-run cannot be combined", as_json, 2
                )
            dry_run = not apply_flag
            report = runtime_update.install_combined_update(
                root,
                app_candidate,
                runtimes=runtimes or None,
                workspace=workspace_path,
                dry_run=dry_run,
                allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
                allow_prerelease=bool(getattr(args, "allow_prerelease", False)),
                platform=(str(getattr(args, "platform", "") or "").strip() or None),
                server_checker=lambda _root: _runtime_cli_server_busy(workspace_path),
            )
            if as_json:
                print(
                    json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
                )
            elif dry_run:
                allowed = bool(report.get("allowed"))
                print(
                    "runtime combined: "
                    + ("allowed" if allowed else "blocked")
                    + " (dry run)"
                )
                print(f"  {report.get('reasons_summary') or ''}")
                if allowed and not report.get("noop"):
                    print("  dry run: pass --apply to update the app and runtimes")
            elif report.get("noop"):
                print("runtime combined: app and runtimes are already at this identity")
            else:
                print(
                    f"runtime combined: updated {report.get('root') or root or workspace_path}"
                )
                print(
                    "  identity before: "
                    + str(report.get("identity_before") or "(incomplete)")
                )
                print(
                    "  identity after: "
                    + str(report.get("identity_after") or "(incomplete)")
                )
            if dry_run:
                return 0 if report.get("allowed") or report.get("noop") else 1
            return 0
        if action == "download":
            report = runtime_update.download_runtime_candidate(
                kind,
                candidate_arg,
                Path(destination_arg).expanduser(),
                sha256_arg,
                version=version_arg,
                platform=(str(getattr(args, "platform", "") or "").strip() or None),
                archive_name=(
                    str(getattr(args, "archive_name", "") or "").strip() or None
                ),
                source_release=str(getattr(args, "release", "") or "").strip(),
                source_asset=str(getattr(args, "source_asset", "") or "").strip(),
                timeout=float(getattr(args, "timeout", 120.0)),
                apply=bool(getattr(args, "apply", False)),
                root=root,
                workspace=workspace_path,
                allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
                allow_prerelease=bool(getattr(args, "allow_prerelease", False)),
                server_checker=lambda _root: _runtime_cli_server_busy(workspace_path),
            )
            if as_json:
                print(
                    json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
                )
            else:
                print(
                    f"runtime download: {kind} {report.get('version') or version_arg} verified"
                )
                print(f"  candidate: {report.get('candidate') or destination_arg}")
                print(f"  sha256: {report.get('sha256') or sha256_arg}")
                installed = report.get("install") or {}
                if report.get("applied"):
                    print(
                        "  installed "
                        f"{installed.get('current_version') or version_arg} "
                        f"(previous: {installed.get('previous_version') or 'none'})"
                    )
                elif report.get("installed"):
                    print("  runtime already at this version; no change")
                else:
                    print("  downloaded only; pass --apply to install it")
            return 0
        if action == "status":
            report = runtime_update.runtime_status(
                root, workspace=workspace_path, kind=kind or None
            )
            if as_json:
                print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print(f"runtime status: {report['root']}")
                print(f"  platform: {report['platform']}")
                print(f"  identity: {report.get('identity_id') or '(incomplete)'}")
                for name, row in report["runtimes"].items():
                    current = row.get("current") or {}
                    print(f"  {name}: {current.get('summary') or 'unknown'}")
                    previous = row.get("previous")
                    if previous:
                        state = (
                            "rollback available"
                            if row.get("rollback_available")
                            else "rollback unavailable"
                        )
                        print(
                            f"    previous: {previous.get('summary') or 'unknown'} "
                            f"({state})"
                        )
                    failed = row.get("failed")
                    if failed:
                        print(f"    failed copy: {failed.get('summary') or 'unknown'}")
                transaction = report.get("transaction") or {}
                if transaction.get("journal_present"):
                    print(
                        "  warning: unresolved install transaction: "
                        + str(
                            transaction.get("status")
                            or transaction.get("error")
                            or "journal present"
                        )
                    )
                pending_swaps = report.get("pending_swaps") or []
                if pending_swaps:
                    print(
                        "  warning: interrupted runtime update pending recovery: "
                        + ", ".join(pending_swaps)
                    )
            health = runtime_update.runtime_health(report)
            return 1 if health.get("status") == "fail" else 0
        if action in ("check", "install"):
            assert candidate is not None
            plan = runtime_update.plan_runtime_update(
                root,
                kind,
                candidate,
                workspace=workspace_path,
                allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
                allow_prerelease=bool(getattr(args, "allow_prerelease", False)),
                server_checker=lambda _root: _runtime_cli_server_busy(workspace_path),
            )
            if action == "check" or not bool(getattr(args, "apply", False)):
                if as_json:
                    print(
                        json.dumps(
                            plan, ensure_ascii=False, indent=2, sort_keys=True
                        )
                    )
                else:
                    print(f"runtime {action}: {plan.get('decision')} for {kind}")
                    print(f"  candidate: {plan.get('candidate')}")
                    print(f"  {plan.get('reasons_summary')}")
                    if action == "install" and plan.get("allowed") and not plan.get("noop"):
                        print("  dry run: pass --apply to replace the runtime")
                return 0 if plan.get("allowed") else 1
            result = runtime_update.install_runtime_tree(
                root,
                kind,
                candidate,
                workspace=workspace_path,
                allow_downgrade=bool(getattr(args, "allow_downgrade", False)),
                allow_prerelease=bool(getattr(args, "allow_prerelease", False)),
                server_checker=lambda _root: _runtime_cli_server_busy(workspace_path),
            )
            if as_json:
                print(
                    json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
                )
            elif result.get("noop"):
                current = result.get("current") or {}
                print(
                    f"runtime install: {kind} is already "
                    f"{current.get('summary') or 'installed'}"
                )
            else:
                print(
                    f"runtime install: {kind} {result.get('current_version') or ''} "
                    f"installed (previous: {result.get('previous_version') or 'none'})"
                )
                if result.get("cleanup_warning"):
                    print("  warning: " + str(result["cleanup_warning"]))
            return 0
        assert kind
        result = runtime_update.rollback_runtime(
            root,
            kind,
            workspace=workspace_path,
            server_checker=lambda _root: _runtime_cli_server_busy(workspace_path),
        )
        if as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(
                f"runtime rollback: {kind} "
                f"{result.get('restored_version') or ''} restored"
            )
            if result.get("failed_copy"):
                print(f"  failed copy kept: {result['failed_copy']}")
        return 0
    except runtime_update.RuntimeUpdateError as exc:
        if as_json:
            payload: Dict[str, Any] = {
                "ok": False,
                "error": str(exc),
                "code": exc.code,
            }
            if exc.report:
                payload["report"] = exc.report
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"OffGrid: {exc}", file=sys.stderr)
        return 1


def cmd_whats_new(args: argparse.Namespace) -> int:
    from .whats_new import recent_changes

    as_json = bool(getattr(args, "json", False))
    root_arg = str(getattr(args, "root", "") or "").strip()
    version_arg = str(getattr(args, "version", "") or "").strip() or None
    limit = int(getattr(args, "limit", 3))
    report = recent_changes(
        Path(root_arg).expanduser() if root_arg else None,
        version=version_arg,
        limit=limit,
    )
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    elif report.get("ok"):
        text = str(report.get("text") or "").rstrip()
        if text:
            print(text)
    else:
        print(
            f"OffGrid: {report.get('error') or 'the changelog could not be read'}",
            file=sys.stderr,
        )
    return 0 if report.get("ok") else 1


def cmd_safety_eval(args: argparse.Namespace) -> int:
    from . import safety_suite

    argv: List[str] = []
    if getattr(args, "json", False):
        argv.append("--json")
    endpoint = str(getattr(args, "endpoint", "") or "").strip()
    if endpoint:
        argv.extend(["--endpoint", endpoint])
    model = str(getattr(args, "model", "") or "").strip()
    if model:
        argv.extend(["--model", model])
    return safety_suite.main(argv)


def _parse_trust_keys(values: Any) -> Dict[str, str]:
    trust_keys: Dict[str, str] = {}
    for item in values or []:
        text = str(item or "").strip()
        if "=" not in text:
            raise ValueError("trust key must look like KEY_ID=PUBLIC_KEY_HEX")
        key_id, public = text.split("=", 1)
        key_id = key_id.strip()
        public = public.strip().lower()
        if not key_id or len(public) != 64 or any(ch not in "0123456789abcdef" for ch in public):
            raise ValueError("trust key id must be non-empty and the public key must be 64 hex characters")
        trust_keys[key_id] = public
    return trust_keys


def cmd_data_safety(args: Any) -> int:
    from . import data_safety

    _config, _ui, workspace = prepare(args)
    action = args.action
    target = str(getattr(args, "path", "") or "").strip()
    try:
        if action in ("backup", "drill"):
            if not target:
                if action == "backup":
                    print("Give a backup file: offgrid data-safety backup BACKUP --passphrase-file FILE")
                else:
                    print("Give a backup file: offgrid data-safety drill BACKUP --passphrase-file FILE")
                return 2
            if action == "backup" and bool(getattr(args, "keep", False)):
                print("--keep is only for data-safety drill, not backup.")
                return 2
            passphrase = _read_command_backup_passphrase(
                args, confirm=(action == "backup")
            )
            if action == "backup":
                verdict = data_safety.create_safe_backup(
                    workspace.root, target, passphrase, overwrite=bool(args.overwrite)
                )
            else:
                verdict = data_safety.run_drill(
                    target, passphrase, keep=bool(args.keep)
                )
        else:
            if not target:
                print("Give a pack path: offgrid data-safety pack PACK")
                return 2
            trust_keys = _parse_trust_keys(getattr(args, "trust_key", []))
            verdict = data_safety.check_pack(
                target,
                trusted_keys=trust_keys,
                require_signature=bool(getattr(args, "require_signature", False)),
            )
    except (ValueError, OSError) as exc:
        print(f"Could not check safety: {exc}")
        return 2
    if getattr(args, "json", False):
        print(json.dumps(verdict, indent=2))
    else:
        for line in data_safety.format_verdict(verdict):
            print(line)
    return 0 if verdict.get("verdict") == "safe" else 1


def cmd_power_plan(args: Any) -> int:
    from . import power_planner

    try:
        loads = [power_planner.parse_load(item) for item in (args.load or [])]
        plan = power_planner.plan_power(
            panels_w=args.panel_w,
            panel_count=args.panels,
            sun_hours=args.sun_hours,
            battery_wh=args.battery_wh,
            battery_ah=args.battery_ah,
            battery_v=args.battery_v,
            dod_pct=args.dod,
            system_loss_pct=args.loss,
            loads=loads,
        )
    except power_planner.PowerPlanError as exc:
        print(f"Power plan needs a fix: {exc}")
        return 2
    if getattr(args, "json", False):
        print(json.dumps(plan, indent=2))
    else:
        for line in power_planner.format_plan(plan):
            print(line)
    return 0


def cmd_meshtastic(args: Any) -> int:
    from . import meshtastic as mesh

    _config, _ui, workspace = prepare(args)
    action = args.action
    try:
        if action == "status":
            data = mesh.bridge_status(workspace.root)
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                for line in mesh.format_status(data):
                    print(line)
            return 0
        if action == "setup-channel":
            channel_name = str(args.channel_name or "").strip()
            is_public = channel_name.lower() == mesh.PUBLIC_CHANNEL.lower()
            key_file = str(getattr(args, "key_file", "") or "").strip()
            key_text = ""
            if not is_public:
                if not key_file:
                    print("Give a private key file: offgrid meshtastic setup-channel --channel-name NAME --key-file PATH")
                    return 2
                key_path = Path(key_file).expanduser()
                if key_path.is_symlink() or not key_path.is_file():
                    print("The key file must be a regular private file, not a folder or shortcut.")
                    return 2
                try:
                    key_text = key_path.read_text(encoding="utf-8").strip()
                except OSError as exc:
                    print(f"Meshtastic alert bridge: could not read the key file: {exc}")
                    return 1
            elif not bool(getattr(args, "public_longfast", False)):
                # Let validate_channel produce its explicit refusal message.
                key_text = ""
            data = mesh.save_channel(
                workspace.root,
                channel_name,
                key_text,
                allow_public=bool(getattr(args, "public_longfast", False)),
            )
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                public = bool(data.get("public"))
                print(f"Alert channel saved ({'PUBLIC' if public else 'private, local'}): {data['name']}")
                print(f"  Public LongFast allowed: {'yes (bonus only)' if public else 'no'}")
                if data.get("warning"):
                    print(f"  WARNING: {data['warning']}")
                if not public:
                    print("  The channel key is not shown. Keep the key file private.")
                else:
                    print("  This is a public channel. Anyone nearby with Meshtastic can read these alerts.")
            return 0
        hub_state = None
        hub_token = ""
        if getattr(args, "from_hub", False):
            token_env = str(getattr(args, "hub_token_env", "") or "").strip()
            hub_token = os.environ.get(token_env, "") if token_env else ""
            hub_url = str(getattr(args, "hub_url", "") or "").strip() or "http://127.0.0.1:8787"
            hub_state = mesh.read_hub_state(hub_url, token=hub_token)
        raw_message = str(getattr(args, "message", "") or "") or None
        result = mesh.send_alert(
            workspace.root,
            text=raw_message,
            hub_state=hub_state,
            gateway=str(getattr(args, "gateway", "") or ""),
            send=(action == "send"),
        )
    except mesh.MeshtasticError as exc:
        print(f"Meshtastic alert bridge: {exc}")
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2))
    else:
        for line in mesh.format_alert_result(result):
            print(line)
    return 0


def cmd_teach(args: Any) -> int:
    from . import teach

    _config, _ui, workspace = prepare(args)
    action = args.action
    try:
        if action == "topics":
            topics = teach.list_topics(domain=args.domain)
            if args.json:
                print(json.dumps(topics, indent=2))
            else:
                for item in topics:
                    print(f"{item['id']}  ({item['domain']}, {item['estimated_minutes']} min)  {item['title']}")
            return 0
        if action == "plan":
            ids = list(args.topic or []) + list(args.args or [])
            plan = teach.build_lesson_plan(ids, class_name=args.class_name, experience=args.experience)
            if args.json:
                print(json.dumps(plan, indent=2))
            else:
                for line in teach.format_lesson_plan(plan):
                    print(line)
            return 0
        if action == "handout":
            topic = (args.args[0] if args.args else (args.topic[0] if args.topic else ""))
            if not topic:
                print("Give a topic id: offgrid teach handout TOPIC [--format html] [--output PATH]")
                return 2
            handout = teach.build_handout(topic, experience=args.experience)
            text = handout["html"] if args.format == "html" else handout["markdown"]
            if args.output:
                output = Path(args.output).expanduser()
                if output.exists():
                    print(f"Output already exists: {output}. Choose a new file name.")
                    return 2
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(text, encoding="utf-8")
                print(f"Handout written: {output}")
                print("  Source: OffGrid Learning Center (read-only). Print from any browser or Markdown viewer.")
            else:
                print(text, end="")
            return 0
        if action == "class-create":
            name = " ".join(args.args) or args.class_name
            data = teach.create_class(workspace.root, name)
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                print(f"Class created locally: {data['class_name']}")
                print("  Progress is stored only on this computer under .offgrid/teach/classes.")
            return 0
        if action == "progress":
            if len(args.args) < 3:
                print("Usage: offgrid teach progress CLASS STUDENT TOPIC --status practicing [--note TEXT]")
                return 2
            class_name, student, topic_id = args.args[0], args.args[1], args.args[2]
            if not args.status:
                print("Give --status: not_started, practicing, or confident")
                return 2
            data = teach.record_progress(
                workspace.root, class_name, student, topic_id, args.status, note=args.note
            )
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                print(f"Saved: {data['student']} - {data['topic_title']}: {data['status'].replace('_', ' ')}")
            return 0
        if action == "class-show":
            name = " ".join(args.args) or args.class_name
            summary = teach.class_summary(workspace.root, name)
            if args.json:
                print(json.dumps(summary, indent=2))
            else:
                for line in teach.format_class_summary(summary):
                    print(line)
            return 0
    except (teach.TeachError, OSError) as exc:
        print(f"Teach mode: {exc}")
        return 2
    return 2


def cmd_content_pack(args: Any) -> int:
    from . import content_packs, field_pack

    _config, _ui, workspace = prepare(args)
    action = args.action
    try:
        if action == "list":
            rows = content_packs.list_content_packs()
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    print(f"{row['topic']}: {row['title']} ({len(row['topics'])} lessons)")
            return 0
        if action == "build":
            if len(args.args) < 2:
                print("Usage: offgrid content-pack build TOPIC OUTPUT [--sign-key PATH]")
                return 2
            topic, output = args.args[0], args.args[1]
            result = content_packs.build_content_pack(
                topic,
                output,
                workspace=workspace.root,
                signing_key=(args.sign_key or None),
                version=(args.version or None),
                force=bool(args.force),
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                for line in content_packs.format_build_result(result):
                    print(line)
            return 0
        if action == "verify":
            if not args.args:
                print("Usage: offgrid content-pack verify PACK [--require-signature] [--trust-key ID=HEX]")
                return 2
            trust_keys = _parse_trust_keys(getattr(args, "trust_key", []))
            report = content_packs.verify_content_pack(
                args.args[0],
                trusted_keys=trust_keys,
                require_signature=bool(args.require_signature),
            )
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(f"Pack verified: {report.get('path', '')}")
                print(f"  Version: {report.get('version', '')}  Files: {report.get('files', 0)}  Bytes: {report.get('bytes', 0)}")
                status = report.get('signature_status', 'unsigned')
                print(f"  Signature: {status}")
                if report.get('signature_key_id'):
                    print(f"  Signing key: {report['signature_key_id']}")
                if status != 'trusted':
                    print("  Note: files are intact, but the pack is not signed by a key trusted on this machine.")
            return 0
    except (content_packs.ContentPackError, field_pack.FieldPackError, ValueError, OSError) as exc:
        print(f"Content pack: {exc}")
        return 1
    return 2


def cmd_security_report(args: Any) -> int:
    from . import security_report

    config, _ui, workspace = prepare(args)
    report = security_report.build_report(config, workspace.root)
    if getattr(args, "json", False):
        text = json.dumps(report, indent=2) + "\n"
    else:
        text = "\n".join(security_report.format_report(report)) + "\n"
    output = str(getattr(args, "output", "") or "").strip()
    if output:
        path = Path(output).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"Security report saved: {path}")
        if report.get("mismatches"):
            print("WARNING: a code self-check failed. Read the report before relying on it.")
            return 1
        return 0
    print(text, end="")
    return 1 if report.get("mismatches") else 0


def cmd_demo_mode(args: Any) -> int:
    from . import demo_mode

    _config, _ui, workspace = prepare(args)
    if getattr(args, "tour", False):
        for line in demo_mode.format_tour(workspace.root, port=args.port):
            print(line)
        return 0
    if getattr(args, "json", False):
        print(json.dumps(demo_mode.demo_instructions(workspace.root, port=args.port), indent=2))
        return 0
    return demo_mode.run_demo_mode(
        workspace.root,
        port=args.port,
        open_browser=not bool(getattr(args, "no_open", False)),
    )


def cmd_update(args: Any) -> int:
    from . import safe_update, update_manager

    action = str(getattr(args, "action", "") or "").strip()
    pack_text = str(getattr(args, "pack", "") or "").strip()
    # With no pack path, check and download, or apply and rollback with release
    # flags, use the low-bandwidth release manager. A pack path uses the field
    # update pack check, apply, and rollback path.
    release_manager_mode = bool(
        pack_text == ""
        and (
            action in ("check", "download")
            or getattr(args, "install_dir", "")
            or getattr(args, "trust_key", [])
            or getattr(args, "offline", False)
            or (
                action in ("apply", "rollback")
                and str(getattr(args, "source", "") or "").strip()
            )
        )
    )
    if not release_manager_mode:
        return safe_update.handle_cli(args)
    if action not in ("check", "download", "apply", "rollback"):
        print(
            "Give an action: offgrid update check|download|apply|rollback"
            " (or give an update pack: offgrid update check PACK)"
        )
        return 2
    _config, _ui, workspace = prepare(args)
    try:
        trust_keys = _parse_trust_keys(getattr(args, "trust_key", [])) or None
        if action == "check":
            result = update_manager.check_for_update(
                workspace.root,
                source=str(getattr(args, "source", "") or ""),
                offline=bool(getattr(args, "offline", False)),
                public_keys=trust_keys,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                for line in update_manager.format_check(result):
                    print(line)
            return 0 if result.get("ok") else 1
        if action == "download":
            result = update_manager.download_update(
                workspace.root,
                source=str(getattr(args, "source", "") or ""),
                public_keys=trust_keys,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                for line in update_manager.format_action(result):
                    print(line)
            return 0
        install_dir = str(getattr(args, "install_dir", "") or "").strip()
        if not install_dir:
            print(
                "Give the app folder: offgrid update %s --install-dir APP_FOLDER"
                % (action or "apply")
            )
            return 2
        if action == "apply":
            result = update_manager.apply_update(
                workspace.root, install_dir, public_keys=trust_keys
            )
        else:
            result = update_manager.rollback_update(workspace.root, install_dir)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            for line in update_manager.format_action(result):
                print(line)
        return 0
    except update_manager.UpdateError as exc:
        print(f"Update: {exc}")
        return 1


def cmd_health(args: Any) -> int:
    from . import field_health, health_dashboard

    action = str(getattr(args, "action", "") or "").strip()
    # Plain health, check, and record-tests run the 0-100 field score. Hub
    # flags select the one-screen dashboard.
    one_screen_flags = bool(
        getattr(args, "hub_url", "")
        or getattr(args, "auto_hub", False)
        or getattr(args, "hub_token_env", "")
        or getattr(args, "gateway", "")
    )
    if action == "record-tests" or not one_screen_flags:
        return field_health.handle_cli(args)
    config, _ui, workspace = prepare(args)
    token_env = str(getattr(args, "hub_token_env", "") or "").strip()
    hub_token = os.environ.get(token_env, "") if token_env else ""
    report = health_dashboard.build_health_report(
        config,
        workspace.root,
        hub_url=str(getattr(args, "hub_url", "") or ""),
        hub_token=hub_token,
        gateway=str(getattr(args, "gateway", "") or ""),
        auto_hub=bool(getattr(args, "auto_hub", False)),
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for line in health_dashboard.format_health_report(report):
            print(line)
    return 1 if report.get("overall") == "red" else 0


def cmd_explain(args: Any) -> int:
    from . import explainer, meshtastic

    _config, _ui, workspace = prepare(args)
    records_limit = int(getattr(args, "records", 0) or 0)
    alert_key = str(getattr(args, "alert", "") or "").strip()
    hub_url = str(getattr(args, "hub_url", "") or "").strip()
    token_env = str(getattr(args, "hub_token_env", "") or "").strip()
    hub_token = os.environ.get(token_env, "") if token_env else ""
    explanations: List[Dict[str, Any]] = []
    source = "hub"
    if alert_key:
        explanations = [
            explainer.explain_alert(
                {"key": alert_key, "title": alert_key, "severity": "warning"}
            )
        ]
        source = "manual"
    elif not records_limit or hub_url:
        url = hub_url or health_dashboard_default_hub()
        try:
            state = meshtastic.read_hub_state(url, token=hub_token)
        except meshtastic.MeshtasticError as exc:
            print(f"Explain: could not read the RV Hub: {exc}")
            print("  Use --alert KEY to explain one rule, or --records N to read the local record.")
            return 1
        explanations = explainer.explain_hub_state(state)
        if not explanations and not records_limit:
            print("No active alerts to explain. The hub reported no alerts.")
            return 0
        if state.get("simulated") is True:
            print("Note: these alerts come from the SIMULATED hub. They are fake teaching data, not real sensor alerts.")
    record_result = None
    if explanations and getattr(args, "record", False):
        record_result = explainer.record_explanations(workspace.root, explanations, source=source)
    if args.json:
        payload: Dict[str, Any] = {"explanations": explanations}
        if record_result is not None:
            payload["record"] = record_result
        if records_limit:
            payload["records"] = explainer.recent_records(workspace.root, records_limit)
        print(json.dumps(payload, indent=2))
        return 0
    for index, item in enumerate(explanations):
        if index:
            print()
        for line in explainer.format_explanation(item):
            print(line)
    if record_result is not None:
        if record_result.get("ok"):
            print(f"\nSaved to the local explainer record: {record_result['path']}")
        else:
            print(f"\nCould not save the explainer record: {record_result.get('error', 'unknown error')}")
            return 1
    if records_limit:
        print()
        for line in explainer.format_records(explainer.recent_records(workspace.root, records_limit)):
            print(line)
    return 0


def health_dashboard_default_hub() -> str:
    from .health_dashboard import DEFAULT_HUB_URL

    return DEFAULT_HUB_URL


def cmd_sensor_wiring(args: Any) -> int:
    from . import meshtastic, sensor_wiring

    _config, _ui, workspace = prepare(args)
    try:
        if args.action == "guide":
            guide = sensor_wiring.get_guide(args.sensor)
            if args.json:
                print(json.dumps(guide, indent=2))
            else:
                for line in sensor_wiring.format_guide(guide):
                    print(line)
            return 0
        hub_url = str(getattr(args, "hub_url", "") or "").strip()
        if not hub_url:
            print("No reading was checked. Give --hub-url http://127.0.0.1:8787 to check a real reading. Here is the wiring guide:")
            for line in sensor_wiring.format_guide(sensor_wiring.get_guide(args.sensor)):
                print(line)
            return 2
        token_env = str(getattr(args, "hub_token_env", "") or "").strip()
        token = os.environ.get(token_env, "") if token_env else ""
        state = meshtastic.read_hub_state(hub_url, token=token)
        result = sensor_wiring.check_sensor_reading(
            args.sensor, state, scenario=str(getattr(args, "scenario", "typical-day") or "typical-day")
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            for line in sensor_wiring.format_check(result):
                print(line)
        return 0 if result.get("ok") else 1
    except (sensor_wiring.SensorWiringError, meshtastic.MeshtasticError) as exc:
        print(f"Sensor wiring: {exc}")
        return 1


def cmd_map_pack(args: Any) -> int:
    from . import map_packs

    _config, _ui, workspace = prepare(args)
    try:
        trust_keys = _parse_trust_keys(getattr(args, "trust_key", [])) or None
        if args.action == "list":
            report = map_packs.list_map_packs(workspace.root)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for line in map_packs.format_list(report):
                    print(line)
            return 0
        if args.action == "fetch":
            if not args.args:
                print("Usage: offgrid map-pack fetch SOURCE_HTTPS_URL_OR_FILE [--require-signature --trust-key ID=HEX]")
                return 2
            report = map_packs.fetch_map_pack(
                workspace.root,
                args.args[0],
                trusted_keys=trust_keys,
                require_signature=bool(args.require_signature),
                expected_sha256=str(getattr(args, "sha256", "") or ""),
            )
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for line in map_packs.format_fetch(report):
                    print(line)
            return 0
        if args.action == "verify":
            if not args.args:
                print("Usage: offgrid map-pack verify PACK [--require-signature --trust-key ID=HEX]")
                return 2
            report = map_packs.verify_map_pack(
                args.args[0], trusted_keys=trust_keys, require_signature=bool(args.require_signature)
            )
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for line in map_packs.format_verify(report):
                    print(line)
            return 0
    except map_packs.MapPackError as exc:
        print(f"Map pack: {exc}")
        return 1
    return 2


def cmd_alerts(args: Any) -> int:
    from . import alert_routing

    _config, _ui, workspace = prepare(args)
    try:
        action = args.action
        if action == "summary":
            config = alert_routing.load_config(workspace.root)
            if args.json:
                print(json.dumps({"config": config, "summary": alert_routing.describe_routes(config)}, indent=2))
            else:
                for line in alert_routing.describe_routes(config):
                    print(line)
            return 0
        if action == "add-recipient":
            if not args.args:
                print("Usage: offgrid alerts add-recipient NAME --channels in_app,meshtastic --min-severity warning")
                return 2
            channels = [item.strip() for item in str(args.channels or "in_app").split(",") if item.strip()]
            config = alert_routing.add_recipient(
                workspace.root, args.args[0], channels, min_severity=args.min_severity
            )
            if args.json:
                print(json.dumps({"config": config, "summary": alert_routing.describe_routes(config)}, indent=2))
            else:
                print("Recipient saved locally.")
                for line in alert_routing.describe_routes(config):
                    print(line)
            return 0
        if action == "quiet-hours":
            config = alert_routing.configure_quiet_hours(
                workspace.root, start=args.start, end=args.end, enabled=True
            )
            if args.json:
                print(json.dumps({"config": config, "summary": alert_routing.describe_routes(config)}, indent=2))
            else:
                print(f"Quiet hours set: {config['quiet_hours']['start']} to {config['quiet_hours']['end']}.")
                print("Critical alerts are never suppressed by quiet hours. Safety alerts are never held back either.")
                print("OffGrid records and prints this plan locally; it does not send messages itself.")
            return 0
        if action in ("route", "record"):
            key = str(args.alert_key or (args.args[0] if args.args else "")).strip()
            if not key:
                print("Give an alert key: --alert-key battery-low")
                return 2
            alert = {"key": key, "severity": args.severity, "title": key}
            if action == "route":
                config = alert_routing.load_config(workspace.root)
                plan = alert_routing.route_alert(alert, config)
            else:
                plan = alert_routing.record_alert(workspace.root, alert)
            if args.json:
                print(json.dumps(plan, indent=2))
            else:
                if plan.get("id"):
                    print(f"Recorded alert id: {plan['id']}")
                for line in alert_routing.format_plan(plan):
                    print(line)
            return 0
        if action == "ack":
            alert_id = args.args[0] if args.args else ""
            member = str(args.member or (args.args[1] if len(args.args) > 1 else "")).strip()
            if not alert_id or not member:
                print("Usage: offgrid alerts ack ALERT_ID --member NAME")
                return 2
            entry = alert_routing.acknowledge_alert(workspace.root, alert_id, member)
            if args.json:
                print(json.dumps(entry, indent=2))
            else:
                print(f"Acknowledged {entry['title']} by {entry['acknowledged_by']} at {entry['acknowledged_at']}.")
            return 0
        if action == "escalations":
            rows = alert_routing.escalation_status(workspace.root)
            if args.json:
                print(json.dumps(rows, indent=2))
            elif not rows:
                print("No unacknowledged alerts need escalation right now.")
            else:
                for row in rows:
                    print(f"Escalate {row['title']} [{row['severity']}]: unacknowledged for {row['elapsed_minutes']} min (rule {row['escalation_minutes']} min). {row['next_step']}")
            return 0
    except alert_routing.AlertRoutingError as exc:
        print(f"Alert routing: {exc}")
        return 2
    return 2


def cmd_export(args: Any) -> int:
    from . import data_export

    config, _ui, workspace = prepare(args)
    try:
        if getattr(args, "verify", ""):
            report = data_export.verify_export(args.verify)
            if args.json:
                print(json.dumps(report, indent=2))
            elif report["ok"]:
                print(f"Export verified: {report['checked']} file(s) match the manifest in {report['export_dir']}")
            else:
                print(f"Export NOT verified: {len(report['missing'])} missing, {len(report['mismatched'])} changed")
            return 0 if report["ok"] else 1
        result = data_export.export_user_data(
            workspace.root,
            config,
            output_dir=(args.output or None),
            rv_hub_data=(args.rv_hub_data or None),
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            for line in data_export.format_export(result):
                print(line)
            for warning in result.get("warnings") or []:
                print(f"  Note: {warning}")
        return 0
    except data_export.ExportError as exc:
        print(f"Export: {exc}")
        return 1


def cmd_accessibility(args: Any) -> int:
    from . import accessibility_check

    _config, _ui, workspace = prepare(args)
    root = Path(workspace.root)
    if not (root / "rv-hub" / "index.html").is_file():
        root = Path(__file__).resolve().parent.parent
    report = accessibility_check.audit_accessibility(root)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for line in accessibility_check.format_audit(report):
            print(line)
    return 0 if report.get("ok") else 1


def cmd_hub_sync(args: Any) -> int:
    from . import hub_sync

    _config, _ui, workspace = prepare(args)
    action = args.action
    try:
        if action == "info":
            info = hub_sync.pairing_info(workspace.root, address=args.address, port=args.port)
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                print(f"Hub sync pairing code: {info['code']}")
                print(f"  This hub: {info['name']} ({info['hub_id']})")
                print(f"  On the other hub run: offgrid hub-sync join {info['url']} {info['code']}")
                print("  " + info["note"])
                print("  Then approve on this hub: offgrid hub-sync requests ; offgrid hub-sync approve REQUEST_ID")
                print("  Shared: alerts and a small status snapshot only. Not shared: notes, chats, settings, files, camera, keys.")
            return 0
        if action == "requests":
            rows = hub_sync.list_pairing_requests(workspace.root)
            if args.json:
                print(json.dumps(rows, indent=2))
            elif not rows:
                print("No pairing requests are waiting for approval.")
            else:
                for row in rows:
                    print(
                        f"Request {row['request_id']}: {row['name']} ({row['hub_id']}) from {row['peer_host']} "
                        f"at {row['requested_at']}"
                    )
                print("Approve with: offgrid hub-sync approve REQUEST_ID ; deny with: offgrid hub-sync deny REQUEST_ID")
            return 0
        if action in ("approve", "deny"):
            if not args.args:
                print(f"Usage: offgrid hub-sync {action} REQUEST_ID")
                return 2
            result = hub_sync.approve_pairing(workspace.root, args.args[0], approve=(action == "approve"))
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(result["message"])
            return 0
        if action == "rotate-code":
            result = hub_sync.rotate_pairing_code(workspace.root)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"New pairing code: {result['code']}")
                print(result["message"])
            return 0
        if action == "serve":
            ident = hub_sync.identity(workspace.root)
            if args.name:
                ident = {**ident, "name": str(args.name).strip()[:80] or ident["name"]}
                (Path(workspace.root) / ".offgrid" / "hub-sync").mkdir(parents=True, exist_ok=True)
                hub_sync._write_private_json(Path(workspace.root) / ".offgrid" / "hub-sync" / "identity.json", ident)
            handle = hub_sync.start_sync_server(
                workspace.root,
                bind_host=args.bind,
                port=args.port,
                cert_address=(args.address if args.address else None),
                name=args.name or None,
            )
            info = hub_sync.pairing_info(workspace.root, address=args.address, port=handle["port"])
            print(f"Hub sync listening on {handle['url']} (local network only, TLS)")
            print(f"Pairing code shown on this screen: {info['code']}")
            print("Pairing needs local approval: offgrid hub-sync requests then offgrid hub-sync approve REQUEST_ID")
            print("Shared: alerts and a small status snapshot only. Press Ctrl+C to stop.")
            try:
                import time

                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            finally:
                hub_sync.stop_sync_server(handle)
                print("Hub sync stopped.")
            return 0
        if action == "join":
            if len(args.args) < 2:
                print("Usage: offgrid hub-sync join https://PEER_IP:8792 CODE")
                return 2
            def _pending(info_row: Dict[str, Any]) -> None:
                if not args.json:
                    print(f"Pairing request {info_row['request_id']} sent. On the serving hub run: offgrid hub-sync approve {info_row['request_id']}")
                    print("Waiting for local approval on the serving hub...")

            peer = hub_sync.join_hub(workspace.root, args.args[0], args.args[1], name=args.name, on_pending=_pending)
            if args.json:
                print(json.dumps(peer, indent=2))
            else:
                print(f"Paired with {peer['name']} at {peer['url']} using the random code shown on its screen and local approval.")
                print("  Traffic uses TLS and pins the peer certificate fingerprint.")
                print("  Shared: alerts and a small status snapshot only. Not shared: notes, chats, settings, files, camera, keys.")
            return 0
        if action in ("unpair", "revoke"):
            if not args.args:
                print(f"Usage: offgrid hub-sync {action} PEER_ID_OR_NAME")
                return 2
            if action == "unpair":
                result = hub_sync.unpair_hub(workspace.root, args.args[0])
            else:
                result = hub_sync.revoke_peer(workspace.root, args.args[0])
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(result["message"])
                if result.get("warning"):
                    print("  " + result["warning"])
            return 0
        if action == "peers":
            peers = hub_sync.list_peers(workspace.root)
            if args.json:
                print(json.dumps(peers, indent=2))
            elif not peers:
                print("No paired hubs yet. On this hub run: offgrid hub-sync info")
            else:
                for peer in peers:
                    print(f"{peer['peer_id']}  {peer['name']} at {peer['url']} (paired {peer['paired_at']}, certificate pinned: {bool(peer['cert_sha256'])})")
            return 0
        if action == "status":
            token_env = str(getattr(args, "hub_token_env", "") or "").strip()
            token = os.environ.get(token_env, "") if token_env else ""
            report = hub_sync.combined_status(workspace.root, hub_url=args.hub_url, hub_token=token)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for line in hub_sync.format_status(report):
                    print(line)
            return 0
    except hub_sync.SyncError as exc:
        print(f"Hub sync: {exc}")
        return 1
    return 2


def cmd_maintenance(args: Any) -> int:
    from . import maintenance_reminders

    _config, _ui, workspace = prepare(args)
    try:
        action = args.action
        if action == "status":
            report = maintenance_reminders.status(workspace.root)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for line in maintenance_reminders.format_status(report):
                    print(line)
            return 0
        if action == "done":
            if not args.task:
                print("Usage: offgrid maintenance done TASK [--note TEXT]")
                return 2
            result = maintenance_reminders.mark_done(workspace.root, args.task, note=args.note)
        elif action == "snooze":
            if not args.task:
                print("Usage: offgrid maintenance snooze TASK [--days 7]")
                return 2
            result = maintenance_reminders.snooze(workspace.root, args.task, days=args.days)
        else:
            rows = maintenance_reminders.history(workspace.root, limit=args.limit)
            if args.json:
                print(json.dumps(rows, indent=2))
            elif not rows:
                print("No maintenance completions recorded yet.")
            else:
                for row in rows:
                    print(f"{row['done_at']}  {row['title']}" + (f" - {row['note']}" if row.get("note") else ""))
            return 0
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(result["message"])
        return 0
    except maintenance_reminders.MaintenanceError as exc:
        print(f"Maintenance: {exc}")
        return 2
def cmd_digest(args: argparse.Namespace) -> int:
    from . import field_digest

    return field_digest.handle_cli(args)


def cmd_guardian(args: argparse.Namespace) -> int:
    from . import field_guardian

    return field_guardian.handle_cli(args)


def cmd_power(args: argparse.Namespace) -> int:
    from . import field_power

    return field_power.handle_cli(args)


def cmd_voice(args: argparse.Namespace) -> int:
    from . import field_voice

    return field_voice.handle_cli(args)


def cmd_convoy(args: argparse.Namespace) -> int:
    from . import field_convoy

    return field_convoy.handle_cli(args)


def cmd_parts(args: argparse.Namespace) -> int:
    from . import field_parts

    return field_parts.handle_cli(args)


def cmd_repair(args: argparse.Namespace) -> int:
    from . import field_repair

    return field_repair.handle_cli(args)


def cmd_translator(args: argparse.Namespace) -> int:
    from . import field_translator

    return field_translator.handle_cli(args)


def cmd_tools(args: argparse.Namespace) -> int:
    from . import field_tool_ledger

    return field_tool_ledger.handle_cli(args)


def cmd_weather(args: argparse.Namespace) -> int:
    from . import field_weather

    return field_weather.handle_cli(args)


def cmd_greenhouse(args: argparse.Namespace) -> int:
    from . import field_greenhouse

    return field_greenhouse.handle_cli(args)


def cmd_medical(args: argparse.Namespace) -> int:
    from . import field_medical

    return field_medical.handle_cli(args)


def cmd_livestock(args: argparse.Namespace) -> int:
    from . import field_livestock

    return field_livestock.handle_cli(args)


def cmd_seeds(args: argparse.Namespace) -> int:
    from . import field_seed

    return field_seed.handle_cli(args)


def cmd_workshop(args: argparse.Namespace) -> int:
    from . import field_workshop

    return field_workshop.handle_cli(args)


def cmd_camp(args: argparse.Namespace) -> int:
    from . import field_camp

    return field_camp.handle_cli(args)


def cmd_story(args: argparse.Namespace) -> int:
    from . import field_story

    return field_story.handle_cli(args)


def cmd_sky(args: argparse.Namespace) -> int:
    from . import field_sky

    return field_sky.handle_cli(args)


def cmd_soil(args: argparse.Namespace) -> int:
    from . import field_soil

    return field_soil.handle_cli(args)


def cmd_sound(args: argparse.Namespace) -> int:
    from . import field_sound

    return field_sound.handle_cli(args)


def cmd_water(args: argparse.Namespace) -> int:
    from . import field_water

    return field_water.handle_cli(args)


def cmd_survival(args: argparse.Namespace) -> int:
    from . import field_survival

    return field_survival.handle_cli(args)


def cmd_market(args: argparse.Namespace) -> int:
    from . import field_market

    return field_market.handle_cli(args)


def cmd_interchange(args: argparse.Namespace) -> int:
    from . import field_interchange

    return field_interchange.handle_cli(args)


def cmd_quiet(args: argparse.Namespace) -> int:
    from . import field_quiet

    return field_quiet.handle_cli(args)


def cmd_first_aid(args: argparse.Namespace) -> int:
    from . import field_first_aid

    return field_first_aid.handle_cli(args)


def cmd_sleep(args: argparse.Namespace) -> int:
    from . import field_sleep

    return field_sleep.handle_cli(args)


def cmd_angel(args: argparse.Namespace) -> int:
    from . import field_angel

    return field_angel.handle_cli(args)


def cmd_land_time(args: argparse.Namespace) -> int:
    from . import field_landtime

    return field_landtime.handle_cli(args)


def cmd_telepathy(args: argparse.Namespace) -> int:
    from . import field_telepathy

    return field_telepathy.handle_cli(args)


def cmd_blackout(args: argparse.Namespace) -> int:
    from . import field_blackout

    return field_blackout.handle_cli(args)


def cmd_house_heal(args: argparse.Namespace) -> int:
    from . import field_househeal

    return field_househeal.handle_cli(args)


def cmd_shelter(args: argparse.Namespace) -> int:
    from . import field_shelter

    return field_shelter.handle_cli(args)


def cmd_shade(args: argparse.Namespace) -> int:
    from . import field_shade

    return field_shade.handle_cli(args)


def cmd_graywater(args: argparse.Namespace) -> int:
    from . import field_graywater

    return field_graywater.handle_cli(args)


def cmd_tracks(args: argparse.Namespace) -> int:
    from . import field_tracks

    return field_tracks.handle_cli(args)


def cmd_meds(args: argparse.Namespace) -> int:
    from . import field_meds

    return field_meds.handle_cli(args)


def cmd_commons(args: argparse.Namespace) -> int:
    from . import field_commons

    return field_commons.handle_cli(args)


def cmd_roof(args: argparse.Namespace) -> int:
    from . import field_roof

    return field_roof.handle_cli(args)


def cmd_water_witch(args: argparse.Namespace) -> int:
    from . import field_dowsing

    return field_dowsing.handle_cli(args)


def cmd_explorer(args: argparse.Namespace) -> int:
    from . import field_explorer

    return field_explorer.handle_cli(args)


def cmd_town_run(args: argparse.Namespace) -> int:
    from . import field_townrun

    return field_townrun.handle_cli(args)


def cmd_ice_load(args: argparse.Namespace) -> int:
    from . import field_iceload

    return field_iceload.handle_cli(args)


def cmd_laundry(args: argparse.Namespace) -> int:
    from . import field_laundry

    return field_laundry.handle_cli(args)


def cmd_road_report(args: argparse.Namespace) -> int:
    from . import field_roadreport

    return field_roadreport.handle_cli(args)


def cmd_heritage(args: argparse.Namespace) -> int:
    from . import field_heritage

    return field_heritage.handle_cli(args)


def cmd_battery_watch(args: argparse.Namespace) -> int:
    from . import field_batterywatch

    return field_batterywatch.handle_cli(args)


def cmd_tank_coach(args: argparse.Namespace) -> int:
    from . import field_tankcoach

    return field_tankcoach.handle_cli(args)


def cmd_neighbor_skills(args: argparse.Namespace) -> int:
    from . import field_skillmap

    return field_skillmap.handle_cli(args)


def cmd_migration(args: argparse.Namespace) -> int:
    from . import field_migration

    return field_migration.handle_cli(args)


def cmd_scrap_metal(args: argparse.Namespace) -> int:
    from . import field_scrapmetal

    return field_scrapmetal.handle_cli(args)


def cmd_night_power(args: argparse.Namespace) -> int:
    from . import field_nightpower

    return field_nightpower.handle_cli(args)


def cmd_mesh_internet(args: argparse.Namespace) -> int:
    from . import field_meshnet

    return field_meshnet.handle_cli(args)


def cmd_garden(args: argparse.Namespace) -> int:
    from . import field_garden

    return field_garden.handle_cli(args)


def cmd_swarm(args: argparse.Namespace) -> int:
    from . import field_swarm

    return field_swarm.handle_cli(args)


def cmd_overwatch(args: argparse.Namespace) -> int:
    from . import field_overwatch

    return field_overwatch.handle_cli(args)


def cmd_wifi_sensing(args: argparse.Namespace) -> int:
    from . import field_wifisense

    return field_wifisense.handle_cli(args)


def cmd_mailbox(args: argparse.Namespace) -> int:
    from . import agent_mailbox

    return agent_mailbox.handle_cli(args)


COMMANDS = {
    "run": cmd_run,
    "chat": cmd_chat,
    "improve": cmd_improve,
    "training": cmd_training,
    "maintain": cmd_maintain,
    "demo": cmd_demo,
    "doctor": cmd_doctor,
    "setup": cmd_setup,
    "first-run": cmd_first_run,
    "fit": cmd_fit,
    "models": cmd_models,
    "agents": cmd_agents,
    "devices": cmd_devices,
    "mechanic": cmd_mechanic,
    "guide": cmd_guide,
    "signals": cmd_signals,
    "easy": cmd_easy,
    "studio": cmd_studio,
    "command": cmd_command,
    "model-proof": cmd_model_proof,
    "field-pack": cmd_field_pack,
    "command-backup": cmd_command_backup,
    "runtime": cmd_runtime,
    "update": cmd_update,
    "health": cmd_health,
    "digest": cmd_digest,
    "guardian": cmd_guardian,
    "power": cmd_power,
    "voice": cmd_voice,
    "convoy": cmd_convoy,
    "parts": cmd_parts,
    "repair": cmd_repair,
    "translator": cmd_translator,
    "tools": cmd_tools,
    "weather": cmd_weather,
    "greenhouse": cmd_greenhouse,
    "medical": cmd_medical,
    "livestock": cmd_livestock,
    "seeds": cmd_seeds,
    "workshop": cmd_workshop,
    "camp": cmd_camp,
    "story": cmd_story,
    "sky": cmd_sky,
    "soil": cmd_soil,
    "sound": cmd_sound,
    "water": cmd_water,
    "survival": cmd_survival,
    "market": cmd_market,
    "interchange": cmd_interchange,
    "quiet": cmd_quiet,
    "first-aid": cmd_first_aid,
    "sleep": cmd_sleep,
    "angel": cmd_angel,
    "land-time": cmd_land_time,
    "telepathy": cmd_telepathy,
    "blackout": cmd_blackout,
    "house-heal": cmd_house_heal,
    "shelter": cmd_shelter,
    "shade": cmd_shade,
    "graywater": cmd_graywater,
    "tracks": cmd_tracks,
    "meds": cmd_meds,
    "commons": cmd_commons,
    "roof": cmd_roof,
    "water-witch": cmd_water_witch,
    "explorer": cmd_explorer,
    "town-run": cmd_town_run,
    "mesh-internet": cmd_mesh_internet,
    "garden": cmd_garden,
    "swarm": cmd_swarm,
    "overwatch": cmd_overwatch,
    "wifi-sensing": cmd_wifi_sensing,
    "ice-load": cmd_ice_load,
    "laundry": cmd_laundry,
    "road-report": cmd_road_report,
    "heritage": cmd_heritage,
    "battery-watch": cmd_battery_watch,
    "tank-coach": cmd_tank_coach,
    "neighbor-skills": cmd_neighbor_skills,
    "migration": cmd_migration,
    "scrap-metal": cmd_scrap_metal,
    "night-power": cmd_night_power,
    "mailbox": cmd_mailbox,
    "whats-new": cmd_whats_new,
    "safety-eval": cmd_safety_eval,
    "config": cmd_config,
    "memory": cmd_memory,
    "lexicon": cmd_lexicon,
    "library": cmd_library,
    "images": cmd_images,
    "research": cmd_research,
    "council": cmd_council,
    "hardware": cmd_hardware,
    "data-safety": cmd_data_safety,
    "power-plan": cmd_power_plan,
    "meshtastic": cmd_meshtastic,
    "teach": cmd_teach,
    "content-pack": cmd_content_pack,
    "security-report": cmd_security_report,
    "demo-mode": cmd_demo_mode,
    "explain": cmd_explain,
    "sensor-wiring": cmd_sensor_wiring,
    "map-pack": cmd_map_pack,
    "alerts": cmd_alerts,
    "export": cmd_export,
    "accessibility": cmd_accessibility,
    "hub-sync": cmd_hub_sync,
    "maintenance": cmd_maintenance,
    "fleet": cmd_fleet,
    "sync": cmd_sync,
    "security": cmd_security,
    "trust": cmd_trust,
    "protect": cmd_protect,
    "distribute": cmd_distribute,
    "desktop": cmd_desktop,
}

from . import round6_cli as _round6_cli
from . import round10_cli as _round10_cli
from . import round12_cli as _round12_cli
from . import round14_cli as _round14_cli
from . import round15_cli as _round15_cli
from . import kiosk_cli as _kiosk_cli
from . import round16_cli as _round16_cli
from . import round4_cli as _round4_cli
from . import wow_cli as _wow_cli

COMMANDS.update(_kiosk_cli.HANDLERS)
COMMANDS.update(_round6_cli.HANDLERS)
COMMANDS.update(_round10_cli.HANDLERS)
COMMANDS.update(_round12_cli.HANDLERS)
COMMANDS.update(_round14_cli.HANDLERS)
COMMANDS.update(_round15_cli.HANDLERS)
COMMANDS.update(_round16_cli.HANDLERS)
COMMANDS.update(_round4_cli.HANDLERS)
COMMANDS.update(_wow_cli.HANDLERS)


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
