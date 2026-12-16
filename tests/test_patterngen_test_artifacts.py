# SPDX-License-Identifier: Apache-2.0
"""Generated helpers must be deployed but never passed directly to llvm-lit."""

from pathlib import Path

import pytest
import yaml

from seal5.backends.patterngen.writer import generated_test_artifact
from seal5.testgen_utils import collect_generated_test_files


@pytest.mark.parametrize("extension_scope", [False, True])
def test_helpers_are_deployed_without_becoming_lit_entries(tmp_path, extension_scope):
    names = [
        "SEAL5_CV_AVG_H.test-cg.ll",
        "SEAL5_CV_AVG_H.test-cg-packed.py",
        "SEAL5_CV_CMPLT_H.test-cg-compare.py",
        "SEAL5_CV_AVG_H.test-cg-average.py",
        "FUTURE.test-cg-helper.py",
    ]
    artifacts = []
    for name in names:
        source = tmp_path / name
        source.write_text("; RUN: true\n" if source.suffix == ".ll" else "# helper\n")
        artifact = generated_test_artifact(source).to_dict()
        artifacts.append(artifact)
        # Helpers remain ordinary file artifacts with valid deployment sources.
        assert Path(artifact["src_path"]).read_text() == source.read_text()
        assert artifact["dest_path"].endswith("/" + name)
    index = {
        "artifacts": [] if extension_scope else artifacts,
        "extensions": [{"artifacts": artifacts}] if extension_scope else [],
    }
    index_file = tmp_path / "index.yml"
    index_file.write_text(yaml.safe_dump(index))
    assert collect_generated_test_files(index_file) == ["CodeGen/RISCV/seal5/generated/SEAL5_CV_AVG_H.test-cg.ll"]
    assert len(artifacts) == len(names)
