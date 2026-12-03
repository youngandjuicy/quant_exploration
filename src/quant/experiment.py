"""Persist experiment configuration, stage outputs, and user-confirmed selections."""

import hashlib
import inspect
import json
import re
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory


def validate_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError(f"Invalid experiment or factor name: {name!r}")
    if name.endswith("."):
        raise ValueError(f"Name may not end with a period: {name!r}")
    return name


def _digest(data):
    document = json.dumps(data, sort_keys=True, allow_nan=False, ensure_ascii=False)
    return hashlib.sha256(document.encode("utf-8")).hexdigest()


def _describe_callback(function):
    source = inspect.getsourcefile(function)
    return {
        "name": f"{function.__module__}.{function.__qualname__}",
        "source_sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest() if source else None,
    }


def _describe_spec(spec):
    return {key: _describe_callback(value) if callable(value) else value for key, value in spec.items()}


def experiment_snapshot(experiment_name, settings):
    """Record effective specs and input identities without reading input price data."""
    inputs = {}
    for key in ("panel_path", "calendar_path"):
        path = Path(settings[key]).resolve()
        stat = path.stat()
        inputs[key] = {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}

    package = Path(__file__).parent
    sources = [package / path for path in ("config.py", "main.py", "experiment.py", "data/calendar.py")]
    for name in ("research", "portfolio"):
        sources.extend(sorted((package / name).glob("*.py")))

    snapshot = {
        "schema_version": 2,
        "experiment_name": experiment_name,
        "inputs": inputs,
        "factor_specs": {
            name: _describe_spec(spec) for name, spec in settings["factor_specs"].items()
        },
        "target_spec": _describe_spec(settings["target_spec"]),
        "sampling_spec": _describe_spec(settings["sampling_spec"]),
        "splits": settings["splits"],
        "n_groups": settings["n_groups"],
        "min_stocks": settings["min_stocks"],
        "selection_rules": settings["selection_rules"],
        "backtest": settings["backtest"],
        "dependencies": {name: version(name) for name in ("numpy", "pandas", "pyarrow", "scipy")},
        "workflow_sources": {
            path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sources
        },
    }
    # Normalize tuples and require portable, serializable configuration values.
    return json.loads(json.dumps(snapshot, allow_nan=False))


def save_json(path, document):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


@contextmanager
def stage_output(experiment_dir, stage):
    """Publish a stage as one directory after its artifacts have been written."""
    destination = experiment_dir / stage
    if destination.exists():
        raise FileExistsError(f"Stage already exists: {destination}. Use a new --experiment name.")
    experiment_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=f".{stage}-", dir=experiment_dir) as temporary:
        output = Path(temporary) / stage
        output.mkdir()
        yield output
        output.rename(destination)


def save_screen_selection(directory, snapshot, selection_report):
    candidates = selection_report["factor"].tolist()
    proposals = selection_report.loc[selection_report["proposed"], "factor"].tolist()
    save_json(directory / "selected_factors.json", {
        "status": "pending",
        "screen_config_sha256": _digest(snapshot),
        "candidates": candidates,
        "proposed_factors": proposals,
        "selected_factors": [],
    })


def _read_screen_selection(directory, snapshot):
    config_path = directory / "experiment_config.json"
    if not config_path.is_file():
        raise FileNotFoundError(f"Screen artifacts missing in {directory}. Run --stage screen first.")
    stored_snapshot = json.loads(config_path.read_text(encoding="utf-8"))
    if _digest(stored_snapshot) != _digest(snapshot):
        raise ValueError("The experiment settings or inputs differ from Screen. Use a new --experiment name.")

    selection = json.loads((directory / "selected_factors.json").read_text(encoding="utf-8"))
    if not isinstance(selection, dict) or selection.get("screen_config_sha256") != _digest(stored_snapshot):
        raise ValueError("Selection does not match the Screen configuration.")
    for key in ("candidates", "proposed_factors", "selected_factors"):
        if not isinstance(selection.get(key), list) or any(not isinstance(name, str) for name in selection[key]):
            raise ValueError(f"Invalid factor list in selection: {key}.")
    if (
        set(selection["candidates"]) != set(snapshot["factor_specs"])
        or not set(selection["proposed_factors"]).issubset(selection["candidates"])
    ):
        raise ValueError("Selection candidates do not match the Screen configuration.")
    return selection


def lock_selection(directory, snapshot, requested=None):
    """Commit a nonempty selection once, after an explicit user command."""
    selection_path = directory / "selected_factors.json"
    if not selection_path.is_file():
        raise FileNotFoundError(f"Screen selection missing in {directory}. Run --stage screen first.")
    pending_path = directory / ".selection-locking"
    try:
        stream = pending_path.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise ValueError("Another selection lock is in progress, or a previous lock was interrupted.") from exc

    try:
        with stream:
            selection = _read_screen_selection(directory, snapshot)
            if selection.get("status") != "pending":
                raise ValueError("Selection already locked. Use a new --experiment name for a different selection.")

            proposals = selection["proposed_factors"]
            chosen = list(requested if requested is not None else proposals)
            allowed = proposals if snapshot["selection_rules"] else selection["candidates"]
            if not chosen:
                raise ValueError("Select at least one factor with --select, or confirm nonempty rule proposals.")
            if len(chosen) != len(set(chosen)) or not set(chosen).issubset(allowed):
                raise ValueError(f"Select unique allowed factor names: {', '.join(allowed)}")

            selection["status"] = "locked"
            selection["selected_factors"] = chosen
            selection["selection_sha256"] = _digest(selection)
            json.dump(selection, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        pending_path.replace(selection_path)
    except BaseException:
        pending_path.unlink(missing_ok=True)
        raise
    return selection


def read_locked_selection(directory, snapshot):
    selection = _read_screen_selection(directory, snapshot)
    if selection.get("status") != "locked":
        raise ValueError("Selection is pending. Run --mode evaluate --stage lock first.")
    expected_digest = selection.pop("selection_sha256", None)
    names = selection["selected_factors"]
    if (
        _digest(selection) != expected_digest
        or not names
        or len(names) != len(set(names))
        or not set(names).issubset(snapshot["factor_specs"])
    ):
        raise ValueError("Locked selection is invalid or has been edited.")
    return {**selection, "selection_sha256": expected_digest}
