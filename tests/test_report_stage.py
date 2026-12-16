# SPDX-License-Identifier: Apache-2.0
"""Tests for the Seal5 report stage."""

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import yaml

from seal5.cli.main import main
from seal5.flow import Seal5Flow
from seal5.wrapper import run_seal5_flow


class ReportStageTests(unittest.TestCase):
    def make_flow(self, root):
        root = Path(root)
        metadata = root / ".seal5"
        models = metadata / "models"
        models.mkdir(parents=True)
        (models / "example.seal5model").touch()

        flow = Seal5Flow.__new__(Seal5Flow)
        flow.meta_dir = metadata
        flow.settings = SimpleNamespace(
            models_dir=models,
            settings_file=metadata / "settings.yml",
        )
        flow.logger = Mock()
        return flow

    def test_generates_workflow_reports_in_default_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            flow = self.make_flow(temporary)
            with patch("seal5.flow.utils.python") as python:
                flow.report()

            expected = {
                "properties.csv",
                "properties.md",
                "status.csv",
                "status_compact.csv",
                "status.md",
                "status_compact.md",
                "pattern_gen.csv",
                "pattern_gen_agg.csv",
                "pattern_gen.md",
                "pattern_gen_agg.md",
                "test_results.csv",
                "test_results_compact.csv",
                "test_results.md",
                "test_results_compact.md",
                "test_coverage.csv",
                "test_coverage_compact.csv",
                "test_coverage.md",
                "test_coverage_compact.md",
                "diff.csv",
                "diff.md",
                "loc.md",
                "stage_times.csv",
                "stage_times.md",
                "stage_times.mermaid",
            }
            self.assertEqual(
                {Path(call.args[call.args.index("--output") + 1]).name for call in python.call_args_list},
                expected - {name for name in expected if name.startswith("test_coverage")},
            )
            coverage_paths = {
                Path(call.args[call.args.index("--coverage") + 1]).name
                for call in python.call_args_list
                if "--coverage" in call.args
            }
            self.assertEqual(coverage_paths, {name for name in expected if name.startswith("test_coverage")})
            self.assertEqual(python.call_count, 20)
            self.assertTrue((flow.meta_dir / "reports").is_dir())
            self.assertIn("seal5.backends.report.pattern_gen.writer", python.call_args_list[6].args)

    def test_uses_custom_destination_and_requires_models(self):
        with tempfile.TemporaryDirectory() as temporary:
            flow = self.make_flow(temporary)
            custom_dest = Path(temporary) / "custom-reports"
            with patch("seal5.flow.utils.python"):
                flow.report(dest=custom_dest)
            self.assertTrue(custom_dest.is_dir())

            for model in flow.settings.models_dir.glob("*.seal5model"):
                model.unlink()
            with self.assertRaisesRegex(RuntimeError, "No Seal5 models found"):
                flow.report()

    def test_report_keep_going_attempts_remaining_writers(self):
        with tempfile.TemporaryDirectory() as temporary:
            flow = self.make_flow(temporary)

            def fail_properties(*args, **kwargs):
                if "seal5.backends.report.properties.writer" in args:
                    raise RuntimeError("incomplete model")

            with patch("seal5.flow.utils.python", side_effect=fail_properties) as python:
                with self.assertRaisesRegex(RuntimeError, "Some reports could not be generated"):
                    flow.report(keep_going=True)
                self.assertEqual(python.call_count, 20)
                self.assertIn("seal5.backends.report.loc.writer", python.call_args.args)
            with patch("seal5.flow.utils.python", side_effect=fail_properties) as python:
                with self.assertRaisesRegex(RuntimeError, "incomplete model"):
                    flow.report()
                self.assertEqual(python.call_count, 1)

    def test_report_cli_forwards_destination(self):
        with patch("seal5.cli.report.Seal5Flow") as flow:
            main(["--dir", "/llvm", "--name", "demo", "--verbose", "report", "--dest", "/reports"])
        flow.assert_called_once_with("/llvm", name="demo")
        flow.return_value.report.assert_called_once_with(dest="/reports", verbose=True, keep_going=False)

    def test_wrapper_cli_forwards_report_options(self):
        with patch("seal5.cli.wrapper.run_seal5_flow") as run:
            main(["--dir", "/llvm", "wrapper", "--no-report", "--report-dir", "/reports"])
        self.assertFalse(run.call_args.kwargs["report"])
        self.assertEqual(run.call_args.kwargs["report_dir"], "/reports")

    def test_wrapper_report_defaults_from_environment(self):
        env = os.environ.copy()
        env.pop("REPORT", None)
        env["REPORT_DIR"] = "reports"
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from unittest.mock import patch\n"
                "from seal5.cli.main import main\n"
                "from seal5.wrapper import run_seal5_flow\n"
                "from inspect import signature\n"
                "assert signature(run_seal5_flow).parameters['report'].default is True\n"
                "assert signature(run_seal5_flow).parameters['report_dir'].default == 'reports'\n"
                "with patch('seal5.cli.wrapper.run_seal5_flow') as run:\n"
                "    main(['wrapper'])\n"
                "    assert run.call_args.kwargs['report'] is True\n"
                "    assert run.call_args.kwargs['report_dir'] == 'reports'\n",
            ],
            env=env,
            check=True,
        )

    def test_demo_workflows_use_wrapper_reports(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("demo.yml", "demo_weekly.yml"):
            with self.subTest(workflow=name):
                workflow = yaml.safe_load((root / ".github" / "workflows" / name).read_text())
                job = workflow["jobs"]["demo"]
                self.assertNotIn("REPORT", job["env"])
                self.assertEqual(job["env"]["REPORT_DIR"], "reports")
                summary = next(
                    step
                    for step in job["steps"]
                    if step.get("name") == "Collect metadata and summarize available reports"
                )
                self.assertIn("scripts/collect_ci_artifacts.py", summary["run"])
                self.assertEqual(summary["if"], "${{ always() }}")
                self.assertNotIn("seal5 report", summary["run"])
                upload = next(step for step in job["steps"] if step.get("name") == "Upload Seal5 Reports")
                self.assertEqual(upload["with"]["path"], "reports/")
                self.assertEqual(upload["if"], "${{ always() }}")

    def test_wrapper_runs_report_only_when_enabled(self):
        with patch("seal5.wrapper.Seal5Flow") as flow:
            flow.return_value.repo = None
            options = dict(
                dest="/llvm",
                reset=False,
                init=False,
                load=False,
                setup=False,
                build=False,
                transform=False,
                generate=False,
                patch=False,
                skip_patterns=True,
                test=False,
                install=False,
                deploy=False,
                export=False,
                rerun=False,
            )
            run_seal5_flow([], report=True, report_dir="/reports", verbose=True, **options)
            flow.return_value.report.assert_called_once_with(dest="/reports", verbose=True)
            flow.return_value.report.reset_mock()
            run_seal5_flow([], report=False, **options)
            flow.return_value.report.assert_not_called()


if __name__ == "__main__":
    unittest.main()
