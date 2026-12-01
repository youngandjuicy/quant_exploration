"""Stage-scoped factor evaluation using the shared research statistics."""

import math
import operator
from collections.abc import Mapping, Sequence
from numbers import Integral, Real

import numpy as np
import pandas as pd

from .evaluation import (
    compute_daily_group_returns,
    compute_daily_rank_ic,
    compute_group_monotonicity,
    compute_long_short_returns,
    summarize_group_returns,
    summarize_long_short_returns,
    summarize_rank_ic,
)
from .grouping import assign_quantile_groups


_SPLITS = ("Discovery", "Validation", "Final_Test")
_OPERATORS = {
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
    "==": operator.eq,
    "!=": operator.ne,
}
_METRICS = (
    "n_signal_days",
    "n_valid_days",
    "mean_ic",
    "ic_std",
    "icir",
    "positive_ratio",
    "mean_n_stocks",
    "n_groups",
    "group_return_spearman",
    "n_valid_long_short_days",
    "mean_long_short",
    "long_short_std",
    "long_short_positive_ratio",
)


def get_stage_splits(splits, stage):
    """Validate stage and prevent overlaps or a buffer into the next split."""
    if stage not in ("screen", "finalize"):
        raise ValueError("stage 必须为 screen 或 finalize")

    normalized = [
        (name, pd.Timestamp(start), pd.Timestamp(end), allow_buffer)
        for name, start, end, allow_buffer in splits
    ]
    names = tuple(name for name, *_ in normalized)
    allowed = (_SPLITS[:2], _SPLITS) if stage == "screen" else (_SPLITS,)
    if names not in allowed:
        raise ValueError(f"{stage} 的研究区间需要按 Discovery、Validation、Final_Test 顺序配置")

    previous_end = None
    for name, start, end, allow_buffer in normalized:
        if pd.isna(start) or pd.isna(end) or start > end:
            raise ValueError(f"研究区间起止日期无效：{name}")
        if previous_end is not None and start <= previous_end:
            raise ValueError("研究区间必须依次排列且互不重叠")
        if name != "Final_Test" and allow_buffer:
            raise ValueError(f"{name} 不允许使用区间外的目标行情")
        previous_end = end

    return normalized[:2] if stage == "screen" else normalized


def _panel_scope(daily_panel, trading_dates, splits, lookback, horizon):
    """Clip callback inputs to the active stage and locate eligible signals."""
    if daily_panel.empty or "date" not in daily_panel:
        raise ValueError("行情面板必须非空且包含 date")
    calendar = pd.DatetimeIndex(pd.to_datetime(trading_dates)).normalize()
    if calendar.hasnans or calendar.has_duplicates or not calendar.is_monotonic_increasing:
        raise ValueError("交易日历必须有效、严格递增且唯一")

    bounds = []
    for name, start, end, allow_buffer in splits:
        first = calendar.searchsorted(start, side="left")
        last = calendar.searchsorted(end, side="right") - 1
        if first > last:
            raise ValueError(f"研究区间没有交易日：{name}")
        last_signal = last if allow_buffer else last - horizon
        if last_signal < first:
            raise ValueError(f"研究区间交易日不足：{name}")
        bounds.append((name, calendar[first], calendar[last_signal]))

    data_start_index = calendar.searchsorted(bounds[0][1]) - lookback
    last_signal = bounds[-1][2]
    data_end_index = calendar.searchsorted(last_signal) + horizon
    if data_start_index < 0 or data_end_index >= len(calendar):
        raise ValueError("交易日历缺少因子回看或预测目标所需的缓冲")

    data_start, data_end = calendar[data_start_index], calendar[data_end_index]
    dates = pd.to_datetime(daily_panel["date"])
    if dates.isna().any():
        raise ValueError("行情数据存在无效日期")
    if dates.min() > data_start or dates.max() < data_end:
        raise ValueError(f"行情数据缺少所需的日期覆盖：{data_start.date()} ~ {data_end.date()}")

    active = dates.between(data_start, data_end)
    scoped_panel = daily_panel if active.all() else daily_panel.loc[active]
    return scoped_panel, calendar[data_start_index:data_end_index + 1], bounds


