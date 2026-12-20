"""Guided local AI security fix runs for the OffGrid Command Center.

The runner reviews local security checks, lets a local model analyze the
issues and order a small allowlist of safe actions that the user confirmed,
applies only those confirmed actions, rechecks, and saves a redacted report.
It never runs shell commands, changes firewalls, or uses a cloud service.
"""

from __future__ import annotations

import copy
import inspect
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .models import Completion, Message
from .private_state import read_private_json, safe_state_path, utc_stamp, write_private_json
from .security_center import redact_secrets

STATE_DIRECTORY = ".offgrid/command-center"
STATE_FILENAME = "security-autofix.json"
HISTORY_FILENAME = "security-autofix-history.json"
SCHEMA_VERSION = 1
MAX_HISTORY = 10
MAX_MODEL_REPLY_CHARS = 60_000
MAX_STEPS = 8
MAX_MANUAL_STEPS = 8
MAX_REMAINING = 10
MAX_TEXT_CHARS = 400
AUTOFIX_ACTION_IDS = (
    "tighten_permissions",
    "revoke_stale_devices",
    "redact_workspace_secrets",
    "verify_runtime",
)
AUTOFIX_ACTION_LABELS = {
    "tighten_permissions": "tighten private file permissions",
    "revoke_stale_devices": "revoke stale paired hub devices",
    "redact_workspace_secrets": (
        "redact detected secrets in workspace files (a private local undo copy "
        "keeps the original text until undo)"
    ),
    "verify_runtime": "verify runtime and model hashes (read-only)",
}


class SecurityAutofixError(Exception):
    """Raised when an AI security fix run cannot start or read its state."""


def _call_provider(provider: Any, messages: Sequence[Message]) -> Any:
    chat = getattr(provider, "chat", None)
    if callable(chat):
        try:
            parameters = list(inspect.signature(chat).parameters.values())
        except (TypeError, ValueError):
            parameters = []
        accepts_kwargs = any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            or parameter.name == "max_tokens"
            for parameter in parameters
        ) or not parameters
        if accepts_kwargs:
            return chat(messages, max_tokens=700)
        return chat(messages)
    if callable(provider):
        return provider(messages)
    raise SecurityAutofixError("the local model provider cannot answer chat")


