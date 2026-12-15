# SPDX-License-Identifier: Apache-2.0
"""CoreDSL frontend CLI and in-process entry point tests."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from seal5.api import Seal5Frontend
from seal5.frontends.coredsl import CoreDSLFrontend

FIXTURE = Path(__file__).parent / "fixtures" / "pattern_normalization.core_desc"


def test_frontend_cli_python_and_repeated_calls(tmp_path):
    from seal5.model_utils import load_model

    cli, direct, repeated = (tmp_path / name for name in ("cli", "direct", "repeated"))
    subprocess.run(
        [sys.executable, "-m", "seal5.frontends.coredsl", str(FIXTURE), "-o", str(cli), "--log", "warning"],
        check=True,
    )
    args = [str(FIXTURE), "-o", str(direct), "--log", "warning"]
    assert isinstance(CoreDSLFrontend(), Seal5Frontend)
    CoreDSLFrontend.main(args)
    CoreDSLFrontend.run(CoreDSLFrontend.get_parser().parse_args([str(FIXTURE), "-o", str(repeated)]))
    models = [load_model(path / (FIXTURE.stem + ".m2isarmodel"), compat=True) for path in (cli, direct, repeated)]
    assert [list(model.sets) for model in models] == [list(models[0].sets)] * 3
    assert [list(next(iter(model.sets.values())).instructions) for model in models] == [
        list(next(iter(models[0].sets.values())).instructions)
    ] * 3
    assert (cli / (FIXTURE.stem + ".m2isarmodel")).read_bytes() == (
        direct / (FIXTURE.stem + ".m2isarmodel")
    ).read_bytes()
    assert (direct / (FIXTURE.stem + ".m2isarmodel")).read_bytes() == (
        repeated / (FIXTURE.stem + ".m2isarmodel")
    ).read_bytes()


def test_frontend_restores_upstream_after_failure(tmp_path):
    from m2isar.frontends.coredsl2_set import parser
    from m2isar.frontends.coredsl2 import importer
    from m2isar.transforms.infer_types import transform as inference
    from m2isar.metamodel.code_info import CodeInfoBase, LineInfoFactory

    before = (
        parser.make_parser,
        parser.ArchitectureModelBuilder,
        parser.BehaviorModelBuilder,
        importer.make_parser,
        inference.InferTypesMutator,
        CodeInfoBase.database,
        CodeInfoBase._CodeInfoBase__id_counter,
        LineInfoFactory.tracker,
    )
    with patch.object(parser, "_parse_model", side_effect=ValueError("test")):
        with pytest.raises(ValueError, match="test"):
            CoreDSLFrontend.main([str(FIXTURE), "-o", str(tmp_path)])
    after = (
        parser.make_parser,
        parser.ArchitectureModelBuilder,
        parser.BehaviorModelBuilder,
        importer.make_parser,
        inference.InferTypesMutator,
        CodeInfoBase.database,
        CodeInfoBase._CodeInfoBase__id_counter,
        LineInfoFactory.tracker,
    )
    assert after == before


def test_frontend_serializes_concurrent_calls(tmp_path):
    def invoke(index):
        CoreDSLFrontend.main([str(FIXTURE), "-o", str(tmp_path / str(index)), "--log", "warning"])
        return (tmp_path / str(index) / (FIXTURE.stem + ".m2isarmodel")).is_file()

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert all(executor.map(invoke, range(2)))
