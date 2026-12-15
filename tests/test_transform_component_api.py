# SPDX-License-Identifier: Apache-2.0
"""Shared API coverage for the standalone transforms."""

import importlib
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from seal5.api import Seal5Transform

COMPONENTS = [
    ("annotate_opcodes.annotate", "AnnotateOpcodes"),
    ("check_pattern_support.check", "CheckPatternSupport"),
    ("collect_immediate_operands.collect", "CollectImmediateOperands"),
    ("collect_operand_types.collect", "CollectOperandTypes"),
    ("collect_raises.collect", "CollectRaises"),
    ("collect_register_operands.collect", "CollectRegisterOperands"),
    ("converter", "Converter"),
    ("detect_calls.collect", "DetectCalls"),
    ("detect_imm_leafs.collect", "DetectImmLeafs"),
    ("detect_inouts.collect", "DetectInouts"),
    ("detect_loops.collect", "DetectLoops"),
    ("detect_registers.detect", "DetectRegisters"),
    ("detect_side_effects.collect", "DetectSideEffects"),
    ("drop_unused.optimizer", "DropUnused"),
    ("eliminate_mod_rfs.transform", "EliminateModRFS"),
    ("eliminate_rd_cmp_zero.transform", "EliminateRdCmpZero"),
    ("explicit_truncations.transform", "ExplicitTruncations"),
    ("filter_model.filter", "FilterModel"),
    ("gen_auto_intrisics.transform", "GenAutoIntrinsics"),
    ("handle_auto_unroll_operands.transform", "HandleAutoUnrollOperands"),
    ("inline_functions.optimizer", "InlineFunctions"),
    ("optimize_instructions.optimizer", "OptimizeInstructions"),
    ("pattern_normalization", "PatternNormalization"),
    ("process_settings.transform", "ProcessSettings"),
    ("simplify_trivial_slices.transform", "SimplifyTrivialSlices"),
    ("unroll_loops.transform", "UnrollLoops"),
]


@pytest.mark.parametrize(("name", "class_name"), COMPONENTS)
def test_entry_points_share_parser_and_runner(name, class_name):
    module = importlib.import_module("seal5.transform." + name)
    cls = getattr(module, class_name)
    assert issubclass(cls, Seal5Transform)
    assert isinstance(cls(), Seal5Transform)
    if "." in name:
        package = importlib.import_module("seal5.transform." + name.split(".")[0])
        assert getattr(package, class_name) is cls
    argv = ["input.seal5model", "-o", "output.seal5model"]
    expected = vars(module.get_parser().parse_args(argv))
    sentinel = object()
    with patch.object(cls, "run", return_value=sentinel) as runner:
        assert cls.main(argv) is sentinel
        assert vars(runner.call_args.args[0]) == expected
        assert module.main(argv) is sentinel
        assert vars(runner.call_args.args[0]) == expected
        cls(argv)
        assert vars(runner.call_args.args[0]) == expected
        with patch.object(sys, "argv", ["program", *argv]):
            assert module.main() is sentinel
            assert sys.argv == ["program", *argv]
            assert vars(runner.call_args.args[0]) == expected
    assert argv == ["input.seal5model", "-o", "output.seal5model"]


@pytest.mark.parametrize(("name", "class_name"), COMPONENTS)
def test_cli_help_and_invalid_arguments(name, class_name):
    module = importlib.import_module("seal5.transform." + name)
    cls = getattr(module, class_name)
    with pytest.raises(SystemExit) as exc:
        cls.main([])
    assert exc.value.code == 2
    result = subprocess.run(
        [sys.executable, "-m", "seal5.transform." + name, "--help"],
        text=True,
        capture_output=True,
        check=True,
    )
    assert "usage:" in result.stdout


def test_transform_specific_options_and_validation():
    from seal5.transform.collect_register_operands.collect import CollectRegisterOperands
    from seal5.transform.converter import Converter
    from seal5.transform.eliminate_rd_cmp_zero.transform import EliminateRdCmpZero
    from seal5.transform.pattern_normalization import PatternNormalization

    args = CollectRegisterOperands.get_parser().parse_args(
        ["input", "--register-pairs", '{"lo": "hi"}', "--compat", "--metrics", "metrics.csv"]
    )
    assert args.register_pairs == {"lo": "hi"} and args.compat and args.metrics == "metrics.csv"
    assert Converter.get_parser().parse_args(["input", "--prefix", "FOO"]).prefix == "FOO"
    assert EliminateRdCmpZero.get_parser().parse_args(
        ["input", "--destination-names", "rd", "dst"]
    ).destination_names == ["rd", "dst"]
    with pytest.raises(SystemExit):
        PatternNormalization.get_parser().parse_args(["input"])
    with pytest.raises(SystemExit):
        Converter.get_parser().parse_args(["input", "--log", "verbose"])


def test_converter_normalization_and_metrics_match_cli(tmp_path, capsys):
    from seal5.transform.converter import Converter
    from seal5.transform.detect_calls.collect import DetectCalls
    from seal5.transform.pattern_normalization import PatternNormalization

    fixture = Path(__file__).parent / "fixtures" / "pattern_normalization.core_desc"
    subprocess.run(
        [sys.executable, "-m", "seal5.frontends.coredsl", str(fixture), "-o", str(tmp_path), "--log", "warning"],
        check=True,
    )
    source = tmp_path / "pattern_normalization.m2isarmodel"
    cli, direct = tmp_path / "cli.seal5model", tmp_path / "direct.seal5model"
    subprocess.run(
        [sys.executable, "-m", "seal5.transform.converter", str(source), "-o", str(cli), "--log", "warning"],
        check=True,
    )
    Converter.main([str(source), "-o", str(direct), "--log", "warning"])
    assert cli.read_bytes() == direct.read_bytes()

    cli_metrics, direct_metrics = tmp_path / "cli.csv", tmp_path / "direct.csv"
    subprocess.run(
        [sys.executable, "-m", "seal5.transform.detect_calls.collect", str(cli), "--metrics", str(cli_metrics)],
        check=True,
    )
    DetectCalls.main([str(direct), "--metrics", str(direct_metrics)])
    assert cli.read_bytes() == direct.read_bytes()
    assert cli_metrics.read_text() == direct_metrics.read_text()

    cli_normal, direct_normal = tmp_path / "cli-normal.seal5model", tmp_path / "direct-normal.seal5model"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "seal5.transform.pattern_normalization",
            str(cli),
            "-o",
            str(cli_normal),
            "--normalize-subscripts",
            "--detect-branches",
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    PatternNormalization.main([str(direct), "-o", str(direct_normal), "--normalize-subscripts", "--detect-branches"])
    assert result.stdout.splitlines()[-1] == capsys.readouterr().out.splitlines()[-1]
    assert cli_normal.read_bytes() == direct_normal.read_bytes()
