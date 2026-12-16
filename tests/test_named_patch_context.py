# SPDX-License-Identifier: Apache-2.0
"""Named insertions retain blank context lines from earlier generation phases."""

import subprocess

import pytest
import yaml

from seal5.tools.inject_patches import generate_patch


@pytest.mark.parametrize("blank_lines", [0, 1, 2])
def test_named_patch_preserves_trailing_blank_context(tmp_path, blank_lines):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    target = tmp_path / "XCoreVMac.td"
    before = (
        "// XCoreVMac.td - includes - INSERTION_START\n"
        'include "seal5/XCoreVMacInstrInfo.td"\n' + "\n" * blank_lines + "// XCoreVMac.td - includes - INSERTION_END\n"
    )
    target.write_text(before)
    subprocess.run(["git", "-C", str(tmp_path), "add", target.name], check=True)
    index = tmp_path / "index.yml"
    index.write_text(
        yaml.safe_dump(
            {
                "artifacts": [
                    {"dest_path": target.name, "key": "includes", "content": 'include "seal5/XCoreVMacPatterns.td"'}
                ],
                "extensions": [],
            }
        )
    )
    patch = tmp_path / "patterns.patch"
    generate_patch(index, llvm_dir=tmp_path, out_file=patch)
    subprocess.run(["git", "-C", str(tmp_path), "apply", "--index", str(patch)], check=True)
    assert target.read_text() == before.replace(
        "// XCoreVMac.td - includes - INSERTION_END",
        'include "seal5/XCoreVMacPatterns.td"\n// XCoreVMac.td - includes - INSERTION_END',
    )
