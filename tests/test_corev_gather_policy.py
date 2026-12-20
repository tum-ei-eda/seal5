# SPDX-License-Identifier: Apache-2.0
"""Keep the experimental CORE-V policies opt-in and their inputs reproducible."""

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("value", ["[]", "null", '{"A": true}', '{"A": -1}', '{"A": 1.5}'])
def test_invalid_instruction_priority_is_rejected_before_loading_model(value):
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "seal5.backends.patterngen.writer",
            "unused.seal5model",
            "--instruction-priority-bonus",
            value,
        ],
        capture_output=True,
        text=True,
    )
    assert p.returncode == 2
    assert "nonnegative integer values" in p.stderr


def test_priority_bonus_forwarded_without_global_boost(tmp_path, monkeypatch):
    from seal5 import pass_list

    settings = SimpleNamespace(models_dir=tmp_path, temp_dir=tmp_path)
    (tmp_path / "Test.seal5model").touch()
    commands = []
    monkeypatch.setattr(pass_list.utils, "python", lambda *args, **kw: commands.append(args))
    monkeypatch.setattr(pass_list, "read_metrics", lambda _: {})
    bonus = {"EXTRACT": 1}
    pass_list.convert_behav_to_tablegen("Test", settings=settings, instruction_priority_bonus=bonus)
    command = commands[0]
    assert json.loads(command[command.index("--instruction-priority-bonus") + 1]) == bonus
    assert "--added-complexity" not in command


def test_baseline_and_experimental_defaults():
    cfg = ROOT / "examples/corev/cfg"
    shared = yaml.safe_load((cfg / "corev.yml").read_text())
    assert shared["passes"]["overrides"]["behav_to_pat"]["added_complexity"] == 0
    overlay = yaml.safe_load((cfg / "llvm22.yml").read_text())
    assert set(overlay["passes"]["overrides"]["behav_to_pat"]["instruction_priority_bonus"]) == {
        "SEAL5_CV_EXTRACT_B",
        "SEAL5_CV_EXTRACT_H",
        "SEAL5_CV_EXTRACTU_B",
    }
    entries = {p["name"]: p for p in overlay["patches"]}
    for name in ["corev_packed_byte_extract", "corev_packed_shuffle", "corev_live_insert", "corev_gather_policy"]:
        assert (cfg / entries[name]["file"]).is_file()
    patch = (cfg / entries["corev_gather_policy"]["file"]).read_text()
    assert "cl::init(false)" in patch and "cl::init(0)" in patch
    assert "UseMaskForCond" in patch and "Alignment >= Align(4)" in patch
    # The LLVM21/23 configs must not silently enable LLVM22-only source patches.
    for version in [21, 23]:
        names = {p["name"] for p in yaml.safe_load((cfg / f"llvm{version}.yml").read_text())["patches"]}
        assert not names.intersection(entries)
