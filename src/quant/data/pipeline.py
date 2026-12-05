
from numbers import Integral
from os import close
from pathlib import Path
from tempfile import mkstemp

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .. import config
from . import baostock_client, cache, panel


# ==================================================
# 1. 通用辅助函数
# ==================================================

def resolve_build_lookback(max_factor_lookback):
    """Apply an optional build-only floor without changing factor configuration."""
    if max_factor_lookback is None:
        return config.PANEL_LOOKBACK
    if isinstance(max_factor_lookback, bool) or not isinstance(max_factor_lookback, Integral) or max_factor_lookback <= 0:
        raise ValueError("--max-factor-lookback 必须是正整数")
    return max(config.PANEL_LOOKBACK or 0, max_factor_lookback)


def _validate_codes(codes):
    """检查股票代码列表。"""

    codes = list(codes)

    if not codes:
        raise ValueError("股票代码列表不能为空")

    if any(
        not isinstance(code, str) or not code.strip()
        for code in codes
    ):
        raise ValueError("股票代码存在空值或非字符串")

    if any(code != code.strip() for code in codes):
        raise ValueError("股票代码存在首尾空格")

    if len(codes) != len(set(codes)):
        raise ValueError("股票代码列表存在重复")

    return codes


def _create_login_manager():
    """
    创建登录管理器。

    只有真正需要下载数据时才登录。
    同一次构建最多登录一次。
    """

    logged_in = False

    def ensure_login():
        nonlocal logged_in

        if not logged_in:
            baostock_client.login()
            logged_in = True

    def logout_if_needed():
        nonlocal logged_in

        if logged_in:
            try:
                baostock_client.logout()
            finally:
                logged_in = False

    return ensure_login, logout_if_needed


def _stock_rows(frame, code, start_date, end_date):
    """Validate keys and normalize a raw BaoStock or cached frame."""
    if frame is None:
        raise RuntimeError(f"{code} 未返回行情结果")
    panel.check_schema(frame)
    columns = config.DAILY_FIELDS.split(",")
    if frame.empty:
        return frame.loc[:, columns]

    dates = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="coerce")
    codes = frame["code"].astype("string").str.strip()
    if not dates.between(start_date, end_date).all():
        raise ValueError(f"{code} 行情含无效或超出缓存区间的日期")
    if not codes.eq(code).fillna(False).all():
        raise ValueError(f"{code} 行情含无效或不匹配的股票代码")
    return frame.loc[:, columns].assign(date=dates.dt.strftime("%Y-%m-%d"), code=codes)


def _download_ranges(code, start_date, end_date, cache_index, force_refresh):
    if force_refresh:
        return [(start_date, end_date)], "force_refresh"

    coverage = cache_index.coverage(code)
    if not coverage:
        return [(start_date, end_date)], cache_index.reuse_reason(code)

    if config.DAILY_FREQUENCY != "d" or config.DAILY_ADJUST_FLAG not in {"1", "3"}:
        # Forward-adjusted snapshots can have different price anchors.
        latest = next(
            ((a, b) for a, b in reversed(coverage) if a <= end_date and b >= start_date), None,
        )
        if latest is not None and latest[0] <= start_date and latest[1] >= end_date:
            return [], None
        return [(start_date, end_date)], "single_snapshot_required"

    gaps = cache.missing_date_ranges(start_date, end_date, coverage)
    reason = cache_index.reuse_reason(code) if gaps else None
    if gaps == [(start_date, end_date)]:
        reason = reason or "outside_target"
    return gaps, reason


def summarize_cache_coverage(codes, start_date, end_date, *, force_refresh=False, cache_dir=None):
    """Plan downloads with the same interval rules as a real build, without writing."""
    codes = _validate_codes(codes)
    cache.missing_date_ranges(start_date, end_date, ())
    cache_index = cache.DailyCacheIndex(cache_dir)
    report = {
        "full_hits": 0, "full_downloads": 0, "prefix": 0, "tail": 0,
        "internal_gaps": 0, "download_requests": 0, "reuse_reasons": {},
    }
    for code in codes:
        gaps, reason = _download_ranges(code, start_date, end_date, cache_index, force_refresh)
        report["download_requests"] += len(gaps)
        if reason:
            report["reuse_reasons"][reason] = report["reuse_reasons"].get(reason, 0) + 1
        if not gaps:
            report["full_hits"] += 1
        elif gaps == [(start_date, end_date)]:
            report["full_downloads"] += 1
        else:
            report["prefix"] += gaps[0][0] == start_date
            report["tail"] += gaps[-1][1] == end_date
            report["internal_gaps"] += any(a > start_date and b < end_date for a, b in gaps)
    return report


