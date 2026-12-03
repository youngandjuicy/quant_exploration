import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from quant import config
from quant.main import main


def _unexpected_target(*args, **kwargs):
    raise AssertionError("Backtest must not construct a forward target")


class TestExperimentCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.experiment_dir = self.root / "results" / "test_exp"
        self.dates = pd.bdate_range("2024-01-02", periods=16)
        calendar_path = self.root / "calendar.csv"
        pd.DataFrame({
            "calendar_date": self.dates.strftime("%Y-%m-%d"), "is_trading_day": 1,
        }).to_csv(calendar_path, index=False)
        panel_path = self.root / "panel.parquet"
        pd.DataFrame({
            "date": self.dates, "code": "sh.600000", "open": 10.0, "close": 10.0,
            "tradestatus": 1, "isST": 0, "target_only": 42,
        }).to_parquet(panel_path, index=False)
        self.config_loader = config.load_experiment_config
        self.settings = self.config_loader()
        self.settings.update(
            panel_path=panel_path,
            calendar_path=calendar_path,
            splits=tuple(
                (name, self.dates[start].strftime("%Y-%m-%d"), self.dates[end].strftime("%Y-%m-%d"), buffer)
                for name, start, end, buffer in (
                    ("Discovery", 2, 5, False), ("Validation", 6, 9, False), ("Final_Test", 10, 13, True),
                )
            ),
            n_groups=2,
            min_stocks=3,
            backtest={"frequency": "monthly", "buy_cost_bps": 15, "sell_cost_bps": 30,
                      "annual_risk_free_rate": 0.01},
        )
        momentum = self.settings["factor_specs"]["momentum"]
        self.settings["factor_specs"] = {
            "momentum": {**momentum, "params": {"window": 2}, "lookback": 2},
            "other": {**momentum, "params": {"window": 1}, "lookback": 1},
        }
        self.settings["target_spec"].update(
            function=_unexpected_target, params={"horizon": 2}, required_columns=["target_only"],
        )
        for attribute, value in (
            ("RESULTS_ROOT", self.experiment_dir.parent),
            ("load_experiment_config", self.load_settings),
        ):
            patcher = patch.object(config, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def load_settings(self, *, factors=None, target=None, sampling=None):
        selected = self.config_loader(target=target, sampling=sampling)
        settings = {**self.settings, "sampling_spec": selected["sampling_spec"]}
        if target == "monthly_open_to_open_return":
            settings["target_spec"] = selected["target_spec"]
        if factors is not None:
            settings["factor_specs"] = {name: settings["factor_specs"][name] for name in factors}
        return settings

    def cli(self, *arguments):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main([*arguments, "--experiment", self.experiment_dir.name])
        return stdout.getvalue()

    def error(self, message, *arguments):
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as caught:
            self.cli(*arguments)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn(message, errors.getvalue())

    def screen(self, proposals=(False, False)):
        report = pd.DataFrame({"factor": ["momentum", "other"], "proposed": list(proposals)})
        evaluation = pd.DataFrame({"split": ["Discovery", "Validation"], "mean_ic": [0.1, 0.2]})
        with patch("quant.main.run_factor_evaluation", return_value={
            "factor_evaluation": evaluation, "selection_report": report,
        }) as evaluate, patch("quant.main.run_backtests") as backtest:
            self.cli("--mode", "evaluate", "--stage", "screen")
            backtest.assert_not_called()
        return evaluate.call_args

    def lock(self):
        self.cli("--mode", "evaluate", "--stage", "lock", "--select", "other")

    def json_result(self, stage, name):
        return json.loads((self.experiment_dir / stage / f"{name}.json").read_text(encoding="utf-8"))

    def test_screen_loads_only_discovery_validation_and_saves_pending_artifacts(self):
        call = self.screen()
        panel = call.args[0]
        plan = call.kwargs["plan"]
        self.assertEqual(panel["date"].min(), self.dates[0])
        self.assertEqual(panel["date"].max(), self.dates[9])
        self.assertEqual(plan.factor_end, self.dates[9])
        self.assertEqual([entry[0] for entry in call.kwargs["splits"]], ["Discovery", "Validation"])
        self.assertEqual(call.kwargs["stage"], "screen")
        self.assertIs(call.kwargs["target_spec"], self.settings["target_spec"])
        self.assertEqual(call.kwargs["min_stocks"], 3)
        self.assertEqual({p.name for p in (self.experiment_dir / "screen").iterdir()}, {
            "factor_evaluation.csv", "selection_report.csv", "selected_factors.json", "experiment_config.json",
        })
        self.assertEqual(self.json_result("screen", "selected_factors")["status"], "pending")
        self.error("Stage already exists", "--mode", "evaluate", "--stage", "screen")

    def test_finalize_requires_explicit_lock_and_passes_only_selected_config(self):
        self.screen()
        command = ("--mode", "evaluate", "--stage", "finalize")
        self.error("Selection is pending", *command)
        self.lock()
        self.error("Selection already locked", "--mode", "evaluate", "--stage", "lock", "--select", "momentum")
        output = {"rank_ic_summary": pd.DataFrame({"split": ["Final_Test"], "mean_ic": [0.9]})}
        with patch("quant.main.run_factor_evaluation", return_value=output) as evaluate, \
             patch("quant.main.run_backtests") as backtest:
            notice = self.cli(*command)
            backtest.assert_not_called()
        self.assertIn("Finalize and Backtest both use Final Test data", notice)
        call = evaluate.call_args
        self.assertEqual(call.args[0]["date"].max(), self.dates[15])
        self.assertEqual(call.kwargs["stage"], "finalize")
        self.assertEqual(set(call.kwargs["factor_specs"]), {"other"})
        self.assertEqual(call.kwargs["selected_factors"], ["other"])
        self.assertEqual(call.kwargs["selection_rules"], ())
        self.assertEqual(self.json_result("finalize", "selected_factors")["selected_factors"], ["other"])
        self.assertEqual(self.json_result("finalize", "experiment_config")["n_groups"], 2)
        self.assertTrue((self.experiment_dir / "finalize" / "rank_ic_summary.csv").is_file())

        altered_lock = self.json_result("screen", "selected_factors")
        altered_lock["selected_factors"] = ["momentum"]
        (self.experiment_dir / "screen" / "selected_factors.json").write_text(
            json.dumps(altered_lock), encoding="utf-8",
        )
        self.error("invalid or has been edited", "--mode", "backtest")

    def test_monthly_screen_binds_sampling_target_and_candidates_independently(self):
        options = ("--sampling", "monthly", "--target", "forward_5d", "--factors", "momentum")
        report = pd.DataFrame({"factor": ["momentum"], "proposed": [False]})
        with patch("quant.main.load_research_data", return_value=(pd.DataFrame(), self.dates, None)) as load, \
             patch("quant.main.run_factor_evaluation", return_value={
                 "factor_evaluation": pd.DataFrame({"mean_ic": [0.1]}),
                 "selection_report": report,
                 "monthly_rank_ic": pd.DataFrame({"rank_ic": [0.1]}),
             }) as evaluate:
            self.cli("--mode", "evaluate", "--stage", "screen", *options)
        self.assertEqual(load.call_args.kwargs["sampling_spec"]["name"], "monthly")
        self.assertEqual(evaluate.call_args.kwargs["sampling_spec"]["name"], "monthly")
        self.assertEqual(evaluate.call_args.kwargs["target_spec"]["name"], "forward_5d")
        self.assertIn("target_only", load.call_args.kwargs["required_columns"])
        snapshot = self.json_result("screen", "experiment_config")
        self.assertEqual(snapshot["schema_version"], 2)
        self.assertEqual(snapshot["sampling_spec"]["name"], "monthly")
        self.assertEqual(snapshot["target_spec"]["name"], "forward_5d")
        self.assertEqual(snapshot["target_spec"]["params"], {"horizon": 2})
        self.assertEqual(list(snapshot["factor_specs"]), ["momentum"])
        self.assertTrue((self.experiment_dir / "screen" / "monthly_rank_ic.csv").is_file())

        lock = ("--mode", "evaluate", "--stage", "lock", "--select", "momentum")
        self.error("differ from Screen", *lock, "--sampling", "daily", "--target", "forward_5d", "--factors", "momentum")
        self.error(
            "differ from Screen", *lock, "--sampling", "monthly", "--target", "monthly_open_to_open_return",
            "--factors", "momentum",
        )
        self.error("differ from Screen", *lock, "--sampling", "monthly", "--target", "forward_5d")
        self.cli(*lock, *options)
        self.assertEqual(self.json_result("screen", "selected_factors")["status"], "locked")
        self.error(
            "differ from Screen", "--mode", "evaluate", "--stage", "finalize", "--sampling", "daily",
            "--target", "forward_5d", "--factors", "momentum",
        )

    def test_backtest_uses_live_panel_and_never_calls_evaluation_or_target(self):
        self.screen()
        self.lock()
        factor_df = pd.DataFrame({"factor": [0.5]})
        output = {"group_returns": pd.DataFrame({"net_return": [0.04]})}
        with patch("quant.main.run_factor_evaluation") as evaluate, \
             patch("quant.main.build_factor_data", return_value=factor_df) as build, \
             patch("quant.main.run_backtests", return_value=output) as backtest:
            notice = self.cli("--mode", "backtest")
            evaluate.assert_not_called()
        self.assertIn("Finalize and Backtest both use Final Test data", notice)
        build.assert_called_once()
        backtest.assert_called_once()
        arguments = backtest.call_args.kwargs
        self.assertIs(arguments["daily_panel"], build.call_args.args[0])
        self.assertIs(arguments["factor_df"], factor_df)
        self.assertIs(build.call_args.args[2], self.settings["factor_specs"]["other"])
        self.assertNotIn("target_only", arguments["daily_panel"].columns)
        self.assertEqual(arguments["daily_panel"]["date"].min(), self.dates[1])
        self.assertEqual(arguments["daily_panel"]["date"].max(), self.dates[-1])
        self.assertEqual([split[0] for split in arguments["splits"]], ["Discovery", "Validation", "Final_Test"])
        for key, value in self.settings["backtest"].items():
            self.assertEqual(arguments[key], value)
        self.assertFalse((self.experiment_dir / "finalize").exists())
        returns = pd.read_csv(self.experiment_dir / "backtest" / "other" / "group_returns.csv")
        self.assertEqual(returns.iloc[0].to_dict(), {"factor": "other", "net_return": 0.04})
        self.assertEqual(self.json_result("backtest", "experiment_config")["backtest"], self.settings["backtest"])

    def test_lock_validates_rules_and_rejects_parameter_change(self):
        self.settings["selection_rules"] = [
            {"split": "Validation", "metric": "mean_ic", "op": ">", "threshold": 0},
        ]
        self.screen(proposals=(True, False))
        self.error("unique allowed", "--mode", "evaluate", "--stage", "lock", "--select", "other")
        self.cli("--mode", "evaluate", "--stage", "lock")
        self.assertEqual(self.json_result("screen", "selected_factors")["selected_factors"], ["momentum"])
        self.settings["factor_specs"]["momentum"]["params"]["window"] = 1
        with patch("quant.main.load_research_data") as load:
            self.error("differ from Screen", "--mode", "backtest")
            self.error("differ from Screen", "--mode", "evaluate", "--stage", "finalize")
            load.assert_not_called()

    def test_lock_validation_failures_leave_original_selection_and_remove_marker(self):
        self.screen()
        screen_dir = self.experiment_dir / "screen"
        selection_path = screen_dir / "selected_factors.json"
        pending = selection_path.read_bytes()
        command = ("--mode", "evaluate", "--stage", "lock", "--select")
        for selection in (("unknown",), ("other", "other")):
            with self.subTest(selection=selection):
                self.error("unique allowed", *command, *selection)
                self.assertFalse((screen_dir / ".selection-locking").exists())
                self.assertEqual(selection_path.read_bytes(), pending)

        self.lock()
        locked = selection_path.read_bytes()
        self.error("Selection already locked", *command, "other")
        self.assertFalse((screen_dir / ".selection-locking").exists())
        self.assertEqual(selection_path.read_bytes(), locked)

    def test_partial_lock_write_failure_cleans_marker_and_allows_retry(self):
        self.screen()
        screen_dir = self.experiment_dir / "screen"
        selection_path = screen_dir / "selected_factors.json"
        pending = selection_path.read_bytes()

        def fail_after_partial_write(document, stream, **kwargs):
            stream.write('{"status": ')
            raise OSError("simulated selection write failure")

        with patch("quant.experiment.json.dump", side_effect=fail_after_partial_write):
            self.error(
                "simulated selection write failure",
                "--mode", "evaluate", "--stage", "lock", "--select", "other",
            )
        self.assertFalse((screen_dir / ".selection-locking").exists())
        self.assertEqual(selection_path.read_bytes(), pending)
        self.lock()
        self.assertEqual(self.json_result("screen", "selected_factors")["selected_factors"], ["other"])

    def test_cli_rejects_ambiguous_modes(self):
        self.error("--stage is required", "--mode", "evaluate")
        self.error("--stage is required", "--mode", "backtest", "--stage", "screen")
        self.error("--select requires", "--mode", "evaluate", "--stage", "screen", "--select", "other")

    def test_cli_rejects_incompatible_target_sampling_pair(self):
        self.error(
            "monthly_open_to_open_return", "--mode", "evaluate", "--stage", "screen",
            "--target", "monthly_open_to_open_return", "--sampling", "daily",
        )
        self.assertFalse(self.experiment_dir.exists())


if __name__ == "__main__":
    unittest.main()