def _build_variable(daily_panel, trading_dates, spec, value_column):
    required = {"date", "code", *spec["required_columns"]}
    missing = required.difference(daily_panel.columns)
    if missing:
        raise ValueError(f"{value_column} 缺少行情字段：{sorted(missing)}")
    result = spec["function"](daily_panel, trading_dates, **spec["params"])
    output_columns = ["date", "code", value_column]
    if not isinstance(result, pd.DataFrame) or not set(output_columns).issubset(result.columns):
        raise ValueError(f"{value_column} 必须返回包含 {output_columns} 的 DataFrame")
    if len(result) != len(daily_panel):
        raise ValueError(f"{value_column} 输出行数与行情数据不一致")

    # Compare values in a common representation across Arrow/pandas dtypes.
    panel_dates = pd.to_datetime(daily_panel["date"]).to_numpy(dtype="datetime64[ns]")
    result_dates = pd.to_datetime(result["date"]).to_numpy(dtype="datetime64[ns]")
    panel_codes = daily_panel["code"].astype("string").reset_index(drop=True)
    result_codes = result["code"].astype("string").reset_index(drop=True)
    if not np.array_equal(panel_dates, result_dates) or not panel_codes.equals(result_codes):
        raise ValueError(f"{value_column} 的 date、code 必须与行情逐行对齐")

    return pd.DataFrame({
        "date": result_dates,
        "code": result_codes,
        value_column: result[value_column].reset_index(drop=True),
    })


def build_factor_data(daily_panel, trading_dates, factor_spec):
    """Build aligned date/code/factor rows without creating a target."""
    return _build_variable(daily_panel, trading_dates, factor_spec, "factor")


def _candidate_names(stage, factor_specs, selected_factors):
    if not isinstance(factor_specs, Mapping) or not factor_specs:
        raise ValueError("因子配置必须为非空的名称映射")
    if stage == "screen":
        if selected_factors is not None:
            raise ValueError("Screen 必须评价全部候选因子")
        return list(factor_specs)

    if (
        isinstance(selected_factors, (str, bytes))
        or not isinstance(selected_factors, Sequence)
        or not selected_factors
        or any(not isinstance(name, str) for name in selected_factors)
    ):
        raise ValueError("Finalize 必须提供非空的已锁定因子名单")
    if len(set(selected_factors)) != len(selected_factors):
        raise ValueError("已锁定因子名单存在重复")
    missing = set(selected_factors).difference(factor_specs)
    if missing:
        raise ValueError(f"已锁定因子未定义：{sorted(missing)}")
    return selected_factors


def _evaluate_split(factor_df, target_df, name, split, start, end, n_groups, min_stocks):
    daily_ic = compute_daily_rank_ic(factor_df, target_df, min_stocks=min_stocks)
    groups = assign_quantile_groups(factor_df, n_groups=n_groups, min_stocks=min_stocks)
    daily_group_returns = compute_daily_group_returns(groups, target_df, n_groups=n_groups)
    daily_long_short = compute_long_short_returns(daily_group_returns, low_group=1, high_group=n_groups)

    ic = summarize_rank_ic(daily_ic)
    group_summary = summarize_group_returns(daily_group_returns)
    monotonicity = compute_group_monotonicity(group_summary)
    long_short = summarize_long_short_returns(daily_long_short)
    signal = {"signal_start": start, "signal_end": end, "n_signal_days": len(daily_ic)}
    factor_evaluation = {
        **signal,
        **ic,
        **monotonicity,
        "n_valid_long_short_days": long_short["n_valid_days"],
        "mean_long_short": long_short["mean_long_short"],
        "long_short_std": long_short["long_short_std"],
        "long_short_positive_ratio": long_short["positive_ratio"],
        **{
            f"group_{group}_mean_target": mean
            for group, mean in zip(group_summary["group"], group_summary["mean_target"])
        },
    }
    outputs = {
        "daily_rank_ic": daily_ic,
        "rank_ic_summary": pd.DataFrame([{**ic, **signal}]),
        "daily_group_returns": daily_group_returns,
        "group_summary": group_summary.assign(signal_start=start, signal_end=end),
        "group_monotonicity": pd.DataFrame([{**monotonicity, **signal}]),
        "daily_long_short_returns": daily_long_short,
        "long_short_summary": pd.DataFrame([{**long_short, **signal}]),
        "factor_evaluation": pd.DataFrame([factor_evaluation]),
    }
    for frame in outputs.values():
        frame.insert(0, "split", split)
        frame.insert(0, "factor", name)
    return outputs


