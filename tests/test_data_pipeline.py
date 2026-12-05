import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

import pandas as pd
from baostock.data import resultset

from quant import config
from quant.data import baostock_client
from quant.data.cache import DailyCacheIndex, missing_date_ranges
from quant.data.calendar import CalendarCoverageError, ensure_trading_calendar, get_required_data_range
from quant.data.pipeline import build_daily_panel_to_parquet, summarize_cache_coverage
from scripts import build_daily_panel


class TestDataPipeline(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.cache_dir = self.root / "cache"
        self.output_path = self.root / "daily_panel.parquet"
        self.start_date = "2024-01-01"
        self.end_date = "2024-01-31"
        self.code = "sh.600000"
        self.raw_df = pd.DataFrame(
            [
                ["2024-01-03", self.code, "10.2", "10.6", "10.0", "10.5",
                 "10.2", "1200", "12600", "1", "0.12", "1", "2.94", "0"],
                ["2024-01-02", self.code, "10.0", "10.5", "9.8", "10.2",
                 "10.0", "1000", "10200", "1", "0.10", "1", "2.00", "0"],
            ],
            columns=config.DAILY_FIELDS.split(","),
        )

    def _seed_cache(self, start_date=None, end_date=None, df=None, *, cache_dir=None):
        index = DailyCacheIndex(self.cache_dir if cache_dir is None else cache_dir)
        return index.publish(
            self.code, start_date or self.start_date, end_date or self.end_date,
            self.raw_df if df is None else df,
        )

    def _build(self, codes, *, start_date=None, end_date=None, **options):
        return build_daily_panel_to_parquet(
            codes, start_date or self.start_date, end_date or self.end_date,
            output_path=self.output_path, batch_size=1, cache_dir=self.cache_dir,
            **options,
        )

    def _missing(self, code, start_date, end_date):
        index = DailyCacheIndex(self.cache_dir)
        return missing_date_ranges(start_date, end_date, index.coverage(code))

    def test_cache_hit_builds_panel_without_network(self):
        self._seed_cache()

        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_daily") as query,
            patch.object(baostock_client, "logout") as logout,
        ):
            report = self._build([self.code], start_date="2024-01-02", end_date="2024-01-02")

        login.assert_not_called()
        query.assert_not_called()
        logout.assert_not_called()
        self.assertEqual(report["n_stocks"], 1)
        self.assertEqual(report["n_rows"], 1)
        self.assertEqual(report["cache_hits"], 1)
        self.assertEqual(report["downloaded"], 0)
        self.assertEqual(report["download_requests"], 0)
        self.assertEqual(report["output_path"], str(self.output_path))

        panel = pd.read_parquet(self.output_path)
        self.assertEqual(panel.columns.tolist(), config.DAILY_FIELDS.split(","))
        self.assertEqual(panel["code"].tolist(), [self.code])
        self.assertEqual(panel["date"].tolist(), [pd.Timestamp("2024-01-02")])
        self.assertEqual(panel["close"].tolist(), [10.2])

    def test_cache_misses_across_batches_share_login_and_are_cached(self):
        self._seed_cache()
        downloaded_codes = ["sh.600519", "sz.000001"]
        responses = [self.raw_df.assign(code=code) for code in downloaded_codes]

        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_daily", side_effect=responses) as query,
            patch.object(baostock_client, "logout") as logout,
        ):
            report = self._build([*reversed(downloaded_codes), self.code])

        login.assert_called_once_with()
        logout.assert_called_once_with()
        self.assertEqual(query.call_args_list, [
            call(code, self.start_date, self.end_date) for code in downloaded_codes
        ])
        self.assertEqual(report["n_rows"], 6)
        self.assertEqual(report["n_batches"], 3)
        self.assertEqual(report["cache_hits"], 1)
        self.assertEqual(report["downloaded"], 2)
        self.assertEqual(report["download_requests"], 2)

        panel = pd.read_parquet(self.output_path)
        self.assertEqual(panel["code"].tolist(), [
            self.code, self.code,
            downloaded_codes[0], downloaded_codes[0],
            downloaded_codes[1], downloaded_codes[1],
        ])
        for code in downloaded_codes:
            self.assertEqual(self._missing(code, self.start_date, self.end_date), [])

    def test_disconnected_cache_downloads_only_prefix_gap_and_tail(self):
        first = self._seed_cache("2024-01-02", "2024-01-05")
        second = self._seed_cache(
            "2024-01-08", self.end_date, self.raw_df.iloc[:1].assign(date="2024-01-08"),
        )
        old_files = {path: path.read_bytes() for path in (first, second)}
        end_date = "2024-02-02"
        prefix = self.raw_df.iloc[:1].assign(date="2024-01-01")
        suspended = self.raw_df.iloc[:1].assign(
            date="2024-02-01", tradestatus="0", volume="0", amount="0", turn="",
        )
        plan = summarize_cache_coverage(
            [self.code], self.start_date, end_date, cache_dir=self.cache_dir,
        )
        self.assertEqual(
            (plan["prefix"], plan["internal_gaps"], plan["tail"], plan["download_requests"]),
            (1, 1, 1, 3),
        )

        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_daily", side_effect=[
                prefix,
                self.raw_df.iloc[:0].copy(),
                pd.concat([suspended, suspended], ignore_index=True),
            ]) as query,
            patch.object(baostock_client, "logout") as logout,
        ):
            report = self._build([self.code], end_date=end_date)

        login.assert_called_once_with()
        logout.assert_called_once_with()
        self.assertEqual(query.call_args_list, [
            call(self.code, self.start_date, "2024-01-01"),
            call(self.code, "2024-01-06", "2024-01-07"),
            call(self.code, "2024-02-01", end_date),
        ])
        self.assertEqual(report["downloaded"], 1)
        self.assertEqual(report["download_requests"], 3)
        self.assertEqual(report["n_rows"], 5)
        panel = pd.read_parquet(self.output_path)
        self.assertEqual(panel["date"].dt.strftime("%Y-%m-%d").tolist(), [
            "2024-01-01", "2024-01-02", "2024-01-03", "2024-01-08", "2024-02-01",
        ])
        self.assertEqual(panel["tradestatus"].tolist(), [1, 1, 1, 1, 0])
        self.assertTrue(pd.isna(panel.iloc[-1]["turn"]))
        self.assertEqual(self._missing(self.code, self.start_date, end_date), [])

        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "logout") as logout,
            patch.object(baostock_client, "query_daily") as query,
        ):
            reused = self._build([self.code], end_date=end_date)
        login.assert_not_called()
        query.assert_not_called()
        logout.assert_not_called()
        self.assertEqual(reused["cache_hits"], 1)
        self.assertEqual(reused["download_requests"], 0)
        pd.testing.assert_frame_equal(pd.read_parquet(self.output_path), panel)
        for path, contents in old_files.items():
            self.assertEqual(path.read_bytes(), contents)

    def test_baostock_tail_failure_prevents_new_cache_publication(self):
        old_cache = self._seed_cache()
        old_bytes = old_cache.read_bytes()
        cached_paths = sorted(path for path in self.cache_dir.rglob("*") if path.is_file())
        pd.DataFrame({"old_panel": [1]}).to_parquet(self.output_path, index=False)
        panel_bytes = self.output_path.read_bytes()
        sdk = resultset.cons
        dates = pd.bdate_range("2024-02-01", periods=sdk.BAOSTOCK_PER_PAGE_COUNT)
        end_date = dates[-1].date().isoformat()
        old_row = self.raw_df.iloc[0].tolist()
        rows = [[date, *old_row[1:]] for date in dates.strftime("%Y-%m-%d")]

        error_body = sdk.MESSAGE_SPLIT.join(("12345", "next page failed"))
        error_reply = resultset.msgheader.to_message_header(
            sdk.MESSAGE_TYPE_GETKDATAPLUS_REQUEST, len(error_body),
        ) + error_body + "\n"

        with patch.object(baostock_client, "login"), patch.object(baostock_client, "logout"):
            for reply, message in ((error_reply, "12345, next page failed"), (None, "分页未正常结束")):
                result = resultset.ResultData()
                result.error_code = "0"
                result.fields = self.raw_df.columns.tolist()
                result.data = rows
                result.cur_page_num = "1"
                result.msg_type = sdk.MESSAGE_TYPE_GETKDATAPLUS_REQUEST
                result.msg_body = sdk.MESSAGE_SPLIT.join(("query_history_k_data_plus", "test", "1"))

                with (
                    self.subTest(message=message),
                    patch.object(baostock_client.bs, "query_history_k_data_plus", return_value=result),
                    patch.object(resultset.sock, "send_msg", return_value=reply) as send,
                    self.assertRaisesRegex(RuntimeError, message),
                ):
                    self._build([self.code], end_date=end_date)
                send.assert_called_once()
                self.assertEqual(self._missing(self.code, self.start_date, end_date), [
                    ("2024-02-01", end_date),
                ])
                self.assertEqual(old_cache.read_bytes(), old_bytes)
                self.assertEqual(self.output_path.read_bytes(), panel_bytes)
                self.assertEqual(
                    sorted(path for path in self.cache_dir.rglob("*") if path.is_file()), cached_paths,
                )

    def test_empty_success_for_new_stock_records_coverage(self):
        self._seed_cache()
        new_code = "sz.000001"
        with (
            patch.object(baostock_client, "login"),
            patch.object(baostock_client, "logout"),
            patch.object(baostock_client, "query_daily", return_value=self.raw_df.iloc[:0]) as query,
        ):
            self._build([self.code, new_code])
            query.assert_called_once_with(new_code, self.start_date, self.end_date)
            query.reset_mock()
            report = self._build([self.code, new_code])
            query.assert_not_called()
        self.assertEqual(self._missing(new_code, self.start_date, self.end_date), [])
        self.assertEqual(report["cache_hits"], 2)
        self.assertEqual(pd.read_parquet(self.output_path)["code"].unique().tolist(), [self.code])

    def test_force_refresh_replaces_target_rows_and_keeps_outside(self):
        history = pd.concat([
            self.raw_df,
            self.raw_df.iloc[:1].assign(date="2024-01-04"),
            self.raw_df.iloc[:1].assign(date="2024-01-10"),
        ])
        old_cache = self._seed_cache(df=history)
        original = old_cache.read_bytes()
        refreshed = self.raw_df.iloc[:1].assign(close="10.6")
        with (
            patch.object(baostock_client, "login"),
            patch.object(baostock_client, "logout"),
            patch.object(baostock_client, "query_daily", return_value=refreshed) as query,
        ):
            self._build([self.code], start_date="2024-01-03", end_date="2024-01-04", force_refresh=True)
            query.assert_called_once_with(self.code, "2024-01-03", "2024-01-04")
            query.reset_mock()
            self._build([self.code])
            query.assert_not_called()

        panel = pd.read_parquet(self.output_path)
        self.assertEqual(panel["date"].dt.strftime("%Y-%m-%d").tolist(), [
            "2024-01-02", "2024-01-03", "2024-01-10",
        ])
        self.assertEqual(panel["close"].tolist(), [10.2, 10.6, 10.5])
        self.assertEqual(old_cache.read_bytes(), original)

    def test_incompatible_profiles_are_reported_and_never_reused(self):
        self._seed_cache()
        cases = (
            ({"DAILY_ADJUST_FLAG": "3"}, self.raw_df.assign(adjustflag="3"), "adjustment_mismatch"),
            ({"DAILY_FIELDS": config.DAILY_FIELDS + ",extra"}, self.raw_df.assign(extra="x"), "fields_mismatch"),
        )
        for settings, response, reason in cases:
            with (
                self.subTest(settings=settings),
                patch.multiple(config, **settings),
                patch.object(baostock_client, "login"),
                patch.object(baostock_client, "logout"),
                patch.object(baostock_client, "query_daily", return_value=response) as query,
            ):
                plan = summarize_cache_coverage(
                    [self.code], self.start_date, self.end_date, cache_dir=self.cache_dir,
                )
                self.assertEqual(plan["full_downloads"], 1)
                self.assertEqual(plan["reuse_reasons"], {reason: 1})
                self._build([self.code])
                query.assert_called_once_with(self.code, self.start_date, self.end_date)

    def test_cli_dry_run_uses_research_dates_without_modifying_files(self):
        raw_dir = self.root / "raw"
        cache_dir = raw_dir / "baostock" / "daily"
        self._seed_cache("2017-12-04", "2026-01-12", cache_dir=cache_dir)
        dates = pd.date_range("2013-10-01", "2026-03-31")
        calendar = self.root / "trade_calendar.csv"
        pd.DataFrame({
            "calendar_date": dates.strftime("%Y-%m-%d"),
            "is_trading_day": (dates.day_of_week < 5).astype(int),
        }).to_csv(calendar, index=False)
        stocks = pd.DataFrame({
            "code": [self.code], "ipo_date": [pd.Timestamp("2000-01-01")],
            "out_date": pd.Series([pd.NaT], dtype="datetime64[ns]"), "type": [1],
        })
        manifest = self.root / "universe_manifest.csv"
        manifest.write_bytes(b"existing universe\n")
        pd.DataFrame({"old_panel": [1]}).to_parquet(self.output_path, index=False)

        def inventory():
            return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

        before = inventory()
        plans = []

        def record_plan(*args, **kwargs):
            plan = summarize_cache_coverage(*args, **kwargs)
            plans.append(plan)
            return plan

        cases = (
            ("2015-01-01", "2024-12-31", "2014-01-16", "2025-01-06", 1, 0),
            ("2020-01-01", "2025-12-31", "2019-01-16", "2026-01-07", 0, 1),
        )
        with (
            patch.object(config, "DATA_RAW_DIR", raw_dir),
            patch.object(build_daily_panel, "load_stock_metadata", return_value=stocks),
            patch.object(build_daily_panel, "TRADE_CALENDAR_PATH", calendar),
            patch.object(build_daily_panel, "DATASET_OUTPUT_PATH", self.output_path),
            patch.object(build_daily_panel, "UNIVERSE_OUTPUT_PATH", manifest),
            patch.object(build_daily_panel, "summarize_cache_coverage", side_effect=record_plan),
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "logout") as logout,
            patch.object(baostock_client, "query_trade_dates") as query_calendar,
            patch.object(baostock_client, "query_daily") as query,
        ):
            for start, end, data_start, data_end, requests, full_hits in cases:
                with (
                    self.subTest(start=start, end=end),
                    patch.multiple(config, RESEARCH_START_DATE=start, RESEARCH_END_DATE=end),
                    redirect_stdout(io.StringIO()) as output,
                ):
                    build_daily_panel.main(["--dry-run"])
                    self.assertIn(data_start, output.getvalue())
                    self.assertIn(data_end, output.getvalue())
                    self.assertEqual(plans[-1]["download_requests"], requests)
                    self.assertEqual(plans[-1]["full_hits"], full_hits)
        login.assert_not_called()
        query_calendar.assert_not_called()
        query.assert_not_called()
        logout.assert_not_called()
        self.assertEqual(inventory(), before)

    def test_cli_extends_calendar_only_for_formal_build_after_validation(self):
        def calendar_rows(start, end):
            dates = pd.date_range(start, end)
            return pd.DataFrame({
                "calendar_date": dates.strftime("%Y-%m-%d"),
                "is_trading_day": (dates.day_of_week < 5).astype(int),
            })

        calendar_path = self.root / "trade_calendar.csv"
        calendar_rows("2024-01-10", "2024-02-15").to_csv(calendar_path, index=False)
        old_calendar = calendar_path.read_bytes()
        self.output_path.write_bytes(b"original panel")
        stocks = pd.DataFrame({
            "code": [self.code], "ipo_date": [pd.Timestamp("2000-01-01")],
            "out_date": pd.Series([pd.NaT], dtype="datetime64[ns]"), "type": [1],
        })

        with (
            patch.multiple(
                config, RESEARCH_START_DATE="2024-01-08", RESEARCH_END_DATE="2024-01-19",
                MOMENTUM_WINDOW=2, PANEL_LOOKBACK=2, PANEL_FORWARD_HORIZON=2,
            ),
            patch.object(build_daily_panel, "load_stock_metadata", return_value=stocks),
            patch.object(build_daily_panel, "TRADE_CALENDAR_PATH", calendar_path),
            patch.object(build_daily_panel, "DATASET_OUTPUT_PATH", self.output_path),
            patch.object(build_daily_panel, "build_daily_panel_to_parquet") as build,
            patch.object(build_daily_panel, "save_universe") as save_universe,
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_trade_dates") as query,
            patch.object(baostock_client, "query_daily") as query_daily,
            patch.object(baostock_client, "logout") as logout,
            redirect_stdout(io.StringIO()),
        ):
            with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as failed:
                build_daily_panel.main(["--dry-run", "--factors", "momentum"])
            self.assertEqual(failed.exception.code, 2)
            self.assertIn("2023-12-21", error.getvalue())
            self.assertIn("2024-01-09", error.getvalue())
            login.assert_not_called()
            query.assert_not_called()
            logout.assert_not_called()
            build.assert_not_called()
            self.assertEqual(calendar_path.read_bytes(), old_calendar)

            query.side_effect = lambda start, end: calendar_rows(start, end).assign(is_trading_day=0)
            with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
                build_daily_panel.main(["--factors", "momentum"])
            self.assertIn("缺少历史缓冲", error.getvalue())
            query.assert_called()
            build.assert_not_called()
            save_universe.assert_not_called()
            self.assertEqual(calendar_path.read_bytes(), old_calendar)
            self.assertEqual(self.output_path.read_bytes(), b"original panel")

            query.reset_mock()
            query.side_effect = calendar_rows
            build_daily_panel.main(["--factors", "momentum"])
            query.assert_called_once_with("2023-12-21", "2024-01-09")
            build.assert_called_once()
            self.assertEqual(build.call_args.kwargs["start_date"], "2024-01-04")
            self.assertEqual(build.call_args.kwargs["end_date"], "2024-01-29")
            self.assertEqual(build.call_args.kwargs["codes"], [self.code])
            save_universe.assert_called_once()
            query_daily.assert_not_called()
            self.assertNotEqual(calendar_path.read_bytes(), old_calendar)

    def test_configured_range_uses_longest_factor_and_actual_exit(self):
        dates = pd.date_range("2018-10-01", "2025-02-15")
        calendar = pd.DataFrame({"date": dates, "is_trading_day": dates.day_of_week < 5})
        settings = config.load_experiment_config()
        settings["factor_specs"]["long_history"] = {"lookback": 260}
        with patch.object(config, "load_experiment_config", return_value=settings):
            needed = get_required_data_range(
                calendar, "2020-01-01", "2024-12-27",
                lookback=config.PANEL_LOOKBACK, forward_horizon=config.PANEL_FORWARD_HORIZON,
            )
        self.assertEqual(needed["data_start_date"], "2019-01-02")
        # Weekly exit on Jan 6 is later than the fifth forward session on Jan 3.
        self.assertEqual(needed["data_end_date"], "2025-01-06")

    def test_panel_range_uses_selected_factor_label_and_independent_backtest(self):
        dates = pd.date_range("2023-01-01", "2025-03-01")
        calendar = pd.DataFrame({"date": dates, "is_trading_day": dates.day_of_week < 5})
        study = ("2024-01-01", "2024-12-31")

        def required(factor, target, allow_buffer):
            settings = config.load_experiment_config(factors=[factor], target=target, sampling="monthly")
            settings["splits"] = (("Final_Test", *study, allow_buffer),)
            return get_required_data_range(calendar, *study, lookback=None, forward_horizon=1, settings=settings)

        fixed = required("momentum", "forward_5d", True)
        monthly = required("holding_ret", "monthly_open_to_open_return", True)
        self.assertEqual((fixed["data_start_date"], fixed["data_end_date"]), ("2023-12-04", "2025-01-07"))
        self.assertEqual((monthly["data_start_date"], monthly["data_end_date"]), ("2023-01-16", "2025-02-03"))

        # Even with a one-session manual floor and no post-split label buffer,
        # the separately configured weekly backtest requires the January exit.
        no_buffer = required("momentum", "forward_5d", False)
        self.assertEqual(no_buffer["data_end_date"], "2025-01-06")

    def test_monthly_panel_planning_reports_unavailable_tail_without_network(self):
        dates = pd.date_range("2023-11-01", "2025-01-31")
        calendar = self.root / "trade_calendar.csv"
        pd.DataFrame({
            "calendar_date": dates.strftime("%Y-%m-%d"),
            "is_trading_day": (dates.day_of_week < 5).astype(int),
        }).to_csv(calendar, index=False)
        contents = calendar.read_bytes()
        study = ("2024-01-01", "2024-12-31")
        settings = config.load_experiment_config(
            factors=["momentum"], target="monthly_open_to_open_return", sampling="monthly",
        )
        settings["splits"] = (("Final_Test", *study, True),)
        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_trade_dates") as query,
            self.assertRaisesRegex(CalendarCoverageError, "monthly_open_to_open_return.*2024-12-31"),
        ):
            ensure_trading_calendar(*study, calendar_path=calendar, dry_run=True, settings=settings)
        login.assert_not_called()
        query.assert_not_called()
        self.assertEqual(calendar.read_bytes(), contents)

    def test_lookback_dry_run_reports_only_known_cache_coverage_for_short_calendar(self):
        dates = pd.date_range("2019-04-01", "2021-08-01")
        calendar = self.root / "trade_calendar.csv"
        pd.DataFrame({
            "calendar_date": dates.strftime("%Y-%m-%d"),
            "is_trading_day": (dates.day_of_week < 5).astype(int),
        }).to_csv(calendar, index=False)
        panel_dates = pd.to_datetime(["2020-01-17", "2021-05-10"])
        self.raw_df.assign(date=panel_dates).to_parquet(self.output_path, index=False)
        self._seed_cache("2019-04-01", "2021-08-01", self.raw_df.assign(date=panel_dates))
        stocks = pd.DataFrame({
            "code": [self.code], "type": [1],
            "ipo_date": [pd.Timestamp("2000-01-01")],
            "out_date": pd.Series([pd.NaT], dtype="datetime64[ns]"),
        })
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

        with (
            patch.multiple(config, RESEARCH_START_DATE="2021-01-01", RESEARCH_END_DATE="2021-04-30", CHIP_LOOKBACK=250),
            patch.object(build_daily_panel, "load_stock_metadata", return_value=stocks),
            patch.object(build_daily_panel, "TRADE_CALENDAR_PATH", calendar),
            patch.object(build_daily_panel, "DATASET_OUTPUT_PATH", self.output_path),
            patch.object(build_daily_panel, "build_daily_panel_to_parquet") as build,
            patch.object(
                build_daily_panel, "summarize_cache_coverage",
                side_effect=lambda *args, **kwargs: summarize_cache_coverage(*args, cache_dir=self.cache_dir, **kwargs),
            ),
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_trade_dates") as query_calendar,
            patch.object(baostock_client, "query_daily") as query_daily,
            redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit) as incomplete,
        ):
            build_daily_panel.main(["--dry-run", "--sampling", "monthly", "--max-factor-lookback", "500"])

        self.assertEqual(incomplete.exception.code, 2)
        report = output.getvalue()
        self.assertIn("最早采样信号日 2021-01-29", report)
        self.assertIn("本地 Daily Panel 实际行情覆盖 2020-01-17 至 2021-05-10", report)
        self.assertIn("待扩展交易日历后确定", report)
        self.assertIn("仅已知行情区间", report)
        self.assertIn("完整命中：1", report)
        self.assertIn("预计新增请求区间数量：0", report)
        for operation in (build, login, query_calendar, query_daily):
            operation.assert_not_called()
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}, before)


if __name__ == "__main__":
    unittest.main()
