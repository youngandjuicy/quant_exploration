
import unittest

import pandas as pd

from quant.portfolio.backtest import build_split_schedule


class TestBacktestSchedule(unittest.TestCase):

    def setUp(self):

        self.trading_dates = pd.bdate_range(
            "2024-12-16",
            "2025-01-10",
        )

    def test_non_final_split_excludes_cross_boundary(self):

        schedule = build_split_schedule(
            trading_dates=self.trading_dates,
            split_name="Discovery",
            start_date="2024-12-16",
            end_date="2024-12-31",
            frequency="weekly",
            allow_future_buffer=False,
        )

        self.assertEqual(
            len(schedule),
            1,
        )

        self.assertEqual(
            schedule.iloc[0]["signal_date"],
            pd.Timestamp("2024-12-20"),
        )

        self.assertLessEqual(
            schedule.iloc[0]["next_execution_date"],
            pd.Timestamp("2024-12-31"),
        )

    def test_final_test_allows_future_buffer(self):

        schedule = build_split_schedule(
            trading_dates=self.trading_dates,
            split_name="Final_Test",
            start_date="2024-12-16",
            end_date="2024-12-31",
            frequency="weekly",
            allow_future_buffer=True,
        )

        self.assertEqual(
            len(schedule),
            2,
        )

        self.assertEqual(
            schedule.iloc[-1]["signal_date"],
            pd.Timestamp("2024-12-27"),
        )

        self.assertEqual(
            schedule.iloc[-1]["next_execution_date"],
            pd.Timestamp("2025-01-06"),
        )

    def test_final_test_requires_future_buffer(self):

        trading_dates = pd.bdate_range(
            "2024-12-16",
            "2024-12-31",
        )

        with self.assertRaisesRegex(
            ValueError,
            "未来缓冲",
        ):

            build_split_schedule(
                trading_dates=trading_dates,
                split_name="Final_Test",
                start_date="2024-12-16",
                end_date="2024-12-31",
                frequency="weekly",
                allow_future_buffer=True,
            )


if __name__ == "__main__":
    unittest.main()