def _validate_selection_rules(rules, metrics):
    for rule in rules:
        if not isinstance(rule, Mapping) or set(rule) != {"split", "metric", "op", "threshold"}:
            raise ValueError("筛选规则需要 split、metric、op 和 threshold")
        if rule["split"] not in _SPLITS[:2]:
            raise ValueError("筛选规则仅可引用 Discovery 或 Validation")
        if rule["metric"] not in metrics or rule["op"] not in _OPERATORS:
            raise ValueError(f"筛选规则指标或运算符无效：{rule}")
        threshold = rule["threshold"]
        if isinstance(threshold, bool) or not isinstance(threshold, Real) or not math.isfinite(threshold):
            raise ValueError(f"筛选阈值必须是有限数值：{rule}")


def _selection_report(evaluation, rules, metrics):
    records = []
    for name, frame in evaluation.groupby("factor", sort=False):
        by_split = frame.set_index("split")
        reasons = []
        proposed = bool(rules)
        for rule in rules:
            split, metric, op = rule["split"], rule["metric"], rule["op"]
            threshold = rule["threshold"]
            value = by_split.at[split, metric]
            if not math.isfinite(value):
                outcome = "missing"
            elif _OPERATORS[op](value, threshold):
                outcome = "passed"
            else:
                outcome = "failed"
            proposed = proposed and outcome == "passed"
            reasons.append(f"{split}.{metric} ({value}) {op} {threshold}: {outcome}")

        status = "manual_review"
        if rules:
            status = "proposed" if proposed else "rejected"
        records.append({
            "factor": name,
            "proposed": proposed,
            "status": status,
            "reason": "; ".join(reasons) if rules else "未配置筛选规则，等待人工确认",
            **{
                f"{split}_{metric}": by_split.at[split, metric]
                for split in _SPLITS[:2]
                for metric in metrics
            },
        })
    return pd.DataFrame(records)


def run_factor_evaluation(
    daily_panel,
    trading_dates,
    *,
    stage,
    factor_specs,
    target_spec,
    splits,
    n_groups=10,
    min_stocks=30,
    selection_rules=(),
    selected_factors=None,
):
    """Evaluate Screen candidates or only the names approved for Finalize.

    The caller owns selection persistence. Each statistic receives eligible
    signal rows for one split, and callbacks see only the active data range.
    """
    active_splits = get_stage_splits(splits, stage)
    names = _candidate_names(stage, factor_specs, selected_factors)
    horizon = target_spec["horizon"]
    lookbacks = [factor_specs[name]["lookback"] for name in names]
    if isinstance(horizon, bool) or not isinstance(horizon, Integral) or horizon < 1:
        raise ValueError("预测目标 horizon 必须是正整数")
    if target_spec["params"].get("horizon", horizon) != horizon:
        raise ValueError("预测目标参数 horizon 与区间截尾 horizon 必须一致")
    if any(isinstance(n, bool) or not isinstance(n, Integral) or n < 0 for n in lookbacks):
        raise ValueError("因子 lookback 必须是非负整数")

    metrics = (*_METRICS, *(f"group_{group}_mean_target" for group in range(1, n_groups + 1)))
    if stage == "screen":
        selection_rules = tuple(selection_rules)
        _validate_selection_rules(selection_rules, metrics)

    panel, calendar, bounds = _panel_scope(
        daily_panel, trading_dates, active_splits, max(lookbacks), horizon,
    )
    target = _build_variable(panel, calendar, target_spec, "target")
    split_rows = []
    for split, start, end in bounds:
        rows = target["date"].between(start, end)
        if not rows.any():
            raise ValueError(f"行情面板缺少研究区间内的信号日期：{split}")
        split_rows.append((split, start, end, rows))

    results = {}
    for name in names:
        factor = build_factor_data(panel, calendar, factor_specs[name])
        for split, start, end, rows in split_rows:
            outputs = _evaluate_split(
                factor.loc[rows], target.loc[rows], name, split, start, end, n_groups, min_stocks,
            )
            for key, frame in outputs.items():
                results.setdefault(key, []).append(frame)

    combined = {key: pd.concat(frames, ignore_index=True) for key, frames in results.items()}
    if stage == "screen":
        combined["selection_report"] = _selection_report(
            combined["factor_evaluation"], selection_rules, metrics,
        )
    return combined
