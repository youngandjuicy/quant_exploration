"""因子研究流程：构造研究变量、按区间评价因子。

不依赖具体实验配置、文件路径或投资组合回测。
"""

import pandas as pd

from .evaluation import (
    compute_daily_rank_ic,
    summarize_rank_ic,
    compute_daily_group_returns,
    summarize_group_returns,
    compute_group_monotonicity,
    compute_long_short_returns,
    summarize_long_short_returns,
)
from .grouping import assign_quantile_groups


def get_split_bounds(
    trading_dates,
    start_date,
    end_date,
    horizon,
    allow_future_buffer,
):
    """
    获取一个研究区间内允许参与评价的信号日期。

    Discovery / Validation:
        未来收益必须在当前区间内完成。

    Final Test:
        允许使用研究区间之后的缓冲行情。
    """

    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)

    split_dates = trading_dates[
        (trading_dates >= start)
        & (trading_dates <= end)
    ]

    if len(split_dates) == 0:
        raise ValueError(
            f"研究区间没有交易日：{start_date} ~ {end_date}"
        )

    if allow_future_buffer:
        signal_end = split_dates[-1]

    else:
        if len(split_dates) <= horizon:
            raise ValueError(
                f"研究区间交易日不足：{start_date} ~ {end_date}"
            )

        signal_end = split_dates[-horizon - 1]

    return split_dates[0], signal_end



def build_research_variables(
    daily_panel,
    trading_dates,
    factor_spec,
    target_spec,
):
    """
    根据实验配置构造因子和预测目标。

    两个函数均遵循统一接口：

    Factor:
        date, code, factor

    Target:
        date, code, target
    """

    # ------------------------------------------
    # 1. 构造因子
    # ------------------------------------------

    print("\n========== 因子构造 ==========")
    print("因子名称：", factor_spec["name"])

    factor_df = factor_spec["function"](
        daily_panel,
        trading_dates,
        **factor_spec["params"],
    )

    if len(factor_df) != len(daily_panel):
        raise ValueError(
            "因子函数输出行数与行情数据不一致"
        )

    if not {"date", "code", "factor"}.issubset(
        factor_df.columns
    ):
        raise ValueError(
            "因子函数输出不符合统一接口"
        )

    print("因子构造完成")
    print(
        "有效因子数量：",
        factor_df["factor"].notna().sum(),
    )

    # ------------------------------------------
    # 2. 构造预测目标
    # ------------------------------------------

    print("\n========== 预测目标构造 ==========")
    print("目标名称：", target_spec["name"])

    target_df = target_spec["function"](
        daily_panel,
        trading_dates,
        **target_spec["params"],
    )

    if len(target_df) != len(daily_panel):
        raise ValueError(
            "目标函数输出行数与行情数据不一致"
        )

    if not {"date", "code", "target"}.issubset(
        target_df.columns
    ):
        raise ValueError(
            "目标函数输出不符合统一接口"
        )

    print("预测目标构造完成")
    print(
        "有效目标数量：",
        target_df["target"].notna().sum(),
    )

    return factor_df, target_df



