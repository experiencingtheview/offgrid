"""Market day assistant: local inventory, owner-set labels and sales notes.

This tool keeps a local list of what you bring to market, prints labels for
the items you choose, and records sales for your own bookkeeping.

Price and guardrail note
-----------------------
The round request asks for pricing, but the project guardrails say no prices,
no checkout and no publishing.  This tool keeps both rules:

* OffGrid has no price database, no price suggestions, no price feed, no
  currency conversion, no checkout, no payment processing and no publishing.
* The owner types their own price text for a label.  OffGrid does not set or
  suggest a price.
* Sales are owner-entered bookkeeping only: quantity sold and the total from
  the owner's price.  No payment is processed.

Everything stays on this machine.  No network, account, telemetry or cloud.

Local rules
-----------
OffGrid does not know your market, health department or labeling rules.  Rules
differ by state, locality and market.  Check with your farmers market, local
health department or agriculture office before selling.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as _xml_escape

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "market.json"
SCHEMA_VERSION = 1
MAX_SALES = 2000
CENT = Decimal("0.01")

PRICE_NOTE = (
    "OffGrid has no price database, no price suggestions, no price feed, no "
    "checkout, no payment processing and no publishing. You type your own "
    "price text for labels. Sales are your own bookkeeping notes only; no "
    "payment is processed."
)

LOCAL_RULES_NOTE = (
    "OffGrid does not know your market, health department or labeling rules. "
    "Rules differ by state, locality and market. Check with your farmers "
    "market, local health department or agriculture office before selling."
)

_SAFETY_SOURCE_IDS: Tuple[str, ...] = ("usda-market-rules",)


class MarketError(ValueError):
    """A plain-language market input problem that the owner can fix."""


class MarketRefused(MarketError):
    """An owner action was refused, such as selling more than is in stock."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _text(value: Any, label: str, *, required: bool = False, limit: int = 120) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise MarketError(f"{label} cannot be empty")
    return text


def _number(value: Any, label: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool):
        raise MarketError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MarketError(f"{label} must be a number") from None
    if number != number or number < minimum:
        raise MarketError(f"{label} must be {minimum:g} or more")
    return round(number, 4)


