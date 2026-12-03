
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from .. import config
from ..portfolio.schedule import build_rebalance_schedule
from .cache import missing_date_ranges


class CalendarCoverageError(ValueError):
    """The available calendar cannot determine the required market sessions."""


def clean_trade_calendar(raw_df):
    """
    清洗 BaoStock 返回的交易日历。

    输出字段：
    date
    is_trading_day
    """

    required = [
        "calendar_date",
        "is_trading_day",
    ]

    missing = set(required) - set(raw_df.columns)

    if missing:
        raise ValueError(f"交易日历缺少字段：{missing}")

    if raw_df.empty:
        raise ValueError("交易日历为空")

    df = raw_df[required].copy()

    # 日期转换
    raw_date = df["calendar_date"].astype("string").str.strip()

    df["date"] = pd.to_datetime(
        raw_date,
        format="%Y-%m-%d",
        errors="coerce",
    )

    if df["date"].isna().any():
        raise ValueError("交易日历存在无效日期")

    # 交易日标记转换
    raw_flag = df["is_trading_day"].astype("string").str.strip()

    flag = pd.to_numeric(
        raw_flag,
        errors="coerce",
    )

    if flag.isna().any():
        raise ValueError("交易日标记存在无效值")

    if not flag.isin([0, 1]).all():
        raise ValueError("交易日标记只能为0或1")

    df["is_trading_day"] = flag.astype("Int64")

    # 检查重复日期
    if df["date"].duplicated().any():
        raise ValueError("交易日历存在重复日期")

    df = (
        df[["date", "is_trading_day"]]
        .sort_values("date")
        .reset_index(drop=True)
    )

    return df


def get_trading_dates(calendar_df):
    """
    获取所有实际交易日。
    """

    required = ["date", "is_trading_day"]

    if not set(required).issubset(calendar_df.columns):
        raise ValueError("输入不是标准交易日历")

    dates = calendar_df.loc[
        calendar_df["is_trading_day"] == 1,
        "date",
    ]

    return pd.DatetimeIndex(dates)


def _research_bounds(research_start, research_end):
    start = pd.Timestamp(research_start)
    end = pd.Timestamp(research_end)
    if pd.isna(start) or pd.isna(end):
        raise ValueError("研究区间起止日期无效")
    start, end = start.normalize(), end.normalize()
    if start > end:
        raise ValueError("研究开始日期不能晚于结束日期")
    return start, end


def _resolve_windows(lookback, forward_horizon, settings=None):
    if (lookback is not None and lookback < 0) or (forward_horizon is not None and forward_horizon < 0):
        raise ValueError("窗口长度不能为负数")
    frequency = None
    if settings is not None:
        factor_lookback = max(spec["lookback"] for spec in settings["factor_specs"].values())
        lookback = max(lookback or 0, factor_lookback, settings["target_spec"].get("lookback", 0))
        forward_horizon = forward_horizon or 0
        frequency = settings["backtest"]["frequency"]
    elif lookback is None or forward_horizon is None:
        settings = config.load_experiment_config()
        if lookback is None:
            lookback = max(spec["lookback"] for spec in settings["factor_specs"].values())
        if forward_horizon is None:
            forward_horizon = settings["target_spec"]["params"].get("horizon", 0)
            frequency = settings["backtest"]["frequency"]
    if frequency is not None and frequency not in {"weekly", "monthly"}:
        raise ValueError("frequency 必须是 weekly 或 monthly")
    return lookback, forward_horizon, frequency


