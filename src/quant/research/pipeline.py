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
)
from .grouping import assign_quantile_groups
from .planning import bind_coverage, build_evaluation_plan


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
        (name, pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize(), allow_buffer)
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


_KEYS = ["date", "code"]


def _panel_columns(daily_panel, spec, component):
    columns = list(dict.fromkeys([*_KEYS, *spec["required_columns"]]))
    missing = set(columns).difference(daily_panel.columns)
    if missing:
        raise ValueError(f"{component} 缺少行情字段：{sorted(missing)}")
    return columns


def _normalize_keys(frame):
    return pd.DataFrame({
        "date": pd.to_datetime(frame["date"]).dt.normalize().to_numpy(dtype="datetime64[ns]"),
        "code": frame["code"].astype("string").str.strip().reset_index(drop=True),
    })


def _normalize_values(frame, column):
    required = {*_KEYS, column}
    if not isinstance(frame, pd.DataFrame) or not required.issubset(frame.columns):
        raise ValueError(f"{column} 必须返回 date、code、{column} 字段")
    keys = _normalize_keys(frame)
    if keys.isna().any().any() or keys["code"].eq("").any():
        raise ValueError(f"{column} 存在缺失日期或股票代码")
    if keys.duplicated().any():
        raise ValueError(f"{column} 存在重复的股票-日期记录")
    keys[column] = pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    return keys


def build_factor_data(daily_panel, trading_dates, factor_spec):
    """Compute a point-in-time factor and check that it preserves the panel's keys."""
    columns = _panel_columns(daily_panel, factor_spec, "factor")
    values = factor_spec["function"](daily_panel[columns], trading_dates, **factor_spec["params"])
    factor = _normalize_values(values, "factor")
    panel_keys = _normalize_keys(daily_panel)
    if len(factor) != len(panel_keys):
        raise ValueError("factor 输出行数与行情数据不一致")
    if factor[_KEYS].equals(panel_keys):
        return factor
    aligned = panel_keys.merge(factor, on=_KEYS, how="left", validate="one_to_one", indicator=True)
    if not aligned["_merge"].eq("both").all():
        raise ValueError("factor 的 date、code 必须覆盖相同的行情键")
    return aligned.drop(columns="_merge")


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