def _read_stock_range(code, start_date, end_date, cache_index, frames_by_path):
    entries = cache_index.entries(code)
    if gaps := cache.missing_date_ranges(start_date, end_date, cache_index.coverage(code)):
        raise RuntimeError(f"{code} 缓存仍缺少请求区间：{gaps}")
    frames = []
    for entry in entries:
        low, high = max(start_date, entry["start_date"]), min(end_date, entry["end_date"])
        if low > high:
            continue
        path = entry["path"]
        frame = frames_by_path.get(path)
        if frame is None:
            frame = _stock_rows(
                cache.read_cache_file(path), code, entry["file_start_date"], entry["file_end_date"],
            )
            frames_by_path[path] = frame
        if not frame.empty:
            frames.append(frame.loc[frame["date"].between(low, high)])
    if not frames:
        return pd.DataFrame(columns=config.DAILY_FIELDS.split(","))
    return (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates(["date", "code"], keep="first")
        .sort_values(["date", "code"], ignore_index=True)
    )


def load_stock_daily(code, start_date, end_date, *, cache_index, ensure_login, force_refresh=False):
    """Download only missing intervals and return the requested rows and request count."""
    cache.missing_date_ranges(start_date, end_date, ())
    gaps, _ = _download_ranges(code, start_date, end_date, cache_index, force_refresh)
    downloaded_frames = {}
    for low, high in gaps:
        ensure_login()
        raw = baostock_client.query_daily(code, low, high)
        frame = _stock_rows(raw, code, low, high).drop_duplicates(["date", "code"], keep="last")
        frame = frame.sort_values(["date", "code"], ignore_index=True)
        if not frame.empty:
            panel.validate_daily_panel(panel.clean_daily_panel(frame))
        path = cache_index.publish(code, low, high, frame)
        downloaded_frames[path] = frame
    return _read_stock_range(code, start_date, end_date, cache_index, downloaded_frames), len(gaps)


def _load_raw_data(codes, start_date, end_date, ensure_login, cache_index, force_refresh=False):
    frames = []
    cache_hits = 0
    requests = 0
    empty_codes = set()
    for code in codes:
        frame, n_requests = load_stock_daily(
            code, start_date, end_date, cache_index=cache_index,
            ensure_login=ensure_login, force_refresh=force_refresh,
        )
        cache_hits += n_requests == 0
        requests += n_requests
        if frame.empty:
            empty_codes.add(code)
        else:
            frames.append(frame)

    raw_panel = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return raw_panel, {
        "cache_hits": cache_hits,
        "downloaded": len(codes) - cache_hits,
        "download_requests": requests,
        "empty_codes": empty_codes,
    }


# ==================================================
# 3. 全市场批量 Pipeline
# ==================================================

