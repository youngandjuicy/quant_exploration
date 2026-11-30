
import numpy as np
import pandas as pd

from .schedule import build_rebalance_schedule
from .construction import build_equal_weight_portfolios
from .returns import compute_stock_holding_returns
from .costs import (
    compute_group_net_returns,
    compute_long_short_net_returns,
)
from .metrics import compute_performance_metrics


# ==================================================
# 1. 构建独立研究区间的调仓计划
# ==================================================

def build_split_schedule(
    trading_dates,
    split_name,
    start_date,
    end_date,
    frequency,
    allow_future_buffer=False,
):
    """
    构建一个独立研究区间的调仓计划。

    Discovery / Validation:
        要求整个持有区间落在研究区间内。

    Final Test:
        允许最后一个持有区间延伸到研究期之外，
        但要求交易日历提供完整的退出日期。
    """

    start = pd.Timestamp(start_date).normalize()
    end = pd.Timestamp(end_date).normalize()

    schedule = build_rebalance_schedule(
        trading_dates,
        frequency=frequency,
        start_date=start,
        end_date=end,
    )

    # ------------------------------------------
    # 1. Discovery / Validation
    # ------------------------------------------

    if not allow_future_buffer:

        valid = (
            schedule["execution_date"].notna()
            & schedule["next_execution_date"].notna()
            & schedule["next_execution_date"].le(end)
        )

        schedule = schedule.loc[valid].copy()

    # ------------------------------------------
    # 2. Final Test
    # ------------------------------------------

    else:

        incomplete = (
            schedule["execution_date"].isna()
            | schedule["next_execution_date"].isna()
        )

        if incomplete.any():
            raise ValueError(
                f"{split_name} 调仓计划缺少完整的退出日期，"
                "请增加交易日历的未来缓冲"
            )

    if schedule.empty:
        raise ValueError(
            f"{split_name} 没有完整的调仓周期"
        )

    # ------------------------------------------
    # 3. 检查相邻持有区间是否连续
    # ------------------------------------------

    if len(schedule) > 1:

        previous_exits = (
            schedule["next_execution_date"]
            .iloc[:-1]
            .reset_index(drop=True)
        )

        next_entries = (
            schedule["execution_date"]
            .iloc[1:]
            .reset_index(drop=True)
        )

        if not previous_exits.equals(next_entries):
            raise ValueError(
                f"{split_name} 调仓计划存在日期断层"
            )

    return schedule.reset_index(drop=True)


# ==================================================
# 2. 检查行情数据覆盖
# ==================================================

def _validate_panel_coverage(
    schedule,
    daily_panel,
):
    """
    检查行情面板是否覆盖所有计划执行日和退出日。

    注意：
        这里只检查市场日期覆盖。
        个股停牌等问题由 returns.py 处理。
    """

    required = {
        "date",
        "code",
        "open",
        "tradestatus",
    }

    if not required.issubset(daily_panel.columns):
        raise ValueError(
            "行情数据缺少必要字段"
        )

    if daily_panel.empty:
        raise ValueError("行情数据不能为空")

    panel_dates = pd.to_datetime(
        daily_panel["date"],
        errors="coerce",
    ).dt.normalize()

    if panel_dates.isna().any():
        raise ValueError("行情面板存在无效日期")

    required_dates = pd.DatetimeIndex(
        pd.concat([
            schedule["execution_date"],
            schedule["next_execution_date"],
        ]).dropna().unique()
    )

    available_dates = pd.DatetimeIndex(
        panel_dates.unique()
    )

    missing_dates = required_dates.difference(
        available_dates
    )

    if not missing_dates.empty:
        missing = [
            d.strftime("%Y-%m-%d")
            for d in missing_dates
        ]

        raise ValueError(
            f"行情面板未覆盖所需执行日期：{missing}"
        )


# ==================================================
# 3. 计算分组绩效
# ==================================================

def _compute_group_performance(
    group_returns,
    periods_per_year,
    annual_risk_free_rate=0.0,
):
    """
    计算十个独立多头组合的绩效。

    如果某个组合存在缺失收益，
    则不计算该组合的完整绩效指标，
    避免静默删除缺失周期。
    """

    records = []

    for group_id, group_df in group_returns.groupby(
        "group",
        sort=True,
    ):

        group_df = group_df.sort_values(
            "execution_date"
        )

        values = pd.to_numeric(
            group_df["net_return"],
            errors="coerce",
        ).to_numpy(dtype=float)

        valid = np.isfinite(values)

        if valid.all():

            metrics = compute_performance_metrics(
                pd.Series(values),
                periods_per_year=periods_per_year,
                annual_risk_free_rate=annual_risk_free_rate,
            )

            status = "ok"

        else:

            metrics = {
                "n_periods": len(values),
                "total_return": np.nan,
                "annualized_return": np.nan,
                "annualized_volatility": np.nan,
                "sharpe_ratio": np.nan,
                "max_drawdown": np.nan,
                "calmar_ratio": np.nan,
                "win_rate": np.nan,
                "mean_period_return": np.nan,
            }

            status = "incomplete_returns"

        metrics.update({
            "group": group_id,
            "n_valid_periods": int(valid.sum()),
            "n_invalid_periods": int((~valid).sum()),
            "performance_status": status,
        })

        records.append(metrics)

    return pd.DataFrame(records)


# ==================================================
# 4. 单个研究区间的回测
# ==================================================

