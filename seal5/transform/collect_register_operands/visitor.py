# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Collect register operands from behavior expressions."""

from functools import singledispatchmethod

from m2isar.metamodel import arch, behav
from m2isar.metamodel.utils.ExprVisitor import ExprVisitor
from seal5 import model
from seal5.custom_registers import is_custom_register
from seal5.register_pairs import is_pair_bank, pair_index_operand

# pylint: disable=unused-argument


class CollectRegisterOperandsVisitor(ExprVisitor):
    """Collect register operands from behavioral expressions."""

    @singledispatchmethod
    def generate(self, expr: behav.BaseNode, context):
        raise NotImplementedError(
            f"No visit method implemented for type " f"{type(expr).__name__} in {type(self).__name__}"
        )

    @generate.register
    def _(self, expr: behav.Operation, context):
        statements = []
        for stmt in expr.statements:
            temp = self.generate(stmt, context)
            if isinstance(temp, list):
                statements.extend(temp)
            else:
                statements.append(temp)

        expr.statements = statements
        return expr

    @generate.register
    def _(self, expr: behav.BinaryOperation, context):
        expr.left = self.generate(expr.left, context)
        expr.right = self.generate(expr.right, context)

        return expr

    @generate.register
    def _(self, expr: behav.SliceOperation, context):
        expr.expr = self.generate(expr.expr, context)
        expr.left = self.generate(expr.left, context)
        expr.right = self.generate(expr.right, context)

        return expr

    @generate.register
    def _(self, expr: behav.ConcatOperation, context):
        expr.left = self.generate(expr.left, context)
        expr.right = self.generate(expr.right, context)

        return expr

    @generate.register
    def _(self, expr: behav.Literal, context):
        return expr

    @generate.register
    def _(self, expr: behav.Tensor, context):
        return expr

    @generate.register
    def _(self, expr: behav.VarDefinition, context):
        return expr

    @generate.register
    def _(self, expr: behav.Break, context):
        return expr

    @generate.register
    def _(self, expr: behav.Assignment, context):
        expr.target = self.generate(expr.target, context)
        expr.expr = self.generate(expr.expr, context)

        return expr

    @generate.register
    def _(self, expr: behav.Conditional, context):
        # print("conditional")
        expr.conds = [self.generate(x, context) for x in expr.conds]
        expr.stmts = [self.generate(x, context) for x in expr.stmts]

        return expr

    @generate.register
    def _(self, expr: behav.Loop, context):
        expr.cond = self.generate(expr.cond, context)
        expr.stmts = [self.generate(x, context) for x in expr.stmts]

        return expr

    @generate.register
    def _(self, expr: behav.Ternary, context):
        expr.cond = self.generate(expr.cond, context)
        expr.then_expr = self.generate(expr.then_expr, context)
        expr.else_expr = self.generate(expr.else_expr, context)

        return expr

    @generate.register
    def _(self, expr: behav.Return, context):
        if expr.expr is not None:
            expr.expr = self.generate(expr.expr, context)

        return expr

    @generate.register
    def _(self, expr: behav.UnaryOperation, context):
        expr.right = self.generate(expr.right, context)

        return expr

    @generate.register
    def _(self, expr: behav.NamedReference, context):
        # if isinstance(expr.reference, arch.BitFieldDescr):
        # raise NotImplementedError
        return expr

    @generate.register
    def _(self, expr: behav.IndexedReference, context):
        if context.custom_registers and is_custom_register(expr.reference):
            # The selector is a value, not an allocatable LLVM register operand.
            expr.index = self.generate(expr.index, context)
            if expr.right is not None:
                expr.right = self.generate(expr.right, context)
            return expr
        # print("indexed_reference", self)
        # print("expr.reference", expr.reference)
        # print("expr.index", expr.index)
        if isinstance(expr.reference, (arch.Memory, arch.RegisterBank)):
            mem_name = expr.reference.name
            mem = expr.reference
            mem_size = mem.ty.element_type.size if hasattr(mem.ty, "element_type") else mem.ty.size
            mem_lanes = 1
            index = expr.index
            offset = 0
            explicit_pair = is_pair_bank(mem)
            if explicit_pair:
                index = pair_index_operand(index)
                if index is None or mem_size != 64:
                    raise ValueError("XP indices must be encoded five-bit register IDs, e.g. XP[rs1]")
                context.register_pairs.add(index.reference.name)
            if isinstance(index, behav.BinaryOperation):  # offset?
                # print("binop!")
                if index.op.value == "+":
                    # print("offset!")
                    if isinstance(index.left, behav.NamedReference):
                        # print("lhs named")
                        if isinstance(index.right, behav.Literal):
                            # print("rhs const")
                            offset = index.right.value
                            index = index.left
                    elif isinstance(index.right, behav.NamedReference):
                        # print("rhs named")
                        if isinstance(index.left, behav.Literal):
                            # print("lhs const")
                            offset = index.left.value
                            index = index.right
            # print("index", index)
            # print("offset", offset)
            if isinstance(index, behav.NamedReference):
                if isinstance(index.reference, arch.BitFieldDescr):
                    op_name = index.reference.name
                    assert op_name in context.operands
                    op = context.operands[op_name]
                    reg_ty_ = model.DataType.U
                    if explicit_pair:
                        reg_class = model.Seal5RegisterClass.GPRPair
                    elif mem_name in ("X", "XW"):
                        if op_name in context.register_pairs:
                            if mem_size != 32 or offset not in (0, 1):
                                raise ValueError("RV32 pairs require X[operand] or X[operand + 1]")
                            reg_class = model.Seal5RegisterClass.GPRPair
                            mem_size = 64
                        elif offset == 0:
                            reg_class = model.Seal5RegisterClass.GPR
                        elif offset == 8:
                            reg_class = model.Seal5RegisterClass.GPRC
                        else:
                            raise NotImplementedError(f"GPR with offset {offset}")
                    elif mem_name == "F":
                        assert offset == 0
                        reg_class = model.Seal5RegisterClass.FPR
                        assert mem_size in [32, 64]
                        reg_ty_ = model.DataType.F if mem_size == 32 else model.DataType.F
                    elif mem_name == "CSR":
                        assert offset == 0
                        reg_class = model.Seal5RegisterClass.CSR
                    else:
                        assert offset == 0  # TODO: write offset to Operand class?
                        reg_class = model.Seal5RegisterClass.UNKNOWN
                    if not isinstance(op, model.Seal5RegOperand):
                        op = model.Seal5RegOperand(op.name, op.ty, op.attributes, op.constraints, reg_class=reg_class)
                    if op_name in context.register_pairs:
                        op.reg_class = reg_class
                        op.attributes[model.Seal5OperandAttribute.REG_CLASS] = reg_class.name
                    reg_ty = model.Seal5Type(reg_ty_, mem_size, mem_lanes)
                    op.reg_ty = reg_ty
                    context.operands[op_name] = op
        # input("1111")
        expr.index = self.generate(expr.index, context)

        return expr

    @generate.register
    def _(self, expr: behav.TypeConv, context):
        expr.expr = self.generate(expr.expr, context)

        return expr

    @generate.register
    def _(self, expr: behav.Callable, context):
        expr.args = [self.generate(arg, context) for arg in expr.args]

        return expr

    @generate.register
    def _(self, expr: behav.Group, context):
        expr.expr = self.generate(expr.expr, context)

        return expr

    @generate.register
    def _(self, expr: behav.ProcedureCall, context):
        expr.fn_args = [self.generate(arg, context) for arg in expr.args]
        return expr
