
import numpy as np
import pandas as pd


# ==================================================
# 1. 整理收益序列
# ==================================================

def _prepare_returns(returns):
    """
    整理收益序列。

    允许末尾存在 NaN（例如最后一个尚未完成的持有期），
    但不允许中间存在缺失收益，避免压缩时间后错误年化。
    """

    if not isinstance(returns, pd.Series):
        returns = pd.Series(returns)

    numeric = pd.to_numeric(
        returns,
        errors="coerce",
    )

    # 非空原始值转换失败，直接报错
    invalid = returns.notna() & numeric.isna()

    if invalid.any():
        raise ValueError("收益序列存在无法转换的数值")

    values = numeric.to_numpy(dtype=np.float64)

    if np.isinf(values).any():
        raise ValueError("收益序列存在无穷值")

    valid = np.isfinite(values)

    if not valid.any():
        return pd.Series(dtype=float)

    last_valid = np.flatnonzero(valid)[-1]

    # 不允许中间缺失，只允许末尾缺失
    if not valid[:last_valid + 1].all():
        raise ValueError(
            "收益序列存在中间缺失，不能直接计算绩效指标"
        )

    result = numeric.iloc[:last_valid + 1].astype(float)

    if isinstance(result.index, pd.DatetimeIndex):
        if not result.index.is_monotonic_increasing:
            raise ValueError("收益序列必须按时间升序排列")

    # 简单收益率不能小于或等于 -100%
    if (result <= -1).any():
        raise ValueError(
            "收益率小于或等于-100%，无法构建正值净值曲线"
        )

    return result


# ==================================================
# 2. 单条收益序列的绩效指标
# ==================================================

def compute_performance_metrics(
    returns,
    periods_per_year,
    annual_risk_free_rate=0.0,
):
    """
    计算一条投资组合收益序列的绩效指标。

    Parameters
    ----------
    returns : pd.Series
        按时间顺序排列的每期净收益。

    periods_per_year : int
        每年的调仓周期数。
        月度：12
        周度：52
        日度：252

    annual_risk_free_rate : float
        年化无风险利率，使用小数表示。
        例如 2% 传入 0.02。

    Returns
    -------
    dict
        总收益、年化收益、年化波动率、
        Sharpe、最大回撤、Calmar、胜率等。
    """

    # ------------------------------------------
    # 1. 参数检查
    # ------------------------------------------

    if (
        isinstance(periods_per_year, bool)
        or not isinstance(
            periods_per_year,
            (int, np.integer),
        )
        or periods_per_year <= 0
    ):
        raise ValueError(
            "periods_per_year 必须是正整数"
        )

    if (
        isinstance(annual_risk_free_rate, bool)
        or not np.isscalar(annual_risk_free_rate)
        or not np.isfinite(annual_risk_free_rate)
        or annual_risk_free_rate <= -1
    ):
        raise ValueError("年化无风险利率必须大于-100%")

    # ------------------------------------------
    # 2. 整理收益序列
    # ------------------------------------------

    r = _prepare_returns(returns)

    if len(r) == 0:

        return {
            "n_periods": 0,
            "total_return": np.nan,
            "annualized_return": np.nan,
            "annualized_volatility": np.nan,
            "sharpe_ratio": np.nan,
            "max_drawdown": np.nan,
            "calmar_ratio": np.nan,
            "win_rate": np.nan,
            "mean_period_return": np.nan,
        }

    values = r.to_numpy(dtype=np.float64)

    n_periods = len(values)

    # ------------------------------------------
    # 3. 净值与累计收益
    # ------------------------------------------

    nav = np.cumprod(1.0 + values)

    total_return = nav[-1] - 1.0

    # ------------------------------------------
    # 4. 年化收益
    # ------------------------------------------

    annualized_return = (
        nav[-1] ** (
            periods_per_year / n_periods
        ) - 1.0
    )

    # ------------------------------------------
    # 5. 年化波动率
    # ------------------------------------------

    period_std = (
        np.std(values, ddof=1)
        if n_periods >= 2
        else np.nan
    )

    annualized_volatility = (
        period_std * np.sqrt(periods_per_year)
        if np.isfinite(period_std)
        else np.nan
    )

    # ------------------------------------------
    # 6. Sharpe Ratio
    # ------------------------------------------

    period_risk_free_rate = (
        (1.0 + annual_risk_free_rate)
        ** (1.0 / periods_per_year)
        - 1.0
    )

    excess_returns = values - period_risk_free_rate

    sharpe_ratio = (
        excess_returns.mean()
        / period_std
        * np.sqrt(periods_per_year)
        if np.isfinite(period_std) and period_std > 0
        else np.nan
    )

    # ------------------------------------------
    # 7. Maximum Drawdown
    # ------------------------------------------

    # 在净值序列前加入初始净值1
    nav_with_initial = np.concatenate([
        [1.0],
        nav,
    ])

    running_peak = np.maximum.accumulate(
        nav_with_initial
    )

    drawdowns = (
        nav_with_initial / running_peak - 1.0
    )

    max_drawdown = drawdowns.min()

    # ------------------------------------------
    # 8. Calmar Ratio
    # ------------------------------------------

    calmar_ratio = (
        annualized_return / abs(max_drawdown)
        if max_drawdown < 0
        else np.nan
    )

    # ------------------------------------------
    # 9. 胜率与其他指标
    # ------------------------------------------

    win_rate = np.mean(values > 0)

    mean_period_return = np.mean(values)

    return {
        "n_periods": n_periods,
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": annualized_volatility,
        "sharpe_ratio": sharpe_ratio,
        "max_drawdown": max_drawdown,
        "calmar_ratio": calmar_ratio,
        "win_rate": win_rate,
        "mean_period_return": mean_period_return,
    }


# ==================================================
# 3. 十个分组的绩效评价
# ==================================================

def compute_group_performance(
    group_returns,
    periods_per_year,
    annual_risk_free_rate=0.0,
    return_col="net_return",
):
    """
    分别计算各个因子分组的绩效指标。
    """

    required = {
        "group",
        return_col,
    }

    if not required.issubset(group_returns.columns):
        raise ValueError("分组收益数据缺少必要字段")

    if "execution_date" in group_returns.columns:
        group_returns = group_returns.sort_values(
            "execution_date"
        )

    records = []

    for group_id, group_df in group_returns.groupby(
        "group",
        sort=True,
    ):

        metrics = compute_performance_metrics(
            group_df[return_col],
            periods_per_year=periods_per_year,
            annual_risk_free_rate=annual_risk_free_rate,
        )

        metrics["group"] = group_id

        records.append(metrics)

    return pd.DataFrame(records)


# ==================================================
# 4. 多空组合绩效评价
# ==================================================

def compute_long_short_performance(
    long_short_returns,
    periods_per_year,
    annual_risk_free_rate=0.0,
    return_col="net_long_short_return",
):
    """
    计算多空组合的绩效指标。
    """

    if return_col not in long_short_returns.columns:
        raise ValueError("多空收益数据缺少必要字段")

    if "execution_date" in long_short_returns.columns:
        long_short_returns = (
            long_short_returns.sort_values(
                "execution_date"
            )
        )

    return compute_performance_metrics(
        long_short_returns[return_col],
        periods_per_year=periods_per_year,
        annual_risk_free_rate=annual_risk_free_rate,
    )
