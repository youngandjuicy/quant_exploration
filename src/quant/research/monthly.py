"""Translate monthly signals to the execution dates defined by the label."""

from ..portfolio.schedule import build_rebalance_schedule


def plan_monthly_endpoints(trading_dates, signal_dates):
    """Plan entry/exit from the full market calendar, including beyond a split."""
    schedule = build_rebalance_schedule(trading_dates, frequency="monthly")
    schedule = schedule.loc[schedule["signal_date"].isin(signal_dates)].copy()
    month = schedule["signal_date"].dt.to_period("M")
    next_month = schedule["next_signal_date"].dt.to_period("M")
    exit_month = schedule["next_execution_date"].dt.to_period("M")
    # A skipped month must never turn into an extended holding period.
    gap = (next_month.notna() & next_month.ne(month + 1)) | (exit_month.notna() & exit_month.ne(month + 2))
    schedule["endpoint_status"] = "eligible"
    schedule.loc[~schedule["is_complete"], "endpoint_status"] = "calendar_tail"
    schedule.loc[gap, "endpoint_status"] = "calendar_gap"
    return schedule.drop(columns="is_complete")
