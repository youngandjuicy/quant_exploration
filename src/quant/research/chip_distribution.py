"""Raw chip-distribution factor based on traded value, volume and turnover."""

import numpy as np
import pandas as pd

from .market_state import build_float_market_weights, compute_mkt_holding_ret


def _weighted_cost(starts, volume, amount, retention, window):
    # One accumulator per window. Later turnover reduces existing chips first.
    remaining_volume = volume[starts]
    remaining_cost = amount[starts]  # Daily average price times daily volume.
    for offset in range(1, window):
        positions = starts + offset
        survival = retention[positions]
        remaining_volume *= survival
        remaining_volume += volume[positions]
        remaining_cost *= survival
        remaining_cost += amount[positions]
    return remaining_cost / remaining_volume


def compute_holding_ret(daily_panel, trading_dates, window=250):
    """Return VWAP / remaining-chip cost - 1 over a trailing market-session window.

    The window includes the current session. A day's contributed volume is
    reduced by the turnover of subsequent sessions only. Explicit suspensions
    contribute no new chips and leave prior chips unchanged. Missing sessions
    and unknown trading status invalidate any window containing them.
    """
    if isinstance(window, bool) or not isinstance(window, (int, np.integer)) or window <= 0:
        raise ValueError("window 必须是正整数")
    window = int(window)

    numeric_columns = ("volume", "amount", "turn", "tradestatus", "isST")
    missing = {"date", "code", *numeric_columns}.difference(daily_panel.columns)
    if missing:
        raise ValueError(f"行情数据缺少字段：{sorted(missing)}")

    result = daily_panel[["date", "code"]].copy()
    if daily_panel.empty:
        return result.assign(factor=np.empty(0, dtype=np.float64))

    calendar = pd.DatetimeIndex(pd.to_datetime(trading_dates, errors="coerce")).normalize()
    if calendar.empty or calendar.hasnans or calendar.has_duplicates or not calendar.is_monotonic_increasing:
        raise ValueError("交易日历必须非空、日期有效、严格递增且不重复")

    dates = pd.to_datetime(daily_panel["date"], errors="coerce").dt.normalize()
    codes = daily_panel["code"].astype("string").str.strip()
    if dates.isna().any() or codes.isna().any() or codes.eq("").any():
        raise ValueError("行情数据存在无效日期或股票代码")
    sessions = calendar.get_indexer(dates)
    if (sessions < 0).any():
        raise ValueError("行情数据中存在不属于交易日历的日期")

    volume, amount, turn, trade_status, is_st = (
        pd.to_numeric(daily_panel[column], errors="coerce").to_numpy(dtype=np.float64, na_value=np.nan)
        for column in numeric_columns
    )
    with np.errstate(divide="ignore", invalid="ignore", over="ignore", under="ignore"):
        avg_price = amount / volume

    suspended = trade_status == 0
    valid_trade = (
        (trade_status == 1)
        & np.isfinite(volume) & (volume > 0)
        & np.isfinite(avg_price) & (avg_price > 0)
        & (turn >= 0) & (turn <= 100)
    )
    known = suspended | valid_trade
    eligible = valid_trade & (is_st == 0)
    values = np.full(len(daily_panel), np.nan)

    for positions in codes.groupby(codes, sort=False).indices.values():
        positions = positions[np.argsort(sessions[positions], kind="stable")]
        stock_sessions = sessions[positions]
        if (np.diff(stock_sessions) == 0).any():
            raise ValueError("发现重复的股票-交易日记录")
        if len(positions) < window:
            continue

        # With unique sessions, this span proves that every required row exists.
        end_rows = positions[window - 1:]
        span = stock_sessions[window - 1:] - stock_sessions[:len(end_rows)]
        invalid_count = np.concatenate(([0], np.cumsum(~known[positions])))
        known_window = invalid_count[window:] == invalid_count[:-window]
        starts = np.flatnonzero((span == window - 1) & known_window & eligible[end_rows])
        if not starts.size:
            continue

        halted = suspended[positions]
        stock_volume = np.where(halted, 0.0, volume[positions])
        stock_amount = np.where(halted, 0.0, amount[positions])
        retention = 1.0 - np.where(halted, 0.0, turn[positions]) / 100.0
        ends = end_rows[starts]
        with np.errstate(divide="ignore", invalid="ignore", over="ignore", under="ignore"):
            cost = _weighted_cost(starts, stock_volume, stock_amount, retention, window)
            holding_ret = avg_price[ends] / cost - 1.0
        finite = np.isfinite(cost) & (cost > 0) & np.isfinite(holding_ret)
        values[ends[finite]] = holding_ret[finite]

    return result.assign(factor=values)


def compute_holding_ret_adj(daily_panel, trading_dates, window=250):
    """Multiply each raw chip return by the sign of its same-day market return."""
    raw = compute_holding_ret(daily_panel, trading_dates, window=window)
    if raw.empty:
        return raw

    weights, _ = build_float_market_weights(daily_panel)
    market = compute_mkt_holding_ret(raw, weights).set_index("date")["mkt_holding_ret"]
    dates = pd.to_datetime(raw["date"]).dt.normalize()
    state = dates.map(market).to_numpy(dtype=float, na_value=np.nan)
    direction = np.sign(np.where(np.isfinite(state), state, np.nan))
    return raw.assign(factor=raw["factor"].to_numpy(dtype=float, na_value=np.nan) * direction)
