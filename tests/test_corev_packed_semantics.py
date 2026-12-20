# SPDX-License-Identifier: Apache-2.0
"""Exercise actual vendor descriptions, encoded boundaries and register aliases."""

import json
from pathlib import Path
import re
import subprocess
import sys

from examples.corev.check_packed_semantics import oracle, validate

ROOT = Path(__file__).resolve().parents[1] / "examples/corev/cdsl"


def test_packed_descriptions_against_independent_oracle(tmp_path):
    names = [
        "CV_MIN_SC_H",
        "CV_SRA_SCI_B",
        "CV_OR_SC_B",
        "CV_CPLXMUL_I_DIV4",
        "CV_SUBROTMJ_DIV2",
        "CV_PACKLO_B",
        "CV_EXTRACT",
    ]
    sources = (ROOT / "XCoreVSimd.core_desc").read_text() + (ROOT / "XCoreVBitmanip.core_desc").read_text()
    blocks = []
    for name in names:
        match = re.search(r"(?m)^        " + name + r"(?: \[\[[^\n]*?\]\])* \{.*?(?=^        CV_|\Z)", sources, re.S)
        assert match, name
        # All selected blocks precede another instruction in their source.
        blocks.append(match.group())
    source = tmp_path / "Packed.core_desc"
    source.write_text(
        "InstructionSet Packed { architectural_state { register unsigned<32> X[32]; } instructions {\n"
        + "\n".join(blocks)
        + "\n} }\n"
    )
    parsed = subprocess.run(
        [sys.executable, "-m", "seal5.frontends.coredsl", str(source), "-o", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    result = validate(tmp_path / "Packed.m2isarmodel", names, tmp_path / "semantic.json", quick=True)
    assert not result["failures"], json.dumps(result["failures"], indent=2)
    assert result["cases"] > 1000


def test_complex_and_shift_boundaries():
    # Imaginary multiply adds both cross-products and preserves the low half.
    assert oracle("CV_CPLXMUL_I", 0x00010001, 0x40004000, 0x12345678) == 0x00015678
    # The 32-bit accumulator wraps before the fractional shift.
    assert oracle("CV_CPLXMUL_I_DIV4", 0x80008000, 0x80008000, 0) == 0xC0000000
    assert oracle("CV_SUBROTMJ", 0x00030002, 0x00010005, 0xDEADBEEF) == 0x00030002
    assert oracle("CV_SRL_SCI_B", 0x80808080, 0, 0, imm=63) == 0x01010101
    assert oracle("CV_SRA_SCI_H", 0x80008000, 0, 0, imm=63) == 0xFFFFFFFF
    assert oracle("CV_EXTRACT", 0x80000000, 0, 0, offset=31, length=0) == 0xFFFFFFFF


def test_empty_typed_values():
    from types import SimpleNamespace
    from m2isar.metamodel.type_info import TypeKind
    from examples.corev.check_packed_semantics import cast

    assert cast(-1, SimpleNamespace(size=0, kind=TypeKind.INT)) == 0
    assert cast(255, SimpleNamespace(size=8, kind=TypeKind.INT)) == -1


def test_signed_extract_across_word_boundary():
    # RTL ALU_BEXT first shifts arithmetically, then extends from bmask_a.
    assert oracle("CV_EXTRACT", 0x80000000, 0, 0, offset=1, length=31) == 0xC0000000
    assert oracle("CV_EXTRACT", 0x7FFFFFFF, 0, 0, offset=1, length=31) == 0x3FFFFFFF
    assert oracle("CV_EXTRACT", 0x80000000, 0, 0, offset=31, length=31) == 0xFFFFFFFF
    assert oracle("CV_EXTRACT", 0x80, 0, 0, offset=4, length=3) == 0xFFFFFFF8
