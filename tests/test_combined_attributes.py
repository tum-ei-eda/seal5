# SPDX-License-Identifier: Apache-2.0
"""Attribute tests follow the configured ISA names, widths and membership graph."""
import subprocess
import sys
from types import SimpleNamespace

from seal5.backends.riscv_features.writer import gen_riscv_features_str
from seal5.model_utils import load_model
from seal5.settings import ExtensionsSettings, RISCVSettings


def test_nested_combination_checks_members_independently():
    def extension(arch, version="1.0", **kwargs):
        settings = ExtensionsSettings(arch=arch, version=version, **kwargs)
        return SimpleNamespace(settings=settings)

    sets = {
        "Parent": extension("xzgroup", requires=["Inner", "First"]),
        "Inner": extension("xinner", requires=["Second"]),
        "First": extension("xalpha", "2.1", riscv=RISCVSettings(xlen=64)),
        "Second": extension("xbeta", riscv=RISCVSettings(xlen=64)),
    }
    _, files = gen_riscv_features_str("Parent", sets["Parent"].settings, None, sets, True)
    test = files["xzgroup.test-attrs.ll"]
    assert "-mtriple=riscv64 -mattr=+xzgroup" in test
    assert 'ATTR-0: .attribute 5, "rv64i2p1_xalpha2p1_xbeta1p0_xinner1p0_xzgroup1p0"' in test
    assert 'ATTR-1: .attribute 5, "rv64i2p1_xbeta1p0_xinner1p0"' in test
    assert 'ATTR-2: .attribute 5, "rv64i2p1_xalpha2p1"' in test


def test_combines_survives_frontend_and_conversion(tmp_path):
    source = tmp_path / "Group.core_desc"
    source.write_text("InstructionSet A {}\nInstructionSet B {}\nInstructionSet AB combines A, B;\n")
    subprocess.run([sys.executable, "-m", "seal5.frontends.coredsl", str(source), "-o", str(tmp_path)], check=True)
    converted = tmp_path / "Group.seal5model"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "seal5.transform.converter",
            str(source.with_suffix(".m2isarmodel")),
            "-o",
            str(converted),
        ],
        check=True,
    )
    group = load_model(converted).sets["AB"]
    assert group.combines == group.extension == ["A", "B"]
