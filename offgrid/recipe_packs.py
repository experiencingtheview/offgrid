"""Curated offline recipe packs for off-grid life.

Each pack is fixed, reviewed content for one off-grid situation: what to
prepare (prerequisites), the safe defaults to start with, plain-language
explanations, and a rehearsal that evaluates the pack's fixed rules against
values the owner types or passes in.  A rehearsal never contacts Home
Assistant, a device or the network, and it never saves or enables anything.
The Home tab still owns the small, closed set of fixed automations it can
write to Home Assistant.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

SCHEMA_VERSION = 1
MAX_INPUT_KEYS = 16

PRIVACY_NOTE = (
    "Recipe packs work offline. A rehearsal reads only the values you type or "
    "pass in and never contacts Home Assistant, devices or the network."
)
REHEARSAL_NOTE = (
    "Rehearsal only. Nothing was sent to Home Assistant or any device, and "
    "nothing was saved."
)


class RecipePackError(ValueError):
    """A recipe pack step was refused with a plain-language reason."""


# Safe defaults are deliberately bounded and conservative.  A pack never
# controls a heater, pump, fuel supply, lock, valve or generator: the only
# control outcome in the catalog is the same bounded porch light at sunset
# outcome the Home tab already allows when light control is permitted.
PACKS: Sequence[Dict[str, Any]] = (
    {
        "id": "cabin",
        "title": "Cabin",
        "subtitle": "Watch a remote cabin between visits",
        "summary": "Cold and open-door checks for a cabin you leave empty.",
        "explanation": (
            "This pack assumes Home Assistant runs at the cabin or can be "
            "reached over a private link. The outcomes only show "
            "notifications; nothing starts a heater or unlocks a door. "
            "Check pipes, power and insurance guidance before you rely on any "
            "alert. Rehearse the cold snap first, then use the Home tab cards "
            "where they match your sensors."
        ),
        "prerequisites": [
            {
                "id": "temperature-sensor",
                "label": "Indoor temperature sensor",
                "detail": (
                    "A temperature sensor in Home Assistant. The rehearsal "
                    "uses degrees Fahrenheit."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
            {
                "id": "door-sensor",
                "label": "Door or contact sensor",
                "detail": "Needed only for the open-door reminder.",
                "required": False,
            },
        ],
        "safe_defaults": [
            {
                "id": "cold-alert",
                "label": "Cold warning",
                "value": "Below 40°F (4°C) for 15 minutes",
                "why": (
                    "Gives pipes a margin before freezing and ignores a short "
                    "drop when a door opens."
                ),
            },
            {
                "id": "door-alert",
                "label": "Open-door reminder",
                "value": "Open for 10 minutes",
                "why": (
                    "Long enough to carry in firewood, short enough to catch "
                    "a door left open in winter."
                ),
            },
            {
                "id": "no-control",
                "label": "No equipment control",
                "value": "Notifications only",
                "why": "The pack never starts a heater, lock or valve.",
            },
        ],
        "recipes": [
            {
                "id": "cabin-cold",
                "title": "Cabin gets too cold",
                "trigger": (
                    "Indoor temperature stays below 40°F (4°C) for 15 minutes."
                ),
                "action": "Show a notification: \"Cabin is cold.\"",
                "explanation": (
                    "The delay lets the room recover after a door opens. Read "
                    "the temperature chip in the notification and check the "
                    "cabin or call a neighbor before pipes freeze."
                ),
            },
            {
                "id": "cabin-door",
                "title": "Cabin door left open",
                "trigger": "A door sensor stays open for 10 minutes.",
                "action": "Show a notification: \"Cabin door is open.\"",
                "explanation": (
                    "A short trip outside does not alert. If your door sensor "
                    "is not installed, leave the rehearsal value at 0."
                ),
            },
        ],
        "rehearsal": {
            "title": "Cold snap and open door",
            "intro": (
                "Start with a cold night example, then change the values to "
                "try a short dip or a door left open."
            ),
            "inputs": [
                {
                    "key": "temperature_f",
                    "label": "Indoor temperature",
                    "unit": "°F",
                    "kind": "number",
                    "default": 34,
                    "min": -60,
                    "max": 120,
                    "step": 1,
                },
                {
                    "key": "cold_minutes",
                    "label": "Minutes below 40°F",
                    "unit": "min",
                    "kind": "number",
                    "default": 20,
                    "min": 0,
                    "max": 720,
                    "step": 5,
                },
                {
                    "key": "door_open_minutes",
                    "label": "Minutes door stays open",
                    "unit": "min",
                    "kind": "number",
                    "default": 0,
                    "min": 0,
                    "max": 240,
                    "step": 5,
                    "note": "Leave at 0 if there is no door sensor.",
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "cabin-cold",
                    "title": "Cabin gets too cold",
                    "condition": [
                        {
                            "input": "temperature_f",
                            "op": "below",
                            "value": 40,
                            "check": "Indoor temperature is below 40°F",
                        },
                        {
                            "input": "cold_minutes",
                            "op": "at_least",
                            "value": 15,
                            "check": (
                                "Temperature stays below 40°F for at least "
                                "15 minutes"
                            ),
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Cabin is "
                        "cold.\""
                    ),
                    "when_false": "No cold notification would be shown.",
                    "explanation": (
                        "Both checks must pass: a cold reading and enough time "
                        "below the threshold."
                    ),
                },
                {
                    "recipe_id": "cabin-door",
                    "title": "Cabin door left open",
                    "condition": [
                        {
                            "input": "door_open_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Door stays open for at least 10 minutes",
                        }
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Cabin "
                        "door is open.\""
                    ),
                    "when_false": "No open-door notification would be shown.",
                    "explanation": (
                        "Only the time the door stays open matters for this "
                        "outcome."
                    ),
                },
            ],
        },
    },
    {
        "id": "solar",
        "title": "Solar",
        "subtitle": "Catch low battery before the lights go out",
        "summary": "Low and critical battery notifications for a solar bank.",
        "explanation": (
            "Works with a battery monitor that reports state of charge as a "
            "percentage. It only notifies; it never disconnects loads or "
            "changes charge settings. Percentage sensors often drift: "
            "calibrate yours and treat 40% as an early warning, not a "
            "guarantee. Follow the battery maker's depth-of-discharge limits."
        ),
        "prerequisites": [
            {
                "id": "battery-percent",
                "label": "Battery percentage sensor",
                "detail": (
                    "A shunt or battery monitor in Home Assistant that reports "
                    "state of charge as a percentage."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
        ],
        "safe_defaults": [
            {
                "id": "low-alert",
                "label": "Low battery warning",
                "value": "At or below 40% for 10 minutes",
                "why": (
                    "Leaves room to shed loads or charge before a deep "
                    "discharge."
                ),
            },
            {
                "id": "critical-alert",
                "label": "Critical battery warning",
                "value": "At or below 20% for 5 minutes",
                "why": (
                    "A second, louder prompt for the last reserve. Adjust only "
                    "to the limit your battery maker allows."
                ),
            },
            {
                "id": "no-control",
                "label": "No equipment control",
                "value": "Notifications only",
                "why": "The pack never switches loads or changes charging.",
            },
        ],
        "recipes": [
            {
                "id": "solar-battery-low",
                "title": "Solar battery is low",
                "trigger": (
                    "Battery percentage stays at or below 40% for 10 minutes."
                ),
                "action": "Show a notification: \"Solar battery is low.\"",
                "explanation": (
                    "The delay ignores a short voltage sag under a heavy load. "
                    "A low warning is the time to turn off optional loads."
                ),
            },
            {
                "id": "solar-battery-critical",
                "title": "Solar battery is critically low",
                "trigger": (
                    "Battery percentage stays at or below 20% for 5 minutes."
                ),
                "action": (
                    "Show a notification: \"Solar battery is critically low. "
                    "Shed loads or start backup power.\""
                ),
                "explanation": (
                    "This is the last reserve warning. It does not start a "
                    "generator or disconnect anything for you."
                ),
            },
        ],
        "rehearsal": {
            "title": "Evening battery drop",
            "intro": (
                "The example shows a low battery that has not reached the "
                "critical level yet."
            ),
            "inputs": [
                {
                    "key": "battery_percent",
                    "label": "Battery level",
                    "unit": "%",
                    "kind": "number",
                    "default": 30,
                    "min": 0,
                    "max": 100,
                    "step": 1,
                },
                {
                    "key": "low_minutes",
                    "label": "Minutes at or below 40%",
                    "unit": "min",
                    "kind": "number",
                    "default": 15,
                    "min": 0,
                    "max": 720,
                    "step": 5,
                },
                {
                    "key": "critical_minutes",
                    "label": "Minutes at or below 20%",
                    "unit": "min",
                    "kind": "number",
                    "default": 6,
                    "min": 0,
                    "max": 720,
                    "step": 5,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "solar-battery-low",
                    "title": "Solar battery is low",
                    "condition": [
                        {
                            "input": "battery_percent",
                            "op": "at_most",
                            "value": 40,
                            "check": "Battery level is at or below 40%",
                        },
                        {
                            "input": "low_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Battery stays low for at least 10 minutes",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Solar "
                        "battery is low.\""
                    ),
                    "when_false": "No low-battery notification would be shown.",
                    "explanation": (
                        "A battery at 41% or a drop shorter than 10 minutes "
                        "does not trigger this warning."
                    ),
                },
                {
                    "recipe_id": "solar-battery-critical",
                    "title": "Solar battery is critically low",
                    "condition": [
                        {
                            "input": "battery_percent",
                            "op": "at_most",
                            "value": 20,
                            "check": "Battery level is at or below 20%",
                        },
                        {
                            "input": "critical_minutes",
                            "op": "at_least",
                            "value": 5,
                            "check": (
                                "Battery stays at or below 20% for at least "
                                "5 minutes"
                            ),
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Solar "
                        "battery is critically low. Shed loads or start "
                        "backup power.\""
                    ),
                    "when_false": "No critical battery notification would be shown.",
                    "explanation": (
                        "Both checks must pass. This warning does not control "
                        "loads or charging."
                    ),
                },
            ],
        },
    },
    {
        "id": "well",
        "title": "Well and water tank",
        "subtitle": "Know when stored water runs low",
        "summary": "A low-water warning for a well, cistern or storage tank.",
        "explanation": (
            "Works with a tank level sensor that reports percent full (float, "
            "ultrasonic or pressure sensor). It does not control the pump and "
            "cannot prove water is safe to drink. Sensor readings can stick; "
            "check the physical tank when you test or replace the sensor. Keep "
            "a manual low-water plan and a spare water supply."
        ),
        "prerequisites": [
            {
                "id": "tank-level",
                "label": "Tank level sensor",
                "detail": (
                    "A float, ultrasonic or pressure sensor in Home Assistant "
                    "that reports percent full."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
        ],
        "safe_defaults": [
            {
                "id": "low-alert",
                "label": "Low water warning",
                "value": "At or below 25% for 10 minutes",
                "why": (
                    "Leaves a quarter tank to cover a refill or repair and "
                    "ignores waves or a short sensor dip."
                ),
            },
            {
                "id": "no-control",
                "label": "No pump control",
                "value": "Notifications only",
                "why": (
                    "The pack never starts or stops a well pump and does not "
                    "treat water."
                ),
            },
        ],
        "recipes": [
            {
                "id": "well-tank-low",
                "title": "Water tank is low",
                "trigger": "Tank level stays at or below 25% for 10 minutes.",
                "action": "Show a notification: \"Water tank is low.\"",
                "explanation": (
                    "The delay ignores a short dip while the pump runs or "
                    "water moves. Check the tank level yourself before you "
                    "carry water or call for a refill."
                ),
            },
        ],
        "rehearsal": {
            "title": "Tank level check",
            "intro": (
                "The example shows a tank that has stayed low for long enough "
                "to warn."
            ),
            "inputs": [
                {
                    "key": "level_percent",
                    "label": "Tank level",
                    "unit": "%",
                    "kind": "number",
                    "default": 20,
                    "min": 0,
                    "max": 100,
                    "step": 1,
                },
                {
                    "key": "low_minutes",
                    "label": "Minutes at or below 25%",
                    "unit": "min",
                    "kind": "number",
                    "default": 15,
                    "min": 0,
                    "max": 720,
                    "step": 5,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "well-tank-low",
                    "title": "Water tank is low",
                    "condition": [
                        {
                            "input": "level_percent",
                            "op": "at_most",
                            "value": 25,
                            "check": "Tank level is at or below 25%",
                        },
                        {
                            "input": "low_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Tank stays low for at least 10 minutes",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Water "
                        "tank is low.\""
                    ),
                    "when_false": "No low-water notification would be shown.",
                    "explanation": (
                        "Both checks must pass: a low level and enough time "
                        "below the threshold."
                    ),
                }
            ],
        },
    },
    {
        "id": "freezer",
        "title": "Freezer",
        "subtitle": "Protect frozen food when power or weather turns",
        "summary": "A warm-freezer alert with a 10-minute delay.",
        "explanation": (
            "Uses a freezer temperature sensor in degrees Fahrenheit. The Home "
            "tab card \"Freezer too warm\" enables a matching fixed Home "
            "Assistant automation; this pack explains it and lets you rehearse "
            "it offline. A notification cannot save the food: check the "
            "freezer and follow local food-safety advice. Set the alert below "
            "your freezer's own alarm if it has one."
        ),
        "prerequisites": [
            {
                "id": "freezer-sensor",
                "label": "Freezer temperature sensor",
                "detail": (
                    "A temperature sensor in Home Assistant that reports "
                    "degrees Fahrenheit."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
        ],
        "safe_defaults": [
            {
                "id": "warm-alert",
                "label": "Warm freezer warning",
                "value": "Above 8°F (-13°C) for 10 minutes",
                "why": (
                    "Leaves a margin below a normal freezer and ignores a short "
                    "door opening or defrost cycle."
                ),
            },
            {
                "id": "no-control",
                "label": "No equipment control",
                "value": "Notifications only",
                "why": "The pack never changes a thermostat or starts a backup.",
            },
        ],
        "recipes": [
            {
                "id": "freezer-too-warm",
                "fixed_recipe": "freezer-too-warm",
                "title": "Freezer too warm",
                "trigger": (
                    "Freezer temperature stays above 8°F (-13°C) for 10 "
                    "minutes."
                ),
                "action": "Show a notification: \"Freezer too warm.\"",
                "explanation": (
                    "This is the same outcome as the Home tab card. Keep the "
                    "sensor away from the door seal and check it with a second "
                    "thermometer before winter."
                ),
            }
        ],
        "rehearsal": {
            "title": "Warm freezer check",
            "intro": (
                "The example shows a warm freezer that has stayed above the "
                "limit for 12 minutes."
            ),
            "inputs": [
                {
                    "key": "freezer_temp_f",
                    "label": "Freezer temperature",
                    "unit": "°F",
                    "kind": "number",
                    "default": 10,
                    "min": -40,
                    "max": 120,
                    "step": 1,
                },
                {
                    "key": "warm_minutes",
                    "label": "Minutes above 8°F",
                    "unit": "min",
                    "kind": "number",
                    "default": 12,
                    "min": 0,
                    "max": 720,
                    "step": 1,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "freezer-too-warm",
                    "title": "Freezer too warm",
                    "condition": [
                        {
                            "input": "freezer_temp_f",
                            "op": "above",
                            "value": 8,
                            "check": "Freezer temperature is above 8°F",
                        },
                        {
                            "input": "warm_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Freezer stays warm for at least 10 minutes",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Freezer "
                        "too warm.\""
                    ),
                    "when_false": "No freezer notification would be shown.",
                    "explanation": (
                        "A temperature of 8°F or lower, or a warm spell shorter "
                        "than 10 minutes, does not trigger the alert."
                    ),
                }
            ],
        },
    },
    {
        "id": "generator",
        "title": "Generator",
        "subtitle": "See low fuel before a run fails",
        "summary": "Low and critical fuel alerts for a backup generator.",
        "explanation": (
            "Uses a fuel level sensor that reports percent. It does not start "
            "or stop the generator and cannot replace carbon-monoxide, fire or "
            "fuel-storage safety. Keep the generator outdoors and follow the "
            "maker's manual. Test the sensor while the tank is full and near "
            "empty before you trust it."
        ),
        "prerequisites": [
            {
                "id": "fuel-level",
                "label": "Fuel level sensor",
                "detail": (
                    "A sensor in Home Assistant that reports generator fuel "
                    "level as a percentage."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
        ],
        "safe_defaults": [
            {
                "id": "low-alert",
                "label": "Low fuel warning",
                "value": "At or below 25% for 10 minutes",
                "why": (
                    "Leaves enough fuel for a short run while you plan a safe "
                    "refuel."
                ),
            },
            {
                "id": "critical-alert",
                "label": "Critical fuel warning",
                "value": "At or below 10% for 5 minutes",
                "why": (
                    "A final prompt before the tank runs dry. Check fuel "
                    "outdoors and never refuel a hot generator."
                ),
            },
            {
                "id": "no-control",
                "label": "No generator control",
                "value": "Notifications only",
                "why": (
                    "The pack never starts, stops or switches a generator or "
                    "fuel supply."
                ),
            },
        ],
        "recipes": [
            {
                "id": "generator-fuel-low",
                "title": "Generator fuel is low",
                "trigger": "Fuel level stays at or below 25% for 10 minutes.",
                "action": "Show a notification: \"Generator fuel is low.\"",
                "explanation": (
                    "The delay ignores fuel slosh while the generator runs. "
                    "Plan a safe refuel before the next long run."
                ),
            },
            {
                "id": "generator-fuel-critical",
                "title": "Generator fuel is critically low",
                "trigger": "Fuel level stays at or below 10% for 5 minutes.",
                "action": (
                    "Show a notification: \"Generator fuel is critically low. "
                    "Refuel safely before the next run.\""
                ),
                "explanation": (
                    "This is the last fuel warning. It does not stop the "
                    "generator for you."
                ),
            },
        ],
        "rehearsal": {
            "title": "Fuel level check",
            "intro": (
                "The example shows a low tank that has not reached the "
                "critical level yet."
            ),
            "inputs": [
                {
                    "key": "fuel_percent",
                    "label": "Fuel level",
                    "unit": "%",
                    "kind": "number",
                    "default": 20,
                    "min": 0,
                    "max": 100,
                    "step": 1,
                },
                {
                    "key": "low_minutes",
                    "label": "Minutes at or below 25%",
                    "unit": "min",
                    "kind": "number",
                    "default": 12,
                    "min": 0,
                    "max": 720,
                    "step": 1,
                },
                {
                    "key": "critical_minutes",
                    "label": "Minutes at or below 10%",
                    "unit": "min",
                    "kind": "number",
                    "default": 6,
                    "min": 0,
                    "max": 720,
                    "step": 1,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "generator-fuel-low",
                    "title": "Generator fuel is low",
                    "condition": [
                        {
                            "input": "fuel_percent",
                            "op": "at_most",
                            "value": 25,
                            "check": "Fuel level is at or below 25%",
                        },
                        {
                            "input": "low_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Fuel stays low for at least 10 minutes",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Generator "
                        "fuel is low.\""
                    ),
                    "when_false": "No low-fuel notification would be shown.",
                    "explanation": (
                        "A fuel level above 25% or a shorter dip does not "
                        "trigger this warning."
                    ),
                },
                {
                    "recipe_id": "generator-fuel-critical",
                    "title": "Generator fuel is critically low",
                    "condition": [
                        {
                            "input": "fuel_percent",
                            "op": "at_most",
                            "value": 10,
                            "check": "Fuel level is at or below 10%",
                        },
                        {
                            "input": "critical_minutes",
                            "op": "at_least",
                            "value": 5,
                            "check": (
                                "Fuel stays at or below 10% for at least 5 "
                                "minutes"
                            ),
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Generator "
                        "fuel is critically low. Refuel safely before the next "
                        "run.\""
                    ),
                    "when_false": "No critical fuel notification would be shown.",
                    "explanation": (
                        "Both checks must pass. This warning does not control "
                        "the generator."
                    ),
                },
            ],
        },
    },
    {
        "id": "leak",
        "title": "Leak detection",
        "subtitle": "Catch water where it starts",
        "summary": "Wet-sensor and offline-sensor alerts for pipes and tanks.",
        "explanation": (
            "Uses a moisture or leak binary sensor in Home Assistant. The Home "
            "tab card \"Leak sensor wet\" enables a matching fixed notification "
            "automation. This pack adds a rehearsal and a reminder that an "
            "offline sensor can also mean trouble. It does not close a valve; "
            "valve shutoff needs the separate audited Guardian setup. Put "
            "sensors where water collects first and test them with a damp "
            "cloth."
        ),
        "prerequisites": [
            {
                "id": "leak-sensor",
                "label": "Moisture or leak binary sensor",
                "detail": (
                    "A leak or moisture sensor in Home Assistant. A binary "
                    "sensor with the moisture, water or leak device class is "
                    "best."
                ),
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
        ],
        "safe_defaults": [
            {
                "id": "wet-alert",
                "label": "Wet sensor warning",
                "value": "Immediate when the sensor reports wet",
                "why": (
                    "A leak alert should not wait. Check the sensor and the "
                    "floor as soon as it fires."
                ),
            },
            {
                "id": "offline-alert",
                "label": "Offline sensor notice",
                "value": "Unavailable for 10 minutes",
                "why": (
                    "A dead battery or lost radio link leaves a leak unseen. "
                    "The delay ignores a short restart."
                ),
            },
            {
                "id": "no-valve",
                "label": "No valve control",
                "value": "Notifications only",
                "why": "The pack never closes a valve or water supply.",
            },
        ],
        "recipes": [
            {
                "id": "leak-sensor-wet",
                "fixed_recipe": "leak-sensor-wet",
                "title": "Leak sensor is wet",
                "trigger": "A moisture or leak binary sensor reports wet (on).",
                "action": "Show a notification: \"Water leak detected.\"",
                "explanation": (
                    "This is the same outcome as the Home tab card. There is "
                    "no delay: a leak alert should not wait."
                ),
            },
            {
                "id": "leak-sensor-offline",
                "title": "Leak sensor is offline",
                "trigger": "The leak sensor stays unavailable for 10 minutes.",
                "action": "Show a notification: \"Leak sensor is offline.\"",
                "explanation": (
                    "A dead battery or lost radio link leaves a leak unseen. "
                    "This reminder is only a prompt to check the sensor."
                ),
            },
        ],
        "rehearsal": {
            "title": "Wet and offline sensor check",
            "intro": (
                "The example starts with a wet sensor that is online. To try "
                "the offline path, turn the wet value off, turn the sensor "
                "offline, and raise offline minutes to 10 or more."
            ),
            "inputs": [
                {
                    "key": "leak_wet",
                    "label": "Leak sensor reports wet",
                    "kind": "bool",
                    "default": True,
                },
                {
                    "key": "sensor_online",
                    "label": "Leak sensor is online",
                    "kind": "bool",
                    "default": True,
                },
                {
                    "key": "offline_minutes",
                    "label": "Minutes sensor stays offline",
                    "unit": "min",
                    "kind": "number",
                    "default": 0,
                    "min": 0,
                    "max": 720,
                    "step": 5,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "leak-sensor-wet",
                    "title": "Leak sensor is wet",
                    "condition": [
                        {
                            "input": "leak_wet",
                            "op": "is_true",
                            "check": "Leak sensor reports wet",
                        }
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Water "
                        "leak detected.\""
                    ),
                    "when_false": "No wet-sensor notification would be shown.",
                    "explanation": (
                        "Wet triggers at once, with no delay and no valve "
                        "action."
                    ),
                },
                {
                    "recipe_id": "leak-sensor-offline",
                    "title": "Leak sensor is offline",
                    "condition": [
                        {
                            "input": "sensor_online",
                            "op": "is_false",
                            "check": "Leak sensor is offline",
                        },
                        {
                            "input": "offline_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": "Sensor stays offline for at least 10 minutes",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Leak "
                        "sensor is offline.\""
                    ),
                    "when_false": "No offline-sensor notification would be shown.",
                    "explanation": (
                        "Both checks must pass. A brief restart does not "
                        "trigger the reminder."
                    ),
                },
            ],
        },
    },
    {
        "id": "away",
        "title": "Away mode",
        "subtitle": "Keep light and critical alerts useful while you are gone",
        "summary": (
            "A sunset porch light plus leak and freezer alerts for an empty "
            "home, gated by one Away mode helper."
        ),
        "explanation": (
            "Away mode uses one Home Assistant helper, input_boolean.away, so "
            "the outcomes only run while you are away. The sunset light is the "
            "only control action, and it needs light control allowed and the "
            "home's write policy set to auto; all other outcomes only notify. "
            "It does not arm locks or cameras. Check local light rules and let "
            "a neighbor know how to reach you. Create the helper in Home "
            "Assistant before you rely on the Away outcomes. The Home tab's "
            "fixed Porch light at sunset card runs every day, so it is not a "
            "substitute for the Away gate."
        ),
        "prerequisites": [
            {
                "id": "away-helper",
                "label": "Away mode helper",
                "detail": (
                    "Create an input_boolean.away helper in Home Assistant and "
                    "turn it on when you leave."
                ),
                "required": True,
            },
            {
                "id": "leak-sensor",
                "label": "Moisture or leak binary sensor",
                "detail": "Needed for the leak alert while away.",
                "required": True,
            },
            {
                "id": "home-assistant",
                "label": "Connected Home Assistant",
                "detail": (
                    "Home Assistant reachable on your private network with "
                    "notifications allowed."
                ),
                "required": True,
            },
            {
                "id": "freezer-sensor",
                "label": "Freezer temperature sensor",
                "detail": "Needed only for the freezer alert while away.",
                "required": False,
            },
            {
                "id": "porch-light",
                "label": "Porch light with control allowed",
                "detail": (
                    "Needed only for the sunset light. The home's write policy "
                    "must be auto."
                ),
                "required": False,
            },
        ],
        "safe_defaults": [
            {
                "id": "away-gate",
                "label": "Away gate",
                "value": "Only when input_boolean.away is on",
                "why": "Home outcomes keep working normally when you are home.",
            },
            {
                "id": "leak-alert",
                "label": "Leak alert while away",
                "value": "Immediate when the sensor reports wet",
                "why": "Water damage does not wait for you to return.",
            },
            {
                "id": "freezer-alert",
                "label": "Freezer alert while away",
                "value": "Above 8°F (-13°C) for 10 minutes",
                "why": "Same safe threshold as the Freezer pack.",
            },
            {
                "id": "sunset-light",
                "label": "Porch light at sunset",
                "value": "Sunset, only while Away mode is on",
                "why": (
                    "A normal lived-in cue. It requires light control allowed "
                    "and an auto write policy."
                ),
            },
            {
                "id": "no-locks",
                "label": "No lock or camera control",
                "value": "Locks and cameras are never armed",
                "why": "The pack does not touch locks, covers or cameras.",
            },
        ],
        "recipes": [
            {
                "id": "away-leak-alert",
                "title": "Leak alert while away",
                "trigger": (
                    "Away mode is on and a leak sensor reports wet."
                ),
                "action": (
                    "Show a notification: \"Water leak detected while away.\""
                ),
                "explanation": (
                    "The Away condition keeps this alert useful only for the "
                    "time you are gone; the Home tab leak card still works "
                    "when you are home."
                ),
            },
            {
                "id": "away-freezer-alert",
                "title": "Freezer alert while away",
                "trigger": (
                    "Away mode is on and freezer temperature stays above 8°F "
                    "(-13°C) for 10 minutes."
                ),
                "action": "Show a notification: \"Freezer too warm while away.\"",
                "explanation": (
                    "Uses the same warm threshold as the Freezer pack and the "
                    "Home tab card, with the Away gate added."
                ),
            },
            {
                "id": "away-sunset-light",
                "title": "Porch light at sunset",
                "trigger": "Away mode is on and the sun sets.",
                "action": (
                    "Turn on the porch light when light control is allowed and "
                    "the home's write policy is auto."
                ),
                "explanation": (
                    "This is the only control outcome in the packs. If light "
                    "control is not allowed, use the notification outcomes "
                    "only. The Home tab card \"Porch light at sunset\" enables "
                    "a matching fixed automation without the Away helper."
                ),
            },
        ],
        "rehearsal": {
            "title": "Empty home evening",
            "intro": (
                "The example shows an empty home at sunset. To try the "
                "freezer outcome, raise the freezer temperature above 8°F "
                "and set warm minutes to 10 or more. Turn on the leak value "
                "to try the leak outcome."
            ),
            "inputs": [
                {
                    "key": "away",
                    "label": "Away mode is on",
                    "kind": "bool",
                    "default": True,
                },
                {
                    "key": "leak_wet",
                    "label": "Leak sensor reports wet",
                    "kind": "bool",
                    "default": False,
                },
                {
                    "key": "freezer_temp_f",
                    "label": "Freezer temperature",
                    "unit": "°F",
                    "kind": "number",
                    "default": 4,
                    "min": -40,
                    "max": 120,
                    "step": 1,
                    "note": "Leave at 4°F if there is no freezer sensor.",
                },
                {
                    "key": "warm_minutes",
                    "label": "Minutes above 8°F",
                    "unit": "min",
                    "kind": "number",
                    "default": 0,
                    "min": 0,
                    "max": 720,
                    "step": 1,
                },
                {
                    "key": "sunset",
                    "label": "Sunset event",
                    "kind": "bool",
                    "default": True,
                },
            ],
            "outcomes": [
                {
                    "recipe_id": "away-leak-alert",
                    "title": "Leak alert while away",
                    "condition": [
                        {
                            "input": "away",
                            "op": "is_true",
                            "check": "Away mode is on",
                        },
                        {
                            "input": "leak_wet",
                            "op": "is_true",
                            "check": "Leak sensor reports wet",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Water "
                        "leak detected while away.\""
                    ),
                    "when_false": "No away leak notification would be shown.",
                    "explanation": (
                        "Both checks must pass. Away mode off keeps this alert "
                        "quiet."
                    ),
                },
                {
                    "recipe_id": "away-freezer-alert",
                    "title": "Freezer alert while away",
                    "condition": [
                        {
                            "input": "away",
                            "op": "is_true",
                            "check": "Away mode is on",
                        },
                        {
                            "input": "freezer_temp_f",
                            "op": "above",
                            "value": 8,
                            "check": "Freezer temperature is above 8°F",
                        },
                        {
                            "input": "warm_minutes",
                            "op": "at_least",
                            "value": 10,
                            "check": (
                                "Freezer stays warm for at least 10 minutes"
                            ),
                        },
                    ],
                    "when_true": (
                        "Home Assistant would show a notification: \"Freezer "
                        "too warm while away.\""
                    ),
                    "when_false": "No away freezer notification would be shown.",
                    "explanation": (
                        "All three checks must pass. The default 4°F freezer "
                        "does not trigger."
                    ),
                },
                {
                    "recipe_id": "away-sunset-light",
                    "title": "Porch light at sunset",
                    "condition": [
                        {
                            "input": "away",
                            "op": "is_true",
                            "check": "Away mode is on",
                        },
                        {
                            "input": "sunset",
                            "op": "is_true",
                            "check": "Sunset event happened",
                        },
                    ],
                    "when_true": (
                        "Home Assistant would turn on the porch light if light "
                        "control is allowed and the write policy is auto. "
                        "Otherwise no control action would run."
                    ),
                    "when_false": "No porch light action would run.",
                    "explanation": (
                        "This rehearsal assumes the allowed control policy; "
                        "the Home tab card still checks the real policy and "
                        "entity before any write."
                    ),
                },
            ],
        },
    },
)

PACK_BY_ID: Dict[str, Dict[str, Any]] = {pack["id"]: pack for pack in PACKS}


def _pack_copy(pack: Mapping[str, Any]) -> Dict[str, Any]:
    return copy.deepcopy(pack)  # type: ignore[return-value]


def catalog() -> Dict[str, Any]:
    """Return every curated pack with its prerequisites and rehearsal inputs."""
    return {
        "ok": True,
        "version": SCHEMA_VERSION,
        "packs": [_pack_copy(pack) for pack in PACKS],
        "note": REHEARSAL_NOTE,
        "privacy": PRIVACY_NOTE,
    }


def list_packs() -> List[Dict[str, Any]]:
    """Return short rows for listing packs."""
    rows: List[Dict[str, Any]] = []
    for pack in PACKS:
        prereqs = pack["prerequisites"]
        rows.append(
            {
                "id": pack["id"],
                "title": pack["title"],
                "subtitle": pack["subtitle"],
                "summary": pack["summary"],
                "prerequisites": len(prereqs),
                "required_prerequisites": sum(
                    1 for item in prereqs if item.get("required")
                ),
                "defaults": len(pack["safe_defaults"]),
                "recipes": len(pack["recipes"]),
                "rehearsal": pack["rehearsal"]["title"],
            }
        )
    return rows


def get_pack(pack_id: Any) -> Dict[str, Any]:
    identifier = str(pack_id or "").strip()
    pack = PACK_BY_ID.get(identifier)
    if pack is None:
        raise RecipePackError(
            "unknown recipe pack"
            + (f": {identifier}" if identifier else "")
            + ". Choose one of: "
            + ", ".join(pack["id"] for pack in PACKS)
            + "."
        )
    return _pack_copy(pack)


def _format_bound(number: Any) -> str:
    if isinstance(number, float) and number.is_integer():
        return str(int(number))
    return str(number)


def _range_error(spec: Mapping[str, Any]) -> str:
    unit = str(spec.get("unit") or "").strip()
    span = (
        f"{_format_bound(spec['min'])} and {_format_bound(spec['max'])}"
    )
    if unit:
        span += f" {unit}"
    return f"{spec['label']} must be between {span}."


def _coerce_number(value: Any, spec: Mapping[str, Any]) -> Any:
    if isinstance(value, bool):
        raise RecipePackError(f"{spec['label']} must be a number.")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise RecipePackError(f"{spec['label']} must be a number.")
        try:
            value = float(text)
        except ValueError as exc:
            raise RecipePackError(
                f"{spec['label']} must be a number."
            ) from exc
    elif not isinstance(value, (int, float)):
        raise RecipePackError(f"{spec['label']} must be a number.")
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RecipePackError(f"{spec['label']} must be a number.") from exc
    if not math.isfinite(numeric):
        raise RecipePackError(f"{spec['label']} must be a finite number.")
    if numeric < spec["min"] or numeric > spec["max"]:
        raise RecipePackError(_range_error(spec))
    if numeric.is_integer():
        return int(numeric)
    return numeric


def _coerce_bool(value: Any, spec: Mapping[str, Any]) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
    raise RecipePackError(f"{spec['label']} must be true or false.")


def _normalise_inputs(
    pack: Mapping[str, Any], inputs: Any
) -> Dict[str, Any]:
    rehearsal = pack["rehearsal"]
    specs = list(rehearsal["inputs"])
    if inputs is None:
        provided: Mapping[str, Any] = {}
    elif isinstance(inputs, Mapping):
        provided = inputs
    else:
        raise RecipePackError("rehearsal inputs must be an object of values")
    if len(provided) > MAX_INPUT_KEYS:
        raise RecipePackError(
            f"rehearsal accepts at most {MAX_INPUT_KEYS} input values"
        )
    known = {spec["key"]: spec for spec in specs}
    unknown = sorted(str(key) for key in provided if key not in known)
    if unknown:
        raise RecipePackError(
            "unknown rehearsal input"
            + ("s" if len(unknown) > 1 else "")
            + ": "
            + ", ".join(unknown)
        )
    values: Dict[str, Any] = {}
    for spec in specs:
        raw = provided[spec["key"]] if spec["key"] in provided else spec["default"]
        if spec["kind"] == "bool":
            values[spec["key"]] = _coerce_bool(raw, spec)
        else:
            values[spec["key"]] = _coerce_number(raw, spec)
    return values


def _format_value(spec: Mapping[str, Any], value: Any) -> str:
    if spec["kind"] == "bool":
        return "yes" if value else "no"
    unit = str(spec.get("unit") or "").strip()
    text = _format_bound(value)
    if not unit:
        return text
    if unit == "%":
        return text + "%"
    return f"{text} {unit}"


def _check_condition(
    condition: Mapping[str, Any], values: Mapping[str, Any]
) -> bool:
    op = condition["op"]
    actual = values[condition["input"]]
    if op == "above":
        return actual > condition["value"]
    if op == "below":
        return actual < condition["value"]
    if op == "at_least":
        return actual >= condition["value"]
    if op == "at_most":
        return actual <= condition["value"]
    if op == "is_true":
        return actual is True
    if op == "is_false":
        return actual is False
    raise RecipePackError(f"unknown rehearsal rule: {op}")


def rehearse_pack(pack_id: Any, inputs: Any = None) -> Dict[str, Any]:
    """Evaluate one pack's fixed rules against typed values.  No side effects."""
    pack = get_pack(pack_id)
    values = _normalise_inputs(pack, inputs)
    input_rows = []
    for spec in pack["rehearsal"]["inputs"]:
        value = values[spec["key"]]
        input_rows.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "value": value,
                "text": _format_value(spec, value),
                "note": str(spec.get("note") or ""),
            }
        )
    outcomes: List[Dict[str, Any]] = []
    for item in pack["rehearsal"]["outcomes"]:
        checks = []
        for condition in item["condition"]:
            checks.append(
                {
                    "check": condition["check"],
                    "met": bool(_check_condition(condition, values)),
                }
            )
        triggered = bool(checks) and all(check["met"] for check in checks)
        outcomes.append(
            {
                "recipe_id": item["recipe_id"],
                "title": item["title"],
                "triggered": triggered,
                "checks": checks,
                "result": item["when_true"] if triggered else item["when_false"],
                "explanation": item.get("explanation", ""),
            }
        )
    triggered_count = sum(1 for item in outcomes if item["triggered"])
    return {
        "ok": True,
        "pack": {
            "id": pack["id"],
            "title": pack["title"],
            "subtitle": pack["subtitle"],
        },
        "rehearsal": pack["rehearsal"]["title"],
        "inputs": input_rows,
        "outcomes": outcomes,
        "triggered": triggered_count,
        "triggered_total": len(outcomes),
        "writes": [],
        "nothing_changes": True,
        "note": REHEARSAL_NOTE,
        "privacy": PRIVACY_NOTE,
    }


