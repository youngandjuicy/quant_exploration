"""Index completed BaoStock requests separately from the trading rows they returned."""

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import pandas as pd

from .. import config


_ONE_DAY = timedelta(days=1)
_PROFILE_PATTERN = r"(?P<frequency>[^_]+)_adj(?P<adjustment>[^_]+)_(?P<fields_hash>[0-9a-f]+)"
_CODE_PATTERN = r"(?P<code>[a-z]{2}_\d{6})"
_LEGACY_NAME = re.compile(
    rf"{_CODE_PATTERN}_(?P<start>\d{{8}})_(?P<end>\d{{8}})_{_PROFILE_PATTERN}\.csv"
)
_MANIFEST_NAME = re.compile(rf"{_CODE_PATTERN}_{_PROFILE_PATTERN}\.json")

# These were published by the previous local builder under this exact profile.
# The request boundaries come from its filename format, never from CSV row dates.
_LEGACY_PROFILE = ("d", "1", "ee1cef943fdee9d06b40663772357a72fecb248e665166b533acfbd7e4897d48")
_LEGACY_FILENAME_PROFILE = (*_LEGACY_PROFILE[:2], _LEGACY_PROFILE[2][:8])
_LEGACY_RANGES = {
    ("2017-12-04", "2026-01-09"),
    ("2017-12-04", "2026-01-12"),
    ("2024-01-01", "2024-06-30"),
}


def _default_cache_dir():
    return config.DATA_RAW_DIR / "baostock" / "daily"


def _fields_hash():
    return hashlib.sha256(config.DAILY_FIELDS.encode("utf-8")).hexdigest()


def _bounds(start_date, end_date):
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if (start.isoformat(), end.isoformat()) != (start_date, end_date):
        raise ValueError("缓存日期必须为 YYYY-MM-DD 格式")
    if start > end:
        raise ValueError(f"缓存区间起止颠倒：{start} ~ {end}")
    return start, end


def missing_date_ranges(start_date, end_date, covered_ranges):
    """Subtract successful, inclusive request ranges from an inclusive target."""
    cursor, end = _bounds(start_date, end_date)
    missing = []
    for left, right in sorted(_bounds(*interval) for interval in covered_ranges):
        if right < cursor:
            continue
        if left > end:
            break
        if left > cursor:
            missing.append((cursor.isoformat(), (left - _ONE_DAY).isoformat()))
        if right >= end:
            return missing
        cursor = right + _ONE_DAY
    missing.append((cursor.isoformat(), end.isoformat()))
    return missing


def get_legacy_daily_cache_path(code, start_date, end_date, cache_dir=None):
    """Return the exact legacy CSV filename for these request parameters."""
    folder = _default_cache_dir() if cache_dir is None else Path(cache_dir)
    safe_code = code.replace(".", "_")
    return folder / (
        f"{safe_code}_{start_date.replace('-', '')}_{end_date.replace('-', '')}_"
        f"{config.DAILY_FREQUENCY}_adj{config.DAILY_ADJUST_FLAG}_{_fields_hash()[:8]}.csv"
    )


def read_cache_file(path):
    """Read raw CSV strings while preserving empty field values and empty tables."""
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as exc:
        raise RuntimeError(f"缓存文件读取失败：{path}") from exc


@contextmanager
def _atomic_path(target):
    with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        yield temporary
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


