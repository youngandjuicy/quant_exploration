
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import pandas as pd
from baostock.data import resultset

from quant.data import baostock_client
from quant.data.calendar import (
    CalendarCoverageError,
    clean_trade_calendar,
    ensure_trading_calendar,
    get_trading_dates,
    get_required_data_range,
)


class TestCalendar(unittest.TestCase):

    def setUp(self):

        dates = pd.date_range(
            "2023-12-01",
            "2024-02-15",
            freq="D",
        )

        raw = pd.DataFrame({
            "calendar_date": dates.strftime("%Y-%m-%d"),
            "is_trading_day": [
                "1" if d.weekday() < 5 else "0"
                for d in dates
            ],
        })

        self.calendar = clean_trade_calendar(raw)

    def test_get_trading_dates(self):

        dates = get_trading_dates(self.calendar)

        self.assertTrue(
            all(d.weekday() < 5 for d in dates)
        )

        self.assertGreater(len(dates), 0)

    def test_required_data_range(self):

        result = get_required_data_range(
            self.calendar,
            research_start="2024-01-01",
            research_end="2024-01-31",
            lookback=20,
            forward_horizon=5,
        )

        trading_dates = get_trading_dates(self.calendar)

        first = pd.Timestamp(
            result["research_first_trading_date"]
        )

        last = pd.Timestamp(
            result["research_last_trading_date"]
        )

        data_start = pd.Timestamp(
            result["data_start_date"]
        )

        data_end = pd.Timestamp(
            result["data_end_date"]
        )

        previous = trading_dates[
            (trading_dates >= data_start)
            & (trading_dates < first)
        ]

        future = trading_dates[
            (trading_dates > last)
            & (trading_dates <= data_end)
        ]

        self.assertEqual(len(previous), 20)
        self.assertEqual(len(future), 5)


def weekday_calendar(start, end):
    dates = pd.date_range(start, end, freq="D")
    return pd.DataFrame({
        "calendar_date": dates.strftime("%Y-%m-%d"),
        "is_trading_day": ["1" if date.weekday() < 5 else "0" for date in dates],
    })


