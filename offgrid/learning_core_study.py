"""Study guides and level self-tests for the core Learning Center topics.

Every topic outside Survival and Scavenging/Repair gets one complete study
guide in the same format as those domains: objectives, a plain-language
overview, key terms, active-recall questions, a scenario check, common
mistakes, a one-page checklist, a hands-on drill, spaced-review prompts, a
payoff, safety lines and provenance that points to the verified source cards.

The guide and the four level self-tests are self-contained and offline.  No
model, account, key or network is needed.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Sequence

from . import (
    learning_core_guides_a as _guides_a,
    learning_core_guides_b as _guides_b,
    learning_core_guides_c as _guides_c,
    learning_core_guides_d as _guides_d,
)


def _qa(pairs: Sequence[Any]) -> List[Dict[str, str]]:
    return [{"question": str(q), "answer": str(a)} for q, a in pairs]


def _terms(pairs: Sequence[Any]) -> List[Dict[str, str]]:
    return [{"term": str(t), "definition": str(d)} for t, d in pairs]


def _g(
    overview: Sequence[str],
    terms: Sequence[Any],
    recall: Sequence[Any],
    scenario: Sequence[str],
    mistakes: Sequence[str],
    checklist: Sequence[str],
) -> Dict[str, Any]:
    return {
        "level": 0,
        "overview": [str(item) for item in overview],
        "key_terms": _terms(terms),
        "recall": _qa(recall),
        "scenario": {
            "prompt": str(scenario[0]),
            "answer": str(scenario[1]),
            "explanation": str(scenario[2]),
        },
        "common_mistakes": [str(item) for item in mistakes],
        "summary_checklist": [str(item) for item in checklist],
    }


STUDY_GUIDES: Dict[str, Dict[str, Any]] = {}
for _source in (_guides_a, _guides_b, _guides_c, _guides_d):
    for _topic_id, _raw in _source.GUIDES.items():
        STUDY_GUIDES[_topic_id] = _g(*_raw)


LEVEL_SELF_TESTS: Dict[int, Dict[str, Any]] = {
    0: {
        "level": 0,
        "title": "Level 0 self-test: first safe steps across the core topics",
        "topics": [],
        "questions": _qa(
            [
                ("Which three parts does every small program have?", "Input, action and output."),
                ("How should you treat clear water from an unknown source?", "As unsafe until it is boiled or disinfected with local health guidance."),
                ("What belongs in a household emergency plan card?", "Contacts, meeting points, a check-in method and water, food, medicine and power needs."),
                ("What belongs at the front of a labeled food shelf?", "The oldest safe food, with dry goods resealed and kept cool and dry."),
                ("What must be true before you light a small fire?", "No burn ban, clear ground and overhead space, water or an extinguisher ready and someone watching."),
                ("Which electrical projects are safe for a beginner?", "Unplugged low-voltage battery projects only. Fixed wiring needs a qualified electrician."),
                ("How do you set a map and compass bearing?", "Orient the map to north, set the bearing and match it to a visible landmark."),
                ("What is the first thing to check when you find someone hurt?", "That the scene is safe, then call or plan to call local emergency services."),
            ]
        ),
        "task": "Make one household emergency card, check one food shelf and name the input, action and output of a small task.",
        "payoff": "You can now take a safe first step in coding, water, shelter, fire, first aid, power, navigation and household planning.",
    },
    1: {
        "level": 1,
        "title": "Level 1 self-test: safer routines for home, tools and the outdoors",
        "topics": [],
        "questions": _qa(
            [
                ("What do you do first when a small script crashes?", "Read the error and reproduce it with the same input."),
                ("How do you test a multimeter before trusting a reading?", "Check it on a known safe source first."),
                ("What must a bolt do before you tighten it with a wrench?", "Turn in smoothly by hand for several turns."),
                ("Which cooking setup is safe for a camp stove?", "Outdoors on a level spot, away from doors, windows and tents."),
                ("What do you do when a carbon monoxide alarm sounds?", "Move everyone to fresh air, call emergency services and wait for responders before re-entering."),
                ("How do you keep a compost pile healthy?", "About half greens and half browns, damp and turned, with no meat, oils or pet waste."),
                ("What do you do when a weather radio gives a severe warning for your area?", "Stop outdoor work, move to a safe building and keep listening for updates."),
                ("What must you have before testing a system you do not own?", "Written permission and a clear scope."),
            ]
        ),
        "task": "Run one clean-separate-cook-chill kitchen check, test your weather radio and practice a backstitch on scrap cloth.",
        "payoff": "You can now debug with evidence and handle water, heat, food, tools and radio alerts with safe routines.",
    },
    2: {
        "level": 2,
        "title": "Level 2 self-test: check systems, store supplies and read risk",
        "topics": [],
        "questions": _qa(
            [
                ("Why test a function with an edge input as well as a normal one?", "Edge inputs such as zero or empty text can fail even when a normal case passes."),
                ("What should a monthly smoke alarm check include?", "Press the test button, and replace the whole alarm 10 years from the manufacture date."),
                ("How do you respond when someone is unresponsive and not breathing normally?", "Call local emergency services at once and follow the dispatcher."),
                ("What makes a water filter right for the germs you worry about?", "Its label states that it removes those germs. Add another treatment if it does not."),
                ("Why use a fuse on a low-voltage battery circuit?", "It opens the circuit when the current is too high."),
                ("What repair shape and stitch suit a small tarp tear?", "A rounded patch slightly larger than the tear, sewn with small even backstitches."),
                ("When thunder is near, where do you go and how long do you wait?", "A substantial building or hard-topped vehicle, and at least 30 minutes after the last thunder."),
                ("What makes an account and its data safe to recover?", "A unique passphrase, two-factor authentication, offline recovery codes and a tested backup."),
            ]
        ),
        "task": "Check one smoke alarm, test a backup restore and rotate one storage shelf.",
        "payoff": "You can now check safety systems, protect supplies and respond to risks with a clear stop line.",
    },
    3: {
        "level": 3,
        "title": "Level 3 self-test: plan, automate and review with evidence",
        "topics": [],
        "questions": _qa(
            [
                ("What is the safest first run for a file-renaming automation?", "A dry run on dummy files, with a backup kept before the real run."),
                ("How do you find a fault in a low-voltage battery circuit?", "Disconnect the battery, check the meter on a known source and test one path at a time."),
                ("What should a home power audit start with?", "A list of each load with its watts and hours used per day."),
                ("Why dry garden seed fully before storing it?", "Damp seed can mold and spoil. Fully dry seed stores safely in a cool, clean, labeled container."),
                ("What do you do with a swollen can found in storage?", "Set it aside, do not eat it and discard it safely."),
                ("How do you make a radio net check-in clear?", "Give your call sign, a short message and wait for an acknowledgment."),
                ("What do you do when a wildfire warning comes and you must leave?", "Take your packed supplies, leave early by the planned route and follow official orders."),
                ("What belongs in a two-week household continuity plan?", "Water, food, medicine, power, money and contacts for fourteen days."),
                ("What is the first step after a device is lost?", "Contain the loss: lock the device, sign out sessions and change the passphrase."),
            ]
        ),
        "task": "Write one two-week household needs sheet, run a dry run of one small script and teach one stop line to a friend.",
        "payoff": "You can now plan, automate, store records and review risks with evidence and clear stop lines.",
    },
}


def attach_study_guides(
    topics: Sequence[Dict[str, Any]],
    field_tasks: Dict[str, Dict[str, Any]],
    lessons: Dict[str, Dict[str, Any]],
) -> int:
    """Attach one complete study guide to every core topic in ``topics``."""
    attached = 0
    by_level: Dict[int, List[str]] = {}
    for topic in topics:
        topic_id = str(topic.get("id") or "")
        if topic_id not in STUDY_GUIDES or topic.get("study_guide"):
            continue
        guide = copy.deepcopy(STUDY_GUIDES[topic_id])
        curriculum = topic.get("curriculum") if isinstance(topic.get("curriculum"), dict) else {}
        lesson = lessons.get(topic_id) if isinstance(lessons, dict) else None
        task = field_tasks.get(topic_id) if isinstance(field_tasks, dict) else None
        guide["topic_id"] = topic_id
        guide["title"] = str(topic.get("title") or topic_id)
        guide["objectives"] = [
            str(item)
            for item in ((lesson or {}).get("objectives") or curriculum.get("objectives") or [])
            if str(item).strip()
        ]
        guide["drill"] = {
            "title": str((task or {}).get("title") or curriculum.get("practice") or ""),
            "steps": [str(item) for item in ((task or {}).get("steps") or [])],
            "tools": [str(item) for item in ((task or {}).get("tools") or [])],
        }
        guide["spaced_review"] = [
            str(item) for item in (curriculum.get("review_prompts") or []) if str(item).strip()
        ]
        guide["payoff"] = str(curriculum.get("payoff") or "")
        guide["next_step"] = str(curriculum.get("next_step") or "")
        guide["level"] = int(topic.get("ladder_level") or guide.get("level") or 0)
        guide["stage"] = str(topic.get("stage") or "")
        safety = [str(item) for item in (topic.get("safety") or []) if str(item).strip()]
        if not safety:
            safety = [
                "This is educational practice, not certified trade, medical, legal or drone-operation advice. Follow local rules and use qualified help for real work.",
                "Stop and get help from a qualified professional or local emergency service if anything is outside this lesson's safe beginner scope.",
            ]
        explanation = topic.get("safety_explanation") or {}
        stop_line = str(explanation.get("stop_line") or "").strip()
        if stop_line and not any("stop" in line.lower() for line in safety):
            safety.append(stop_line)
        topic["safety"] = list(safety)
        guide["safety"] = safety
        guide["safety_explanation"] = copy.deepcopy(explanation)
        guide["source_ids"] = [
            str(card_id) for card_id in ((topic.get("provenance") or {}).get("source_ids") or [])
        ]
        guide["provenance"] = copy.deepcopy(topic.get("provenance") or {})
        topic["study_guide"] = guide
        attached += 1
        by_level.setdefault(guide["level"], []).append(topic_id)
    for level in LEVEL_SELF_TESTS:
        LEVEL_SELF_TESTS[level]["topics"] = list(by_level.get(level, []))
    return attached


def study_guide_for(topic_id: str) -> Optional[Dict[str, Any]]:
    """Return a safe copy of one core study guide, or None."""
    guide = STUDY_GUIDES.get(str(topic_id or ""))
    return copy.deepcopy(guide) if guide else None


def self_tests() -> List[Dict[str, Any]]:
    """Return the four core level self-tests in level order."""
    return [copy.deepcopy(LEVEL_SELF_TESTS[level]) for level in sorted(LEVEL_SELF_TESTS)]
