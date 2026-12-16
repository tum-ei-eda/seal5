# SPDX-License-Identifier: Apache-2.0
"""Demo concurrency, reduced installation and separated timing intervals."""

from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
import yaml

from seal5 import utils
from seal5.wrapper import run_seal5_flow
from seal5.backends.report.times.writer import main as times_main
from seal5.tools import llvm


def test_worker_budget():
    with patch("os.sched_getaffinity", return_value={2, 3}):
        assert utils.worker_count("auto") == 2
    assert utils.worker_count("4") == 4
    for value in [0, -1, True, "invalid"]:
        with pytest.raises(ValueError):
            utils.worker_count(value)


def test_wrapper_parallel_reduced_and_experimental_targets():
    with patch("seal5.wrapper.Seal5Flow") as cls:
        cls.return_value.repo = None
        run_seal5_flow(
            [],
            dest="/llvm",
            reset=False,
            init=False,
            load=False,
            setup=False,
            transform=False,
            generate=False,
            patch=False,
            prepatched=False,
            rerun=False,
            build=True,
            test=True,
            install=True,
            deploy=False,
            export=False,
            report=False,
            skip_patterns=False,
            reduced=True,
            install_strip=True,
            minimal_intermediate=True,
            defer_build=False,
            test_threads=4,
        )
        flow = cls.return_value
        assert flow.test.call_args.kwargs["parallel"] == 4
        assert flow.install.call_args.kwargs["reduced"] is True
        assert flow.install.call_args.kwargs["strip"] is True
        assert all(call.kwargs["reduced"] for call in flow.build.call_args_list)
        assert flow.build.call_args_list[1].kwargs["target"] == "pattern-gen,llc,opt"
        assert "target" not in flow.build.call_args_list[-1].kwargs


def test_ci_budget_and_cache():
    root = Path(__file__).resolve().parents[1]
    for name in ["demo", "demo_weekly"]:
        workflow = yaml.safe_load((root / f".github/workflows/{name}.yml").read_text())
        job = workflow["jobs"]["demo"]
        assert job["env"]["SEAL5_NUM_THREADS"] == 1
        assert job["env"]["TEST_THREADS"] == "auto"
        assert job["env"]["SEAL5_PATTERN_THREADS"] == "auto"
        assert job["env"]["REDUCED"] == 1
        assert job["env"]["INSTALL_STRIP"] == 1
        assert "MINIMAL_INTERMEDIATE" not in job["env"]
        cache = next(step for step in job["steps"] if step.get("name") == "Setup ccache")
        assert cache["with"]["max-size"] == "512M"
        assert cache["with"]["append-timestamp"] is False


def test_repeated_generation_intervals(tmp_path):
    def stage(start, end):
        return {
            "generate": {
                "start": start,
                "end": end,
                "time_s": end - start,
                "passes": [{"generate_passes": {"start": start, "end": end, "time_s": end - start}}],
            }
        }

    metrics = [stage(10, 20), {"build": {"start": 20, "end": 100, "time_s": 80}}, stage(100, 105)]
    settings = tmp_path / "settings.yml"
    settings.write_text(yaml.safe_dump({"metrics": metrics}))
    for suffix in ["csv", "mermaid"]:
        output = tmp_path / f"times.{suffix}"
        with patch(
            "sys.argv", ["writer", "--yaml", str(settings), "--output", str(output), "--pass-times", "--sum-level", "2"]
        ):
            times_main()
        if suffix == "csv":
            rows = pd.read_csv(output)
            rows = rows[rows["pass"] == "generate_passes"]
            assert list(rows["time_s"]) == [10, 5]
            assert list(rows["start"]) == [10, 100]
        else:
            text = output.read_text()
            assert "generate_passes : 10000, 20000" in text
            assert "generate_passes : 100000, 105000" in text
            assert "generate_passes : 10000, 105000" not in text


def test_reduced_install_has_headers_and_archiver_alias(tmp_path):
    with patch.object(llvm.utils, "make") as make:
        llvm.build_llvm(
            tmp_path,
            tmp_path / "build",
            skip_configure=True,
            install=True,
            reduced=True,
            target=None,
            install_dir=tmp_path / "install",
            cmake_options={"CMAKE_INSTALL_DO_STRIP": True},
        )
    targets = make.call_args.kwargs["target"]
    assert "install-clang-resource-headers" in targets
    assert "install-llvm-ranlib-stripped" in targets
    assert "install-clang-stripped" in targets


def test_pattern_worker_budget_reaches_writer(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from seal5 import pass_list

    for name in ("models", "patches", "temp"):
        (tmp_path / name).mkdir()
    (tmp_path / "models/Model.seal5model").touch()
    settings = SimpleNamespace(
        models_dir=tmp_path / "models", patches_dir=tmp_path / "patches", temp_dir=tmp_path / "temp"
    )
    commands = []
    monkeypatch.setenv("SEAL5_PATTERN_THREADS", "4")
    monkeypatch.setattr(pass_list.utils, "python", lambda *args, **kwargs: commands.append(args))
    monkeypatch.setattr(pass_list, "read_metrics", lambda *args: {})
    pass_list.convert_behav_to_tablegen("Model", settings=settings, parallel=True)
    args = commands[0]
    assert args[args.index("--parallel") + 1] == "4"


def test_manual_cold_build_skips_cache_action_and_disables_caching():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / ".github/workflows/demo.yml").read_text(), Loader=yaml.BaseLoader)
    option = workflow["on"]["workflow_dispatch"]["inputs"]["cold_build"]
    assert option["type"] == "boolean"
    assert option["default"] == "false"
    job = workflow["jobs"]["demo"]
    assert job["env"]["CCACHE"] == "${{ inputs.cold_build && '0' || matrix.ccache }}"
    assert job["env"]["BUILD_CACHE"] == "${{ inputs.cold_build && '0' || github.event.inputs.build_cache }}"
    steps = {step.get("name"): step for step in job["steps"]}
    for name in ("Setup ccache", "Install build caching deps", "Run the demo (again)"):
        assert "!inputs.cold_build" in steps[name]["if"]
    for name in ("Run the demo", "Run the demo (again)"):
        assert "CCACHE=" not in steps[name]["run"]
        assert "BUILD_CACHE=" not in steps[name]["run"]


def test_manual_ci_monitor_options():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/demo.yml").read_text())
    steps = {step.get("name"): step for step in workflow["jobs"]["demo"]["steps"]}
    for name in ("Run the demo", "Run the demo (again)"):
        command = steps[name]["run"]
        for option in (
            "--display compact",
            "--interval 60",
            "--progress-interval 60",
            "--build-progress",
            "--stage-progress",
            "--disk-path /tmp",
        ):
            assert option in command


def test_manual_ci_cache_monitor_disabled_for_cold_build():
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/demo.yml").read_text()
    commands = [line for line in workflow.splitlines() if "python3 scripts/monitor_demo.py --display" in line]
    assert len(commands) == 2
    for command in commands:
        assert "--cache-stats ${{ inputs.cold_build && 'off' || 'sccache' }}" in command
        assert "--interval 60" in command