def _target_data_range(trading_dates, start, end, lookback, settings):
    from ..research.planning import build_evaluation_plan

    splits = []
    for name, split_start, split_end, allow_buffer in settings["splits"]:
        left = max(start, pd.Timestamp(split_start))
        right = min(end, pd.Timestamp(split_end))
        if left <= right:
            splits.append((name, left, right, allow_buffer))
    if not splits:
        raise ValueError("行情构建区间与配置的研究分段没有交集")

    plan = build_evaluation_plan(
        trading_dates, splits, lookback=lookback,
        target_spec=settings["target_spec"], sampling_spec=settings["sampling_spec"],
    )
    unresolved = plan.signals.loc[plan.signals["status"].isin(["calendar_tail", "calendar_gap"])]
    if not unresolved.empty:
        signal = unresolved["signal_date"].max()
        raise CalendarCoverageError(
            f"交易日历无法确定 {settings['target_spec']['name']} 在 {signal.date()} 信号的完整收益端点"
        )
    return plan.read_start, plan.read_end


def get_required_data_range(
    calendar_df,
    research_start,
    research_end,
    lookback=20,
    forward_horizon=5,
    *,
    settings=None,
):
    """
    根据研究区间、因子窗口和预测窗口，
    自动计算需要下载的完整行情区间。

    lookback=None 使用已配置因子的最大回看窗口。
    forward_horizon=None 同时覆盖已配置标签窗口和最后一笔调仓退出。
    提供 settings 时，合并所选因子、标签端点和回测退出；窗口参数作为最低缓冲。
    """

    start, end = _research_bounds(research_start, research_end)
    lookback, forward_horizon, frequency = _resolve_windows(lookback, forward_horizon, settings)

    trading_dates = get_trading_dates(calendar_df)
    calendar_start = calendar_df["date"].min()
    calendar_end = calendar_df["date"].max()
    if pd.isna(calendar_start) or start < calendar_start or end > calendar_end:
        raise CalendarCoverageError(
            f"交易日历未覆盖完整研究区间：需要 {start.date()} 至 {end.date()}，"
            f"当前日历为 {calendar_start} 至 {calendar_end}"
        )

    research_dates = trading_dates[
        (trading_dates >= start)
        & (trading_dates <= end)
    ]

    if len(research_dates) == 0:
        raise ValueError("研究区间内没有交易日")

    first_date = research_dates[0]
    last_date = research_dates[-1]

    # 研究开始日之前的交易日
    previous_dates = trading_dates[
        trading_dates < first_date
    ]

    # 研究结束日之后的交易日
    future_dates = trading_dates[
        trading_dates > last_date
    ]

    if len(previous_dates) < lookback:
        raise CalendarCoverageError(f"交易日历缺少历史缓冲：需要 {lookback} 个交易日，现有 {len(previous_dates)} 个")

    if len(future_dates) < forward_horizon:
        raise CalendarCoverageError(f"交易日历缺少前瞻缓冲：需要 {forward_horizon} 个交易日，现有 {len(future_dates)} 个")

    data_start = (
        previous_dates[-lookback]
        if lookback > 0
        else first_date
    )

    data_end = (
        future_dates[forward_horizon - 1]
        if forward_horizon > 0
        else last_date
    )

    if settings is not None:
        target_start, target_end = _target_data_range(trading_dates, start, end, lookback, settings)
        data_start = min(data_start, target_start)
        data_end = max(data_end, target_end)

    if frequency is not None:
        schedule = build_rebalance_schedule(trading_dates, frequency=frequency)
        schedule = schedule.loc[schedule["signal_date"].between(start, end)]
        if not schedule["is_complete"].all():
            raise CalendarCoverageError("交易日历缺少最后一笔完整持有期的退出日期")
        if not schedule.empty:
            data_end = max(data_end, schedule["next_execution_date"].iloc[-1])

    return {
        "research_first_trading_date": first_date.strftime("%Y-%m-%d"),
        "research_last_trading_date": last_date.strftime("%Y-%m-%d"),
        "data_start_date": data_start.strftime("%Y-%m-%d"),
        "data_end_date": data_end.strftime("%Y-%m-%d"),
    }


def _calendar_gaps(calendar, start, end):
    known = calendar.loc[calendar["date"].between(start, end), "date"].dt.strftime("%Y-%m-%d")
    return missing_date_ranges(start.date().isoformat(), end.date().isoformat(), ((day, day) for day in known))