def _format_pack_text(pack: Mapping[str, Any]) -> str:
    lines = [f"{pack['title']} ({pack['id']}) — {pack['subtitle']}", pack["summary"], ""]
    lines.append(f"Why: {pack['explanation']}")
    lines.append("")
    lines.append("Prerequisites:")
    for item in pack["prerequisites"]:
        tag = "required" if item.get("required") else "optional"
        lines.append(f"  [{tag}] {item['label']}: {item['detail']}")
    lines.append("")
    lines.append("Safe defaults:")
    for item in pack["safe_defaults"]:
        lines.append(f"  {item['label']}: {item['value']} — {item['why']}")
    lines.append("")
    lines.append("Recipes:")
    for item in pack["recipes"]:
        lines.append(f"  {item['title']} ({item['id']})")
        lines.append(f"    When: {item['trigger']}")
        lines.append(f"    Then: {item['action']}")
        lines.append(f"    Why: {item['explanation']}")
        if item.get("fixed_recipe"):
            lines.append(
                f"    Fixed Home card: {item['fixed_recipe']} "
                "(use that card's Enable or Remove button; this command never writes)"
            )
    lines.append("")
    lines.append(f"Rehearsal — {pack['rehearsal']['title']}: {pack['rehearsal']['intro']}")
    for spec in pack["rehearsal"]["inputs"]:
        default = _format_value(spec, spec["default"])
        unit = str(spec.get("unit") or "").strip()
        label = spec["label"] + (f" ({unit})" if unit and unit != "%" else "")
        note = f" {spec['note']}" if spec.get("note") else ""
        lines.append(f"  {spec['key']}: {label} — default {default}.{note}")
    lines.append("")
    lines.append(REHEARSAL_NOTE)
    lines.append(PRIVACY_NOTE)
    return "\n".join(lines)