class DailyCacheIndex:
    """Read local request coverage and publish immutable chunks through per-stock manifests."""

    def __init__(self, cache_dir=None):
        self.directory = _default_cache_dir() if cache_dir is None else Path(cache_dir)
        self.manifest_dir = self.directory / ".coverage"
        self._profile = (config.DAILY_FREQUENCY, config.DAILY_ADJUST_FLAG, _fields_hash())
        self._legacy = {}
        self._profiles = {}
        self._visible = {}
        self._missing_files = set()
        trust_legacy = (
            self._profile == _LEGACY_PROFILE
            and self.directory.resolve() == _default_cache_dir().resolve()
        )
        for path in self.directory.glob("*.csv"):
            match = _LEGACY_NAME.fullmatch(path.name)
            if match is None:
                continue
            code, profile = self._note_profile(match)
            if not trust_legacy or profile != _LEGACY_FILENAME_PROFILE:
                continue
            try:
                start, end = (datetime.strptime(match[key], "%Y%m%d").date().isoformat() for key in ("start", "end"))
            except ValueError:
                continue
            if (start, end) in _LEGACY_RANGES:
                self._legacy.setdefault(code, []).append({
                    "start_date": start, "end_date": end, "path": path,
                })
        for path in self.manifest_dir.glob("*.json"):
            match = _MANIFEST_NAME.fullmatch(path.name)
            if match is not None:
                self._note_profile(match)

    def _note_profile(self, match):
        code = match["code"].replace("_", ".")
        profile = (match["frequency"], match["adjustment"], match["fields_hash"])
        self._profiles.setdefault(code, set()).add(profile)
        return code, profile

    def _compatible(self, profile):
        if profile == _LEGACY_FILENAME_PROFILE:
            return self._profile == _LEGACY_PROFILE
        return profile[:2] == self._profile[:2] and profile[2] in {
            self._profile[2], self._profile[2][:8],
        }

    def _manifest_path(self, code):
        if not re.fullmatch(r"[a-z]{2}\.\d{6}", code):
            raise ValueError(f"无效的 BaoStock 代码：{code}")
        frequency, adjustment, fields_hash = self._profile
        return self.manifest_dir / f"{code.replace('.', '_')}_{frequency}_adj{adjustment}_{fields_hash}.json"

    def _manifest_identity(self, code):
        frequency, adjustment, fields_hash = self._profile
        return {"code": code, "frequency": frequency, "adjustment": adjustment, "fields_hash": fields_hash}

    def _manifest_records(self, code, path):
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            expected = {"version": 1, **self._manifest_identity(code)}
            if any(payload[key] != value for key, value in expected.items()):
                raise ValueError("缓存索引标识不匹配")
            records = payload["records"]
            if not isinstance(records, list):
                raise ValueError("缓存索引记录必须为列表")
            for entry in records:
                _bounds(entry["start_date"], entry["end_date"])
                file = entry["file"]
                prefix = f"{code.replace('.', '_')}."
                if (
                    entry["success"] is not True
                    or not isinstance(file, str)
                    or not file.startswith(prefix)
                    or re.fullmatch(r"[0-9a-f]{32}\.csv", file[len(prefix):]) is None
                ):
                    raise ValueError("无效的缓存记录")
            return records
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise RuntimeError(f"缓存索引读取失败：{path}") from exc

    def entries(self, code):
        """Return usable source coverage slices and paths, oldest to newest."""
        if code not in self._visible:
            path = self._manifest_path(code)
            records = self._manifest_records(code, path)
            sources = sorted(self._legacy.get(code, ()), key=lambda entry: entry["end_date"])
            sources.extend({
                "start_date": item["start_date"], "end_date": item["end_date"],
                "path": self.manifest_dir / item["file"],
            } for item in records)

            newer_ranges = []
            newest_first = []
            for source in reversed(sources):
                start, end = source["start_date"], source["end_date"]
                # Never fall back to stale older rows inside a missing newer chunk.
                if source["path"].is_file():
                    newest_first.extend({
                        "start_date": left,
                        "end_date": right,
                        "file_start_date": start,
                        "file_end_date": end,
                        "path": source["path"],
                    } for left, right in reversed(missing_date_ranges(start, end, newer_ranges)))
                else:
                    self._missing_files.add(code)
                newer_ranges.append((start, end))
            self._visible[code] = list(reversed(newest_first))
        return list(self._visible[code])

    def coverage(self, code):
        """Return closed-date coverage from completed requests for this stock and profile."""
        return [(entry["start_date"], entry["end_date"]) for entry in self.entries(code)]

    def reuse_reason(self, code):
        """Explain why a source cannot be reused, including incompatible profiles."""
        self.entries(code)
        if code in self._missing_files:
            return "missing_cache_file"
        if self._visible[code]:
            return None
        profiles = self._profiles.get(code)
        if not profiles:
            return "no_cache"
        frequency, adjustment, _ = self._profile
        frequency_matches = [profile for profile in profiles if profile[0] == frequency]
        if not frequency_matches:
            return "frequency_mismatch"
        adjustment_matches = [profile for profile in frequency_matches if profile[1] == adjustment]
        if not adjustment_matches:
            return "adjustment_mismatch"
        if not any(self._compatible(profile) for profile in adjustment_matches):
            return "fields_mismatch"
        return "unverified_legacy"

    def publish(self, code, start_date, end_date, df):
        """Commit one validated complete request, including a header-only success."""
        start, end = _bounds(start_date, end_date)
        manifest = self._manifest_path(code)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        lock = manifest.with_suffix(".lock")
        try:
            with lock.open("x"):
                pass
        except FileExistsError as exc:
            raise RuntimeError(f"缓存索引正在写入或上次写入中断：{lock}") from exc

        try:
            records = self._manifest_records(code, manifest)
            path = self.manifest_dir / f"{code.replace('.', '_')}.{uuid4().hex}.csv"
            with _atomic_path(path) as temporary:
                df.to_csv(temporary, index=False, encoding="utf-8-sig")
            records.append({
                "start_date": start.isoformat(), "end_date": end.isoformat(),
                "file": path.name, "success": True,
            })
            payload = {"version": 1, **self._manifest_identity(code), "records": records}
            with _atomic_path(manifest) as temporary:
                temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        finally:
            lock.unlink(missing_ok=True)
        self._visible.pop(code, None)
        self._missing_files.discard(code)
        self._profiles.setdefault(code, set()).add(self._profile)
        return path
