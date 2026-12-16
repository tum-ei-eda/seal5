# SPDX-License-Identifier: Apache-2.0
"""Build scheduling without compiling LLVM."""

import argparse
from unittest.mock import patch

import pytest

from seal5.cli.wrapper import add_wrapper_options, handle
from seal5.wrapper import run_seal5_flow


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("rerun", [False, True, "auto"])
@pytest.mark.parametrize("skip_patterns", [False, True])
@pytest.mark.parametrize("defer_build", [False, True])
def test_build_sequence(tmp_path, existing, rerun, skip_patterns, defer_build):
    if existing:
        (tmp_path / "CMakeCache.txt").touch()
    with patch("seal5.wrapper.Seal5Flow") as cls:
        flow = cls.return_value
        flow.repo = None
        flow.settings.get_llvm_build_dir.return_value = tmp_path
        run_seal5_flow(
            [],
            dest=tmp_path,
            reset=False,
            init=False,
            load=False,
            setup=False,
            transform=True,
            generate=True,
            patch=True,
            prepatched=False,
            rerun=rerun,
            build=True,
            test=False,
            install=False,
            deploy=False,
            export=False,
            report=False,
            cleanup=False,
            skip_patterns=skip_patterns,
            defer_build=defer_build,
            minimal_intermediate=False,
        )
        calls = flow.method_calls
        builds = [call for call in calls if call[0] == "build"]
        generates = [call for call in calls if call[0] == "generate"]
        if defer_build:
            assert len(builds) == (1 if skip_patterns else 2)
            # Both definition generation and its patch application precede any build.
            assert calls.index(generates[0]) < calls.index(builds[0])
            patches = [call for call in calls if call[0] == "patch"]
            assert calls.index(patches[1]) < calls.index(builds[0])
            assert builds[0].kwargs["skip_configure"] is existing
            if not skip_patterns:
                assert builds[0].kwargs["target"] == "pattern-gen,llc,opt"
                assert calls.index(builds[0]) < calls.index(generates[1]) < calls.index(builds[-1])
                assert builds[-1].kwargs["skip_configure"] is True
            assert "target" not in builds[-1].kwargs
        else:
            effective_rerun = existing if rerun == "auto" else rerun
            assert len(builds) == (0 if effective_rerun else 2) + (0 if skip_patterns else 2) + 1
            if not effective_rerun:
                assert calls.index(builds[0]) < calls.index(generates[0])
                assert builds[0].kwargs["skip_configure"] is False


@pytest.mark.parametrize("test_only", [False, True])
def test_no_build_requested(tmp_path, test_only):
    with patch("seal5.wrapper.Seal5Flow") as cls:
        flow = cls.return_value
        flow.repo = None
        flow.settings.get_llvm_build_dir.return_value = tmp_path
        run_seal5_flow(
            [],
            dest=tmp_path,
            reset=False,
            init=False,
            load=False,
            setup=False,
            build=False,
            test=False,
            test_only=test_only,
            install=False,
            deploy=False,
            export=False,
            report=False,
            cleanup=False,
            defer_build=True,
        )
        flow.build.assert_not_called()


@pytest.mark.parametrize("flag,expected", [(None, True), ("--defer-build", True), ("--no-defer-build", False)])
def test_cli_build_schedule(flag, expected):
    parser = argparse.ArgumentParser()
    with patch("seal5.cli.wrapper.DEFER_BUILD", True):
        add_wrapper_options(parser)
    args = parser.parse_args(([flag] if flag else []) + ["Example.core_desc"])
    args.dir = "/llvm"
    with patch("seal5.cli.wrapper.run_seal5_flow") as run:
        handle(args)
    assert run.call_args.kwargs["defer_build"] is expected


def test_cli_can_override_environment_default():
    parser = argparse.ArgumentParser()
    with patch("seal5.cli.wrapper.DEFER_BUILD", False):
        add_wrapper_options(parser)
    assert parser.parse_args([]).defer_build is False
    assert parser.parse_args(["--defer-build"]).defer_build is True
