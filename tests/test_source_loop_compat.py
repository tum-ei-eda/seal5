# SPDX-License-Identifier: Apache-2.0
"""Source loops must be canonical before Seal5's legacy visitors run."""

from types import SimpleNamespace

import pytest
from m2isar.metamodel import arch, behav
from m2isar.metamodel.type_info import TypeKind

from seal5.transform.converter import normalize_source_loops
from seal5.transform.drop_unused.optimizer import DropUnusedContext
from seal5.transform.drop_unused.track_uses import TrackUsesVisitor


@pytest.mark.parametrize("kind", ["Loop", "WhileLoop", "DoWhileLoop", "ForLoop"])
def test_source_loop_references_survive_conversion(kind):
    if not hasattr(behav, kind):
        pytest.skip("Source loop types require M2-ISA-R 0.1.7")
    names = ["condition", "body", "initializer", "update"]
    refs = {name: behav.NamedReference(arch.Register(name, TypeKind.UINT, 32, {})) for name in names}
    body = behav.Operation([refs["body"]])
    if kind == "Loop":
        loop = behav.Loop(refs["condition"], [body], False)
    elif kind == "WhileLoop":
        loop = behav.WhileLoop(refs["condition"], behav.Block(body.statements))
    elif kind == "DoWhileLoop":
        loop = behav.DoWhileLoop(behav.Block(body.statements), refs["condition"])
    else:
        loop = behav.ForLoop(
            [refs["initializer"]], refs["condition"], [refs["update"]], behav.Block(body.statements)
        )
    instruction = SimpleNamespace(operation=behav.Operation([loop]))
    component = SimpleNamespace(
        functions={}, always_blocks={}, instructions={"test": instruction}, unencoded_instructions={}
    )
    model = SimpleNamespace(cores={}, sets={"test": component})
    assert normalize_source_loops(model) is model
    context = DropUnusedContext(names)
    TrackUsesVisitor().generate(instruction.operation, context)
    assert context.to_keep == (set(names) if kind == "ForLoop" else {"condition", "body"})
