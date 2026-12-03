"""Build the market chip return and coverage reports from the local daily panel."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from quant import config
from quant.data.calendar import clean_trade_calendar, get_required_data_range, get_trading_dates
from quant.experiment import save_json, stage_output, validate_name
from quant.research.chip_distribution import compute_holding_ret
from quant.research.market_state import build_float_market_weights, compute_mkt_holding_ret
from quant.research.sampling import monthly_signals


_SERIES_COLUMNS = ["date", "mkt_holding_ret"]
_FACTOR_COLUMNS = ["date", "code", "volume", "amount", "turn", "tradestatus", "isST"]
_OPTIONAL_WEIGHT_COLUMNS = ["float_market_value", "float_shares", "unadjusted_close", "close", "adjustflag"]
_WEIGHT_FORMULAS = {
    "reported_float_market_value": "reported float_market_value",
    "float_shares_raw_close": "reported float_shares * unadjusted close",
    "implied_float_shares_raw_close": "volume / (turn / 100) * unadjusted close",
    "turnover_amount_proxy": "amount / (turn / 100)",
}


def _load_inputs(panel_path, calendar_path, start_date, end_date, lookback):
    raw_calendar = pd.read_csv(calendar_path, dtype=str, keep_default_na=False)
    calendar = clean_trade_calendar(raw_calendar)
    bounds = get_required_data_range(
        calendar, start_date, end_date, lookback=lookback, forward_horizon=0,
    )
    load_start = pd.Timestamp(bounds["data_start_date"])
    first_day = pd.Timestamp(bounds["research_first_trading_date"])
    last_day = pd.Timestamp(bounds["research_last_trading_date"])
    trading_dates = get_trading_dates(calendar)
    factor_calendar = trading_dates[(trading_dates >= load_start) & (trading_dates <= last_day)]
    study_dates = factor_calendar[factor_calendar >= first_day]

    schema_columns = set(pq.ParquetFile(panel_path).schema_arrow.names)
    if missing := set(_FACTOR_COLUMNS) - schema_columns:
        raise ValueError(f"Daily Panel 缺少 holding_ret 所需字段：{sorted(missing)}")
    columns = [*_FACTOR_COLUMNS, *(name for name in _OPTIONAL_WEIGHT_COLUMNS if name in schema_columns)]
    panel = pd.read_parquet(
        panel_path, engine="pyarrow", columns=columns,
        filters=[("date", ">=", load_start), ("date", "<=", last_day)],
    )
    if panel.empty or panel["date"].min() > load_start or panel["date"].max() < last_day:
        raise ValueError(f"Daily Panel 未覆盖所需范围：{load_start.date()} 至 {last_day.date()}")

    month_ends = monthly_signals(trading_dates)
    # A calendar cut short within a month cannot confirm the last market session.
    complete = month_ends.to_period("M").end_time.normalize() <= calendar["date"].max()
    return panel, factor_calendar, study_dates, month_ends[complete]


def _summarize(daily):
    valid = daily.loc[np.isfinite(daily["mkt_holding_ret"]), "mkt_holding_ret"]
    if valid.empty:
        raise ValueError("研究区间没有同时具备有效筹码收益与有效流通市值权重的交易日")
    return pd.DataFrame([{
        "mean": valid.mean(),
        "median": valid.median(),
        "std": valid.std(ddof=1),
        "positive_ratio": valid.gt(0).mean(),
        "n_valid_days": len(valid),
        "n_market_days": len(daily),
    }])


def _save_plot(daily, monthly, path):
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.ticker import PercentFormatter
    except ImportError as error:
        raise ValueError("生成时间序列图需要 Matplotlib。请在项目根目录安装 `python -m pip install -e '.[plots]'`。") from error

    figure = Figure(figsize=(12, 5), layout="constrained", facecolor="white")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    axis.plot(daily["date"], daily["mkt_holding_ret"], color="#18547A", lw=1, label="Daily")
    axis.scatter(monthly["date"], monthly["mkt_holding_ret"], s=10, color="#CB7146", label="Month-end", zorder=3)
    axis.axhline(0, color="#667085", lw=0.8, ls="--")
    axis.set_title("Market chip return", loc="left", fontsize=15, fontweight="bold")
    axis.set_ylabel("Weighted holding return")
    axis.yaxis.set_major_formatter(PercentFormatter(1))
    axis.grid(axis="y", alpha=0.22)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(loc="upper right", frameon=False)
    figure.savefig(path, dpi=180)


def _run(args):
    experiment_name = validate_name(args.experiment)
    experiment_dir = config.RESULTS_ROOT / experiment_name
    with stage_output(experiment_dir, "market_state") as directory:
        panel, factor_calendar, study_dates, month_ends = _load_inputs(
            config.PANEL_PATH, config.CALENDAR_PATH, args.start_date, args.end_date, config.CHIP_LOOKBACK,
        )
        print(f"使用本地 Daily Panel，计算 {study_dates[0].date()} 至 {study_dates[-1].date()} 的筹码收益。", flush=True)
        holding = compute_holding_ret(panel[_FACTOR_COLUMNS], factor_calendar, window=config.CHIP_LOOKBACK)
        in_study = panel["date"].ge(study_dates[0])
        weights, method = build_float_market_weights(panel.loc[in_study])
        holding = holding.loc[in_study]
        del panel, in_study
        coverage = compute_mkt_holding_ret(holding, weights).set_index("date").reindex(study_dates)
        del holding, weights
        counts = [name for name in coverage if name.startswith("n_")]
        coverage[counts] = coverage[counts].fillna(0).astype("int64")
        for name in ("total_available_weight", "total_valid_weight"):
            coverage[name] = coverage[name].fillna(0)
        coverage = coverage.rename_axis("date").reset_index()
        daily = coverage[_SERIES_COLUMNS]
        monthly = daily.loc[daily["date"].isin(month_ends)]
        summary = _summarize(daily)

        files = {
            "mkt_holding_ret.csv": daily,
            "weight_coverage.csv": coverage,
            "mkt_holding_ret_monthly.csv": monthly,
            "summary.csv": summary,
        }
        for filename, frame in files.items():
            frame.to_csv(directory / filename, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        _save_plot(daily, monthly, directory / "mkt_holding_ret.png")
        save_json(directory / "experiment_config.json", {
            "experiment_name": experiment_name,
            "indicator": "mkt_holding_ret",
            "inputs": {"panel_path": str(config.PANEL_PATH), "calendar_path": str(config.CALENDAR_PATH)},
            "first_trading_date": str(study_dates[0].date()),
            "last_trading_date": str(study_dates[-1].date()),
            "factor_history_start": str(factor_calendar[0].date()),
            "holding_ret_window": config.CHIP_LOOKBACK,
            "weight_method": method,
            "weight_priority": list(_WEIGHT_FORMULAS),
            "weight_formulas": _WEIGHT_FORMULAS,
            "used_weight_source_counts": {name.removeprefix("n_used_"): int(coverage[name].sum())
                                            for name in counts if name.startswith("n_used_")},
            "turnover_reference": "https://baostock.com/mainContent?file=DailyUpdates.md",
            "replication_assumption": "Float-market-value weighting is a replication assumption.",
            "weight_coverage_denominator": "Sum of observable positive finite weights in the same day's panel.",
            "proxy_limit": "amount / (turn / 100) values implied float shares at daily VWAP instead of the unadjusted close.",
            "frequency": "daily",
            "monthly_observation": "Last market session of a complete calendar month, with no filling of missing values.",
        })
    print(summary.to_string(index=False))
    print(f"市场筹码收益已保存至 {experiment_dir / 'market_state'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="基于本地 Daily Panel 构建市场筹码收益")
    parser.add_argument("--experiment", required=True, help="结果目录使用的独立实验名")
    parser.add_argument("--start-date", default=config.RESEARCH_START_DATE, help="观察起点，YYYY-MM-DD")
    parser.add_argument("--end-date", default=config.RESEARCH_END_DATE, help="观察终点，YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        _run(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