def _format_ranges(ranges):
    return "、".join(f"{start} 至 {end}" for start, end in ranges)


def _daily_calendar_range(calendar, start, end, lookback, forward_horizon, settings):
    if missing := _calendar_gaps(calendar, start, end):
        raise CalendarCoverageError(f"交易日历在研究区间内缺少自然日：{_format_ranges(missing)}")
    result = get_required_data_range(
        calendar, start, end, lookback=lookback, forward_horizon=forward_horizon, settings=settings,
    )
    first = min(start, pd.Timestamp(result["data_start_date"]))
    last = max(end, pd.Timestamp(result["data_end_date"]))
    if missing := _calendar_gaps(calendar, first, last):
        raise CalendarCoverageError(f"交易日历缓冲内缺少自然日：{_format_ranges(missing)}")
    return result


def _write_calendar(calendar, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        calendar.rename(columns={"date": "calendar_date"}).to_csv(
            temporary, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d",
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def ensure_trading_calendar(
    start_date, end_date, *, calendar_path=None, dry_run=False, lookback=None, forward_horizon=None,
    settings=None,
):
    """Return a validated calendar and exact market data range, extending if needed."""
    start, end = _research_bounds(start_date, end_date)
    back, ahead, frequency = _resolve_windows(lookback, forward_horizon, settings)
    path = Path(config.CALENDAR_PATH if calendar_path is None else calendar_path)
    if path.exists():
        calendar = clean_trade_calendar(pd.read_csv(path, dtype=str, keep_default_na=False))
    else:
        calendar = pd.DataFrame({"date": pd.DatetimeIndex([]), "is_trading_day": pd.Series(dtype="Int64")})

    try:
        return calendar, _daily_calendar_range(calendar, start, end, lookback, forward_horizon, settings)
    except CalendarCoverageError as exc:
        # The request is in civil days. The exact windows are recalculated in market sessions.
        left_days = 2 * back + 14 if back else 0
        target_pad = 0
        if settings is not None:
            target = settings["target_spec"]
            target_pad = max(target.get("calendar_buffer_days", 0), 2 * target["params"].get("horizon", 0) + 14)
        right_days = max(2 * ahead + 14 if ahead else 0, target_pad, {"weekly": 21, "monthly": 70}.get(frequency, 0))
        low = start - pd.Timedelta(days=left_days)
        high = end + pd.Timedelta(days=right_days)
        missing = _calendar_gaps(calendar, low, high)
        if not missing:
            raise
        if dry_run:
            raise CalendarCoverageError(
                f"{exc}。拟补交易日历区间：{_format_ranges(missing)}。"
                "dry-run 保持离线，请由正式构建自动扩展。"
            ) from exc

    from . import baostock_client

    additions = []
    baostock_client.login()
    try:
        for first, last in missing:
            try:
                raw = baostock_client.query_trade_dates(first, last)
                if raw is None:
                    raise RuntimeError("BaoStock 未返回交易日历")
                incoming = clean_trade_calendar(raw)
                expected = pd.date_range(first, last)
                observed = pd.DatetimeIndex(incoming["date"])
                if len(observed) != len(expected) or not (observed == expected).all():
                    raise CalendarCoverageError("返回日期与请求不一致，必须完整覆盖该区间的每个自然日")
                additions.append(incoming)
            except (ValueError, RuntimeError, OSError) as exc:
                raise CalendarCoverageError(f"扩展交易日历失败（{first} 至 {last}）：{exc}") from exc
    finally:
        baostock_client.logout()

    combined = (
        pd.concat([calendar, *additions], ignore_index=True)
        .drop_duplicates("date", keep="first")
        .sort_values("date", ignore_index=True)
    )
    if combined["date"].duplicated().any() or not combined["date"].is_monotonic_increasing:
        raise CalendarCoverageError("合并后的交易日历日期重复或顺序异常")
    result = _daily_calendar_range(combined, start, end, lookback, forward_horizon, settings)
    _write_calendar(combined, path)
    return combined, result