def _extract_reply_text(result: Any) -> str:
    if isinstance(result, Completion):
        return str(result.text or "")
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] if isinstance(choices[0], dict) else {}
            message = first.get("message") if isinstance(first, dict) else None
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
        for key in ("content", "text", "reply"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    for attr in ("text", "content"):
        value = getattr(result, attr, None)
        if isinstance(value, str):
            return value
    return ""


def _find_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = text.strip()
    if not raw or len(raw) > MAX_MODEL_REPLY_CHARS:
        return None
    candidates: List[str] = [raw]
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    candidates[:0] = [block.strip() for block in fenced if block.strip()]
    decoder = json.JSONDecoder()
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            direct = json.loads(candidate)
        except ValueError:
            direct = None
        if isinstance(direct, dict):
            return direct
        for match in re.finditer(r"\{", candidate):
            try:
                value, _ = decoder.raw_decode(candidate[match.start() :])
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    return None


def _clean_text(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    if not isinstance(value, str):
        return ""
    return redact_secrets(value.strip(), limit)


def _clean_text_list(value: Any, limit: int, max_items: int) -> List[str]:
    if not isinstance(value, list):
        return []
    out: List[str] = []
    seen = set()
    for item in value:
        text = _clean_text(item, limit)
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
        if len(out) >= max_items:
            break
    return out


def _parse_ai_plan(
    reply: str, allowed_tokens: Sequence[str]
) -> Tuple[List[str], str, List[str]]:
    obj = _find_json_object(reply)
    if obj is None:
        raise ValueError("the local model did not return valid JSON")
    raw_actions = obj.get("actions", [])
    if not isinstance(raw_actions, list):
        raise ValueError("the local model did not return an action list")
    allowed = set(allowed_tokens)
    actions: List[str] = []
    for item in raw_actions[:MAX_STEPS]:
        token = item.get("id") if isinstance(item, dict) else item
        if not isinstance(token, str) or not token.strip():
            raise ValueError("the local model returned an invalid action")
        token = token.strip()
        if token not in allowed:
            raise ValueError("the local model chose an action that is not available")
        if token not in actions:
            actions.append(token)
    summary = _clean_text(obj.get("summary"), MAX_TEXT_CHARS)
    manual = _clean_text_list(obj.get("manual_steps"), 300, MAX_MANUAL_STEPS)
    return actions, summary, manual


def _brief_review(review: Any) -> Dict[str, Any]:
    data = review if isinstance(review, dict) else {}
    counts_raw = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    counts: Dict[str, int] = {}
    for key in ("pass", "warn", "fail", "skip"):
        try:
            counts[key] = max(0, int(counts_raw.get(key, 0) or 0))
        except (TypeError, ValueError):
            counts[key] = 0
    findings = data.get("findings")
    try:
        findings_total = max(0, int(data.get("findings_total") or 0))
    except (TypeError, ValueError):
        findings_total = 0
    if findings_total == 0 and isinstance(findings, list):
        findings_total = len(findings)
    overall = str(data.get("overall") or "warn").lower()
    if overall not in ("ok", "warn", "fail"):
        overall = "warn"
    return {"overall": overall, "counts": counts, "findings_total": findings_total}


def _has_issues(brief: Dict[str, Any]) -> bool:
    counts = brief.get("counts", {})
    return (
        brief.get("overall") in ("warn", "fail")
        or int(counts.get("warn", 0)) > 0
        or int(counts.get("fail", 0)) > 0
        or int(brief.get("findings_total", 0)) > 0
    )


def has_open_issues(review: Any) -> bool:
    """Return True when a security review has any open warning or finding."""
    return _has_issues(_brief_review(review))


def _issue_count(brief: Dict[str, Any]) -> int:
    counts = brief.get("counts", {})
    return (
        int(counts.get("warn", 0))
        + int(counts.get("fail", 0))
        + int(brief.get("findings_total", 0))
    )


def _remaining_issues(review: Any) -> List[Dict[str, Any]]:
    data = review if isinstance(review, dict) else {}
    issues: List[Dict[str, Any]] = []
    checks = data.get("checks") if isinstance(data.get("checks"), list) else []
    for item in checks:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "").lower()
        if status not in ("warn", "fail"):
            continue
        issues.append(
            {
                "kind": "check",
                "id": _clean_text(item.get("id"), 80),
                "title": _clean_text(item.get("title") or item.get("id") or "Check", 160),
                "status": status,
                "detail": _clean_text(item.get("detail"), 300),
                "hint": _clean_text(item.get("hint"), 300),
            }
        )
        if len(issues) >= MAX_REMAINING:
            return issues
    findings = data.get("findings") if isinstance(data.get("findings"), list) else []
    for item in findings:
        if not isinstance(item, dict):
            continue
        issues.append(
            {
                "kind": "finding",
                "check": _clean_text(item.get("check"), 80),
                "severity": _clean_text(item.get("severity"), 40),
                "title": _clean_text(item.get("title") or item.get("message") or "Finding", 200),
                "message": _clean_text(item.get("message"), 300),
                "path": _clean_text(item.get("path"), 240),
                "line": item.get("line") if isinstance(item.get("line"), int) else None,
                "remediation": _clean_text(item.get("remediation"), 300),
            }
        )
        if len(issues) >= MAX_REMAINING:
            break
    return issues


def _clean_step(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    action = _clean_text(item.get("action"), 80)
    if not action:
        return None
    undo_id = item.get("undo_id")
    return {
        "action": action,
        "title": _clean_text(item.get("title") or action, 160),
        "ok": bool(item.get("ok")),
        "detail": _clean_text(item.get("detail"), 300),
        "undoable": bool(item.get("undoable")),
        "undo_id": undo_id[:80] if isinstance(undo_id, str) else "",
        "read_only": bool(item.get("read_only")),
    }


def _history_entry(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    ident = _clean_text(item.get("id"), 80)
    if not ident:
        return None
    status = str(item.get("status") or "manual")
    if status not in ("clean", "fixed", "partial", "manual"):
        status = "manual"
    steps: List[Dict[str, Any]] = []
    raw_steps = item.get("steps") if isinstance(item.get("steps"), list) else []
    for raw in raw_steps[:MAX_STEPS]:
        cleaned = _clean_step(raw)
        if cleaned:
            steps.append(
                {
                    "action": cleaned["action"],
                    "title": cleaned["title"],
                    "ok": cleaned["ok"],
                    "undoable": cleaned["undoable"],
                    "undo_id": cleaned["undo_id"],
                }
            )
    raw_undo = item.get("undo_ids") if isinstance(item.get("undo_ids"), list) else []
    undo_ids = [
        value[:80]
        for value in raw_undo[:MAX_STEPS]
        if isinstance(value, str) and value
    ]
    return {
        "id": ident,
        "finished_at": _clean_text(item.get("finished_at"), 60),
        "status": status,
        "ai_used": bool(item.get("ai_used")),
        "summary": _clean_text(item.get("summary"), MAX_TEXT_CHARS),
        "message": _clean_text(item.get("message"), MAX_TEXT_CHARS),
        "steps": steps,
        "undo_ids": undo_ids,
    }


def _clean_issue(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    kind = str(item.get("kind") or "").lower()
    if kind not in ("check", "finding"):
        return None
    out: Dict[str, Any] = {"kind": kind}
    for key, limit in (
        ("id", 80),
        ("check", 80),
        ("title", 200),
        ("status", 20),
        ("detail", 300),
        ("hint", 300),
        ("severity", 40),
        ("message", 300),
        ("path", 240),
        ("remediation", 300),
    ):
        value = item.get(key)
        if isinstance(value, str) and value:
            out[key] = _clean_text(value, limit)
    line = item.get("line")
    if isinstance(line, int) and not isinstance(line, bool) and line >= 0:
        out["line"] = line
    return out


class SecurityAutofix:
    """Run one autonomous local security fix pass and keep the last report."""

    def __init__(
        self,
        root: Path,
        security: Any,
        actions: Any,
        *,
        provider_factory: Optional[Callable[[], Any]] = None,
        on_provider: Optional[Callable[[Any], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.security = security
        self.actions = actions
        self.provider_factory = provider_factory
        self.on_provider = on_provider
        self.clock = clock or time.time
        self.state_dir = self.root / STATE_DIRECTORY
        self.state_path = self.state_dir / STATE_FILENAME
        self.history_path = self.state_dir / HISTORY_FILENAME
        self._run_lock = threading.Lock()

    def _now(self) -> str:
        try:
            return utc_stamp(self.clock)
        except Exception:  # noqa: BLE001 - timestamps must not stop a fix run
            return utc_stamp()

    def _review(self) -> Dict[str, Any]:
        try:
            report = self.security.review(run_network=True)
        except Exception as exc:  # noqa: BLE001 - surface a safe message
            raise SecurityAutofixError(
                "the security review could not run: " + redact_secrets(str(exc), 200)
            ) from None
        if not isinstance(report, dict):
            raise SecurityAutofixError("the security review returned no report")
        return report

    def _eligible_actions(
        self, review: Dict[str, Any], preview: Dict[str, Any]
    ) -> Dict[str, Dict[str, Any]]:
        raw_actions = preview.get("actions") if isinstance(preview.get("actions"), list) else []
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in raw_actions:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                by_id[item["id"]] = item
        candidates: Dict[str, Dict[str, Any]] = {}
        perm = by_id.get("tighten_permissions") or {}
        if perm.get("available") is True and perm.get("apply_supported") is not False:
            candidates["tighten_permissions"] = {
                "action": "tighten_permissions",
                "options": None,
                "read_only": False,
                "description": "Set private OffGrid file permissions to owner-only.",
            }
        hub = by_id.get("revoke_paired_device") or {}
        stale_ids = hub.get("stale_ids") if isinstance(hub.get("stale_ids"), list) else []
        if (
            hub.get("available") is True
            and hub.get("apply_supported") is not False
            and stale_ids
        ):
            candidates["revoke_stale_devices"] = {
                "action": "revoke_paired_device",
                "options": {"stale": True},
                "read_only": False,
                "description": "Revoke stale paired hub devices that were not seen recently.",
                "stale_count": len(stale_ids),
            }
        redact = by_id.get("redact_workspace_secrets") or {}
        if redact.get("available") is True and redact.get("apply_supported") is not False:
            candidates["redact_workspace_secrets"] = {
                "action": "redact_workspace_secrets",
                "options": None,
                "read_only": False,
                "description": (
                    "Replace detected hard-coded secret values in workspace text "
                    "files with a placeholder."
                ),
            }
        verify = by_id.get("verify_runtime") or {}
        checks = review.get("checks") if isinstance(review.get("checks"), list) else []
        local_models = next(
            (
                item
                for item in checks
                if isinstance(item, dict) and item.get("id") == "local_models"
            ),
            {},
        )
        if (
            verify.get("available") is True
            and verify.get("apply_supported") is not False
            and str(local_models.get("status") or "").lower() == "pass"
        ):
            candidates["verify_runtime"] = {
                "action": "verify_runtime",
                "options": None,
                "read_only": True,
                "description": "Verify the installed engine and model hashes (read only).",
            }
        return candidates

    def available_actions(
        self, review: Any = None, preview: Any = None
    ) -> List[Dict[str, str]]:
        """Return the safe actions that the server can confirm and run now."""
        try:
            if review is None:
                review = self._review()
            if preview is None:
                preview = self.actions.preview()
        except Exception:  # noqa: BLE001 - keep the security page usable
            return []
        if not isinstance(review, dict) or not isinstance(preview, dict):
            return []
        candidates = self._eligible_actions(review, preview)
        return [
            {
                "id": token,
                "label": AUTOFIX_ACTION_LABELS.get(token, token.replace("_", " ")),
            }
            for token in candidates
        ]

    def _issue_lines(self, review: Dict[str, Any]) -> List[str]:
        lines: List[str] = []
        checks = review.get("checks") if isinstance(review.get("checks"), list) else []
        for item in checks:
            if not isinstance(item, dict):
                continue
            status = str(item.get("status") or "").lower()
            if status not in ("warn", "fail"):
                continue
            line = (
                f"- check {_clean_text(item.get('id'), 80)}: "
                f"{_clean_text(item.get('title'), 160)} — "
                f"{_clean_text(item.get('detail'), 300)}"
            )
            hint = _clean_text(item.get("hint"), 300)
            if hint:
                line += f" Hint: {hint}"
            lines.append(line)
        findings = review.get("findings") if isinstance(review.get("findings"), list) else []
        for item in findings[:10]:
            if not isinstance(item, dict):
                continue
            location = _clean_text(item.get("path"), 200) or "workspace"
            line_no = item.get("line")
            if isinstance(line_no, int) and not isinstance(line_no, bool) and line_no > 0:
                location += f":{line_no}"
            line = (
                f"- finding [{_clean_text(item.get('severity'), 40) or 'info'}] "
                f"{location}: {_clean_text(item.get('message'), 300)}"
            )
            remediation = _clean_text(item.get("remediation"), 300)
            if remediation:
                line += f" Fix: {remediation}"
            lines.append(line)
        try:
            events = self.security.events(50)
        except Exception:  # noqa: BLE001 - optional context
            events = []
        if isinstance(events, list):
            unack = sum(
                1
                for event in events
                if isinstance(event, dict) and not event.get("acknowledged")
            )
            if unack:
                lines.append(f"- {unack} unacknowledged local security event note(s).")
        return lines[:16]

    def _ask_ai(
        self,
        review: Dict[str, Any],
        candidates: Dict[str, Dict[str, Any]],
    ) -> Tuple[Optional[List[str]], str, List[str], str]:
        """Return (actions, summary, manual_steps, note) or (None, ...)."""
        if self.provider_factory is None:
            return None, "", [], "Local model is not configured."
        try:
            provider = self.provider_factory()
        except Exception as exc:  # noqa: BLE001 - continue with safe fixes
            detail = redact_secrets(str(exc), 200)
            return (
                None,
                "",
                [],
                "Local model is not ready"
                + (": " + detail if detail else "") + ".",
            )
        if provider is None or not (
            callable(getattr(provider, "chat", None)) or callable(provider)
        ):
            return None, "", [], "Local model is not ready."
        issue_lines = self._issue_lines(review)
        action_lines = [
            f"- {token}: {candidate['description']}"
            + (
                f" ({candidate['stale_count']} device(s))"
                if candidate.get("stale_count")
                else ""
            )
            for token, candidate in candidates.items()
        ]
        system = (
            "You are the OffGrid local security fix helper. Analyze the redacted local "
            "security issues and list the allowed safe actions in the order they should "
            "run. Pick every allowed action that directly helps with the issues; use "
            "manual steps only for what a safe action cannot fix. The program will run "
            "the allowed actions you list, then any remaining confirmed safe action. "
            "Do not run commands, do not invent tools, do not ask for secrets, "
            "and do not claim work you did not plan. Return only one JSON object with exactly "
            "these fields: {\"summary\": \"one short sentence\", \"actions\": [\"allowed "
            "action name\"], \"manual_steps\": [\"short step\"]}. Use only allowed action "
            "names. Use at most 4 manual steps. Do not use markdown fences or add text "
            "outside the JSON object."
        )
        user_parts = ["Local security issues:"]
        user_parts.extend(issue_lines or ["- No specific issue lines were available."])
        user_parts.append("")
        user_parts.append("Allowed safe actions:")
        user_parts.extend(action_lines or ["- None. Explain manual steps only."])
        messages = [
            Message(role="system", content=system),
            Message(role="user", content="\n".join(user_parts)),
        ]
        try:
            raw = _call_provider(provider, messages)
            if callable(self.on_provider):
                try:
                    self.on_provider(provider)
                except Exception:  # noqa: BLE001 - source memory is optional
                    pass
            text = _extract_reply_text(raw).strip()
            if len(text) > MAX_MODEL_REPLY_CHARS:
                raise ValueError("the local model reply is too large")
            actions, summary, manual = _parse_ai_plan(text, list(candidates.keys()))
            return actions, summary, manual, ""
        except Exception as exc:  # noqa: BLE001 - fall back to safe actions
            detail = redact_secrets(str(exc), 200)
            note = "The local model reply was not usable"
            if detail:
                note += ": " + detail
            return None, "", [], note + "."

    def _apply_candidates(
        self,
        selected_tokens: List[str],
        candidates: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        for token in selected_tokens:
            candidate = candidates.get(token)
            if not candidate:
                continue
            action_id = candidate["action"]
            try:
                raw = self.actions.apply(
                    action_id,
                    confirm=True,
                    options=copy.deepcopy(candidate.get("options")),
                )
                result = raw if isinstance(raw, dict) else {}
                ok = bool(result.get("ok", True))
                detail = _clean_text(
                    result.get("detail")
                    or result.get("summary")
                    or result.get("message")
                    or ("done" if ok else "not complete"),
                    300,
                )
                step = {
                    "action": action_id,
                    "title": _clean_text(
                        result.get("title") or action_id.replace("_", " "), 160
                    ),
                    "ok": ok,
                    "detail": detail,
                    "undoable": bool(result.get("undoable")),
                    "undo_id": str(result.get("undo_id") or ""),
                    "read_only": bool(candidate.get("read_only")),
                }
            except Exception as exc:  # noqa: BLE001 - keep going to other actions
                step = {
                    "action": action_id,
                    "title": action_id.replace("_", " "),
                    "ok": False,
                    "detail": redact_secrets(str(exc), 300),
                    "undoable": False,
                    "undo_id": "",
                    "read_only": bool(candidate.get("read_only")),
                }
            cleaned = _clean_step(step)
            if cleaned:
                steps.append(cleaned)
            if len(steps) >= MAX_STEPS:
                break
        return steps

    def _fallback_manual_steps(
        self, review: Dict[str, Any], ai_manual: List[str]
    ) -> List[str]:
        steps: List[str] = list(ai_manual)
        for issue in _remaining_issues(review):
            if len(steps) >= MAX_MANUAL_STEPS:
                break
            if issue.get("kind") == "check":
                title = issue.get("title") or issue.get("id") or "Security check"
                detail = issue.get("hint") or issue.get("detail") or ""
                text = _clean_text(
                    title + (": " + detail if detail else ""), 300
                )
            else:
                location = issue.get("path") or "workspace"
                if issue.get("line"):
                    location += f":{issue['line']}"
                remediation = (
                    issue.get("remediation")
                    or "review this finding and remove or rotate any exposed secret"
                )
                text = _clean_text(f"{location}: {remediation}", 300)
            if text and text not in steps:
                steps.append(text)
        return steps[:MAX_MANUAL_STEPS]

    def _store(self, report: Dict[str, Any]) -> Dict[str, Any]:
        payload = copy.deepcopy(report)
        payload.pop("stored", None)
        payload.pop("storage_note", None)
        try:
            if not safe_state_path(self.root, self.state_path):
                raise SecurityAutofixError(
                    "the AI security fix state path is not safe to write"
                )
            write_private_json(
                self.root,
                self.state_path,
                payload,
                error_cls=SecurityAutofixError,
                invalid_message="the AI security fix state path is not safe to write",
                failure_prefix="the AI security fix report could not be saved",
            )
            report["stored"] = True
        except Exception as exc:  # noqa: BLE001 - fixes already ran; keep the report
            report["stored"] = False
            report["storage_note"] = redact_secrets(str(exc), 200)
        if report.get("stored"):
            try:
                self._append_history(payload)
            except Exception:  # noqa: BLE001 - history is optional
                pass
        return report

    def _append_history(self, report: Dict[str, Any]) -> bool:
        entry = _history_entry(report)
        if not entry or not safe_state_path(self.root, self.history_path):
            return False
        runs: List[Dict[str, Any]] = []
        existing = read_private_json(self.root, self.history_path)
        if (
            isinstance(existing, dict)
            and existing.get("version") == SCHEMA_VERSION
            and isinstance(existing.get("runs"), list)
        ):
            for item in existing["runs"]:
                cleaned = _history_entry(item)
                if not cleaned:
                    continue
                if cleaned.get("id") == entry.get("id"):
                    continue
                runs.append(cleaned)
                if len(runs) >= MAX_HISTORY - 1:
                    break
        write_private_json(
            self.root,
            self.history_path,
            {"version": SCHEMA_VERSION, "runs": [entry] + runs},
            error_cls=SecurityAutofixError,
            invalid_message="the AI security fix history path is not safe to write",
            failure_prefix="the AI security fix history could not be saved",
        )
        return True

    def history(self, limit: int = MAX_HISTORY) -> List[Dict[str, Any]]:
        """Return bounded saved fix-run summaries, newest first."""
        try:
            count = max(1, min(int(limit), MAX_HISTORY))
        except (TypeError, ValueError):
            count = MAX_HISTORY
        raw = read_private_json(self.root, self.history_path)
        if not isinstance(raw, dict) or raw.get("version") != SCHEMA_VERSION:
            return []
        runs = raw.get("runs")
        if not isinstance(runs, list):
            return []
        out: List[Dict[str, Any]] = []
        for item in runs:
            if len(out) >= count:
                break
            cleaned = _history_entry(item)
            if cleaned:
                out.append(cleaned)
        return out

    def clear_history(self) -> Dict[str, Any]:
        """Remove saved fix-run summaries while keeping the latest report."""
        with self._run_lock:
            if not safe_state_path(self.root, self.history_path):
                raise SecurityAutofixError(
                    "the AI security fix history path is not safe to write"
                )
            cleared = len(self.history(MAX_HISTORY))
            write_private_json(
                self.root,
                self.history_path,
                {"version": SCHEMA_VERSION, "runs": []},
                error_cls=SecurityAutofixError,
                invalid_message="the AI security fix history path is not safe to write",
                failure_prefix="the AI security fix history could not be cleared",
            )
            return {
                "ok": True,
                "cleared": cleared,
                "detail": "Fix run history cleared. The latest fix report was kept.",
            }

    def _validate_confirmed_actions(
        self, confirmed_actions: Optional[Sequence[str]]
    ) -> Optional[List[str]]:
        if confirmed_actions is None:
            return None
        if isinstance(confirmed_actions, (str, bytes)) or not isinstance(
            confirmed_actions, (list, tuple)
        ):
            raise SecurityAutofixError(
                "confirmed_actions must be a list of safe action names"
            )
        out: List[str] = []
        for item in confirmed_actions:
            if not isinstance(item, str) or item not in AUTOFIX_ACTION_IDS:
                raise SecurityAutofixError("unknown AI security fix action")
            if item not in out:
                out.append(item)
        return out

    def run(
        self,
        confirm: bool = False,
        confirmed_actions: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        if confirm is not True:
            raise SecurityAutofixError(
                "confirm=true is required to start the local AI security fix run"
            )
        confirmed = self._validate_confirmed_actions(confirmed_actions)
        if not self._run_lock.acquire(blocking=False):
            raise SecurityAutofixError(
                "another local AI security fix run is already active"
            )
        try:
            return self._run_locked(confirmed)
        finally:
            self._run_lock.release()

    def _run_locked(self, confirmed: Optional[List[str]]) -> Dict[str, Any]:
        started_at = self._now()
        before = self._review()
        before_brief = _brief_review(before)
        if not _has_issues(before_brief):
            report: Dict[str, Any] = {
                "version": SCHEMA_VERSION,
                "id": uuid.uuid4().hex[:12],
                "started_at": started_at,
                "finished_at": self._now(),
                "status": "clean",
                "ai_used": False,
                "ai_note": "",
                "summary": "No security issues were found. Nothing needed a fix.",
                "message": "No security issues found. Nothing needed a fix.",
                "before": before_brief,
                "after": before_brief,
                "steps": [],
                "manual_steps": [],
                "remaining_issues": [],
                "undo_ids": [],
            }
            return self._store(report)

        preview: Dict[str, Any] = {}
        try:
            raw_preview = self.actions.preview()
            if isinstance(raw_preview, dict):
                preview = raw_preview
        except Exception:  # noqa: BLE001 - AI can still analyze manual steps
            preview = {}
        candidates = self._eligible_actions(before, preview)
        if confirmed is not None:
            confirmed_set = set(confirmed)
            candidates = {
                token: item
                for token, item in candidates.items()
                if token in confirmed_set
            }
        ai_actions, ai_summary, ai_manual, ai_note = self._ask_ai(before, candidates)
        ai_used = ai_actions is not None
        if ai_used:
            selected = list(ai_actions or [])
            for token in candidates:
                if token not in selected:
                    selected.append(token)
        else:
            selected = list(candidates.keys())

        steps = self._apply_candidates(selected, candidates)
        recheck_failed = False
        recheck_note = ""
        try:
            after = self._review()
        except SecurityAutofixError as exc:
            after = before
            recheck_failed = True
            recheck_note = _clean_text(
                "The recheck after safe fixes failed: " + str(exc), 300
            )
        after_brief = _brief_review(after)
        remaining_issues = _remaining_issues(after)
        manual_steps = self._fallback_manual_steps(after, ai_manual)
        if any(
            step.get("action") == "redact_workspace_secrets" and step.get("ok")
            for step in steps
        ):
            follow_up = (
                "Move the redacted values to environment variables or a secrets "
                "store, and update the app to use them."
            )
            if follow_up not in manual_steps and len(manual_steps) < MAX_MANUAL_STEPS:
                manual_steps.append(follow_up)
        real_ok = [step for step in steps if step.get("ok") and not step.get("read_only")]
        failed_real = [
            step for step in steps if not step.get("ok") and not step.get("read_only")
        ]
        failed_readonly = [
            step for step in steps if not step.get("ok") and step.get("read_only")
        ]
        if not ai_used:
            if real_ok:
                suffix = "Safe fixes ran without AI."
            elif any(step.get("ok") for step in steps):
                suffix = "Read-only verification ran without AI."
            elif failed_real:
                suffix = "No safe fix completed."
            else:
                suffix = "No safe automatic fix was available."
            ai_note = (ai_note + " " + suffix).strip()
        after_clean = not _has_issues(after_brief) and not recheck_failed
        prefix = "Local AI security fix" if ai_used else "Safe security fix"

        if after_clean:
            status = "fixed"
            message = f"{prefix} finished: all local checks pass now."
        elif real_ok:
            status = "partial"
            message = (
                f"{prefix} finished: {len(real_ok)} safe fix(es) applied; "
                f"{_issue_count(after_brief)} issue(s) still need review."
            )
        else:
            status = "manual"
            if failed_real:
                message = (
                    f"{prefix} could not apply a safe fix. "
                    "Review the steps and the model note."
                )
            else:
                message = (
                    f"{prefix} finished: {_issue_count(after_brief)} issue(s) "
                    "need manual review. Follow the steps below."
                )
        if failed_real and status != "manual":
            message += f" {len(failed_real)} action(s) did not complete."
        if failed_readonly:
            message += " Read-only runtime verification did not pass."
        if recheck_failed:
            message += " The recheck did not run; results may be stale."

        summary = ai_summary or (
            "Applied safe local fixes and listed the remaining steps."
            if real_ok or after_clean
            else "Reviewed local issues and listed manual steps."
        )
        report = {
            "version": SCHEMA_VERSION,
            "id": uuid.uuid4().hex[:12],
            "started_at": started_at,
            "finished_at": self._now(),
            "status": status,
            "ai_used": ai_used,
            "ai_note": ai_note,
            "recheck_failed": recheck_failed,
            "recheck_note": recheck_note,
            "summary": _clean_text(summary, MAX_TEXT_CHARS),
            "message": _clean_text(message, MAX_TEXT_CHARS),
            "before": before_brief,
            "after": after_brief,
            "steps": steps,
            "manual_steps": manual_steps,
            "remaining_issues": remaining_issues,
            "undo_ids": [step["undo_id"] for step in steps if step.get("undo_id")],
        }
        return self._store(report)

    def last_report(self) -> Dict[str, Any]:
        raw = read_private_json(self.root, self.state_path)
        if not isinstance(raw, dict) or raw.get("version") != SCHEMA_VERSION:
            return {}
        steps: List[Dict[str, Any]] = []
        if isinstance(raw.get("steps"), list):
            for item in raw["steps"][:MAX_STEPS]:
                cleaned = _clean_step(item)
                if cleaned:
                    steps.append(cleaned)
        issues: List[Dict[str, Any]] = []
        if isinstance(raw.get("remaining_issues"), list):
            for item in raw["remaining_issues"][:MAX_REMAINING]:
                cleaned_issue = _clean_issue(item)
                if cleaned_issue:
                    issues.append(cleaned_issue)
        before = _brief_review(raw.get("before"))
        after = _brief_review(raw.get("after"))
        undo_ids = raw.get("undo_ids") if isinstance(raw.get("undo_ids"), list) else []
        status = str(raw.get("status") or "manual")
        if status not in ("clean", "fixed", "partial", "manual"):
            status = "manual"
        return {
            "version": SCHEMA_VERSION,
            "id": _clean_text(raw.get("id"), 80),
            "started_at": _clean_text(raw.get("started_at"), 60),
            "finished_at": _clean_text(raw.get("finished_at"), 60),
            "status": status,
            "ai_used": bool(raw.get("ai_used")),
            "ai_note": _clean_text(raw.get("ai_note"), MAX_TEXT_CHARS),
            "recheck_failed": bool(raw.get("recheck_failed")),
            "recheck_note": _clean_text(raw.get("recheck_note"), 300),
            "summary": _clean_text(raw.get("summary"), MAX_TEXT_CHARS),
            "message": _clean_text(raw.get("message"), MAX_TEXT_CHARS),
            "stored": True,
            "before": before,
            "after": after,
            "steps": steps,
            "manual_steps": _clean_text_list(
                raw.get("manual_steps"), 300, MAX_MANUAL_STEPS
            ),
            "remaining_issues": issues,
            "undo_ids": [
                item[:80] for item in undo_ids[:MAX_STEPS] if isinstance(item, str)
            ],
        }
