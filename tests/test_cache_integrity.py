import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

import pandas as pd

from quant import config
from quant.data import cache
from scripts import audit_cache_integrity as audit


class TestCacheIntegrityAudit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache_dir = self.root / "daily"
        self.cache_dir.mkdir()
        self.universe_path = self.root / "universe_manifest.csv"
        self.output_dir = self.root / "data_audit"

    def row(self, code, date, **changes):
        return {
            "code": code, "date": date, "open": "10", "high": "11", "low": "9", "close": "10",
            "preclose": "10", "volume": "100", "amount": "1000", "adjustflag": "1", "turn": "",
            "tradestatus": "1", "pctChg": "0", "isST": "0", **changes,
        }

    def write_universe(self, entries):
        pd.DataFrame(entries, columns=["code", "code_name", "ipo_date"]).to_csv(self.universe_path, index=False)

    def write_legacy(self, code):
        path = cache.get_legacy_daily_cache_path(code, audit.AUDIT_START, audit.AUDIT_END, self.cache_dir)
        pd.DataFrame([self.row(code, "2024-01-02")]).to_csv(path, index=False)
        return path

    def test_comparison_distinguishes_keys_values_missingness_and_duplicates(self):
        code = "sh.600000"
        old = pd.DataFrame([
            self.row(code, "2024-01-02"), self.row(code, "2024-01-03"),
            self.row(code, "2024-01-04"), self.row(code, "2024-01-04"),
            self.row(code, "2024-01-05"),
        ])
        new = pd.DataFrame([
            self.row(code, "2024-01-02", close="10.000000000001"),
            self.row(code, "2024-01-03", close="10.5", volume="101", amount="1000.5",
                     tradestatus="0", isST="1", turn="0.5"),
            self.row(code, "2024-01-04", close="11"), self.row(code, "2024-01-08"),
        ])

        counts, details = audit.compare_daily_rows(old, new, code)

        self.assertEqual((counts["cache_rows"], counts["download_rows"]), (5, 4))
        self.assertEqual((counts["cache_unique_dates"], counts["cache_unique_keys"]), (4, 4))
        self.assertEqual((counts["cache_duplicate_rows"], counts["download_duplicate_rows"]), (1, 0))
        self.assertEqual((counts["compared_keys"], counts["ambiguous_shared_keys"]), (2, 1))
        self.assertEqual((counts["cache_only"], counts["download_only"]), (1, 1))
        self.assertEqual((counts["changed_value_cells"], counts["changed_missing_cells"]), (5, 1))
        self.assertEqual({(r["date"], r["difference"], r["field"]) for r in details}, {
            ("2024-01-05", "cache_only", ""), ("2024-01-08", "download_only", ""),
            ("2024-01-04", "duplicate_key", "row_count"),
            ("2024-01-03", "missingness_changed", "turn"),
            *(("2024-01-03", "value_changed", field) for field in ("close", "volume", "amount", "tradestatus", "isST")),
        })

    def test_sample_plan_uses_available_strata_and_original_cache(self):
        stocks = [
            (f"{exchange}.{start + index:06d}", f"stock-{index}", f"{2000 + index}-01-01")
            for exchange, start in (("sh", 600000), ("sz", 1))
            for index in range(5)
        ]
        excluded = stocks.pop()
        self.write_universe([*reversed(stocks), excluded])
        indexed_code = stocks[1][0]
        for legacy_code, _, _ in stocks:
            if legacy_code != indexed_code:
                self.write_legacy(legacy_code)
        with patch.object(cache, "_default_cache_dir", return_value=self.cache_dir):
            index = cache.DailyCacheIndex()
        indexed_path = index.publish(
            indexed_code, audit.AUDIT_START, audit.AUDIT_END,
            pd.DataFrame([self.row(indexed_code, "2024-01-02")]),
        )
        code = stocks[0][0]
        legacy_path = cache.get_legacy_daily_cache_path(code, audit.AUDIT_START, audit.AUDIT_END, self.cache_dir)
        self.assertEqual(index.entries(code)[0]["path"], legacy_path)
        refreshed_path = index.publish(
            code, audit.AUDIT_START, audit.AUDIT_END,
            pd.DataFrame([self.row(code, "2024-01-02", close="11")]),
        )
        self.assertEqual(index.entries(code)[0]["path"], refreshed_path)

        selected, skipped = audit.plan_sample(self.universe_path, index, 8, 42)

        self.assertEqual(skipped, [(excluded[0], "缺少同请求区间的历史缓存文件")])
        self.assertEqual(len(selected), 8)
        self.assertEqual(len({stock["code"] for stock in selected}), 8)
        self.assertEqual({(stock["exchange"], stock["ipo_tier"]) for stock in selected[:6]}, {
            (exchange, tier) for exchange in ("sh", "sz") for tier in audit.TIERS
        })
        self.assertEqual(selected, audit.plan_sample(self.universe_path, index, 8, 42)[0])
        entire, _ = audit.plan_sample(self.universe_path, index, 20, 42)
        paths = {stock["code"]: stock["cache_file"] for stock in entire}
        self.assertEqual(paths[code], legacy_path)
        self.assertEqual(cache.read_cache_file(paths[code]).at[0, "close"], "10")
        self.assertEqual(paths[indexed_code], indexed_path)

    def test_plan_is_offline_and_request_failure_is_not_a_difference(self):
        sh, sz = "sh.600000", "sz.000001"
        self.write_universe([(sh, "Shanghai", "1990-01-01"), (sz, "Shenzhen", "2000-01-01")])
        old_bytes = {path: path.read_bytes() for path in (self.write_legacy(sh), self.write_legacy(sz))}
        successful_empty = pd.DataFrame(columns=config.DAILY_FIELDS.split(","))
        with (
            patch.object(audit, "UNIVERSE_PATH", self.universe_path),
            patch.object(audit, "AUDIT_DIR", self.output_dir),
            patch.object(cache, "_default_cache_dir", return_value=self.cache_dir),
            patch.object(audit.baostock_client, "login") as login,
            patch.object(audit.baostock_client, "logout") as logout,
            patch.object(audit.baostock_client, "query_daily", side_effect=[RuntimeError("分页失败"), successful_empty]) as query,
            redirect_stdout(io.StringIO()),
        ):
            audit.main(["--plan", "--sample-size", "2"])
            login.assert_not_called()
            query.assert_not_called()
            self.assertFalse(self.output_dir.exists())
            audit.main(["--sample-size", "2"])
            login.assert_called_once_with()
            logout.assert_called_once_with()
            self.assertEqual(query.call_args_list, [call(code, audit.AUDIT_START, audit.AUDIT_END) for code in (sh, sz)])

        summary = pd.read_csv(self.output_dir / "cache_integrity_summary.csv").set_index("code")
        self.assertEqual(summary.at[sh, "request_status"], "failed")
        self.assertEqual(summary.at[sh, "status"], "request_error")
        self.assertIn("分页失败", summary.at[sh, "error"])
        self.assertTrue(pd.isna(summary.at[sh, "cache_only"]))
        self.assertEqual(summary.at[sz, "request_status"], "success")
        self.assertEqual(summary.at[sz, "cache_only"], 1)
        details = pd.read_csv(self.output_dir / "cache_integrity_details.csv")
        self.assertEqual(details[["code", "difference"]].to_records(index=False).tolist(), [(sz, "cache_only")])
        self.assertEqual({path: path.read_bytes() for path in self.cache_dir.iterdir()}, old_bytes)


if __name__ == "__main__":
    unittest.main()