def run_factor_evaluation(
    factor_df,
    target_df,
    trading_dates,
    horizon,
    splits,
    n_groups=10,
    min_stocks=30,
):
    """
    综合评价因子：
    1. Rank IC
    2. 分组收益
    3. 分组收益单调性
    4. 理论多空收益

    所有评价统一使用 Discovery / Validation /
    Final Test 的信号日期边界。
    """

    if not splits:
        raise ValueError("研究区间配置不能为空")

    # ------------------------------------------
    # 1. Rank IC
    # ------------------------------------------

    print("\n========== 每日 Rank IC ==========")

    daily_ic = compute_daily_rank_ic(
        factor_df,
        target_df,
        min_stocks=min_stocks,
    )

    print("有效 IC 交易日数：",
          daily_ic["rank_ic"].notna().sum())

    # ------------------------------------------
    # 2. 因子分组
    # ------------------------------------------

    print("\n========== 因子分组 ==========")

    group_df = assign_quantile_groups(
        factor_df,
        n_groups=n_groups,
        min_stocks=min_stocks,
    )

    # 注意：分组只依据因子，不依据未来收益
    daily_group_returns = compute_daily_group_returns(
        group_df,
        target_df,
        n_groups=n_groups,
    )

    del group_df

    # ------------------------------------------
    # 3. 理论多空收益
    # ------------------------------------------

    daily_long_short = compute_long_short_returns(
        daily_group_returns,
        low_group=1,
        high_group=n_groups,
    )

    # ------------------------------------------
    # 4. 按研究区间分别评价
    # ------------------------------------------

    ic_daily_results = []
    ic_summary_results = []

    group_daily_results = []
    group_summary_results = []
    monotonicity_results = []

    long_short_daily_results = []
    long_short_summary_results = []

    for (
        split_name,
        start_date,
        end_date,
        allow_future_buffer,
    ) in splits:

        signal_start, signal_end = get_split_bounds(
            trading_dates,
            start_date,
            end_date,
            horizon,
            allow_future_buffer,
        )

        # 三类每日结果统一使用相同信号日期边界
        split_ic = daily_ic.loc[
            daily_ic["date"].between(
                signal_start,
                signal_end,
            )
        ].copy()

        split_groups = daily_group_returns.loc[
            daily_group_returns["date"].between(
                signal_start,
                signal_end,
            )
        ].copy()

        split_long_short = daily_long_short.loc[
            daily_long_short["date"].between(
                signal_start,
                signal_end,
            )
        ].copy()

        # --------------------------------------
        # 4.1 Rank IC 汇总
        # --------------------------------------

        ic_summary = summarize_rank_ic(
            split_ic
        )

        ic_summary.update({
            "split": split_name,
            "signal_start": signal_start,
            "signal_end": signal_end,
            "n_signal_days": len(split_ic),
        })

        split_ic.insert(0, "split", split_name)

        ic_daily_results.append(split_ic)
        ic_summary_results.append(ic_summary)

        # --------------------------------------
        # 4.2 分组收益汇总
        # --------------------------------------

        group_summary = summarize_group_returns(
            split_groups
        )

        group_summary.insert(
            0,
            "split",
            split_name,
        )

        group_summary["signal_start"] = signal_start
        group_summary["signal_end"] = signal_end

        # 分组收益单调性
        monotonicity = compute_group_monotonicity(
            group_summary
        )

        monotonicity.update({
            "split": split_name,
            "signal_start": signal_start,
            "signal_end": signal_end,
            "n_signal_days": len(split_ic),
        })

        split_groups.insert(
            0,
            "split",
            split_name,
        )

        group_daily_results.append(split_groups)
        group_summary_results.append(group_summary)
        monotonicity_results.append(monotonicity)

        # --------------------------------------
        # 4.3 理论多空收益汇总
        # --------------------------------------

        long_short_summary = summarize_long_short_returns(
            split_long_short
        )

        long_short_summary.update({
            "split": split_name,
            "signal_start": signal_start,
            "signal_end": signal_end,
            "n_signal_days": len(split_ic),
        })

        split_long_short.insert(
            0,
            "split",
            split_name,
        )

        long_short_daily_results.append(split_long_short)
        long_short_summary_results.append(
            long_short_summary
        )

        # --------------------------------------
        # 4.4 输出区间摘要
        # --------------------------------------

        print(f"\n========== {split_name} ==========")

        print(
            "信号区间：",
            signal_start.date(),
            "~",
            signal_end.date(),
        )

        print("Mean IC：", ic_summary["mean_ic"])
        print("ICIR：", ic_summary["icir"])

        print(
            "Group Return Spearman：",
            monotonicity["group_return_spearman"],
        )

        print(
            "Mean Long-Short：",
            long_short_summary["mean_long_short"],
        )

    # ------------------------------------------
    # 5. 整理最终结果
    # ------------------------------------------

    return {
        "daily_rank_ic": pd.concat(
            ic_daily_results,
            ignore_index=True,
        ),

        "rank_ic_summary": pd.DataFrame(
            ic_summary_results
        ),

        "daily_group_returns": pd.concat(
            group_daily_results,
            ignore_index=True,
        ),

        "group_summary": pd.concat(
            group_summary_results,
            ignore_index=True,
        ),

        "group_monotonicity": pd.DataFrame(
            monotonicity_results
        ),

        "daily_long_short_returns": pd.concat(
            long_short_daily_results,
            ignore_index=True,
        ),

        "long_short_summary": pd.DataFrame(
            long_short_summary_results
        ),
    }

