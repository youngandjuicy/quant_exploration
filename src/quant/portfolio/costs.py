
import numpy as np
import pandas as pd


# ==================================================
# 1. 参数检查
# ==================================================

def _validate_cost_bps(value, name):

    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是非负有限数值")

    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是非负有限数值")

    if not np.isfinite(value) or value < 0:
        raise ValueError(f"{name} 必须是非负有限数值")

    return value / 10000.0


# ==================================================
# 2. 计算单个分组的调仓成本
# ==================================================

def _compute_group_costs(
    stock_returns,
    buy_rate,
    sell_rate,
    position_sign=1,
):
    """
    计算一个或多个分组的调仓成本。

    position_sign:
        1  : 普通做多组合
        -1 : 做空组合

    每个调仓时点：

        1. 获取上一期实际持仓权重
        2. 根据上一期股票收益计算权重漂移
        3. 与当前目标权重比较
        4. 计算买入、卖出换手率
        5. 计算交易成本

    成本在当前调仓执行时点计入当前组合。
    """

    if position_sign not in (1, -1):
        raise ValueError("position_sign 必须是 1 或 -1")

    required = {
        "signal_date",
        "execution_date",
        "next_execution_date",
        "code",
        "group",
        "weight",
        "stock_return",
    }

    if not required.issubset(stock_returns.columns):
        raise ValueError("股票收益数据缺少必要字段")

    if stock_returns.empty:
        raise ValueError("股票收益数据不能为空")

    df = stock_returns.copy()

    df["weight"] = pd.to_numeric(
        df["weight"],
        errors="coerce",
    )

    if (
        not np.isfinite(df["weight"].to_numpy(dtype=float)).all()
        or (df["weight"] <= 0).any()
    ):
        raise ValueError("组合权重必须是有限正数")

    duplicate_keys = [
        "signal_date",
        "execution_date",
        "group",
        "code",
    ]

    if df.duplicated(duplicate_keys).any():
        raise ValueError("存在重复的股票持仓记录")

    records = []

    # 分别处理每一个因子分组
    for group_id, group_df in df.groupby(
        "group",
        sort=True,
    ):

        periods = [
            period.copy()
            for _, period in group_df.groupby(
                ["signal_date", "execution_date"],
                sort=True,
            )
        ]

        for i, current in enumerate(periods):

            # ----------------------------------
            # 1. 当前目标权重
            # ----------------------------------

            current_weights = current.set_index(
                "code"
            )["weight"]

            if not np.isclose(
                current_weights.sum(),
                1.0,
                atol=1e-8,
            ):
                raise ValueError(
                    f"分组 {group_id} 目标权重之和不为1"
                )

            signal_date = current["signal_date"].iloc[0]
            execution_date = current["execution_date"].iloc[0]
            next_execution_date = current["next_execution_date"].iloc[0]

            # 当前执行日必须具备可执行的开盘价格
            entry_valid = True

            if "entry_tradestatus" in current.columns:
                entry_valid &= (
                    pd.to_numeric(
                        current["entry_tradestatus"],
                        errors="coerce",
                    ).eq(1).all()
                )

            if "entry_open" in current.columns:
                entry_open = pd.to_numeric(
                    current["entry_open"],
                    errors="coerce",
                ).to_numpy(dtype=float)

                entry_valid &= (
                    np.isfinite(entry_open).all()
                    and (entry_open > 0).all()
                )

            # ----------------------------------
            # 2. 第一次建仓：现金转为股票
            # ----------------------------------

            if i == 0:

                if entry_valid:

                    trade = (
                        position_sign
                        * current_weights
                    )

                    buy_turnover = float(
                        trade.clip(lower=0).sum()
                    )

                    sell_turnover = float(
                        (-trade.clip(upper=0)).sum()
                    )

                    cost_status = "initial_cash"

                else:

                    buy_turnover = np.nan
                    sell_turnover = np.nan
                    cost_status = "current_entry_unavailable"

            # ----------------------------------
            # 3. 后续调仓：计算漂移后的旧权重
            # ----------------------------------

            else:

                previous = periods[i - 1]

                previous_next_date = (
                    previous["next_execution_date"].iloc[0]
                )

                if (
                    pd.isna(previous_next_date)
                    or previous_next_date != execution_date
                ):
                    raise ValueError(
                        f"分组 {group_id} 的相邻持有区间日期不连续"
                    )

                previous_returns = pd.to_numeric(
                    previous["stock_return"],
                    errors="coerce",
                ).to_numpy(dtype=float)

                previous_weights = previous["weight"].to_numpy(
                    dtype=float
                )

                # 上一期所有成分股必须具有有效收益
                if not np.isfinite(previous_returns).all():

                    buy_turnover = np.nan
                    sell_turnover = np.nan
                    cost_status = "previous_period_incomplete"

                else:

                    previous_return = float(
                        np.sum(
                            previous_weights
                            * previous_returns
                        )
                    )

                    previous_nav = 1.0 + previous_return

                    if previous_nav <= 0:

                        buy_turnover = np.nan
                        sell_turnover = np.nan
                        cost_status = "previous_nav_nonpositive"

                    elif not entry_valid:

                        buy_turnover = np.nan
                        sell_turnover = np.nan
                        cost_status = "current_entry_unavailable"

                    else:

                        # 计算旧组合漂移后的权重
                        drifted_weights = (
                            previous_weights
                            * (1.0 + previous_returns)
                            / previous_nav
                        )

                        old_weights = pd.Series(
                            drifted_weights,
                            index=previous["code"].to_numpy(),
                        )

                        # 新旧股票取并集
                        all_codes = old_weights.index.union(
                            current_weights.index
                        )

                        old_weights = old_weights.reindex(
                            all_codes,
                            fill_value=0.0,
                        )

                        new_weights = current_weights.reindex(
                            all_codes,
                            fill_value=0.0,
                        )

                        # position_sign=-1 时，
                        # 买卖方向与普通做多组合相反
                        trade = position_sign * (
                            new_weights - old_weights
                        )

                        buy_turnover = float(
                            trade.clip(lower=0).sum()
                        )

                        sell_turnover = float(
                            (-trade.clip(upper=0)).sum()
                        )

                        cost_status = "ok"

            # ----------------------------------
            # 4. 计算成本
            # ----------------------------------

            if (
                np.isfinite(buy_turnover)
                and np.isfinite(sell_turnover)
            ):

                buy_cost = buy_turnover * buy_rate
                sell_cost = sell_turnover * sell_rate

                transaction_cost = buy_cost + sell_cost

            else:

                buy_cost = np.nan
                sell_cost = np.nan
                transaction_cost = np.nan

            # ----------------------------------
            # 5. 计算当前组合毛收益和净收益
            # ----------------------------------

            current_returns = pd.to_numeric(
                current["stock_return"],
                errors="coerce",
            ).to_numpy(dtype=float)

            current_gross_return = (
                float(
                    np.sum(
                        current_weights.to_numpy()
                        * current_returns
                    )
                )
                if np.isfinite(current_returns).all()
                else np.nan
            )

            if (
                np.isfinite(current_gross_return)
                and np.isfinite(transaction_cost)
            ):

                if transaction_cost >= 1:
                    raise ValueError(
                        "交易成本达到或超过组合全部资产"
                    )

                net_return = (
                    (1.0 + current_gross_return)
                    * (1.0 - transaction_cost)
                    - 1.0
                )

            else:
                net_return = np.nan

            records.append({
                "signal_date": signal_date,
                "execution_date": execution_date,
                "next_execution_date": next_execution_date,
                "group": group_id,

                "gross_return": current_gross_return,
                "net_return": net_return,

                "buy_turnover": buy_turnover,
                "sell_turnover": sell_turnover,

                "one_way_turnover": (
                    max(buy_turnover, sell_turnover)
                    if np.isfinite(buy_turnover)
                    and np.isfinite(sell_turnover)
                    else np.nan
                ),

                "total_turnover": (
                    buy_turnover + sell_turnover
                    if np.isfinite(buy_turnover)
                    and np.isfinite(sell_turnover)
                    else np.nan
                ),

                "buy_cost": buy_cost,
                "sell_cost": sell_cost,
                "transaction_cost": transaction_cost,

                "cost_status": cost_status,
            })

    return pd.DataFrame(records)