def run_split_backtest(
    factor_df,
    daily_panel,
    trading_dates,
    split_name,
    start_date,
    end_date,
    frequency,
    allow_future_buffer=False,
    factor_col="factor",
    n_groups=10,
    min_stocks=30,
    buy_cost_bps=10,
    sell_cost_bps=10,
    annual_risk_free_rate=0.0,
):
    """
    对单个研究区间执行完整回测。

    每个区间独立从现金开始，
    并在最后一个完整持有期结束时清仓。

    Returns
    -------
    dict:
        schedule
        portfolio
        stock_returns
        group_returns
        group_performance
        long_short_returns
    """

    # ------------------------------------------
    # 1. 生成独立调仓计划
    # ------------------------------------------

    schedule = build_split_schedule(
        trading_dates=trading_dates,
        split_name=split_name,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        allow_future_buffer=allow_future_buffer,
    )

    # ------------------------------------------
    # 2. 检查行情覆盖
    # ------------------------------------------

    _validate_panel_coverage(
        schedule,
        daily_panel,
    )

    # ------------------------------------------
    # 3. 构建十个等权组合
    # ------------------------------------------

    portfolio = build_equal_weight_portfolios(
        factor_df=factor_df,
        schedule=schedule,
        factor_col=factor_col,
        n_groups=n_groups,
        min_stocks=min_stocks,
    )

    # ------------------------------------------
    # 4. 计算股票持有期收益
    # ------------------------------------------

    stock_returns = compute_stock_holding_returns(
        portfolio_df=portfolio,
        daily_panel=daily_panel,
    )

    # ------------------------------------------
    # 5. 计算组合净收益和清仓成本
    # ------------------------------------------

    group_returns = compute_group_net_returns(
        stock_returns=stock_returns,
        buy_cost_bps=buy_cost_bps,
        sell_cost_bps=sell_cost_bps,
        liquidate_at_end=True,
    )

    group_returns = group_returns.sort_values(
        ["group", "execution_date"]
    ).reset_index(drop=True)

    # 各组分别计算净值
    group_returns["net_value"] = (
        group_returns.groupby(
            "group",
            sort=False,
        )["net_return"]
        .transform(
            lambda x: (1.0 + x).cumprod(skipna=False)
        )
    )

    # ------------------------------------------
    # 6. 计算十个组合的绩效
    # ------------------------------------------

    periods_per_year = {
        "weekly": 52,
        "monthly": 12,
    }

    if frequency not in periods_per_year:
        raise ValueError(
            "frequency 必须是 weekly 或 monthly"
        )

    performance = _compute_group_performance(
        group_returns=group_returns,
        periods_per_year=periods_per_year[frequency],
        annual_risk_free_rate=annual_risk_free_rate,
    )

    # ------------------------------------------
    # 7. 计算 Q10 - Q1 理论多空收益
    # ------------------------------------------

    long_short_returns = compute_long_short_net_returns(
        stock_returns=stock_returns,
        buy_cost_bps=buy_cost_bps,
        sell_cost_bps=sell_cost_bps,
        long_group=n_groups,
        short_group=1,
    )

    # 注意：
    # long_short_returns 是理论多空收益差，
    # 不将其视为独立账户净值进行复利。

    # ------------------------------------------
    # 8. 添加实验元数据
    # ------------------------------------------

    outputs = {
        "schedule": schedule,
        "portfolio": portfolio,
        "stock_returns": stock_returns,
        "group_returns": group_returns,
        "group_performance": performance,
        "long_short_returns": long_short_returns,
    }

    for name, frame in outputs.items():

        frame.insert(
            0,
            "split",
            split_name,
        )

        frame.insert(
            1,
            "frequency",
            frequency,
        )

        frame["buy_cost_bps"] = buy_cost_bps
        frame["sell_cost_bps"] = sell_cost_bps

    return outputs


# ==================================================
# 5. 三个研究区间统一回测
# ==================================================

def run_backtests(
    factor_df,
    daily_panel,
    trading_dates,
    splits,
    frequency,
    n_groups=10,
    min_stocks=30,
    buy_cost_bps=10,
    sell_cost_bps=10,
    annual_risk_free_rate=0.0,
):
    """
    分别运行 Discovery、Validation、Final Test。

    splits 格式：

        [
            (name, start_date, end_date, allow_future_buffer),
            ...
        ]

    每次 run_split_backtest 都独立初始化组合。
    """

    if not splits:
        raise ValueError("研究区间配置不能为空")

    output_names = [
        "schedule",
        "portfolio",
        "stock_returns",
        "group_returns",
        "group_performance",
        "long_short_returns",
    ]

    results = {
        name: []
        for name in output_names
    }

    seen_splits = set()

    for (
        split_name,
        start_date,
        end_date,
        allow_future_buffer,
    ) in splits:

        if split_name in seen_splits:
            raise ValueError(
                f"研究区间名称重复：{split_name}"
            )

        seen_splits.add(split_name)

        print(
            f"\n========== Backtest: {split_name} =========="
        )

        split_result = run_split_backtest(
            factor_df=factor_df,
            daily_panel=daily_panel,
            trading_dates=trading_dates,
            split_name=split_name,
            start_date=start_date,
            end_date=end_date,
            frequency=frequency,
            allow_future_buffer=allow_future_buffer,
            n_groups=n_groups,
            min_stocks=min_stocks,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
            annual_risk_free_rate=annual_risk_free_rate,
        )

        for name in output_names:
            results[name].append(
                split_result[name]
            )

    return {
        name: pd.concat(
            frames,
            ignore_index=True,
        )
        for name, frames in results.items()
    }
