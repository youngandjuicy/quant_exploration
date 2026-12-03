"""Future return labels constructed from an explicit market-session plan."""

from numbers import Integral

import numpy as np
import pandas as pd

from ..portfolio.returns import compute_stock_holding_returns
from .monthly import plan_monthly_endpoints
from .sampling import validate_trading_dates


_ENDPOINTS = ["signal_date", "execution_date", "next_execution_date"]
_TARGET_STATUSES = (
    "ok",
    "missing_entry_record",
    "entry_not_trading",
    "invalid_entry_price",
    "missing_exit_record",
    "exit_not_trading",
    "invalid_exit_price",
    "invalid_return",
)


def plan_forward_endpoints(trading_dates, signal_dates, *, horizon):
    """Plan open t+1 and close t+horizon; unavailable sessions stay NaT."""
    if isinstance(horizon, bool) or not isinstance(horizon, Integral) or horizon < 1:
        raise ValueError("horizon 必须是正整数")
    positions = trading_dates.get_indexer(signal_dates)
    if (positions < 0).any():
        raise ValueError("信号日期不属于交易日历")
    dates = trading_dates.to_numpy(dtype="datetime64[ns]")
    result = {"signal_date": signal_dates}
    for column, offset in (("execution_date", 1), ("next_execution_date", horizon)):
        planned = np.full(len(positions), np.datetime64("NaT"), dtype="datetime64[ns]")
        if offset < len(dates):
            present = positions < len(dates) - offset
            planned[present] = dates[positions[present] + offset]
        result[column] = planned
    return pd.DataFrame(result)


def _normalize_keys(daily_panel):
    dates = pd.to_datetime(daily_panel["date"], errors="coerce").dt.normalize()
    codes = daily_panel["code"].astype("string").str.strip()
    if dates.isna().any() or codes.isna().any() or codes.eq("").any():
        raise ValueError("行情数据含无效股票代码或日期")
    keys = pd.DataFrame({"date": dates, "code": codes})
    if keys.duplicated().any():
        raise ValueError("发现重复的股票-交易日记录")
    return keys


def _target_inputs(daily_panel, signals, fields):
    required = {"date", "code", "tradestatus", *fields}
    if missing := required.difference(daily_panel.columns):
        raise ValueError(f"行情数据缺少字段：{sorted(missing)}")
    keys = _normalize_keys(daily_panel)
    positions = keys.loc[keys["date"].isin(signals["signal_date"])].rename(columns={"date": "signal_date"})
    positions = positions.merge(signals[_ENDPOINTS], on="signal_date", how="left", validate="many_to_one")
    price_dates = pd.concat([signals["execution_date"], signals["next_execution_date"]]).dropna().unique()
    in_prices = keys["date"].isin(price_dates)
    prices = keys.loc[in_prices].copy()
    for column in (*fields, "tradestatus"):
        prices[column] = pd.to_numeric(daily_panel.loc[in_prices, column], errors="coerce").to_numpy(
            dtype=np.float64, na_value=np.nan,
        )
    return positions, prices


def _quote_keys(positions, date_column):
    return pd.MultiIndex.from_arrays([positions[date_column], positions["code"]], names=["date", "code"])


def _target_status(entry_exists, entry_status, entry_price, exit_exists, exit_status, exit_price):
    return np.select(
        [
            ~entry_exists,
            entry_status != 1,
            ~np.isfinite(entry_price) | (entry_price <= 0),
            ~exit_exists,
            exit_status != 1,
            ~np.isfinite(exit_price) | (exit_price <= 0),
        ],
        np.arange(1, len(_TARGET_STATUSES) - 1, dtype=np.int8),
        default=np.int8(0),
    )


def _target_result(positions, values, status):
    status[(status == 0) & ~np.isfinite(values)] = len(_TARGET_STATUSES) - 1
    return pd.DataFrame({
        "date": positions["signal_date"].to_numpy(dtype="datetime64[ns]"),
        "code": positions["code"],
        "target": np.where(status == 0, values, np.nan),
        "target_status": pd.Categorical.from_codes(status, _TARGET_STATUSES),
    })


