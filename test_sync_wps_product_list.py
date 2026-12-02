import argparse
import unittest
from unittest.mock import patch

from sync_wps_product_list import main, partition_tvl_catalog


def row(asin, status, sku="", enabled=False):
    return {
        "asin": asin,
        "product_status": status,
        "sku": sku,
        "enabled": enabled,
        "url": f"https://www.amazon.fr/dp/{asin}" if asin else "",
    }


class TvlCatalogTests(unittest.TestCase):
    def test_excludes_two_statuses_and_invalid_asins(self):
        active, skipped = partition_tvl_catalog(
            [row("B000000001", "正常在售", enabled=True)],
            [
                row(" b000000002 ", "从未补货"),
                row("B000000003", " 已清完 "),
                row("B000000004", "未上架"),
                row("B000000005", ""),
                row("B000000006", "清货"),
                row("", "停售", sku="only-sku"),
            ],
        )

        self.assertEqual([p["asin"] for p in active], ["B000000001", "B000000002", "B000000005", "B000000006"])
        self.assertTrue(all(p["enabled"] for p in active))
        self.assertEqual(active[1]["url"], "https://www.amazon.fr/dp/B000000002")
        self.assertEqual([p["product_status"].strip() for p in skipped], ["已清完", "未上架", "停售"])

    def test_prefers_existing_active_row_for_duplicate_asin(self):
        asin = "B000000001"
        active, skipped = partition_tvl_catalog(
            [row(asin, "正常在售", sku="current", enabled=True)],
            [row(asin, "已清完", sku="excluded"), row(asin, "从未补货", sku="other")],
        )

        self.assertEqual([p["sku"] for p in active], ["current"])
        self.assertEqual(skipped, [])

    def sync(self, result, *, market="FR", include_all=False):
        args = argparse.Namespace(
            market=market, site=f"Amazon.{market.lower()}", output="unused.json",
            source="test", include_all_valid_asins=include_all,
            additional_active_status=[], isku_prefix="",
        )
        with (
            patch("sync_wps_product_list.parse_args", return_value=args),
            patch("sync_wps_product_list.required_env", return_value="mock"),
            patch("sync_wps_product_list.call_airscript", return_value=result),
            patch("sync_wps_product_list.write_json_atomic") as write_json,
            patch("builtins.print"),
        ):
            exit_code = main()
        payload = write_json.call_args.args[1] if write_json.called else None
        return exit_code, payload

    def test_tvl_sync_uses_both_wps_arrays_and_updates_filter_metadata(self):
        exit_code, payload = self.sync({
            "products": [],
            "non_active_products": [row("B000000001", "从未补货"), row("B000000002", "未上架")],
        })
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["filter"]["excluded_product_statuses"], ["已清完", "未上架"])
        self.assertEqual(payload["stats"]["exported_products"], 1)
        self.assertEqual(payload["stats"]["exported_non_active_products"], 1)

    def test_no_eligible_rows_does_not_replace_the_existing_catalog(self):
        code, payload = self.sync({"products": [], "non_active_products": [row("B000000001", "已清完")]})
        self.assertEqual(code, 1)
        self.assertIsNone(payload)

    def test_other_accounts_keep_their_all_asin_policy(self):
        code, payload = self.sync({
            "products": [row("B000000001", "新品", enabled=True)],
            "non_active_products": [row("B000000002", "已清完")],
        }, market="NL", include_all=True)
        self.assertEqual(code, 0)
        self.assertEqual(payload["filter"]["product_status"], "all")
        self.assertEqual(len(payload["products"]), 2)