class TestCalendarExtension(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "trade_calendar.csv"

    def ensure(self, *, dry_run=False):
        return ensure_trading_calendar(
            "2024-01-08", "2024-01-19", calendar_path=self.path,
            dry_run=dry_run, lookback=2, forward_horizon=2,
        )

    def test_sufficient_local_calendar_uses_no_network_or_writes(self):
        # These dates fit the exact requirement without the wider download buffer.
        weekday_calendar("2024-01-04", "2024-01-23").to_csv(self.path, index=False)
        old_bytes = self.path.read_bytes()
        with (
            patch.object(baostock_client, "login") as login,
            patch.object(baostock_client, "query_trade_dates") as query,
            patch.object(baostock_client, "logout") as logout,
        ):
            for dry_run in (False, True):
                with self.subTest(dry_run=dry_run):
                    _, data_range = self.ensure(dry_run=dry_run)
                    self.assertEqual(data_range["data_start_date"], "2024-01-04")
                    self.assertEqual(data_range["data_end_date"], "2024-01-23")
        login.assert_not_called()
        query.assert_not_called()
        logout.assert_not_called()
        self.assertEqual(self.path.read_bytes(), old_bytes)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path})

    def test_fills_calendar_gaps_and_preserves_existing_flags(self):
        prefix = call("2023-12-21", "2024-01-09")
        tail = call("2024-01-15", "2024-02-06")
        cases = (
            ("2024-01-10", "2024-02-15", None, [prefix]),
            ("2023-12-15", "2024-01-14", None, [tail]),
            ("2024-01-10", "2024-01-14", None, [prefix, tail]),
            ("2023-12-15", "2024-02-15", "2024-01-13", [call("2024-01-13", "2024-01-13")]),
        )
        for start, end, missing_date, expected_calls in cases:
            with self.subTest(start=start, end=end, missing_date=missing_date):
                old = weekday_calendar(start, end)
                old.loc[old["calendar_date"].eq("2024-01-14"), "is_trading_day"] = "1"
                if missing_date:
                    old = old.loc[old["calendar_date"].ne(missing_date)]
                old.to_csv(self.path, index=False)
                with (
                    patch.object(baostock_client, "login") as login,
                    patch.object(baostock_client, "query_trade_dates", side_effect=weekday_calendar) as query,
                    patch.object(baostock_client, "logout") as logout,
                ):
                    merged, data_range = self.ensure()

                self.assertEqual(query.call_args_list, expected_calls)
                login.assert_called_once_with()
                logout.assert_called_once_with()
                self.assertTrue(merged["date"].is_monotonic_increasing)
                self.assertFalse(merged["date"].duplicated().any())
                self.assertEqual(
                    len(merged), (merged["date"].iloc[-1] - merged["date"].iloc[0]).days + 1,
                )
                saved = pd.read_csv(self.path, dtype=str)
                self.assertEqual(
                    saved.loc[saved["calendar_date"].isin(old["calendar_date"])].to_dict("list"),
                    old.to_dict("list"),
                )
                pd.testing.assert_frame_equal(clean_trade_calendar(saved), merged)
                self.assertEqual(data_range["data_start_date"], "2024-01-04")
                self.assertEqual(data_range["data_end_date"], "2024-01-23")

    def test_rejects_missing_or_duplicate_vendor_dates_before_publish(self):
        weekday_calendar("2024-01-10", "2024-02-15").to_csv(self.path, index=False)
        old_bytes = self.path.read_bytes()
        full = weekday_calendar("2023-12-21", "2024-01-09")
        cases = (
            ("empty", full.iloc[:0]),
            ("missing", full.drop(index=3)),
            ("duplicate", pd.concat([full, full.iloc[:1]])),
            ("invalid flag", full.assign(is_trading_day="2")),
        )
        for name, response in cases:
            with (
                self.subTest(name=name),
                patch.object(baostock_client, "login"),
                patch.object(baostock_client, "query_trade_dates", return_value=response),
                patch.object(baostock_client, "logout"),
                self.assertRaises(CalendarCoverageError),
            ):
                self.ensure()
            self.assertEqual(self.path.read_bytes(), old_bytes)
            self.assertEqual(set(self.path.parent.iterdir()), {self.path})

    def test_second_request_failure_does_not_publish_first_extension(self):
        weekday_calendar("2024-01-10", "2024-01-14").to_csv(self.path, index=False)
        old_bytes = self.path.read_bytes()
        with (
            patch.object(baostock_client, "login"),
            patch.object(baostock_client, "query_trade_dates", side_effect=[
                weekday_calendar("2023-12-21", "2024-01-09"), OSError("calendar request failed"),
            ]) as query,
            patch.object(baostock_client, "logout") as logout,
            self.assertRaisesRegex(CalendarCoverageError, "calendar request failed"),
        ):
            self.ensure()
        self.assertEqual(query.call_count, 2)
        logout.assert_called_once_with()
        self.assertEqual(self.path.read_bytes(), old_bytes)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path})

    def test_client_rejects_vendor_errors_and_silent_pagination_failure(self):
        sdk = resultset.cons
        paged = resultset.ResultData()
        paged.error_code = "0"
        paged.fields = ["calendar_date", "is_trading_day"]
        paged.data = weekday_calendar("2015-01-01", "2030-01-01").iloc[
            :sdk.BAOSTOCK_PER_PAGE_COUNT
        ].values.tolist()
        paged.cur_page_num = "1"
        paged.msg_type = sdk.MESSAGE_TYPE_QUERYTRADEDATES_REQUEST
        paged.msg_body = sdk.MESSAGE_SPLIT.join(("query_trade_dates", "test", "1"))
        rejected = resultset.ResultData()
        rejected.error_code, rejected.error_msg = "12345", "calendar denied"
        for result, message in (
            (None, "未返回结果对象"), (rejected, "12345"), (paged, "分页未正常结束"),
        ):
            with (
                self.subTest(message=message),
                patch.object(baostock_client.bs, "query_trade_dates", return_value=result),
                patch.object(resultset.sock, "send_msg", return_value=None),
                self.assertRaisesRegex(RuntimeError, message),
            ):
                baostock_client.query_trade_dates("2015-01-01", "2030-01-01")


if __name__ == "__main__":
    unittest.main()
