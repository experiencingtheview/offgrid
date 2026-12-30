"""Scale chat context and memory to the device instead of truncating blindly.

A phone-hub model has a small context window.  Sending every earlier turn
wastes that window, and simply dropping old turns loses facts the person
already gave.  This module keeps the newest turns, writes a short summary of
the older turns (a local deterministic summary, or a supplied summarizer such
as the active model), and retrieves the few older lines and saved local notes
that match the current question.

No network, database or third-party package is used.  The functions take plain
messages and return plain data, so the same logic can be tested with simulated
phone, small-computer and workstation profiles.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

MIN_BUDGET_CHARS = 400

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_SENTENCE_RE = re.compile(r"^(.+?[.!?])(?:\s|$)")
_STOPWORDS = frozenset(
    """
    about above after again also and any are because been before being between
    both but can could did does doing done for from further had has have having
    her here hers him his how into its just like make many more most much must
    not now off once only other our ours out over own same she should some such
    than that the their theirs them then there these they this those through
    too under until very was were what when where which while who whom why will
    with would you your yours
    """.split()
)


@dataclass(frozen=True)
class ContextProfile:
    """Char budget and retrieval limits for one device class."""

    name: str
    max_chars: int
    keep_recent: int
    summary_chars: int
    retrieve_limit: int
    memory_limit: int
    note: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "max_chars": self.max_chars,
            "keep_recent": self.keep_recent,
            "summary_chars": self.summary_chars,
            "retrieve_limit": self.retrieve_limit,
            "memory_limit": self.memory_limit,
            "note": self.note,
        }


PROFILES: Dict[str, ContextProfile] = {
    "phone_low": ContextProfile(
        name="phone_low",
        max_chars=2400,
        keep_recent=2,
        summary_chars=280,
        retrieve_limit=2,
        memory_limit=2,
        note="small phone: two newest turns, a short summary and two retrieved lines",
    ),
    "phone": ContextProfile(
        name="phone",
        max_chars=5000,
        keep_recent=4,
        summary_chars=450,
        retrieve_limit=3,
        memory_limit=2,
        note="phone hub: newest turns, a summary and a few relevant older lines",
    ),
    "small": ContextProfile(
        name="small",
        max_chars=10000,
        keep_recent=6,
        summary_chars=700,
        retrieve_limit=4,
        memory_limit=3,
        note="small computer: more recent turns, summary and saved notes",
    ),
    "workhorse": ContextProfile(
        name="workhorse",
        max_chars=16000,
        keep_recent=6,
        summary_chars=800,
        retrieve_limit=4,
        memory_limit=3,
        note="laptop or desktop: longer recent history with retrieval",
    ),
    "workstation": ContextProfile(
        name="workstation",
        max_chars=28000,
        keep_recent=8,
        summary_chars=1100,
        retrieve_limit=6,
        memory_limit=4,
        note="large machine: long recent history, summary and more retrieved notes",
    ),
}


def _android_environment() -> bool:
    prefix = os.environ.get("PREFIX", "")
    return "com.termux" in prefix or os.environ.get("ANDROID_ROOT") is not None


def profile_for(
    *,
    tier: str = "",
    android: Optional[bool] = None,
    ram_gb: Any = 0.0,
    context_chars: Any = -1,
) -> ContextProfile:
    """Choose the context profile for a device; an explicit budget caps it."""

    device_tier = str(tier or "").strip().lower()
    try:
        ram = float(ram_gb or 0.0)
    except (TypeError, ValueError):
        ram = 0.0
    is_android = _android_environment() if android is None else bool(android)
    if device_tier == "phone" or is_android:
        base = PROFILES["phone_low"] if 0 < ram < 4.5 else PROFILES["phone"]
    elif device_tier in ("small_computer", "pi", "mini_pc") or (0 < ram < 9.0):
        base = PROFILES["small"]
    elif device_tier in ("high_kit", "workstation", "server") or ram >= 32.0:
        base = PROFILES["workstation"]
    else:
        base = PROFILES["workhorse"]
    try:
        requested = int(context_chars)
    except (TypeError, ValueError):
        requested = -1
    if requested > 0 and requested < base.max_chars:
        cap = max(MIN_BUDGET_CHARS, requested)
        keep = 2 if cap < 3000 else min(base.keep_recent, 3)
        summary = min(base.summary_chars, max(100, cap // 6))
        retrieve = 2 if cap < 3000 else min(base.retrieve_limit, 3)
        memory = 2 if cap < 3000 else min(base.memory_limit, 3)
        return replace(
            base,
            name="custom",
            max_chars=cap,
            keep_recent=keep,
            summary_chars=summary,
            retrieve_limit=retrieve,
            memory_limit=memory,
            note=f"budget capped to {cap} characters by the context setting",
        )
    return base


def _tokens(text: str) -> List[str]:
    return [
        word
        for word in _TOKEN_RE.findall(str(text or "").lower())
        if word not in _STOPWORDS
    ]


def _score(query: str, text: str) -> float:
    query_words = set(_tokens(query))
    text_words = set(_tokens(text))
    if not query_words or not text_words:
        return 0.0
    shared = query_words & text_words
    if not shared:
        return 0.0
    return len(shared) / len(query_words) + 0.25 * len(shared) / len(text_words)


def _one_line(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _clip(text: Any, limit: int) -> str:
    value = _one_line(text)
    limit = int(limit)
    if limit <= 0:
        return ""
    if len(value) <= limit:
        return value
    if limit <= 3:
        return value[:limit]
    return value[: limit - 3].rstrip() + "..."


def _first_sentence(text: Any, limit: int) -> str:
    value = _one_line(text)
    if not value:
        return ""
    found = _SENTENCE_RE.match(value)
    if found:
        value = found.group(1).strip()
    return _clip(value, limit)


def _normalise_messages(messages: Iterable[Any]) -> List[Dict[str, str]]:
    clean: List[Dict[str, str]] = []
    for item in messages or ():
        if isinstance(item, Mapping):
            role = item.get("role")
            content = item.get("content")
        else:
            role = getattr(item, "role", None)
            content = getattr(item, "content", None)
        role_text = str(role or "").strip().lower()
        if role_text not in ("user", "assistant", "system", "tool"):
            role_text = "user"
        content_text = str(content or "").strip()
        if not content_text:
            continue
        clean.append({"role": role_text, "content": content_text})
    return clean


def _role_label(role: str) -> str:
    if role == "user":
        return "User"
    if role == "assistant":
        return "Assistant"
    if role == "system":
        return "System"
    return "Tool"


def deterministic_summary(
    messages: Sequence[Mapping[str, Any]], max_chars: int
) -> str:
    """Build a bounded summary of older turns without a model call."""

    limit = int(max_chars)
    if limit <= 0 or not messages:
        return ""
    prefix = f"Earlier conversation summary ({len(messages)} messages): "
    if len(prefix) + 24 > limit:
        prefix = "Earlier summary: "
        if len(prefix) + 12 > limit:
            return _clip("Earlier: " + "; ".join(str(m.get("content") or "") for m in messages), limit)
    budget = limit - len(prefix)
    parts: List[str] = []
    used = 0
    # Keep the newest older turns when the summary budget is small.  Retrieved
    # relevant lines cover older details that matter to the current question.
    for message in reversed(list(messages)):
        role = _role_label(str(message.get("role") or "user"))
        snippet = _first_sentence(message.get("content"), 120)
        if not snippet:
            continue
        separator = " | " if parts else ""
        piece = f"{role}: {snippet}"
        room = budget - used - len(separator)
        if len(piece) > room:
            if not parts and room >= len(role) + 8:
                piece = f"{role}: {_clip(snippet, room - len(role) - 2)}"
            else:
                break
        parts.append(piece)
        used += len(separator) + len(piece)
    parts.reverse()
    return _clip(prefix + " | ".join(parts), limit)


def retrieve_messages(
    query: str, messages: Sequence[Mapping[str, Any]], limit: int = 3
) -> List[Dict[str, Any]]:
    """Return older messages that share words with the question."""

    ranked: List[Dict[str, Any]] = []
    for index, message in enumerate(messages):
        score = _score(query, str(message.get("content") or ""))
        if score <= 0.0:
            continue
        ranked.append(
            {
                "index": index,
                "role": str(message.get("role") or "user"),
                "content": str(message.get("content") or ""),
                "score": round(score, 4),
            }
        )
    ranked.sort(key=lambda item: (-item["score"], -item["index"]))
    return ranked[: max(0, int(limit))]


def _memory_text(item: Any) -> str:
    if isinstance(item, Mapping):
        value = item.get("text", item.get("content", ""))
    elif isinstance(item, str):
        value = item
    else:
        value = getattr(item, "text", "") or getattr(item, "content", "")
    return str(value or "").strip()


def retrieve_memories(
    query: str, notes: Iterable[Any], limit: int = 3
) -> List[Dict[str, Any]]:
    """Rank saved local notes by word overlap with the question."""

    ranked: List[Dict[str, Any]] = []
    seen = set()
    for item in notes or ():
        text = _memory_text(item)
        if not text or text in seen:
            continue
        seen.add(text)
        score = _score(query, text)
        if score <= 0.0:
            continue
        ranked.append({"text": text, "score": round(score, 4)})
    ranked.sort(key=lambda item: -item["score"])
    return ranked[: max(0, int(limit))]


def _message_chars(messages: Sequence[Mapping[str, Any]]) -> int:
    if not messages:
        return 0
    return sum(len(str(m.get("content") or "")) for m in messages) + 2 * (
        len(messages) - 1
    )


def _trim_context(messages: List[Dict[str, str]], budget_chars: int) -> None:
    """Trim system/context blocks in place until they fit ``budget_chars``."""

    while messages and _message_chars(messages) > budget_chars:
        overflow = _message_chars(messages) - budget_chars
        first = messages[0]
        if first.get("role") == "system" and len(messages) > 1:
            new_len = len(first["content"]) - overflow - 1
            if new_len >= 40:
                first["content"] = _clip(first["content"], new_len)
            else:
                messages.pop(0)
            continue
        if len(messages) > 1:
            messages.pop(0)
            continue
        content = first["content"]
        new_len = len(content) - overflow
        if new_len <= 0:
            messages.clear()
        else:
            first["content"] = _clip(content, new_len)


def _memory_block(
    notes: Sequence[Mapping[str, Any]], cap: int
) -> tuple[Optional[Dict[str, str]], int]:
    if cap < 60 or not notes:
        return None, 0
    header = "Saved notes that may help (from local memory):"
    lines: List[str] = []
    used = len(header) + 1
    for note in notes:
        line = "- " + _clip(note.get("text"), 200)
        if used + len(line) + 1 > cap:
            continue
        lines.append(line)
        used += len(line) + 1
    if not lines:
        return None, 0
    content = header + "\n" + "\n".join(lines)
    return {"role": "system", "content": content}, len(content)


def _retrieval_block(
    query: str, older: Sequence[Mapping[str, Any]], cap: int, limit: int
) -> tuple[Optional[Dict[str, str]], int, int]:
    if cap < 60 or not older or limit <= 0:
        return None, 0, 0
    ranked = retrieve_messages(query, older, limit=limit)
    if not ranked:
        return None, 0, 0
    header = "Relevant earlier lines from this chat:"
    lines: List[str] = []
    used = len(header) + 1
    included = 0
    for item in ranked:
        room = cap - used - 1 - 12  # room for role label, "- " and newline
        if room < 24:
            continue
        snippet = _clip(item["content"], min(200, room))
        line = f"- {_role_label(item['role'])}: {snippet}"
        if used + len(line) + 1 > cap:
            continue
        lines.append(line)
        used += len(line) + 1
        included += 1
    if not lines:
        return None, 0, 0
    content = header + "\n" + "\n".join(lines)
    return {"role": "system", "content": content}, len(content), included


def plan_context(
    messages: Iterable[Any],
    query: str,
    *,
    profile: Optional[ContextProfile] = None,
    memory_notes: Iterable[Any] = (),
    summarizer: Optional[Callable[[List[Dict[str, str]], int], str]] = None,
) -> Dict[str, Any]:
    """Return bounded context messages plus stats for one chat turn.

    The returned ``messages`` do not include the current user question.  A
    caller sends the main system prompt, these context messages, then the
    current user question.
    """

    chosen = profile or PROFILES["phone"]
    budget = max(MIN_BUDGET_CHARS, int(chosen.max_chars))
    query_text = str(query or "")
    history = _normalise_messages(messages)
    original_chars = sum(len(m["content"]) for m in history)
    available = max(0, budget - len(query_text))
    errors: List[str] = []

    # 1. Saved local memory relevant to the question (never all notes).
    memory_cap = min(chosen.summary_chars, max(80, available // 4)) if available else 0
    memory_ranked = retrieve_memories(query_text, memory_notes, chosen.memory_limit)
    memory_msg, memory_chars = _memory_block(memory_ranked, memory_cap)
    history_budget = max(0, available - (memory_chars + 2 if memory_msg else 0))

    kept: List[Dict[str, str]] = []
    older: List[Dict[str, str]] = []
    summary = ""
    summary_source = "none"
    retrieved_count = 0
    kept_count = 0
    summary_msg: Optional[Dict[str, str]] = None
    retrieval_msg: Optional[Dict[str, str]] = None

    history_total = _message_chars(history)
    if not history:
        kept = []
    elif history_total <= history_budget:
        kept = [dict(m) for m in history]
    else:
        # 2. Reserve room for a summary and relevant lines, keep newest turns.
        summary_cap = min(chosen.summary_chars, max(100, history_budget // 4))
        retrieve_cap = min(chosen.summary_chars, max(0, history_budget // 5))
        if history_budget < 700:
            summary_cap = min(summary_cap, max(80, history_budget // 5))
            retrieve_cap = min(retrieve_cap, max(0, history_budget // 6))
        recent_cap = max(0, history_budget - summary_cap - retrieve_cap - 8)
        kept_reverse: List[Dict[str, str]] = []
        used = 0
        for message in reversed(history):
            cost = len(message["content"]) + (2 if kept_reverse else 0)
            if used + cost <= recent_cap:
                kept_reverse.append(dict(message))
                used += cost
                continue
            if not kept_reverse and recent_cap >= 20:
                kept_reverse.append(
                    {
                        "role": message["role"],
                        "content": _clip(message["content"], recent_cap),
                    }
                )
            break
        kept_reverse.reverse()
        kept = kept_reverse
        older = [dict(m) for m in history[: len(history) - len(kept)]]
        if not older and len(history) > len(kept):
            older = [dict(m) for m in history[:1]]
            kept = [dict(m) for m in history[1:]]
            _trim_context(kept, history_budget)

        if older:
            if callable(summarizer):
                try:
                    value = summarizer([dict(m) for m in older], summary_cap)
                    if isinstance(value, str) and value.strip():
                        summary = _clip(
                            "Earlier conversation summary: " + value.strip(),
                            summary_cap,
                        )
                        summary_source = "model"
                except Exception as exc:  # noqa: BLE001 - fall back locally
                    errors.append(f"summarizer failed: {type(exc).__name__}")
            if not summary:
                summary = deterministic_summary(older, summary_cap)
                summary_source = "deterministic" if summary else "none"
            if summary:
                summary_msg = {"role": "system", "content": summary}
            retrieval_msg, _retrieved_chars, retrieved_count = _retrieval_block(
                query_text, older, retrieve_cap, chosen.retrieve_limit
            )

    # 3. Memory first, then summary/retrieval, then the kept recent turns.
    context: List[Dict[str, str]] = []
    if memory_msg:
        context.append(memory_msg)
    if summary_msg:
        context.append(summary_msg)
    if retrieval_msg:
        context.append(retrieval_msg)
    context.extend(kept)
    _trim_context(context, available)

    # Stats from the final context (trimming may have removed a block).
    final_summary_used = bool(summary) and any(
        summary[:24] in message["content"]
        for message in context
        if message.get("role") == "system"
    )
    final_retrieved = 0
    final_notes = 0
    for message in context:
        if message.get("role") != "system":
            continue
        content = message["content"]
        if content.startswith("Relevant earlier lines"):
            final_retrieved += sum(1 for line in content.splitlines() if line.startswith("- "))
        elif content.startswith("Saved notes that may help"):
            final_notes += sum(1 for line in content.splitlines() if line.startswith("- "))
    kept_count = sum(1 for message in context if message.get("role") != "system")
    output_chars = len(query_text) + _message_chars(context)
    stats: Dict[str, Any] = {
        "profile": chosen.name,
        "budget_chars": budget,
        "input_messages": len(history),
        "kept_messages": kept_count,
        "summarized_messages": len(older) if kept or summary else 0,
        "retrieved_messages": final_retrieved,
        "retrieved_notes": final_notes,
        "original_chars": original_chars,
        "output_chars": output_chars,
        "summary_chars": len(summary) if final_summary_used else 0,
        "summary_source": summary_source if final_summary_used else "none",
        "memory_available": len(memory_ranked),
        "compact": len(older) > 0,
        "within_budget": output_chars <= budget,
        "errors": errors,
    }
    return {
        "messages": context,
        "stats": stats,
        "summary": summary if final_summary_used else "",
        "memory": [
            message["content"]
            for message in context
            if message.get("role") == "system"
            and message["content"].startswith("Saved notes that may help")
        ],
        "retrieved": final_retrieved,
    }
