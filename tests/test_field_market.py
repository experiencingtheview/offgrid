"""Tests for the Market Day Assistant (offgrid.field_market)."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from offgrid import field_market
from offgrid.field_market import (
    LOCAL_RULES_NOTE,
    MarketDay,
    MarketError,
    MarketRefused,
    PRICE_NOTE,
)


def _parser():
    parser = argparse.ArgumentParser(prog="offgrid market")
    field_market.add_arguments(parser)
    return parser


def _handle(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = field_market.handle_cli(_parser().parse_args(list(argv)))
    return code, out.getvalue()


class MarketDayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.market = MarketDay(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_add_item_with_owner_price_and_list(self) -> None:
        item = self.market.add_item(
            "Tomatoes", quantity=12, unit="lb", price="3.50", currency="USD", category="produce"
        )
        self.assertEqual(item["name"], "Tomatoes")
        self.assertEqual(item["price"], "3.50")
        self.assertEqual(item["currency"], "USD")
        items = self.market.list_items()
        self.assertEqual(len(items), 1)
        shown = self.market.show_item(item["id"])
        self.assertEqual(shown["quantity"], 12.0)
        # A second instance loads the saved ledger.
        self.assertEqual(len(MarketDay(self.root).list_items()), 1)

    def test_empty_price_is_labeled_not_set(self) -> None:
        item = self.market.add_item("Mystery jam", quantity=3, unit="jar")
        text = self.market.label_text(item["id"])
        self.assertIn("Mystery jam", text)
        self.assertIn("Price not set", text)
        self.assertNotIn("Price:", text)

    def test_label_text_and_svg_escape_xml(self) -> None:
        item = self.market.add_item(
            "Tomatoes & Basil <fresh>", quantity=5, price="4.25", currency="USD"
        )
        text = self.market.label_text(item["id"], seller="Sam's stall", note="Grown here")
        self.assertIn("Tomatoes & Basil <fresh>", text)
        self.assertIn("Price: USD 4.25", text)
        self.assertIn("Seller: Sam's stall", text)
        svg = self.market.labels_svg([item["id"]], seller="Sam's stall", note="Grown here")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("Tomatoes &amp; Basil &lt;fresh&gt;", svg)
        self.assertNotIn("<fresh>", svg)
        self.assertIn("4.25", svg)

    def test_write_labels_only_to_exact_owner_path(self) -> None:
        item = self.market.add_item("Bread", quantity=4, price="6.00", currency="USD")
        target = self.root / "labels" / "bread.txt"
        result = self.market.write_labels(target, [item["id"]], seller="Sam")
        self.assertEqual(Path(result["path"]), target)
        self.assertTrue(target.is_file())
        self.assertIn("Bread", target.read_text(encoding="utf-8"))
        self.assertEqual(len(result["sha256"]), 64)
        self.assertIn("Nothing was published", result["note"])
        # SVG goes to the named path too.
        svg_target = self.root / "labels" / "bread.svg"
        result = self.market.write_labels(svg_target, [item["id"]], fmt="svg")
        self.assertTrue(svg_target.read_text(encoding="utf-8").startswith("<svg"))
        self.assertEqual(result["format"], "svg")

    def test_write_labels_refuses_symlink_and_empty_path(self) -> None:
        self.market.add_item("Bread", quantity=4, price="6.00")
        victim = self.root / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        link = self.root / "label-link.txt"
        try:
            link.symlink_to(victim)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(MarketError):
            self.market.write_labels(link)
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep")
        with self.assertRaises(MarketError):
            self.market.write_labels("")

    def test_sale_updates_stock_and_uses_decimal_total(self) -> None:
        item = self.market.add_item("Eggs", quantity=10, unit="dozen", price="5.25", currency="USD")
        sale = self.market.sell(item["id"], 3, note="opening hour")
        self.assertEqual(sale["total"], "15.75")
        self.assertEqual(sale["unit_price"], "5.25")
        self.assertEqual(sale["quantity"], 3.0)
        self.assertEqual(self.market.show_item(item["id"])["quantity"], 7.0)
        sales = self.market.sales()
        self.assertEqual(len(sales), 1)
        self.assertEqual(sales[0]["id"], sale["id"])
        summary = self.market.sales_summary()
        self.assertEqual(summary["sales_count"], 1)
        self.assertEqual(summary["units_sold"], 3.0)
        self.assertEqual(summary["totals_by_currency"]["USD"], "15.75")
        self.assertIn("No payment was processed", summary["note"])

    def test_sale_without_price_records_units_only(self) -> None:
        item = self.market.add_item("Free herbs", quantity=3, unit="bunch")
        sale = self.market.sell(item["id"], 1)
        self.assertEqual(sale["total"], "")
        self.assertIn("No price was set", sale["note"])
        self.assertEqual(self.market.show_item(item["id"])["quantity"], 2.0)

    def test_over_sale_refused_and_stock_unchanged(self) -> None:
        item = self.market.add_item("Bread", quantity=2, price="6.00", currency="USD")
        with self.assertRaises(MarketRefused):
            self.market.sell(item["id"], 3)
        self.assertEqual(self.market.show_item(item["id"])["quantity"], 2.0)
        self.assertEqual(self.market.sales(), [])
        with self.assertRaises(MarketError):
            self.market.sell(item["id"], 0)
        # Owner price text can be any label text; a non-number only fails
        # when a money total is needed for a sale.
        bad = self.market.add_item("Bad price", quantity=1, price="abc")
        with self.assertRaises(MarketError):
            self.market.sell(bad["id"], 1)
        self.assertEqual(self.market.show_item(bad["id"])["quantity"], 1.0)

    def test_price_set_is_owner_action_and_no_lookup(self) -> None:
        item = self.market.add_item("Tomatoes", quantity=5)
        updated = self.market.set_price(item["id"], "4.00", "USD")
        self.assertEqual(updated["price"], "4.00")
        self.assertEqual(updated["currency"], "USD")
        names = {name.lower() for name in dir(field_market)}
        for banned in ("suggest_price", "lookup_price", "fetch_price", "market_price"):
            self.assertNotIn(banned, names)
        source = Path(field_market.__file__).read_text(encoding="utf-8")
        for needle in ("import urllib", "import requests", "import socket", "import http.client", "from urllib"):
            self.assertNotIn(needle, source)

    def test_price_note_and_local_rules_note_and_safety(self) -> None:
        for phrase in ("no price database", "no price suggestions", "no checkout", "no payment processing", "no publishing"):
            self.assertIn(phrase, PRICE_NOTE)
        self.assertIn("does not know your market", LOCAL_RULES_NOTE)
        self.assertIn("health department", LOCAL_RULES_NOTE)
        rules = self.market.rules()
        safety = rules["safety"]
        for key in ("why", "recognize", "safe_procedure", "stop_and_get_help", "sources"):
            self.assertTrue(safety[key], key)
        self.assertTrue(safety["sources"])
        url = safety["sources"][0]["url"]
        self.assertTrue(url.startswith("https://www.usda.gov/"))
        self.assertIn("state", rules["note"].lower())
        self.assertEqual(rules["sources"], self.market.sources())

    def test_summary_and_formatting(self) -> None:
        self.market.add_item("Tomatoes", quantity=5, price="3.50", currency="USD")
        summary = self.market.summary()
        text = field_market.format_summary(summary)
        self.assertIn("Price note:", text)
        self.assertIn("Local rules:", text)
        self.assertIn("Items: 1", text)

    def test_cli_json_flow_and_exit_codes(self) -> None:
        ws = ["--workspace", str(self.root)]
        code, out = _handle(["item-add", "--name", "Tomatoes", "--quantity", "10", "--price", "3.50", "--currency", "USD", "--json", *ws])
        self.assertEqual(code, 0, out)
        item = json.loads(out)
        code, out = _handle(["sale", item["id"], "--amount", "2", "--json", *ws])
        self.assertEqual(code, 0, out)
        sale = json.loads(out)
        self.assertEqual(sale["total"], "7.00")
        code, out = _handle(["item-list", "--json", *ws])
        self.assertEqual(code, 0, out)
        listed = json.loads(out)
        self.assertEqual(listed["items"][0]["quantity"], 8.0)
        code, out = _handle(["sale", item["id"], "--amount", "99", *ws])
        self.assertEqual(code, 1, out)
        self.assertIn("not enough stock", out)
        code, out = _handle(["summary", "--json", *ws])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["sales"]["totals_by_currency"]["USD"], "7.00")
        # No labels file is written unless --out is named.
        code, out = _handle(["labels", "--item", item["id"], *ws])
        self.assertEqual(code, 2, out)
        target = self.root / "sheet.svg"
        code, out = _handle(["labels", "--item", item["id"], "--out", str(target), "--format", "svg", "--json", *ws])
        self.assertEqual(code, 0, out)
        self.assertTrue(target.is_file())
        self.assertTrue(target.read_text(encoding="utf-8").startswith("<svg"))
        code, out = _handle(["rules", "--json", *ws])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads(out)["safety"]["sources"])


if __name__ == "__main__":
    unittest.main()
