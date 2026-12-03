"""Select market sessions independently of which returns will be evaluated."""

import pandas as pd

from .evaluation import summarize_monthly_rank_ic, summarize_rank_ic


def validate_trading_dates(trading_dates):
    calendar = pd.DatetimeIndex(pd.to_datetime(trading_dates)).normalize()
    if calendar.empty or calendar.hasnans or calendar.has_duplicates or not calendar.is_monotonic_increasing:
        raise ValueError("交易日历必须非空、严格递增且不重复")
    return calendar


def daily_signals(trading_dates):
    """Each market session produces a candidate signal."""
    return trading_dates


def monthly_signals(trading_dates):
    """Only the last market session of each calendar month produces a signal."""
    months = trading_dates.to_period("M")
    return trading_dates[~months.duplicated(keep="last")]


SAMPLING_SPECS = {
    "daily": {
        "name": "daily",
        "function": daily_signals,
        "params": {},
        "summarize_ic": summarize_rank_ic,
        "extra_ic_metrics": (),
    },
    "monthly": {
        "name": "monthly",
        "function": monthly_signals,
        "params": {},
        "summarize_ic": summarize_monthly_rank_ic,
        "extra_ic_metrics": ("ic_t_stat", "ic_autocorr"),
    },
}