def _format_rehearsal_text(result: Mapping[str, Any]) -> str:
    pack = result["pack"]
    lines = [
        f"Rehearsal: {pack['title']} — {result['rehearsal']}",
        "Inputs: " + "; ".join(
            f"{row['label']}: {row['text']}" for row in result["inputs"]
        ),
        "",
    ]
    for outcome in result["outcomes"]:
        status = "WOULD TRIGGER" if outcome["triggered"] else "WOULD NOT TRIGGER"
        lines.append(f"- {outcome['title']}: {status}")
        for check in outcome["checks"]:
            lines.append(
                f"    [{'met' if check['met'] else 'not met'}] {check['check']}"
            )
        lines.append(f"    {outcome['result']}")
        if outcome.get("explanation"):
            lines.append(f"    Why: {outcome['explanation']}")
    lines.append("")
    lines.append(result["note"])
    return "\n".join(lines)


def _parse_inputs(raw_values: Sequence[str]) -> Dict[str, str]:
    parsed: Dict[str, str] = {}
    for raw in raw_values or []:
        text = str(raw or "")
        if "=" not in text:
            raise RecipePackError(
                f"rehearsal input must be KEY=VALUE, got: {text or '(empty)'}"
            )
        key, value = text.split("=", 1)
        key = key.strip()
        if not key:
            raise RecipePackError("rehearsal input key cannot be empty")
        parsed[key] = value.strip()
    return parsed


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "show", "rehearse"],
        help="list, show or rehearse a recipe pack (default: list)",
    )
    parser.add_argument(
        "pack",
        nargs="?",
        default="",
        help="pack id for show or rehearse",
    )
    parser.add_argument(
        "--input",
        dest="inputs",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="rehearse: typed input value; repeat for each input",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")


def handle_cli(args: argparse.Namespace) -> int:
    action = str(getattr(args, "action", "list") or "list")
    pack_id = str(getattr(args, "pack", "") or "").strip()
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "list":
            rows = list_packs()
            if as_json:
                print(json.dumps({"ok": True, "packs": rows}, indent=2))
                return 0
            for row in rows:
                print(
                    f"{row['id']:10} {row['title']} — {row['summary']} "
                    f"({row['recipes']} recipe(s), {row['required_prerequisites']} "
                    "required prerequisite(s))"
                )
            print("")
            print("Use 'offgrid recipe-pack show PACK' or 'rehearse PACK --input KEY=VALUE'.")
            print(REHEARSAL_NOTE)
            return 0
        if action == "show":
            if not pack_id:
                raise RecipePackError("show needs a pack id; use 'list' to see packs")
            pack = get_pack(pack_id)
            if as_json:
                print(json.dumps(pack, indent=2))
            else:
                print(_format_pack_text(pack))
            return 0
        if action == "rehearse":
            if not pack_id:
                raise RecipePackError(
                    "rehearse needs a pack id; use 'list' to see packs"
                )
            inputs = _parse_inputs(getattr(args, "inputs", []) or [])
            result = rehearse_pack(pack_id, inputs)
            if as_json:
                print(json.dumps(result, indent=2))
            else:
                print(_format_rehearsal_text(result))
            return 0
        raise RecipePackError(f"unknown action: {action}")
    except RecipePackError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"recipe-pack: {exc}")
        return 2


__all__ = [
    "MAX_INPUT_KEYS",
    "PACKS",
    "PACK_BY_ID",
    "PRIVACY_NOTE",
    "REHEARSAL_NOTE",
    "SCHEMA_VERSION",
    "RecipePackError",
    "add_arguments",
    "catalog",
    "get_pack",
    "handle_cli",
    "list_packs",
    "rehearse_pack",
]
