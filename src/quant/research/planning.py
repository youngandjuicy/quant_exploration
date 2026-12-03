"""Build research signal and endpoint requirements before reading market data."""

from copy import deepcopy
from dataclasses import dataclass
from numbers import Integral

import pandas as pd

from .sampling import validate_trading_dates


@dataclass(frozen=True)
class EvaluationPlan:
    """One stage's candidate signals, factor calendar and panel projection bounds."""

    splits: tuple
    signals: pd.DataFrame
    factor_start: pd.Timestamp
    factor_end: pd.Timestamp
    factor_calendar: pd.DatetimeIndex
    read_start: pd.Timestamp
    read_end: pd.Timestamp
    factor_lookback: int
    target_spec: dict
    sampling_spec: dict


def _candidate_signals(calendar, splits, sampling_spec):
    sampled = pd.DatetimeIndex(sampling_spec["function"](calendar, **sampling_spec["params"]))
    if sampled.has_duplicates or not sampled.isin(calendar).all():
        raise ValueError("采样日期必须唯一，且必须属于市场交易日历")

    candidates = []
    previous_end = None
    for split, start, end, allow_buffer in splits:
        if pd.isna(start) or pd.isna(end) or end < start or (previous_end is not None and start <= previous_end):
            raise ValueError("研究分段必须是有效、按日期排序且互不重叠的区间")
        market_days = calendar[(calendar >= start) & (calendar <= end)]
        if market_days.empty:
            raise ValueError(f"交易日历缺少 {split} 区间内的市场交易日")
        dates = sampled[(sampled >= start) & (sampled <= end)]
        candidates.append(pd.DataFrame({
            "split": split,
            "signal_date": dates.sort_values(),
            "split_end": end,
            "allow_future_buffer": allow_buffer,
        }))
        previous_end = end
    return pd.concat(candidates, ignore_index=True)


def build_evaluation_plan(trading_dates, splits, *, lookback, target_spec, sampling_spec):
    """Combine independently selected signals and label endpoints for one stage."""
    required_sampling = target_spec["required_sampling"]
    if required_sampling is not None and required_sampling != sampling_spec["name"]:
        raise ValueError(f"标签 {target_spec['name']} 需要 {required_sampling} 采样，不能与 {sampling_spec['name']} 组合")
    target_lookback = target_spec["lookback"]
    for name, window in (("因子", lookback), ("标签", target_lookback)):
        if isinstance(window, bool) or not isinstance(window, Integral) or window < 0:
            raise ValueError(f"{name}回看窗口必须是非负整数")

    calendar = validate_trading_dates(trading_dates)
    splits = tuple(
        (name, pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize(), buffer)
        for name, start, end, buffer in splits
    )
    if not splits:
        raise ValueError("研究阶段没有配置任何分段")
    candidates = _candidate_signals(calendar, splits, sampling_spec)
    first = calendar.searchsorted(splits[0][1])
    last = calendar.searchsorted(splits[-1][2], side="right") - 1
    required_lookback = max(lookback, target_lookback)
    if first < required_lookback:
        raise ValueError(f"交易日历缺少历史缓冲：需要 {required_lookback} 个交易日，现有 {first} 个")

    signal_dates = pd.DatetimeIndex(candidates["signal_date"])
    endpoints = target_spec["endpoints"](calendar, signal_dates, **target_spec["params"])
    if not signal_dates.isin(endpoints["signal_date"]).all() or not endpoints["signal_date"].isin(signal_dates).all():
        raise ValueError("标签端点计划必须覆盖且仅包含候选信号日期")
    signals = candidates.merge(endpoints, on="signal_date", how="left", validate="one_to_one")

    entry = signals["execution_date"]
    exit_ = signals["next_execution_date"]
    status = signals.pop("endpoint_status") if "endpoint_status" in signals else pd.Series("eligible", index=signals.index)
    complete = entry.notna() & exit_.notna()
    status = status.mask(~complete & status.eq("eligible"), "calendar_tail")
    if ((entry <= signals["signal_date"]) | (exit_ < entry)).any():
        raise ValueError("标签端点必须在信号之后，且退出日期不能早于买入日期")
    for dates in (entry, exit_):
        if not dates.dropna().isin(calendar).all():
            raise ValueError("标签端点必须属于市场交易日历")

    # If post-split quotes are forbidden, an unresolved right tail is already
    # outside the split represented by the available calendar.
    forbidden = ~signals["allow_future_buffer"] & (exit_.gt(signals["split_end"]) | status.eq("calendar_tail"))
    signals["status"] = status.mask(forbidden, "split_exit")
    signals = signals.drop(columns=["split_end", "allow_future_buffer"])
    last_exit = signals.loc[signals["status"].eq("eligible"), "next_execution_date"].max()
    return EvaluationPlan(
        splits=splits,
        signals=signals,
        factor_start=calendar[first - lookback],
        factor_end=calendar[last],
        factor_calendar=calendar[first - lookback:last + 1],
        read_start=calendar[first - required_lookback],
        read_end=calendar[last] if pd.isna(last_exit) else max(calendar[last], last_exit),
        factor_lookback=lookback,
        target_spec={**target_spec, "params": deepcopy(target_spec["params"])},
        sampling_spec={**sampling_spec, "params": deepcopy(sampling_spec["params"])},
    )


def bind_coverage(plan, price_dates):
    """Report plan exclusions from missing market sessions, before stock checks."""
    available = pd.DatetimeIndex(pd.to_datetime(price_dates)).normalize()
    if available.empty:
        raise ValueError("行情面板没有可用于评价的日期")
    signals = plan.signals.copy()
    dates_and_reasons = (
        ("signal_date", "missing_market_signal"),
        ("execution_date", "missing_market_entry"),
        ("next_execution_date", "missing_market_exit"),
    )
    tail = signals["next_execution_date"] > available.max()
    signals.loc[signals["status"].eq("eligible") & tail, "status"] = "panel_tail"
    for column, reason in dates_and_reasons:
        missing = ~signals[column].isin(available)
        signals.loc[signals["status"].eq("eligible") & missing, "status"] = reason
    return signals