def _evaluate_split(factor_df, target_df, name, split, start, end, n_groups, min_stocks, sampling_spec):
    daily_ic = compute_daily_rank_ic(factor_df, target_df, min_stocks=min_stocks)
    groups = assign_quantile_groups(factor_df, n_groups=n_groups, min_stocks=min_stocks)
    daily_group_returns = compute_daily_group_returns(groups, target_df, n_groups=n_groups)
    daily_long_short = compute_long_short_returns(daily_group_returns, low_group=1, high_group=n_groups)

    frequency = sampling_spec["name"]
    ic = sampling_spec["summarize_ic"](daily_ic)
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
        f"{frequency}_rank_ic": daily_ic,
        "rank_ic_summary": pd.DataFrame([{**ic, **signal}]),
        f"{frequency}_group_returns": daily_group_returns,
        "group_summary": group_summary.assign(signal_start=start, signal_end=end),
        "group_monotonicity": pd.DataFrame([{**monotonicity, **signal}]),
        f"{frequency}_long_short_returns": daily_long_short,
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
    sampling_spec,
    splits,
    n_groups=10,
    min_stocks=30,
    selection_rules=(),
    selected_factors=None,
    plan=None,
):
    """Evaluate Screen candidates or only the names approved for Finalize.

    CLI callers pass the plan used to read the panel. Standalone callers use
    the same planner here. The caller owns selection persistence.
    """
    active_splits = get_stage_splits(splits, stage)
    names = _candidate_names(stage, factor_specs, selected_factors)
    lookbacks = [factor_specs[name]["lookback"] for name in names]
    if any(isinstance(n, bool) or not isinstance(n, Integral) or n < 0 for n in lookbacks):
        raise ValueError("因子 lookback 必须是非负整数")
    if plan is None:
        plan = build_evaluation_plan(
            trading_dates, active_splits, lookback=max(lookbacks),
            target_spec=target_spec, sampling_spec=sampling_spec,
        )
    elif (
        tuple(active_splits) != plan.splits
        or max(lookbacks) != plan.factor_lookback
        or target_spec != plan.target_spec
        or sampling_spec != plan.sampling_spec
    ):
        raise ValueError("评价计划与当前阶段、因子回看、标签或采样配置不一致")

    metrics = (
        *_METRICS,
        *(f"group_{group}_mean_target" for group in range(1, n_groups + 1)),
        *sampling_spec["extra_ic_metrics"],
    )
    if stage == "screen":
        selection_rules = tuple(selection_rules)
        _validate_selection_rules(selection_rules, metrics)

    columns = _panel_columns(daily_panel, target_spec, "target")
    dates = pd.to_datetime(daily_panel["date"], errors="coerce").dt.normalize()
    if daily_panel.empty or dates.isna().any():
        raise ValueError("行情面板必须非空且日期有效")
    if dates.min() > plan.read_start or dates.max() < plan.factor_end:
        raise ValueError(f"行情数据缺少所需的日期覆盖：{plan.read_start.date()} ~ {plan.factor_end.date()}")

    signals = bind_coverage(plan, dates.unique())
    eligible = signals.loc[signals["status"].eq("eligible")]
    for split, *_ in active_splits:
        if not eligible["split"].eq(split).any():
            reasons = signals.loc[signals["split"].eq(split), "status"].value_counts().to_dict()
            raise ValueError(f"研究区间没有可评价信号：{split}，排除原因：{reasons}")

    target_panel = daily_panel.loc[dates.between(plan.read_start, plan.read_end), columns]
    labels = target_spec["function"](target_panel, eligible, **target_spec["params"])
    target = _normalize_values(labels, "target")
    if "target_status" in labels:
        target["target_status"] = labels["target_status"].reset_index(drop=True)

    # The price buffer for labels is never passed to a factor callback.
    factor_rows = dates.between(plan.factor_start, plan.factor_end)
    panel = daily_panel if factor_rows.all() else daily_panel.loc[factor_rows]

    results = {}
    coverage = []
    for name in names:
        factor = build_factor_data(panel, plan.factor_calendar, factor_specs[name])
        for split, periods in eligible.groupby("split", sort=False):
            signal_dates = periods["signal_date"]
            factor_split = factor.loc[factor["date"].isin(signal_dates)]
            labels_split = target.loc[target["date"].isin(signal_dates)]
            aligned = factor_split[_KEYS].merge(labels_split, on=_KEYS, how="left", validate="one_to_one")
            finite = np.isfinite(aligned["target"])
            aligned["target"] = aligned["target"].where(finite)
            if "target_status" in aligned:
                reasons = aligned["target_status"].astype("string").fillna("missing_target")
            else:
                reasons = pd.Series("missing_target", index=aligned.index, dtype="string")
            reasons = reasons.where(~finite, "ok")
            reasons = reasons.mask(~finite & reasons.eq("ok"), "invalid_target")
            count = reasons.loc[np.isfinite(factor_split["factor"].to_numpy())].value_counts().sort_index()
            coverage.extend(
                {"factor": name, "split": split, "target_status": status, "n_rows": n_rows}
                for status, n_rows in count.items()
            )
            outputs = _evaluate_split(
                factor_split, aligned, name, split, signal_dates.min(), signal_dates.max(),
                n_groups, min_stocks, sampling_spec,
            )
            for key, frame in outputs.items():
                results.setdefault(key, []).append(frame)

    combined = {key: pd.concat(frames, ignore_index=True) for key, frames in results.items()}
    combined["signals"] = signals
    combined["target_coverage"] = pd.DataFrame(coverage, columns=["factor", "split", "target_status", "n_rows"])
    if "next_signal_date" in eligible:
        combined["monthly_schedule"] = eligible.assign(is_complete=True)[
            ["signal_date", "execution_date", "next_signal_date", "next_execution_date", "is_complete", "split"]
        ]
    if stage == "screen":
        combined["selection_report"] = _selection_report(
            combined["factor_evaluation"], selection_rules, metrics,
        )
    return combined
