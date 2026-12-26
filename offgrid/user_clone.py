"""Clone of the User: answers only from one person's recordings, with citations.

Any person can be set up as a local clone. Every answer is labeled as an AI
clone, uses only sentences from that person's own saved recordings, and shows
a citation for each sentence. No model, network, account, or cloud service is
used. The person must give explicit consent, and can revoke it at any time.
Revoking stops new recordings and answers but keeps the saved records.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import safety_cards, wow_common as common

FILENAME = "user_clone.json"
STOPWORDS = frozenset(
    "a an and are as at be but by did do does for from had has have how i if in is it its me my of on or our she so that the their them then there these they this to was we were what when where which who why will with you your".split()
)


CloneError = common.WowError


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"people": {}})


def _people(state: Dict[str, Any]) -> Dict[str, Any]:
    people = state.get("people")
    if not isinstance(people, dict):
        people = {}
        state["people"] = people
    return people


def _same_display_name(left: Any, right: Any) -> bool:
    return " ".join(str(left or "").split()).casefold() == " ".join(str(right or "").split()).casefold()


def _validate_existing_profile(profile: Any, name: str) -> Dict[str, Any]:
    if not isinstance(profile, dict):
        raise CloneError("the saved clone entry is invalid. Saved data was not changed.")
    stored_name = profile.get("name")
    if not isinstance(stored_name, str) or not _same_display_name(stored_name, name):
        raise CloneError(
            f"the name {name!r} matches the saved clone ID for a different display name ({stored_name!r}). Use the saved name or choose a different name. Saved data was not changed."
        )
    return profile


def _profile(state: Dict[str, Any], person: str) -> Dict[str, Any]:
    key = common.slug(person, "person")
    people = _people(state)
    if key not in people:
        raise CloneError(f"no clone is set up for {person!r}. Run: offgrid user-clone configure \"NAME\" --consent --owner \"YOU\"")
    return _validate_existing_profile(people[key], person)


def _require_consent(profile: Dict[str, Any]) -> None:
    if not profile.get("consent"):
        raise CloneError(
            f"consent for {profile['name']} is revoked or missing. The clone cannot take new recordings or answer questions until the person gives consent again with configure --consent."
        )


def _summary(profile: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "person": profile["name"],
        "owner": profile.get("owner", ""),
        "consent": bool(profile.get("consent")),
        "consented_at": profile.get("consented_at"),
        "revoked_at": profile.get("revoked_at"),
        "recording_count": len(profile.get("recordings") or []),
        "query_count": len(profile.get("queries") or []),
        "label": f"AI CLONE of {profile['name']} (not the real person)",
        "answers_only_from_recordings": True,
    }


def configure(workspace: Any, person: str, *, consent: bool = False, owner: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    name = common.clean_text(person, 80, "person name", required=True)
    owner_name = common.clean_text(owner, 80, "owner")
    if not consent:
        raise CloneError(
            "explicit consent from the person is required. Ask the person first, then run configure with --consent. The person can revoke at any time."
        )
    state = _state(workspace)
    key = common.slug(name, "person name")
    people = _people(state)
    if key in people:
        profile = _validate_existing_profile(people[key], name)
    else:
        profile = {
            "name": name,
            "recordings": [],
            "queries": [],
        }
    profile["name"] = name
    profile["owner"] = owner_name or profile.get("owner", "")
    profile["consent"] = True
    profile["consented_at"] = common.now_iso(now)
    profile["revoked_at"] = None
    profile["label"] = f"AI CLONE of {name} (not the real person)"
    people[key] = profile
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Local AI clone set up for {name}. Every answer will be labeled as an AI clone and will use only {name}'s saved recordings, with citations.",
        "profile": _summary(profile),
        "notes": [
            "This is not the real person. OffGrid does not use a model, network, or cloud service to answer.",
            "Any person can be set up. Each person's recordings are separate and never used for another person.",
            "Revoke with: offgrid user-clone revoke \"NAME\". Revoking keeps the saved recordings.",
        ],
        "safety": [safety_cards.get_card("user_clone")],
    }


def add_recording(
    workspace: Any,
    person: str,
    title: str,
    text: str,
    *,
    recorded_on: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    profile = _profile(state, person)
    _require_consent(profile)
    clean_title = common.clean_text(title, 120, "recording title", required=True)
    body = common.clean_long_text(text, 20000, "recording text", required=True)
    day = common.today(now)
    recorded = common.parse_date(recorded_on, "recorded on") if recorded_on not in (None, "") else day
    if recorded > day:
        raise CloneError("recorded on date cannot be in the future")
    rows = profile.setdefault("recordings", [])
    recording = {
        "id": f"rec-{len(rows) + 1}",
        "title": clean_title,
        "text": body,
        "recorded_on": recorded.isoformat(),
        "added_at": common.now_iso(now),
    }
    rows.append(recording)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved recording {recording['id']} for {profile['name']}: {clean_title}. Answers will cite it as [{recording['id']}].",
        "recording": {"id": recording["id"], "title": clean_title, "recorded_on": recording["recorded_on"], "characters": len(body)},
        "label": profile["label"],
        "note": "Stored locally in this workspace. Nothing is uploaded. Only this person's recordings are used for this clone.",
    }


def _tokens(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9']+", str(text or "").lower())
    return [word for word in words if len(word) >= 2 and word not in STOPWORDS]


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", str(text or ""))
    return [part.strip() for part in parts if part.strip()]


def ask(workspace: Any, person: str, question: str, *, limit: Any = 3, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    profile = _profile(state, person)
    _require_consent(profile)
    clean_question = common.clean_text(question, 500, "question", required=True)
    count = int(common.as_number(limit, "citation limit", low=1.0, high=5.0))
    wanted = set(_tokens(clean_question))
    if not wanted:
        raise CloneError("question needs some words to search for")
    ranked: List[Dict[str, Any]] = []
    for recording in profile.get("recordings") or []:
        for sentence in _sentences(recording.get("text", "")):
            words = set(_tokens(sentence))
            overlap = wanted & words
            if not overlap:
                continue
            score = len(overlap) / len(wanted)
            ranked.append(
                {
                    "recording_id": recording["id"],
                    "title": recording["title"],
                    "recorded_on": recording["recorded_on"],
                    "excerpt": sentence,
                    "match_score": round(score, 3),
                }
            )
    ranked.sort(key=lambda row: (-row["match_score"], row["recording_id"]))
    citations = ranked[:count]
    rows = profile.setdefault("queries", [])
    query = {
        "id": f"q-{len(rows) + 1}",
        "question": clean_question,
        "at": common.now_iso(now),
        "answered_from_recordings": bool(citations),
        "citation_ids": [f"[{row['recording_id']}]" for row in citations],
    }
    rows.append(query)
    common.save_state(workspace, FILENAME, state)
    label = f"AI CLONE of {profile['name']} (not the real person)"
    if citations:
        answer = " ".join(f"{row['excerpt']} [{row['recording_id']}]" for row in citations)
        message = (
            f"{label}. Answer built only from {profile['name']}'s saved recordings with citations. "
            "It may repeat old words and may not reflect what the person thinks now."
        )
    else:
        answer = f"I do not have a recording from {profile['name']} that answers that."
        message = f"{label}. No matching recording was found, so no answer was generated. Nothing was invented."
    return {
        "ai_clone": True,
        "simulated_person": False,
        "label": label,
        "person": profile["name"],
        "question": clean_question,
        "answer": answer,
        "answered_from_recordings": bool(citations),
        "citations": citations,
        "query_id": query["id"],
        "message": message,
        "note": "This is an AI clone, not the real person. Every quoted sentence comes from a saved local recording and shows its citation. It does not give consent, medical, legal, or financial advice.",
        "safety": [safety_cards.get_card("user_clone")],
    }


def revoke(workspace: Any, person: str, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    profile = _profile(state, person)
    already = not profile.get("consent")
    profile["consent"] = False
    profile["revoked_at"] = profile.get("revoked_at") if already else common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Consent revoked for {profile['name']}. New recordings and answers are refused. Saved records are kept and were not deleted."
        if not already
        else f"Consent for {profile['name']} was already revoked.",
        "profile": _summary(profile),
        "recording_count_kept": len(profile.get("recordings") or []),
        "safety": [safety_cards.get_card("user_clone")],
    }


def recordings(workspace: Any, person: str) -> Dict[str, Any]:
    state = _state(workspace)
    profile = _profile(state, person)
    rows = [
        {"id": row["id"], "title": row["title"], "recorded_on": row["recorded_on"], "characters": len(row.get("text", ""))}
        for row in profile.get("recordings") or []
    ]
    return {
        "person": profile["name"],
        "count": len(rows),
        "recordings": rows,
        "label": profile["label"],
        "note": "Recording text stays local. Only this person's recordings are used for this clone.",
    }


def _valid_summary(profile: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(profile, dict):
        return None
    name = profile.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    for field in ("recordings", "queries"):
        value = profile.get(field)
        if value is not None and not isinstance(value, list):
            return None
    return _summary(profile)


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    people = _people(state)
    profiles: List[Dict[str, Any]] = []
    invalid_count = 0
    for profile in people.values():
        summary = _valid_summary(profile)
        if summary is None:
            invalid_count += 1
        else:
            profiles.append(summary)
    if not profiles and invalid_count:
        message = f"No valid user clones are set up; {invalid_count} saved clone entr{'y is' if invalid_count == 1 else 'ies are'} invalid and skipped. Saved data was not changed."
    elif not profiles:
        message = "No user clones are set up."
    else:
        message = f"{len(profiles)} local user clone(s) saved. All answers are labeled AI clones and cite the person's own recordings."
        if invalid_count:
            message += f" {invalid_count} saved clone entr{'y was' if invalid_count == 1 else 'ies were'} invalid and skipped. Saved data was not changed."
    return {
        "configured": bool(profiles),
        "count": len(profiles),
        "invalid_count": invalid_count,
        "people": sorted(profiles, key=lambda row: row["person"].lower()),
        "message": message,
        "note": "No model, network, account, or cloud service is used. Consent is required and can be revoked at any time. Nothing is deleted on revoke.",
        "safety": [safety_cards.get_card("user_clone")],
    }


def format_ask(result: Dict[str, Any]) -> List[str]:
    lines = [
        result["label"],
        "Question: " + result["question"],
        "Answer: " + result["answer"],
    ]
    if result["citations"]:
        lines.append("Citations:")
        for row in result["citations"]:
            lines.append(f"  [{row['recording_id']}] {row['title']} ({row['recorded_on']}): {row['excerpt']}")
    else:
        lines.append("Citations: none (no matching recording).")
    lines.append(result["note"])
    for card in result.get("safety") or []:
        lines.extend(safety_cards.format_card(card))
    return lines
