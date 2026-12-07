# SPDX-License-Identifier: Apache-2.0
"""Signedness-only casts from M2-ISA-R 0.1.7 retain the operand width."""

import pytest
from types import SimpleNamespace

from m2isar.metamodel import behav
from m2isar.metamodel.type_info import PrimitiveType, TypeKind

from examples.normalization.check_llvm23 import check_condition_immediate
from seal5.backends.coredsl2.utils import Seal5CoreDSL2Writer
from seal5.backends.coredsl2.visitor import Seal5CDSLWriterVisitor


def test_current_writer_signedness_only_cast():
    reference = behav.NamedReference(SimpleNamespace(name="constant", ty=PrimitiveType(TypeKind.UINT, 5)))
    cast = behav.TypeConv(TypeKind.INT, None, reference)
    cast.ty = PrimitiveType(TypeKind.INT, 5)
    visitor = Seal5CDSLWriterVisitor()
    writer = Seal5CoreDSL2Writer(visitor)
    visitor.generate(cast, writer)
    check_condition_immediate(f"signed<5> constant; behavior: branch({writer.text});", "constant", 5, True)


@pytest.mark.parametrize("cast", ["(signed)(constant)", "(signed<5>)(constant)", "( signed < 5 > ) ( constant )"])
def test_signed_cast_spellings(cast):
    check_condition_immediate(
        f"signed<5> constant [[is_imm]]; behavior: branch(X[rs1] == ({cast}));", "constant", 5, True
    )


@pytest.mark.parametrize(
    "declaration,condition",
    [
        ("signed<5>", "constant"),
        ("signed<5>", "(unsigned<5>)(constant)"),
        ("signed<5>", "(signed<4>)(constant)"),
        ("signed<5>", "(signed)(other)"),
        ("unsigned<5>", "(signed)(constant)"),
        ("signed<6>", "(signed)(constant)"),
    ],
)
def test_missing_or_changed_signed_type_is_rejected(declaration, condition):
    with pytest.raises(AssertionError):
        check_condition_immediate(f"{declaration} constant; behavior: branch({condition});", "constant", 5, True)


def test_unsigned_immediate_keeps_its_width():
    check_condition_immediate("unsigned<3> limit; behavior: branch(X[rs1] < limit);", "limit", 3, False)
