"""Compare a bounded sample of historical CSV caches with current BaoStock data."""

import argparse
import hashlib
import random
import sys

import numpy as np
import pandas as pd

from quant import config
from quant.data import baostock_client, cache, panel


AUDIT_START = "2017-12-04"
AUDIT_END = "2026-01-12"
UNIVERSE_PATH = config.DATA_INTERIM_DIR / "universe_manifest.csv"
AUDIT_DIR = config.RESULTS_ROOT / "data_audit"
LEGACY_PROFILE = ("d", "1", "ee1cef943fdee9d06b40663772357a72fecb248e665166b533acfbd7e4897d48")
TIERS = ("较早上市", "居中上市", "较晚上市")
KEYS = ["date", "code"]
RTOL = 1e-10
ATOL = 1e-8
DETAIL_COLUMNS = ["code", "date", "difference", "field", "cache_value", "download_value"]
COUNT_COLUMNS = [
    *(f"{side}_{field}" for side in ("cache", "download") for field in (
        "rows", "unique_dates", "unique_keys", "duplicate_rows", "missing_cells",
    )),
    "cache_only", "download_only", "changed_value_cells", "changed_missing_cells",
    "compared_keys", "ambiguous_shared_keys",
]


def _check_profile():
    profile = (
        config.DAILY_FREQUENCY, config.DAILY_ADJUST_FLAG,
        hashlib.sha256(config.DAILY_FIELDS.encode("utf-8")).hexdigest(),
    )
    if profile != LEGACY_PROFILE:
        raise ValueError("审计要求与原历史缓存使用相同配置：日频、后复权及原始字段列表")


