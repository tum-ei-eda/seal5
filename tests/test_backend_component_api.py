# SPDX-License-Identifier: Apache-2.0
"""Tests for the standalone backend component API."""

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from m2isar.metamodel import behav

from seal5.api import Seal5Backend

BACKENDS = (
    ("seal5.backends.coredsl2.writer", "CoreDSL2Backend"),
    ("seal5.backends.dot.viewer", "DotViewerBackend"),
    ("seal5.backends.llvmir.writer", "LLVMIRBackend"),
    ("seal5.backends.patterngen.writer", "PatternGenBackend"),
    ("seal5.backends.report.diff.writer", "DiffReportBackend"),
    ("seal5.backends.report.pattern_gen.writer", "PatternGenReportBackend"),
    ("seal5.backends.report.properties.writer", "PropertiesReportBackend"),
    ("seal5.backends.report.status.writer", "StatusReportBackend"),
    ("seal5.backends.report.test_results.writer", "TestResultsReportBackend"),
    ("seal5.backends.report.times.writer", "TimesReportBackend"),
    ("seal5.backends.riscv_disass.writer", "RiscvDisassBackend"),
    ("seal5.backends.riscv_features.writer", "RiscvFeaturesBackend"),
    ("seal5.backends.riscv_field_types.writer", "RiscvFieldTypesBackend"),
    ("seal5.backends.riscv_gisel_legalizer.writer", "RiscvGiselLegalizerBackend"),
    ("seal5.backends.riscv_gnu.writer", "RiscvGnuBackend"),
    ("seal5.backends.riscv_instr_info.writer", "RiscvInstrInfoBackend"),
    ("seal5.backends.riscv_intrinsics.writer", "RiscvIntrinsicsBackend"),
    ("seal5.backends.riscv_isa_info.writer", "RiscvIsaInfoBackend"),
    ("seal5.backends.riscv_legalizer.writer", "RiscvLegalizerBackend"),
    ("seal5.backends.riscv_register_info.writer", "RiscvRegisterInfoBackend"),
    ("seal5.backends.viewer_seal5.viewer", "Seal5ViewerBackend"),
    ("seal5.backends.yaml.writer", "YamlBackend"),
)


@pytest.mark.parametrize(("module_name", "backend_name"), BACKENDS)
def test_standalone_backend_exposes_shared_component_api(module_name, backend_name):
    module = importlib.import_module(module_name)
    backend = getattr(module, backend_name)

    assert issubclass(backend, Seal5Backend)
    assert callable(backend.get_parser)
    assert callable(backend.run)
    assert callable(backend.main)
    assert callable(module.main)
    assert backend.get_parser() is not None


def test_backend_main_uses_explicit_argv_without_mutating_sys_argv():
    module = importlib.import_module("seal5.backends.dot.viewer")
    backend = module.DotViewerBackend
    argv = ["model.seal5model", "--text", "--log", "debug"]
    original_argv = sys.argv[:]

    with patch.object(backend, "run") as run:
        module.main(argv)

    run.assert_called_once()
    args = run.call_args.args[0]
    assert args.top_level == Path("model.seal5model")
    assert args.text is True
    assert args.log == "debug"
    assert sys.argv == original_argv


def test_nonstandard_backend_parser_arguments_are_preserved():
    gnu = importlib.import_module("seal5.backends.riscv_gnu.writer").RiscvGnuBackend
    gnu_args = gnu.get_parser().parse_args(["one.seal5model", "--source", "src", "--output", "patch.diff"])
    assert gnu_args.models == [Path("one.seal5model")]
    assert gnu_args.source == Path("src")
    assert gnu_args.output == Path("patch.diff")

    legalizer = importlib.import_module("seal5.backends.riscv_legalizer.writer").RiscvLegalizerBackend
    legalizer_args = legalizer.get_parser().parse_args(
        ["model.seal5model", "--yaml", "settings.yaml", "--output", "rules.cpp", "--selector", "gisel"]
    )
    assert legalizer_args.log == "warning"
    assert legalizer_args.selector == "gisel"


def test_dot_backend_main_and_direct_run_write_identical_output(tmp_path):
    module = importlib.import_module("seal5.backends.dot.viewer")
    function = SimpleNamespace(
        extern=False,
        ty="i32",
        throws=(),
        attributes={},
        args={},
        operation=behav.Operation([behav.Literal(42)]),
    )
    model = SimpleNamespace(
        sets={
            "Example": SimpleNamespace(
                constants={"ANSWER": SimpleNamespace(value=42)},
                memories={},
                memory_aliases={},
                functions={"answer": function},
                instructions={},
            )
        }
    )
    model_path = tmp_path / "model.seal5model"
    cli_output = tmp_path / "cli.dot"
    direct_output = tmp_path / "direct.dot"

    with patch.object(module, "load_model", return_value=model):
        module.main([str(model_path), "--output", str(cli_output), "--operation", "--log", "warning"])
        args = module.DotViewerBackend.get_parser().parse_args(
            [str(model_path), "--output", str(direct_output), "--operation", "--log", "warning"]
        )
        module.DotViewerBackend.run(args)

    assert cli_output.read_text(encoding="utf-8") == direct_output.read_text(encoding="utf-8")
    assert "Example" in cli_output.read_text(encoding="utf-8")
    assert "42" in cli_output.read_text(encoding="utf-8")


def test_yaml_backend_main_accepts_argv_and_preserves_compat_option():
    module = importlib.import_module("seal5.backends.yaml.writer")
    with patch.object(module.YamlBackend, "run") as run:
        module.main(["model.seal5model", "--output", "extensions.yaml", "--compat"])

    args = run.call_args.args[0]
    assert args.top_level == "model.seal5model"
    assert args.output == "extensions.yaml"
    assert args.compat is True
