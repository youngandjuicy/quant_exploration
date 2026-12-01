import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from quant import config
from quant.data.cache import (
    DailyCacheIndex,
    get_legacy_daily_cache_path,
    missing_date_ranges,
    read_cache_file,
)


class TestDailyCache(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.code = "sh.600000"
        self.raw = pd.DataFrame({"date": ["2024-01-02"], "code": [self.code], "close": ["10.5"]})

    def test_interval_subtraction(self):
        known = [("2017-12-04", "2026-01-12")]
        cases = [
            ("2018-01-01", "2025-12-31", known, []),
            ("2017-12-04", "2026-06-30", known, [("2026-01-13", "2026-06-30")]),
            ("2015-01-01", "2026-01-12", known, [("2015-01-01", "2017-12-03")]),
            ("2015-01-01", "2026-06-30", known,
             [("2015-01-01", "2017-12-03"), ("2026-01-13", "2026-06-30")]),
            ("2019-01-01", "2020-12-31", known, []),
            ("2018-01-01", "2026-06-30", known, [("2026-01-13", "2026-06-30")]),
            ("2015-01-01", "2022-12-31",
             [("2020-01-01", "2022-12-31"), ("2016-01-01", "2018-12-31"), ("2014-01-01", "2016-02-01")],
             [("2019-01-01", "2019-12-31")]),
            ("2024-02-28", "2024-03-01", [("2024-02-28", "2024-02-29"), ("2024-03-01", "2024-03-01")], []),
        ]
        for start, end, covered, expected in cases:
            with self.subTest(start=start, end=end):
                self.assertEqual(missing_date_ranges(start, end, covered), expected)

    def test_empty_refresh_commits_coverage_and_masks_old_rows(self):
        index = DailyCacheIndex(self.root)
        original = index.publish(self.code, "2024-01-01", "2024-01-31", self.raw)
        pd.testing.assert_frame_equal(read_cache_file(original), self.raw)

        refresh = index.publish(self.code, "2024-01-02", "2024-01-02", self.raw.iloc[:0])
        reopened = DailyCacheIndex(self.root)
        self.assertEqual(reopened.coverage(self.code), [
            ("2024-01-01", "2024-01-01"), ("2024-01-03", "2024-01-31"), ("2024-01-02", "2024-01-02"),
        ])
        self.assertTrue(read_cache_file(refresh).empty)
        self.assertTrue(original.is_file())
        metadata = json.loads(next(index.manifest_dir.glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(metadata["records"][-1], {
            "start_date": "2024-01-02", "end_date": "2024-01-02", "file": refresh.name, "success": True,
        })

        # A missing refresh artifact must schedule a retry instead of exposing old rows.
        refresh.unlink()
        reopened = DailyCacheIndex(self.root)
        self.assertEqual(missing_date_ranges("2024-01-01", "2024-01-31", reopened.coverage(self.code)), [
            ("2024-01-02", "2024-01-02"),
        ])
        self.assertEqual(reopened.reuse_reason(self.code), "missing_cache_file")

    def test_failed_metadata_replace_does_not_expose_uncommitted_chunk(self):
        index = DailyCacheIndex(self.root)
        index.publish(self.code, "2024-01-01", "2024-01-31", self.raw)
        original_replace = Path.replace

        def fail_manifest_replace(source, target):
            if target.suffix == ".json":
                raise OSError("simulated metadata replace error")
            return original_replace(source, target)

        with patch.object(Path, "replace", fail_manifest_replace):
            with self.assertRaisesRegex(OSError, "simulated metadata replace error"):
                index.publish(self.code, "2024-02-01", "2024-02-29", self.raw.iloc[:0])

        reopened = DailyCacheIndex(self.root)
        self.assertEqual(reopened.coverage(self.code), [("2024-01-01", "2024-01-31")])
        self.assertEqual(list(index.manifest_dir.glob("*.lock")), [])
        self.assertEqual(list(index.manifest_dir.glob("*.tmp")), [])

    def test_legacy_bootstrap_uses_trusted_request_names_without_writes(self):
        bounds = "2017-12-04", "2026-01-12"
        with patch.object(config, "DATA_RAW_DIR", self.root):
            legacy_path = get_legacy_daily_cache_path(self.code, *bounds)
            legacy_path.parent.mkdir(parents=True)
            self.raw.to_csv(legacy_path, index=False)
            unknown_path = get_legacy_daily_cache_path("sh.600004", "2021-01-01", "2026-06-30")
            self.raw.assign(code="sh.600004").to_csv(unknown_path, index=False)
            index = DailyCacheIndex()
            self.assertEqual(index.coverage(self.code), [bounds])
            self.assertEqual(index.reuse_reason(self.code), None)
            self.assertEqual(index.coverage("sh.600004"), [])
            self.assertEqual(index.reuse_reason("sh.600004"), "unverified_legacy")
            self.assertFalse(index.manifest_dir.exists())

            with patch.object(config, "DAILY_ADJUST_FLAG", "2"):
                self.assertEqual(DailyCacheIndex().reuse_reason(self.code), "adjustment_mismatch")
            with patch.object(config, "DAILY_FIELDS", "date,code,open"):
                self.assertEqual(DailyCacheIndex().reuse_reason(self.code), "fields_mismatch")


if __name__ == "__main__":
    unittest.main()