def plan_sample(universe_path, cache_index, sample_size=8, seed=42):
    """Select reproducible exchange/IPO strata from stocks with complete request files."""
    _check_profile()
    if not 1 <= sample_size <= 20:
        raise ValueError("sample-size 必须在 1 到 20 之间")
    universe = pd.read_csv(universe_path, dtype=str, keep_default_na=False)
    required = {"code", "code_name", "ipo_date"}
    if not required.issubset(universe.columns) or universe.empty:
        raise ValueError("股票清单缺少 code、code_name 或 ipo_date，或清单为空")
    universe = universe.assign(code=universe["code"].str.strip())
    if not universe["code"].str.fullmatch(r"(?:sh|sz)\.\d{6}").all() or universe["code"].duplicated().any():
        raise ValueError("股票清单存在无效或重复的沪深股票代码")

    eligible, excluded = [], []
    for stock in universe[["code", "code_name", "ipo_date"]].itertuples(index=False):
        try:
            ipo_date = pd.Timestamp(stock.ipo_date)
            if pd.isna(ipo_date):
                raise ValueError("上市日期为空")
        except ValueError:
            excluded.append((stock.code, "无有效上市日期"))
            continue
        # The audit targets the original request even if a later refresh superseded it.
        path = cache.get_legacy_daily_cache_path(stock.code, AUDIT_START, AUDIT_END, cache_index.directory)
        if not path.is_file():
            try:
                path = next((
                    entry["path"] for entry in cache_index.entries(stock.code)
                    if (entry["file_start_date"], entry["file_end_date"]) == (AUDIT_START, AUDIT_END)
                ), None)
            except RuntimeError as exc:
                excluded.append((stock.code, str(exc)))
                continue
        if path is None:
            excluded.append((stock.code, "缺少同请求区间的历史缓存文件"))
            continue
        eligible.append({
            "code": stock.code, "code_name": stock.code_name, "ipo_date": ipo_date.date().isoformat(),
            "exchange": stock.code[:2], "cache_file": path,
        })

    rng = random.Random(seed)
    buckets = {}
    for exchange in ("sh", "sz"):
        stocks = sorted(
            (stock for stock in eligible if stock["exchange"] == exchange),
            key=lambda stock: (stock["ipo_date"], stock["code"]),
        )
        for rank, stock in enumerate(stocks):
            tier = TIERS[rank * len(TIERS) // len(stocks)]
            stock["ipo_tier"] = tier
            buckets.setdefault((tier, exchange), []).append(stock)

    selected = []
    for tier in TIERS:
        for exchange in ("sh", "sz"):
            group = buckets.get((tier, exchange))
            if group and len(selected) < sample_size:
                selected.append({**rng.choice(group), "selection_reason": "交易所与上市时段分层"})

    selected_codes = {stock["code"] for stock in selected}
    remaining = sorted(
        (stock for stock in eligible if stock["code"] not in selected_codes), key=lambda stock: stock["code"],
    )
    extras = rng.sample(remaining, min(sample_size - len(selected), len(remaining)))
    selected.extend({**stock, "selection_reason": "固定种子随机补充"} for stock in extras)
    return selected, excluded


def _standardize(raw, code):
    frame = panel.clean_daily_panel(raw)
    if not frame["code"].eq(code).fillna(False).all():
        raise ValueError("响应含空证券代码或其他证券的记录")
    if not frame["date"].between(AUDIT_START, AUDIT_END).all():
        raise ValueError("响应含空日期或请求区间之外的记录")
    return frame


def _counts(frame, side):
    return {
        f"{side}_rows": len(frame), f"{side}_unique_dates": frame["date"].nunique(),
        f"{side}_unique_keys": len(frame.drop_duplicates(KEYS)),
        f"{side}_duplicate_rows": int(frame.duplicated(KEYS).sum()),
        f"{side}_missing_cells": int(frame.drop(columns=KEYS).isna().sum().sum()),
    }


def compare_daily_rows(cached, downloaded, code):
    """Compare key membership, duplicates and unambiguous shared field values."""
    old, new = _standardize(cached, code), _standardize(downloaded, code)
    stats = {**_counts(old, "cache"), **_counts(new, "download")}
    old_counts = old.groupby(KEYS).size()
    new_counts = new.groupby(KEYS).size()
    old_only = old_counts.index.difference(new_counts.index)
    new_only = new_counts.index.difference(old_counts.index)
    duplicate_keys = old_counts[old_counts.gt(1)].index.union(new_counts[new_counts.gt(1)].index)
    shared = old_counts.index.intersection(new_counts.index)
    comparable = shared.difference(duplicate_keys)
    stats.update(
        cache_only=len(old_only), download_only=len(new_only), compared_keys=len(comparable),
        ambiguous_shared_keys=len(shared) - len(comparable), changed_value_cells=0, changed_missing_cells=0,
    )

    details = []

    def record(date, difference, field="", old_value="", new_value=""):
        details.append({
            "code": code, "date": date.strftime("%Y-%m-%d"), "difference": difference,
            "field": field, "cache_value": old_value, "download_value": new_value,
        })

    for date, _ in old_only:
        record(date, "cache_only")
    for date, _ in new_only:
        record(date, "download_only")
    for key in duplicate_keys:
        record(key[0], "duplicate_key", "row_count", old_counts.get(key, 0), new_counts.get(key, 0))

    left = old.set_index(KEYS).loc[comparable]
    right = new.set_index(KEYS).loc[comparable]
    for field in left.columns:
        before, after = left[field], right[field]
        missing_change = before.isna() ^ after.isna()
        for date, key_code in before.index[missing_change]:
            record(date, "missingness_changed", field, before.at[(date, key_code)], after.at[(date, key_code)])
        stats["changed_missing_cells"] += int(missing_change.sum())

        present = before.notna() & after.notna()
        before, after = before[present], after[present]
        if field in panel.FLOAT_COLUMNS:
            changed = ~np.isclose(before.to_numpy(dtype=float), after.to_numpy(dtype=float), rtol=RTOL, atol=ATOL)
        else:
            changed = before.ne(after)
        for date, key_code in before.index[changed]:
            record(date, "value_changed", field, before.at[(date, key_code)], after.at[(date, key_code)])
        stats["changed_value_cells"] += int(np.count_nonzero(changed))

    return stats, details


def audit_samples(samples):
    """Request each sample through the real SDK adapter and return report frames."""
    _check_profile()
    summaries, differences = [], []
    logged_in = False
    login_error = None
    try:
        try:
            baostock_client.login()
            logged_in = True
        except Exception as exc:
            login_error = f"{type(exc).__name__}: {exc}"

        for sample in samples:
            code = sample["code"]
            summary = {
                **sample, "request_start": AUDIT_START, "request_end": AUDIT_END,
                "frequency": config.DAILY_FREQUENCY, "adjustment": config.DAILY_ADJUST_FLAG,
                "fields_hash": LEGACY_PROFILE[2], "request_status": "not_attempted", "error": "",
            }
            summaries.append(summary)
            try:
                cached = cache.read_cache_file(sample["cache_file"])
                summary["cache_rows"] = len(cached)
            except Exception as exc:
                summary.update(status="cache_error", error=f"{type(exc).__name__}: {exc}")
                continue
            if login_error:
                summary.update(status="login_error", error=login_error)
                continue
            try:
                downloaded = baostock_client.query_daily(code, AUDIT_START, AUDIT_END)
            except Exception as exc:
                summary.update(status="request_error", request_status="failed", error=f"{type(exc).__name__}: {exc}")
                continue
            summary.update(request_status="success", download_rows=len(downloaded))
            try:
                stats, details = compare_daily_rows(cached, downloaded, code)
            except ValueError as exc:
                summary.update(status="comparison_error", error=str(exc))
                continue
            summary.update(stats, status="difference" if details else "match")
            differences.extend(details)
    finally:
        if logged_in:
            try:
                baostock_client.logout()
            except Exception as exc:
                print(f"BaoStock 退出失败：{exc}", file=sys.stderr)

    summary = pd.DataFrame(summaries)
    for column in COUNT_COLUMNS:
        summary[column] = summary.get(column, pd.Series(index=summary.index, dtype="Int64")).astype("Int64")
    return summary, pd.DataFrame(differences, columns=DETAIL_COLUMNS)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读抽样审计历史行情缓存")
    parser.add_argument("--sample-size", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--plan", action="store_true", help="只列出拟抽样股票，不联网或写文件")
    args = parser.parse_args(argv)
    try:
        samples, excluded = plan_sample(UNIVERSE_PATH, cache.DailyCacheIndex(), args.sample_size, args.seed)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"抽样数量 {len(samples)}/{args.sample_size}，固定种子 {args.seed}，排除 {len(excluded)} 只")
    for code, reason in excluded:
        print(f"排除 {code} · {reason}")
    for stock in samples:
        print(f"{stock['code']} {stock['code_name']} · {stock['ipo_date']} · {stock['ipo_tier']} · {stock['selection_reason']}")
    if not samples:
        parser.error("没有可审计的历史缓存")
    if args.plan:
        return

    summary, details = audit_samples(samples)
    summary.insert(0, "sample_seed", args.seed)
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    summary.to_csv(AUDIT_DIR / "cache_integrity_summary.csv", index=False, encoding="utf-8-sig")
    details.to_csv(AUDIT_DIR / "cache_integrity_details.csv", index=False, encoding="utf-8-sig")
    print(summary[["code", "request_status", "status", "cache_rows", "download_rows", "error"]].to_string(index=False))
    print(f"抽样报告已写入 {AUDIT_DIR}。差异需结合历史修订、复权变化、回填及原缓存缺失判断。")


if __name__ == "__main__":
    main()