# ==================================================
# 3. 十个分组的净收益
# ==================================================

def compute_group_net_returns(
    stock_returns,
    buy_cost_bps,
    sell_cost_bps,
):
    """
    计算所有分组的换手率、交易成本和净收益。

    每个分组独立按照100%资金构建。
    """

    buy_rate = _validate_cost_bps(
        buy_cost_bps,
        "buy_cost_bps",
    )

    sell_rate = _validate_cost_bps(
        sell_cost_bps,
        "sell_cost_bps",
    )

    return _compute_group_costs(
        stock_returns,
        buy_rate,
        sell_rate,
        position_sign=1,
    )


# ==================================================
# 4. 多空组合净收益
# ==================================================

def compute_long_short_net_returns(
    stock_returns,
    buy_cost_bps,
    sell_cost_bps,
    long_group=None,
    short_group=None,
):
    """
    计算 Q10-Q1 多空组合的净收益。

    多头：
        正常买入和卖出。

    空头：
        卖出开仓，买入平仓。

    不包含借券费用。
    """

    groups = sorted(
        stock_returns["group"].dropna().unique()
    )

    if len(groups) < 2:
        raise ValueError("至少需要两个分组")

    if long_group is None:
        long_group = groups[-1]

    if short_group is None:
        short_group = groups[0]

    if (
        long_group == short_group
        or long_group not in groups
        or short_group not in groups
    ):
        raise ValueError("多空分组设置无效")

    buy_rate = _validate_cost_bps(
        buy_cost_bps,
        "buy_cost_bps",
    )

    sell_rate = _validate_cost_bps(
        sell_cost_bps,
        "sell_cost_bps",
    )

    # 多头腿
    long_costs = _compute_group_costs(
        stock_returns.loc[
            stock_returns["group"] == long_group
        ],
        buy_rate,
        sell_rate,
        position_sign=1,
    )

    # 空头腿：交易方向反转
    short_costs = _compute_group_costs(
        stock_returns.loc[
            stock_returns["group"] == short_group
        ],
        buy_rate,
        sell_rate,
        position_sign=-1,
    )

    keys = [
        "signal_date",
        "execution_date",
        "next_execution_date",
    ]

    long_costs = long_costs.rename(
        columns={
            "gross_return": "long_gross_return",
            "buy_turnover": "long_buy_turnover",
            "sell_turnover": "long_sell_turnover",
            "transaction_cost": "long_cost",
        }
    )

    short_costs = short_costs.rename(
        columns={
            "gross_return": "short_gross_return",
            "buy_turnover": "short_buy_turnover",
            "sell_turnover": "short_sell_turnover",
            "transaction_cost": "short_cost",
        }
    )

    result = long_costs[
        keys + [
            "long_gross_return",
            "long_buy_turnover",
            "long_sell_turnover",
            "long_cost",
        ]
    ].merge(
        short_costs[
            keys + [
                "short_gross_return",
                "short_buy_turnover",
                "short_sell_turnover",
                "short_cost",
            ]
        ],
        on=keys,
        how="inner",
        validate="one_to_one",
    )

    result["long_short_gross_return"] = (
        result["long_gross_return"]
        - result["short_gross_return"]
    )

    result["transaction_cost"] = (
        result["long_cost"]
        + result["short_cost"]
    )

    result["net_long_short_return"] = (
        result["long_short_gross_return"]
        - result["transaction_cost"]
    )

    return result.sort_values(
        "signal_date"
    ).reset_index(drop=True)