def build_daily_panel_to_parquet(
    codes,
    start_date,
    end_date,
    output_path=None,
    batch_size=100,
    force_refresh=False,
    cache_dir=None,
):
    """
    分批获取全市场日线数据，并写入单个 Parquet 文件。

    不将全部股票数据同时保存在内存中。

    Parameters
    ----------
    codes : list
        全部股票代码。

    start_date : str
        行情开始日期。

    end_date : str
        行情结束日期。

    output_path : str or Path or None
        最终 Parquet 文件路径。

    batch_size : int
        每批股票数量，默认 100。

    force_refresh : bool
        是否强制刷新整个目标区间。区间之外的缓存仍可复用。

    cache_dir : str or Path or None
        原始数据缓存目录。

    Returns
    -------
    report : dict
        数据构建报告。
    """

    # ------------------------------------------
    # 1. 参数检查
    # ------------------------------------------

    codes = _validate_codes(codes)

    if batch_size <= 0:
        raise ValueError("batch_size 必须大于 0")

    cache.missing_date_ranges(start_date, end_date, ())
    cache_index = cache.DailyCacheIndex(cache_dir)

    # 固定排序，保证每次批次划分一致
    codes = sorted(codes)

    if output_path is None:

        output_path = (
            config.DATA_PROCESSED_DIR
            / "daily_panel.parquet"
        )

    output_path = Path(output_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    descriptor, temporary_name = mkstemp(
        dir=output_path.parent, prefix=f".{output_path.name}-", suffix=".tmp",
    )
    close(descriptor)
    temp_path = Path(temporary_name)

    total_batches = (
        len(codes) + batch_size - 1
    ) // batch_size

    # ------------------------------------------
    # 2. 初始化
    # ------------------------------------------

    ensure_login, logout_if_needed = (
        _create_login_manager()
    )

    writer = None
    arrow_schema = None

    total_rows = 0
    total_cache_hits = 0
    total_downloaded = 0
    total_requests = 0
    total_empty_stocks = 0

    actual_start_date = None
    actual_end_date = None

    # ------------------------------------------
    # 3. 分批处理
    # ------------------------------------------

    try:

        for batch_index, start in enumerate(
            range(0, len(codes), batch_size),
            start=1,
        ):

            batch_codes = codes[
                start:start + batch_size
            ]

            print(
                f"\n========== "
                f"Batch {batch_index}/{total_batches} "
                f"=========="
            )

            print(
                f"股票数量：{len(batch_codes)}"
            )

            # ----------------------------------
            # 3.1 加载原始数据
            # ----------------------------------

            raw_batch, load_stats = _load_raw_data(
                codes=batch_codes,
                start_date=start_date,
                end_date=end_date,
                ensure_login=ensure_login,
                cache_index=cache_index,
                force_refresh=force_refresh,
            )

            total_cache_hits += (
                load_stats["cache_hits"]
            )

            total_downloaded += (
                load_stats["downloaded"]
            )
            total_requests += load_stats["download_requests"]
            total_empty_stocks += len(load_stats["empty_codes"])

            print(f"完整缓存命中：{load_stats['cache_hits']}")
            print(f"需要下载的股票：{load_stats['downloaded']}，请求区间：{load_stats['download_requests']}")
            if raw_batch.empty:
                print("本批成功查询但无行情记录")
                continue

            # ----------------------------------
            # 3.2 清洗
            # ----------------------------------

            daily_batch = panel.clean_daily_panel(
                raw_batch
            )

            # ----------------------------------
            # 3.3 数据质量检查
            # ----------------------------------

            batch_report = (
                panel.validate_daily_panel(
                    daily_batch
                )
            )

            # 成功空结果允许没有行情行，其余股票须全部出现。
            actual_codes = set(
                daily_batch["code"]
                .astype("string")
                .unique()
            )

            expected_codes = set(batch_codes) - load_stats["empty_codes"]
            if actual_codes != expected_codes:

                raise ValueError(
                    "本批实际股票代码与预期不一致。"
                    f"缺失：{expected_codes - actual_codes}；"
                    f"额外：{actual_codes - expected_codes}"
                )

            # ----------------------------------
            # 3.4 统一排序
            # ----------------------------------

            # 按股票代码、日期排序。
            # 因为批次之间的股票代码不重复且有序，
            # 所以最终文件也保持确定的代码顺序。

            daily_batch = (
                daily_batch
                .sort_values(["code", "date"])
                .reset_index(drop=True)
            )

            # ----------------------------------
            # 3.5 转换为 Arrow Table
            # ----------------------------------

            table = pa.Table.from_pandas(
                daily_batch,
                preserve_index=False,
            )

            if writer is None:

                # 第一个批次确定 Parquet Schema
                arrow_schema = table.schema

                writer = pq.ParquetWriter(
                    str(temp_path),
                    arrow_schema,
                    compression="snappy",
                )

            else:

                # 后续批次必须具有一致的数据结构
                same_schema = (
                    table.schema
                    .remove_metadata()
                    .equals(
                        arrow_schema.remove_metadata()
                    )
                )

                if not same_schema:

                    raise TypeError(
                        "不同批次的 Arrow Schema 不一致："
                        f"{table.schema}"
                    )

                table = table.cast(
                    arrow_schema
                )

            # ----------------------------------
            # 3.6 写入 Parquet
            # ----------------------------------

            writer.write_table(
                table,
                row_group_size=100_000,
            )

            # ----------------------------------
            # 3.7 更新统计信息
            # ----------------------------------

            total_rows += len(daily_batch)

            batch_start = batch_report["start_date"]
            batch_end = batch_report["end_date"]

            if (
                actual_start_date is None
                or batch_start < actual_start_date
            ):
                actual_start_date = batch_start

            if (
                actual_end_date is None
                or batch_end > actual_end_date
            ):
                actual_end_date = batch_end

            print(
                f"本批数据行数：{len(daily_batch)}"
            )

            print(
                f"累计数据行数：{total_rows}"
            )

            # 释放本批数据
            del raw_batch
            del daily_batch
            del table

        # --------------------------------------
        # 4. 完成写入
        # --------------------------------------

        if writer is None:
            raise RuntimeError(
                "没有生成任何有效行情数据"
            )

        writer.close()
        writer = None

        # 原子替换正式文件
        temp_path.replace(output_path)

    except BaseException:

        # 关闭尚未完成的 Parquet Writer
        if writer is not None:

            try:
                writer.close()
            except Exception:
                pass

        # 删除未完成的临时文件
        if temp_path.exists():
            temp_path.unlink()

        raise

    finally:

        logout_if_needed()

    # ------------------------------------------
    # 5. 返回构建报告
    # ------------------------------------------

    report = {
        "output_path": str(output_path),
        "n_stocks": len(codes) - total_empty_stocks,
        "requested_stocks": len(codes),
        "empty_stocks": total_empty_stocks,
        "n_batches": total_batches,
        "n_rows": total_rows,
        "cache_hits": total_cache_hits,
        "downloaded": total_downloaded,
        "download_requests": total_requests,
        "start_date": actual_start_date,
        "end_date": actual_end_date,
    }

    print("\n========== 数据构建完成 ==========")

    for key, value in report.items():
        print(f"{key}: {value}")

    return report
