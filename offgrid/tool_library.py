"""Community Tool Library Heavy Edition: heavy-tool skill sign-off and loans.

A sign-off is a local record that a named person confirmed a borrower's skill
for one tool. It is not a licence and does not replace the manufacturer manual
or local law. Heavy tools cannot be checked out without a current sign-off and
safety-card acknowledgement. No accounts, cloud, or automatic sharing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "tool_library.json"
CATEGORIES = ("hand", "power", "garden", "ladder", "trailer", "kitchen", "other")
CONDITIONS = ("good", "needs_clean", "damaged")


class ToolLibraryError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"tools": {}, "signoffs": {}, "loans": {}, "next_tool": 1, "next_signoff": 1, "next_loan": 1},
    )


def _card(tool: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        return safety_cards.get_card(tool.get("required_card") or "machinery")
    except ValueError:
        return safety_cards.get_card("machinery")


def add_tool(
    workspace: Any,
    name: str,
    *,
    category: str = "power",
    heavy: bool = True,
    required_card: str = "machinery",
    max_loan_days: Any = 7,
    notes: str = "",
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 100, "tool name", required=True)
    cat = str(category or "other").strip().lower()
    if cat not in CATEGORIES:
        raise ToolLibraryError(f"category must be one of: {', '.join(CATEGORIES)}")
    card = safety_cards.get_card(required_card)
    days = int(common.as_number(max_loan_days, "max loan days", low=1.0, high=90.0))
    state = _state(workspace)
    tool_id = f"tool-{int(state.get('next_tool', 1))}"
    state["next_tool"] = int(state.get("next_tool", 1)) + 1
    tool = {
        "id": tool_id,
        "name": clean_name,
        "category": cat,
        "heavy": bool(heavy),
        "required_card": card["id"],
        "max_loan_days": days,
        "notes": common.clean_text(notes, 300, "notes"),
        "status": "available",
        "added_at": common.now_iso(),
        "active_loan_id": None,
    }
    state.setdefault("tools", {})[tool_id] = tool
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Tool saved: {tool_id} {clean_name}. Heavy tool: {'yes' if tool['heavy'] else 'no'}. Required safety card: {card['id']}.",
        "tool": tool,
        "safety": card,
        "note": "A sign-off is a local record, not a licence. The borrower must still follow the manual and local rules.",
    }


def _get_tool(state: Mapping[str, Any], tool_id: Any) -> Dict[str, Any]:
    key = str(tool_id or "").strip().lower()
    tool = (state.get("tools") or {}).get(key)
    if not tool:
        raise ToolLibraryError(f"no tool with id {tool_id!r}. Run: offgrid tool-library list")
    return tool


def sign_off(
    workspace: Any,
    borrower: str,
    tool_id: str,
    *,
    skill: str,
    signed_by: str,
    safety_card_ack: bool = False,
    expires_on: Any = None,
    notes: str = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_borrower = common.clean_text(borrower, 80, "borrower", required=True)
    skill_text = common.clean_text(skill, 200, "skill", required=True)
    signer = common.clean_text(signed_by, 80, "signed by", required=True)
    if not safety_card_ack:
        raise ToolLibraryError("the qualified person must confirm the borrower reviewed the safety card (--safety-card-ack)")
    state = _state(workspace)
    tool = _get_tool(state, tool_id)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.date()
    expiry = common.parse_date(expires_on, "expires on") if expires_on not in (None, "") else today + timedelta(days=180)
    if expiry <= today:
        raise ToolLibraryError("sign-off expiry must be after today")
    if (expiry - today).days > 730:
        raise ToolLibraryError("sign-off expiry must be within 2 years")
    signoff_id = f"signoff-{int(state.get('next_signoff', 1))}"
    state["next_signoff"] = int(state.get("next_signoff", 1)) + 1
    card = _card(tool)
    row = {
        "id": signoff_id,
        "borrower": clean_borrower,
        "tool_id": tool["id"],
        "tool_name": tool["name"],
        "skill": skill_text,
        "signed_by": signer,
        "safety_card_ack": True,
        "safety_card_id": card["id"],
        "expires_on": expiry.isoformat(),
        "notes": common.clean_text(notes, 300, "notes"),
        "created_at": common.now_iso(current),
        "note": "Local skill sign-off record, not a licence or certificate.",
    }
    state.setdefault("signoffs", {})[signoff_id] = row
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Skill sign-off {signoff_id} saved: {signer} confirmed {clean_borrower} for {tool['name']} until {expiry.isoformat()}.",
        "signoff": row,
        "safety": card,
        "note": "A local record only. It is not a licence and does not replace training, the manual, or local law.",
    }


def checkout(
    workspace: Any,
    tool_id: str,
    borrower: str,
    *,
    signoff_id: str = "",
    due_on: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_borrower = common.clean_text(borrower, 80, "borrower", required=True)
    state = _state(workspace)
    tool = _get_tool(state, tool_id)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.date()
    if tool["status"] != "available":
        raise ToolLibraryError(f"{tool['name']} is not available (status: {tool['status']})")
    due = common.parse_date(due_on, "due on") if due_on not in (None, "") else today + timedelta(days=int(tool["max_loan_days"]))
    if due <= today:
        raise ToolLibraryError("due date must be after today")
    if (due - today).days > int(tool["max_loan_days"]):
        raise ToolLibraryError(f"due date is more than the {tool['max_loan_days']}-day limit for {tool['name']}")
    signoff = None
    card = _card(tool)
    if tool["heavy"]:
        if not signoff_id:
            raise ToolLibraryError(f"{tool['name']} is a heavy tool and needs a current skill sign-off. Run: offgrid tool-library sign-off \"{clean_borrower}\" {tool['id']} --skill \"...\" --signed-by \"...\" --safety-card-ack")
        signoff = (state.get("signoffs") or {}).get(str(signoff_id).strip().lower())
        if not signoff:
            raise ToolLibraryError(f"no sign-off with id {signoff_id!r}")
        if signoff["borrower"].casefold() != clean_borrower.casefold():
            raise ToolLibraryError("this sign-off belongs to a different borrower")
        if signoff["tool_id"] != tool["id"]:
            raise ToolLibraryError("this sign-off is for a different tool")
        expires = common.parse_date(signoff["expires_on"], "expires on")
        if expires < today:
            raise ToolLibraryError(f"sign-off {signoff['id']} expired on {expires.isoformat()}; renew it before checkout")
        if expires < due:
            raise ToolLibraryError(f"loan due date {due.isoformat()} is after sign-off expiry {expires.isoformat()}; shorten the loan or renew the sign-off")
        if not signoff.get("safety_card_ack"):
            raise ToolLibraryError("sign-off does not show safety-card acknowledgement")
    loan_id = f"loan-{int(state.get('next_loan', 1))}"
    state["next_loan"] = int(state.get("next_loan", 1)) + 1
    loan = {
        "id": loan_id,
        "tool_id": tool["id"],
        "tool_name": tool["name"],
        "borrower": clean_borrower,
        "signoff_id": signoff["id"] if signoff else "",
        "checked_out_at": common.now_iso(current),
        "due_on": due.isoformat(),
        "returned_at": None,
        "condition": "",
        "return_notes": "",
        "safety_card_id": card["id"],
    }
    state.setdefault("loans", {})[loan_id] = loan
    tool["status"] = "checked_out"
    tool["active_loan_id"] = loan_id
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{tool['name']} checked out to {clean_borrower} until {due.isoformat()} (loan {loan_id}).",
        "loan": loan,
        "safety": card,
        "note": "Handle the tool as the manual says. Stop and ask a qualified person if anything is damaged or unsafe.",
    }


def return_tool(workspace: Any, tool_id: str, *, condition: str = "good", notes: str = "") -> Dict[str, Any]:
    state = _state(workspace)
    tool = _get_tool(state, tool_id)
    loan_id = tool.get("active_loan_id")
    if tool["status"] != "checked_out" or not loan_id:
        raise ToolLibraryError(f"{tool['name']} is not checked out")
    cond = str(condition or "good").strip().lower()
    if cond not in CONDITIONS:
        raise ToolLibraryError(f"condition must be one of: {', '.join(CONDITIONS)}")
    loan = state["loans"][loan_id]
    loan["returned_at"] = common.now_iso()
    loan["condition"] = cond
    loan["return_notes"] = common.clean_text(notes, 300, "notes")
    tool["active_loan_id"] = None
    if cond == "damaged":
        tool["status"] = "maintenance"
    elif cond == "needs_clean":
        tool["status"] = "needs_clean"
    else:
        tool["status"] = "available"
    common.save_state(workspace, FILENAME, state)
    next_step = "Run: offgrid tool-library repair TOOL_ID --note \"what was fixed\"" if cond != "good" else "The tool is ready for the next borrower."
    if cond == "damaged":
        next_step = "Keep it out of use. " + next_step + " If you make a temporary repair, add a dated machine-first-aid label."
    return {
        "message": f"{tool['name']} returned in condition: {cond}. Status: {tool['status']}.",
        "tool": tool,
        "loan": loan,
        "next_step": next_step,
        "safety": _card(tool),
    }


def repair(workspace: Any, tool_id: str, *, note: str = "") -> Dict[str, Any]:
    clean_note = common.clean_text(note, 300, "note", required=True)
    state = _state(workspace)
    tool = _get_tool(state, tool_id)
    if tool["status"] not in ("maintenance", "needs_clean"):
        raise ToolLibraryError(f"{tool['name']} is not waiting for repair or cleaning")
    tool["status"] = "available"
    tool["repair_note"] = clean_note
    tool["repaired_at"] = common.now_iso()
    common.save_state(workspace, FILENAME, state)
    return {"message": f"{tool['name']} marked available after: {clean_note}", "tool": tool, "note": "The tool is marked available from your note. Check it is safe before the next borrower uses it."}


def list_tools(workspace: Any) -> List[Dict[str, Any]]:
    state = _state(workspace)
    return [state["tools"][key] for key in sorted(state.get("tools") or {})]


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    tools = list_tools(workspace)
    signoffs = [state["signoffs"][key] for key in sorted(state.get("signoffs") or {})]
    loans = [state["loans"][key] for key in sorted(state.get("loans") or [])]
    return {
        "configured": bool(tools),
        "tools": tools,
        "signoffs": signoffs,
        "loans": loans,
        "counts": {"tools": len(tools), "available": sum(1 for t in tools if t["status"] == "available"), "checked_out": sum(1 for t in tools if t["status"] == "checked_out")},
        "note": "Local library records only. Sign-offs are not licences. Nothing is shared or uploaded.",
    }


def format_status(report: Mapping[str, Any]) -> List[str]:
    lines = ["Community Tool Library Heavy Edition", f"Tools: {report['counts']['tools']}, available: {report['counts']['available']}, checked out: {report['counts']['checked_out']}"]
    if not report["tools"]:
        lines.append("  No tools yet. Run: offgrid tool-library add-tool \"Table saw\" --category power")
    for tool in report["tools"]:
        lines.append(
            f"  - {tool['id']}: {tool['name']} [{tool['status']}] heavy={'yes' if tool['heavy'] else 'no'} card={tool['required_card']} max {tool['max_loan_days']} days"
        )
    if report["signoffs"]:
        lines.append("Sign-offs:")
        for row in report["signoffs"]:
            lines.append(f"  - {row['id']}: {row['borrower']} for {row['tool_name']} signed by {row['signed_by']} until {row['expires_on']} (card {row['safety_card_id']})")
    if report["loans"]:
        lines.append("Loans:")
        for row in report["loans"]:
            lines.append(f"  - {row['id']}: {row['tool_name']} to {row['borrower']} due {row['due_on']}" + (f", returned {row['returned_at']} ({row['condition']})" if row.get("returned_at") else " (out)"))
    lines.append(report["note"])
    return lines
