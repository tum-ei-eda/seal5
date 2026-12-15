# SPDX-License-Identifier: Apache-2.0
"""Stripped LLVM installation options."""

import argparse
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from seal5.cli import install as install_cli
from seal5.flow import Seal5Flow
from seal5.tools import llvm


@pytest.mark.parametrize(
    "strip,reduced,configured_strip,expected",
    [
        (False, False, False, "install"),
        (True, False, False, "install/strip"),
        (False, False, True, "install/strip"),
        (False, True, False, "install-clang"),
        (True, True, False, "install-clang-stripped"),
    ],
)
def test_install_strip_targets(tmp_path, monkeypatch, strip, reduced, configured_strip, expected):
    options = {"CMAKE_INSTALL_DO_STRIP": configured_strip}
    settings = Mock()
    settings.directory = str(tmp_path)
    settings.llvm = SimpleNamespace(
        default_config="release",
        configs={"release": SimpleNamespace(options=options)},
        ccache=None,
        ninja=False,
    )
    settings.metrics = []
    settings.get_llvm_build_dir.return_value = tmp_path / "build"
    flow = Seal5Flow.__new__(Seal5Flow)
    flow.settings = settings
    flow.logger = Mock()
    configure = Mock()
    make = Mock()
    monkeypatch.setattr(llvm.utils, "cmake", configure)
    monkeypatch.setattr(llvm.utils, "make", make)

    flow.install(dest=tmp_path / "install", strip=strip, reduced=reduced)

    target = make.call_args.kwargs["target"]
    if reduced:
        assert expected in target
        assert not any("FileCheck" in item for item in target)
        assert "install-clang-resource-headers" in target
        assert all(
            item.endswith("-stripped") == (strip or configured_strip)
            for item in target
            if item != "install-clang-resource-headers"
        )
    else:
        assert target == expected
    assert options == {"CMAKE_INSTALL_DO_STRIP": configured_strip}
    assert f"-DCMAKE_INSTALL_DO_STRIP={'ON' if configured_strip else 'OFF'}" in configure.call_args.args
    settings.save.assert_called_once()


@pytest.mark.parametrize("strip", [False, True])
def test_install_cli_forwards_strip(monkeypatch, strip):
    parser = argparse.ArgumentParser()
    install_cli.add_install_options(parser)
    args = parser.parse_args(["--strip"] if strip else [])
    args.dir = args.name = None
    args.verbose = False
    flow = Mock()
    monkeypatch.setattr(install_cli, "Seal5Flow", Mock(return_value=flow))

    install_cli.handle(args)

    assert flow.install.call_args.kwargs["strip"] is strip