def _forward_target(daily_panel, signals, *, horizon):
    """Use the planned entry open and exit close without deriving dates again."""
    positions, prices = _target_inputs(daily_panel, signals, ("open", "close"))
    prices = prices.set_index(["date", "code"])
    entry_keys = _quote_keys(positions, "execution_date")
    exit_keys = _quote_keys(positions, "next_execution_date")
    entry = prices[["open", "tradestatus"]].reindex(entry_keys)
    exit_ = prices[["close", "tradestatus"]].reindex(exit_keys)
    entry_price = entry["open"].to_numpy()
    exit_price = exit_["close"].to_numpy()
    status = _target_status(
        entry_keys.isin(prices.index), entry["tradestatus"].to_numpy(), entry_price,
        exit_keys.isin(prices.index), exit_["tradestatus"].to_numpy(), exit_price,
    )
    values = np.full(len(positions), np.nan)
    valid = status == 0
    with np.errstate(over="ignore", under="ignore"):
        values[valid] = exit_price[valid] / entry_price[valid] - 1
    return _target_result(positions, values, status)


def build_monthly_target(daily_panel, signals):
    """Reuse portfolio open-to-open returns for the planned stock endpoints."""
    positions, prices = _target_inputs(daily_panel, signals, ("open",))
    # The portfolio routine validates weight and group but does not use either
    # to calculate stock returns. Actual factor grouping happens in evaluation.
    returns = compute_stock_holding_returns(positions.assign(group=1, weight=1.0), prices)
    price_keys = pd.MultiIndex.from_frame(prices[["date", "code"]])
    status = _target_status(
        _quote_keys(returns, "execution_date").isin(price_keys),
        returns["entry_tradestatus"].to_numpy(), returns["entry_open"].to_numpy(),
        _quote_keys(returns, "next_execution_date").isin(price_keys),
        returns["exit_tradestatus"].to_numpy(), returns["exit_open"].to_numpy(),
    )
    return _target_result(returns, returns["stock_return"].to_numpy(), status)


def compute_forward_return(daily_panel, trading_dates, horizon):
    """Calculate fixed-horizon labels on every input row in its original order."""
    if daily_panel.empty:
        raise ValueError("行情数据为空")
    if missing := {"date", "code", "open", "close", "tradestatus"}.difference(daily_panel.columns):
        raise ValueError(f"行情数据缺少字段：{sorted(missing)}")
    calendar = validate_trading_dates(trading_dates)
    dates = pd.to_datetime(daily_panel["date"], errors="coerce").dt.normalize()
    if not dates.isin(calendar).all():
        raise ValueError("行情数据中存在不属于交易日历的日期")
    signals = plan_forward_endpoints(calendar, pd.DatetimeIndex(dates.unique()), horizon=horizon)
    return _forward_target(daily_panel, signals, horizon=horizon)[["date", "code", "target"]]


TARGET_SPECS = {
    "forward_5d": {
        "name": "forward_5d",
        "function": _forward_target,
        "endpoints": plan_forward_endpoints,
        "params": {"horizon": 5},
        "required_columns": ["open", "close", "tradestatus"],
        "required_sampling": None,
        "lookback": 0,
        "calendar_buffer_days": 24,
        "entry_price": "open",
        "exit_price": "close",
        "endpoint_policy": "require_trading_and_positive_finite_price",
    },
    "monthly_open_to_open_return": {
        "name": "monthly_open_to_open_return",
        "function": build_monthly_target,
        "endpoints": plan_monthly_endpoints,
        "params": {},
        "required_columns": ["open", "tradestatus"],
        "required_sampling": "monthly",
        "lookback": 0,
        "calendar_buffer_days": 70,
        "entry_price": "open",
        "exit_price": "open",
        "endpoint_policy": "require_trading_and_positive_finite_price",
    },
}
