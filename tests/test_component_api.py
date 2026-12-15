# SPDX-License-Identifier: Apache-2.0
"""Tests for the incremental component API and pass dispatch."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from seal5.api import Seal5Backend, Seal5Frontend, Seal5Transform
from seal5.pass_list import _run_transform
from seal5.passes import PassScope, PassStatus, PassType, Seal5Pass
from seal5.settings import PassesSettings, Seal5Settings
from seal5.transform.infer_types import InferTypes


def test_interfaces_are_abstract():
    for interface in (Seal5Frontend, Seal5Transform, Seal5Backend):
        with pytest.raises(TypeError):
            interface()
    assert isinstance(InferTypes(), Seal5Transform)


def test_inference_parser_and_legacy_entry_point():
    argv = ["input.seal5model", "--compat", "--log", "debug", "-o", "output.m2isarmodel"]
    with patch.object(InferTypes, "run") as run:
        InferTypes.main(argv)
        first = run.call_args.args[0]
        InferTypes(argv)
        assert vars(run.call_args.args[0]) == vars(first)
    assert first.compat and first.log == "debug" and first.output == "output.m2isarmodel"


def test_dispatch_preserves_args_and_subprocess_options(tmp_path):
    path = tmp_path / "input.seal5model"
    env = {"CUSTOM": "value"}
    with patch("seal5.transform.infer_types.transform.main") as main:
        _run_transform("seal5.transform.infer_types.transform", [path, "--compat"], use_subprocess=False,
                       env=env, verbose=False)
    main.assert_called_once_with([str(path), "--compat"])
    with patch("seal5.pass_list.utils.python") as python:
        _run_transform("seal5.transform.infer_types.transform", [path, "--compat"], use_subprocess=True,
                       env=env, verbose=True)
    assert python.call_args.args == ("-m", "seal5.transform.infer_types.transform", path, "--compat")
    assert python.call_args.kwargs["env"] is env
    assert python.call_args.kwargs["live"] is True


def test_global_pass_settings_override_and_skip():
    calls = []

    def handler(_model, *, settings, value):
        calls.append(value)

    settings = Seal5Settings(passes=PassesSettings(skip=[], only=[], overrides={"example": {"value": 2}}))
    pass_ = Seal5Pass("example", PassType.GENERATE, PassScope.GLOBAL, handler, options={"value": 1})
    pass_.run([], settings=settings)
    assert calls == [2]
    settings.passes.skip = ["example"]
    skipped = Seal5Pass("example", PassType.GENERATE, PassScope.GLOBAL, handler, options={"value": 1})
    skipped.run([], settings=settings)
    assert skipped.status == PassStatus.SKIPPED
    assert calls == [2]


def test_inference_cli_and_python_generate_same_model(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "pattern_normalization.core_desc"
    subprocess.run(
        [sys.executable, "-m", "seal5.frontends.coredsl", str(fixture), "-o", str(tmp_path), "--log", "warning"],
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "seal5.transform.converter", str(tmp_path / "pattern_normalization.m2isarmodel"),
         "--log", "warning"],
        check=True,
    )
    source = tmp_path / "pattern_normalization.seal5model"
    cli = tmp_path / "cli.seal5model"
    direct = tmp_path / "direct.seal5model"
    subprocess.run(
        [sys.executable, "-m", "seal5.transform.infer_types.transform", str(source), "-o", str(cli),
         "--log", "warning"],
        check=True,
    )
    InferTypes.main([str(source), "-o", str(direct), "--log", "warning"])
    assert cli.read_bytes() == direct.read_bytes()