def _money(value: Any, label: str = "price") -> Optional[Decimal]:
    """Parse an owner-typed price into cents, or return None when empty."""
    text = _clean(value, 40).replace(",", "")
    if not text:
        return None
    if text.startswith("$"):
        text = text[1:].strip()
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        raise MarketError(
            f"{label} must be a plain number like 3.50 for a sales total"
        ) from None
    if amount < 0:
        raise MarketError(f"{label} must be 0 or more")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "items": [], "sales": [], "updated_at": ""}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(Path(root).expanduser(), _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    items = raw.get("items")
    sales = raw.get("sales")
    if isinstance(items, list):
        state["items"] = [dict(row) for row in items if isinstance(row, Mapping)][:1000]
    if isinstance(sales, list):
        state["sales"] = [dict(row) for row in sales if isinstance(row, Mapping)][-MAX_SALES:]
    state["updated_at"] = str(raw.get("updated_at") or "")
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise MarketError("the market ledger path is not safe to write")
    write_private_json(
        base,
        path,
        {
            "version": SCHEMA_VERSION,
            "items": list(state.get("items") or [])[:1000],
            "sales": list(state.get("sales") or [])[-MAX_SALES:],
            "updated_at": state.get("updated_at") or "",
        },
        error_cls=MarketError,
        invalid_message="the market ledger path is not safe to write",
        failure_prefix="the market ledger could not be saved",
    )


def _log(root: Path, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, "action", "market", title, detail, meta=meta)
    except FieldLogError:
        pass


def _new_id(taken: set) -> str:
    while True:
        ident = uuid.uuid4().hex[:8]
        if ident not in taken:
            return ident


def _safety_block() -> Dict[str, Any]:
    return {
        "why": (
            "Food, label and vendor rules differ by state, locality and market. "
            "Selling without checking local rules can break a permit, labeling "
            "or food-safety requirement."
        ),
        "recognize": (
            "You plan to sell food or other goods at a market and have not "
            "checked the market's vendor rules or your local health or "
            "agriculture office."
        ),
        "safe_procedure": [
            "Ask the market manager what permits, labels and displays they require.",
            "Ask your local health department or agriculture office what rules apply to your products.",
            "Keep copies of any permits and labels with your market kit.",
            "Follow any local rules that are stricter than this note.",
        ],
        "stop_and_get_help": (
            "If you are unsure whether a product can be sold, do not sell it "
            "yet. Ask the market manager, local health department or "
            "agriculture office before you offer it."
        ),
        "sources": source_records(_SAFETY_SOURCE_IDS),
    }


class MarketDay:
    """Local market inventory, owner-set labels and bookkeeping sales notes."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    # -- internal ---------------------------------------------------------
    def _save(self) -> None:
        self._state["updated_at"] = utc_stamp(self.clock)
        _save_state(self.root, self._state)

    def _item(self, ident_or_name: Any) -> Dict[str, Any]:
        needle = _clean(ident_or_name, 120).casefold()
        if not needle:
            raise MarketError("give an item id or name")
        for row in self._state["items"]:
            if str(row.get("id") or "").casefold() == needle:
                return row
        for row in self._state["items"]:
            if str(row.get("name") or "").casefold() == needle:
                return row
        raise MarketError(f"no item found for: {ident_or_name}")

    # -- items ------------------------------------------------------------
    def add_item(
        self,
        name: Any,
        *,
        quantity: Any = 0.0,
        unit: str = "each",
        price: str = "",
        currency: str = "",
        category: str = "",
        note: str = "",
    ) -> Dict[str, Any]:
        label = _text(name, "item name", required=True, limit=120)
        amount = _number(quantity, "quantity")
        item = {
            "id": _new_id({str(row.get("id")) for row in self._state["items"]}),
            "name": label,
            "quantity": amount,
            "unit": _text(unit, "unit", limit=30) or "each",
            "price": _clean(price, 40),
            "currency": _text(currency, "currency", limit=12),
            "category": _text(category, "category", limit=60),
            "note": _text(note, "note", limit=300),
            "added_at": utc_stamp(self.clock),
            "updated_at": utc_stamp(self.clock),
        }
        self._state["items"].append(item)
        self._save()
        _log(self.root, "Market item added", label, item_id=item["id"])
        return dict(item)

    def list_items(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._state["items"]]

    def show_item(self, ident_or_name: Any) -> Dict[str, Any]:
        return dict(self._item(ident_or_name))

    def set_quantity(self, ident_or_name: Any, quantity: Any) -> Dict[str, Any]:
        item = self._item(ident_or_name)
        item["quantity"] = _number(quantity, "quantity")
        item["updated_at"] = utc_stamp(self.clock)
        self._save()
        return dict(item)

    def set_price(self, ident_or_name: Any, price: Any, currency: str = "") -> Dict[str, Any]:
        item = self._item(ident_or_name)
        item["price"] = _clean(price, 40)
        if currency is not None and str(currency).strip():
            item["currency"] = _text(currency, "currency", limit=12)
        item["updated_at"] = utc_stamp(self.clock)
        self._save()
        _log(
            self.root,
            "Owner set an item price text",
            str(item.get("name") or ""),
            item_id=item.get("id", ""),
        )
        return dict(item)

    def _label_lines(
        self, item: Mapping[str, Any], *, seller: str = "", note: str = ""
    ) -> List[str]:
        price = str(item.get("price") or "").strip()
        currency = str(item.get("currency") or "").strip()
        price_line = f"Price: {currency + ' ' if currency else ''}{price}" if price else "Price not set"
        lines = [str(item.get("name") or "")]
        lines.append(price_line)
        lines.append(
            f"{float(item.get('quantity') or 0):g} {item.get('unit') or 'each'} in stock"
        )
        if item.get("category"):
            lines.append(f"Category: {item['category']}")
        if item.get("note"):
            lines.append(f"Note: {item['note']}")
        seller_line = _clean(seller, 120)
        if seller_line:
            lines.append(f"Seller: {seller_line}")
        note_line = _clean(note, 300)
        if note_line:
            lines.append(note_line)
        return lines

    def label_text(
        self, ident_or_name: Any, *, seller: str = "", note: str = ""
    ) -> str:
        item = self._item(ident_or_name)
        return "\n".join(self._label_lines(item, seller=seller, note=note))

    def labels_svg(
        self,
        item_ids: Optional[Sequence[str]] = None,
        *,
        seller: str = "",
        note: str = "",
    ) -> str:
        if item_ids:
            items = [self._item(ident) for ident in item_ids]
        else:
            items = list(self._state["items"])
        width = 360
        line_height = 18
        blocks: List[str] = []
        y = 24
        if not items:
            blocks.append(
                f'<text x="12" y="{y}" font-family="monospace" font-size="14">No items yet.</text>'
            )
            y += line_height
        for item in items:
            for line in self._label_lines(item, seller=seller, note=note):
                blocks.append(
                    f'<text x="12" y="{y}" font-family="monospace" font-size="13">'
                    f"{_xml_escape(line)}</text>"
                )
                y += line_height
            y += 12
        height = max(60, y + 8)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">'
            f'<rect width="{width}" height="{height}" fill="#ffffff"/>'
            + "".join(blocks)
            + "</svg>\n"
        )

    def write_labels(
        self,
        out_path: Any,
        item_ids: Optional[Sequence[str]] = None,
        *,
        seller: str = "",
        note: str = "",
        fmt: str = "text",
    ) -> Dict[str, Any]:
        mode = _clean(fmt, 10).lower() or "text"
        if mode not in ("text", "svg"):
            raise MarketError("format must be text or svg")
        raw_path = str(out_path or "").strip()
        if not raw_path:
            raise MarketError("give an output path with --out PATH")
        target = Path(raw_path).expanduser()
        for guard in (target.parent, target):
            try:
                if is_link_like(guard):
                    raise MarketError("the label output path must not be a symbolic link")
            except OSError:
                raise MarketError("the label output path is not safe to write") from None
        if target.exists() and target.is_dir():
            raise MarketError("the label output path is a folder, not a file")
        if item_ids:
            payload = "".join(
                self.label_text(ident, seller=seller, note=note) + "\n\n"
                for ident in item_ids
            )
            if mode == "svg":
                payload = self.labels_svg(item_ids, seller=seller, note=note)
        elif mode == "svg":
            payload = self.labels_svg(None, seller=seller, note=note)
        else:
            payload = "".join(
                self.label_text(item["id"], seller=seller, note=note) + "\n\n"
                for item in self._state["items"]
            ) or "No items yet.\n"
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload, encoding="utf-8")
        except OSError as exc:
            raise MarketError(f"the label file could not be written: {exc}") from None
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        count = len(item_ids) if item_ids else len(self._state["items"])
        _log(
            self.root,
            "Wrote market labels to a local file",
            str(target.name),
            format=mode,
            items=count,
        )
        return {
            "path": str(target),
            "format": mode,
            "bytes": len(payload.encode("utf-8")),
            "sha256": digest,
            "items": count,
            "note": "Written only to the path you named. Nothing was published.",
        }

    # -- sales ------------------------------------------------------------
    def sell(
        self,
        item_id: Any,
        quantity: Any,
        *,
        note: str = "",
        date: str = "",
    ) -> Dict[str, Any]:
        item = self._item(item_id)
        amount = _number(quantity, "sale quantity")
        if amount <= 0:
            raise MarketError("sale quantity must be more than 0")
        stock = float(item.get("quantity") or 0.0)
        if amount > stock + 1e-9:
            raise MarketRefused(
                f"not enough stock for {item.get('name')}: {stock:g} in stock, {amount:g} requested"
            )
        price_text = str(item.get("price") or "").strip()
        if price_text:
            unit_price = _money(price_text, "item price")
            assert unit_price is not None
            total_value = (unit_price * Decimal(str(amount))).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            total_text = f"{total_value:.2f}"
            unit_price_text = f"{unit_price:.2f}"
        else:
            unit_price_text = ""
            total_text = ""
        item["quantity"] = round(stock - amount, 4)
        item["updated_at"] = utc_stamp(self.clock)
        sale = {
            "id": _new_id({str(row.get("id")) for row in self._state["sales"]}),
            "item_id": item.get("id", ""),
            "name": item.get("name", ""),
            "quantity": amount,
            "unit": item.get("unit", "each"),
            "unit_price": unit_price_text,
            "currency": item.get("currency", ""),
            "total": total_text,
            "date": _text(date, "date", limit=40),
            "note": _text(note, "note", limit=300),
            "created_at": utc_stamp(self.clock),
        }
        if not total_text:
            sale["note"] = (
                (sale["note"] + " ").strip()
                + "No price was set; units recorded without a money total."
            ).strip()
        self._state["sales"].append(sale)
        if len(self._state["sales"]) > MAX_SALES:
            self._state["sales"] = self._state["sales"][-MAX_SALES:]
        self._save()
        _log(
            self.root,
            "Recorded a market sale note",
            f"{amount:g} {item.get('unit', 'each')} of {item.get('name', '')}",
            item_id=item.get("id", ""),
        )
        return dict(sale)

    def sales(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, min(int(limit), MAX_SALES))
        except (TypeError, ValueError):
            count = 50
        return [dict(row) for row in self._state["sales"][-count:]]

    def sales_summary(self) -> Dict[str, Any]:
        totals: Dict[str, Decimal] = {}
        units = 0.0
        for row in self._state["sales"]:
            units += float(row.get("quantity") or 0.0)
            total_text = str(row.get("total") or "").strip()
            if not total_text:
                continue
            currency = str(row.get("currency") or "").strip()
            try:
                totals[currency] = totals.get(currency, Decimal("0")) + Decimal(total_text)
            except InvalidOperation:
                continue
        return {
            "sales_count": len(self._state["sales"]),
            "units_sold": round(units, 4),
            "totals_by_currency": {
                key: f"{value:.2f}" for key, value in sorted(totals.items())
            },
            "note": (
                "Owner-entered bookkeeping totals only. No payment was "
                "processed. Currency labels are whatever you typed; OffGrid "
                "does no conversion."
            ),
        }

    # -- rules and provenance --------------------------------------------
    def rules(self) -> Dict[str, Any]:
        return {
            "note": LOCAL_RULES_NOTE,
            "price_note": PRICE_NOTE,
            "safety": _safety_block(),
            "sources": source_records(_SAFETY_SOURCE_IDS),
        }

    def summary(self) -> Dict[str, Any]:
        return {
            "items_count": len(self._state["items"]),
            "sales": self.sales_summary(),
            "rules": LOCAL_RULES_NOTE,
            "price_note": PRICE_NOTE,
            "sources": source_records(_SAFETY_SOURCE_IDS),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(_SAFETY_SOURCE_IDS)


# ---------------------------------------------------------------------------
# formatting helpers
# ---------------------------------------------------------------------------
def format_item(item: Mapping[str, Any]) -> str:
    price = str(item.get("price") or "").strip()
    currency = str(item.get("currency") or "").strip()
    price_line = f"{currency + ' ' if currency else ''}{price}" if price else "price not set"
    lines = [
        f"{item.get('name', '')} [{item.get('id', '')}]",
        f"  In stock: {float(item.get('quantity') or 0):g} {item.get('unit') or 'each'}",
        f"  Owner price: {price_line}",
    ]
    if item.get("category"):
        lines.append(f"  Category: {item['category']}")
    if item.get("note"):
        lines.append(f"  Note: {item['note']}")
    return "\n".join(lines)


def format_list(items: Sequence[Mapping[str, Any]]) -> str:
    if not items:
        return "No market items are saved yet. Add one with: offgrid market item-add --name \"Tomatoes\" --quantity 12 --price 3.50"
    return "\n\n".join(format_item(item) for item in items)


def format_sale(sale: Mapping[str, Any]) -> str:
    total = str(sale.get("total") or "").strip()
    currency = str(sale.get("currency") or "").strip()
    total_line = f"{currency + ' ' if currency else ''}{total}" if total else "no money total"
    line = (
        f"{sale.get('created_at', '')} {sale.get('name', '')} x "
        f"{float(sale.get('quantity') or 0):g} {sale.get('unit', '')} = {total_line}"
    )
    if sale.get("note"):
        line += f" ({sale['note']})"
    return line


def format_summary(data: Mapping[str, Any]) -> str:
    summary = data.get("sales") if isinstance(data.get("sales"), Mapping) else data
    totals = summary.get("totals_by_currency") if isinstance(summary, Mapping) else {}
    lines = [
        "Market day summary",
        f"  Items: {data.get('items_count', 0)}",
        f"  Sales notes: {summary.get('sales_count', 0)}",
        f"  Units sold: {float(summary.get('units_sold') or 0):g}",
    ]
    if isinstance(totals, Mapping) and totals:
        for currency, total in totals.items():
            label = currency or "(no currency)"
            lines.append(f"  Total {label}: {total}")
    else:
        lines.append("  Totals: none recorded yet")
    lines.append(f"  Price note: {PRICE_NOTE}")
    lines.append(f"  Local rules: {LOCAL_RULES_NOTE}")
    return "\n".join(lines)


def format_rules(data: Mapping[str, Any]) -> str:
    lines = [str(data.get("note") or LOCAL_RULES_NOTE), "", str(data.get("price_note") or PRICE_NOTE), ""]
    safety = data.get("safety")
    if isinstance(safety, Mapping):
        lines.append("Why it matters: " + str(safety.get("why") or ""))
        lines.append("How to spot it: " + str(safety.get("recognize") or ""))
        lines.append("Safe steps:")
        for step in safety.get("safe_procedure") or []:
            lines.append(f"  - {step}")
        lines.append("Stop and get help: " + str(safety.get("stop_and_get_help") or ""))
        for row in safety.get("sources") or []:
            lines.append(f"Source: {row.get('publisher')}, {row.get('title')} ({row.get('url')})")
    return "\n".join(lines)


def format_sources(rows: Sequence[Mapping[str, Any]]) -> str:
    return "\n".join(
        f"{row.get('publisher')}, {row.get('title')} ({row.get('url')}): {row.get('supports')}"
        for row in rows
    )


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register the ``offgrid market`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="summary",
        choices=[
            "item-add",
            "item-list",
            "item-show",
            "price-set",
            "quantity-set",
            "label",
            "labels",
            "sale",
            "sales",
            "summary",
            "rules",
            "sources",
        ],
        help="item-add, item-list, item-show, price-set, quantity-set, label, labels, sale, sales, summary, rules or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="item id or name")
    parser.add_argument("--name", default="", help="item name for item-add")
    parser.add_argument("--quantity", default=None, help="item quantity in stock")
    parser.add_argument("--unit", default="each", help="unit such as each, bunch, loaf or jar")
    parser.add_argument("--price", default="", help="your own price text, such as 3.50 (no price lookup)")
    parser.add_argument("--currency", default="", help="your own currency label, such as USD")
    parser.add_argument("--category", default="", help="item category")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--seller", default="", help="seller name for labels")
    parser.add_argument("--out", default="", help="exact path for written labels; nothing is published")
    parser.add_argument("--format", dest="fmt", choices=["text", "svg"], default="text", help="label file format")
    parser.add_argument("--date", default="", help="sale date")
    parser.add_argument("--item", default="", help="item id or name")
    parser.add_argument("--amount", default=None, help="quantity for sale or quantity-set")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, default=str))


def handle_cli(args: argparse.Namespace) -> int:
    """Run one ``offgrid market`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "summary") or "summary"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    item_ref = str(getattr(args, "item", "") or "").strip() or value
    try:
        market = MarketDay(workspace)
        if action == "item-add":
            item = market.add_item(
                getattr(args, "name", "") or value,
                quantity=getattr(args, "quantity", None) if getattr(args, "quantity", None) is not None else 0.0,
                unit=getattr(args, "unit", "each") or "each",
                price=getattr(args, "price", "") or "",
                currency=getattr(args, "currency", "") or "",
                category=getattr(args, "category", "") or "",
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json(item)
            else:
                print(format_item(item))
                print(PRICE_NOTE)
            return 0
        if action == "item-list":
            items = market.list_items()
            if as_json:
                _print_json({"items": items, "count": len(items)})
            else:
                print(format_list(items))
            return 0
        if action == "item-show":
            item = market.show_item(item_ref)
            if as_json:
                _print_json(item)
            else:
                print(format_item(item))
            return 0
        if action == "price-set":
            item = market.set_price(
                item_ref,
                getattr(args, "price", "") or "",
                getattr(args, "currency", "") or "",
            )
            if as_json:
                _print_json(item)
            else:
                print(format_item(item))
                print(PRICE_NOTE)
            return 0
        if action == "quantity-set":
            amount = getattr(args, "amount", None)
            if amount is None:
                amount = getattr(args, "quantity", None)
            if amount is None:
                raise MarketError("give a quantity with --amount or --quantity")
            item = market.set_quantity(item_ref, amount)
            if as_json:
                _print_json(item)
            else:
                print(format_item(item))
            return 0
        if action == "label":
            text = market.label_text(
                item_ref,
                seller=getattr(args, "seller", "") or "",
                note=getattr(args, "note", "") or "",
            )
            if as_json:
                _print_json({"text": text})
            else:
                print(text)
            return 0
        if action == "labels":
            out_path = str(getattr(args, "out", "") or "").strip()
            if not out_path:
                raise MarketError("give --out PATH to write labels. Nothing is published.")
            result = market.write_labels(
                out_path,
                [item_ref] if item_ref else None,
                seller=getattr(args, "seller", "") or "",
                note=getattr(args, "note", "") or "",
                fmt=getattr(args, "fmt", "text") or "text",
            )
            if as_json:
                _print_json(result)
            else:
                print(f"Wrote {result['items']} label(s) to {result['path']}.")
                print(result["note"])
            return 0
        if action == "sale":
            amount = getattr(args, "amount", None)
            if amount is None:
                amount = getattr(args, "quantity", None)
            if amount is None:
                raise MarketError("give the quantity sold with --amount")
            sale = market.sell(
                item_ref,
                amount,
                note=getattr(args, "note", "") or "",
                date=getattr(args, "date", "") or "",
            )
            if as_json:
                _print_json(sale)
            else:
                print(format_sale(sale))
                print("Bookkeeping note only. No payment was processed.")
            return 0
        if action == "sales":
            try:
                limit = int(getattr(args, "amount", None) or 50)
            except (TypeError, ValueError):
                limit = 50
            rows = market.sales(limit)
            if as_json:
                _print_json({"sales": rows, "count": len(rows)})
            elif not rows:
                print("No sales notes yet.")
            else:
                for row in rows:
                    print(format_sale(row))
            return 0
        if action == "summary":
            data = market.summary()
            if as_json:
                _print_json(data)
            else:
                print(format_summary(data))
            return 0
        if action == "rules":
            data = market.rules()
            if as_json:
                _print_json(data)
            else:
                print(format_rules(data))
            return 0
        if action == "sources":
            rows = market.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                print(format_sources(rows))
            return 0
        raise MarketError(f"unknown action: {action}")
    except MarketRefused as exc:
        print(f"Market action refused: {exc}")
        return 1
    except (MarketError, OSError) as exc:
        print(f"Market day could not finish: {exc}")
        return 2


__all__ = [
    "CENT",
    "LOCAL_RULES_NOTE",
    "MarketDay",
    "MarketError",
    "MarketRefused",
    "PRICE_NOTE",
    "SCHEMA_VERSION",
    "add_arguments",
    "format_item",
    "format_list",
    "format_rules",
    "format_sale",
    "format_sources",
    "format_summary",
    "handle_cli",
]
