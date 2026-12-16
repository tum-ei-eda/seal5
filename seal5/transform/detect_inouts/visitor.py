# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Detect input/output operands through behavioral reads and writes."""

from functools import singledispatchmethod

from m2isar.metamodel import arch, behav
from m2isar.metamodel.utils.ExprVisitor import ExprVisitor

from .utils import IOMode

# pylint: disable=unused-argument


class DetectInoutsVisitor(ExprVisitor):
    """Collect a set of names read and written by the instruction behavior."""

    @singledispatchmethod
    def generate(self, expr: behav.BaseNode, context):
        raise NotImplementedError(
            f"No visit method implemented for type {type(expr).__name__} in {type(self).__name__}"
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
    def _(self, expr: behav.Block, context):
        stmts = []
        for stmt in expr.statements:
            stmt = self.generate(stmt, context)
            if isinstance(stmt, behav.Conditional):
                if (
                    len(stmt.conds) == 1
                    and len(stmt.stmts) == 1
                    and isinstance(stmt.stmts[0], behav.Block)
                    and len(stmt.stmts[0].statements) == 0
                ):
                    continue
            stmts.append(stmt)
        expr.statements = stmts
        return expr

    @generate.register
    def _(self, expr: behav.BinaryOperation, context):
        expr.left = self.generate(expr.left, context)
        expr.right = self.generate(expr.right, context)
        return expr

    @generate.register
    def _(self, expr: behav.SliceOperation, context):
        from seal5.transform.explicit_names import ungroup

        if context.is_write and not all(isinstance(ungroup(bound), behav.Literal) for bound in (expr.left, expr.right)):
            # A variable lane write preserves bits outside the selected lane.
            # Its destination is therefore also an input (e.g. cv.insert).
            context.push(IOMode.READ)
            self.generate(expr.expr, context)
            context.pop()
        expr.expr = self.generate(expr.expr, context)
        context.push(IOMode.READ)
        expr.left = self.generate(expr.left, context)
        context.pop()
        context.push(IOMode.READ)
        expr.right = self.generate(expr.right, context)
        context.pop()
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
    def _(self, expr: behav.Assignment, context):
        context.push(IOMode.WRITE)
        expr.target = self.generate(expr.target, context)
        context.pop()
        context.push(IOMode.READ)
        expr.expr = self.generate(expr.expr, context)
        context.pop()
        return expr

    @generate.register
    def _(self, expr: behav.Conditional, context):
        for i, cond in enumerate(expr.conds):
            context.push(IOMode.READ)
            expr.conds[i] = self.generate(cond, context)
            context.pop()
        for op in expr.stmts:
            self.generate(op, context)
        return expr

    @generate.register
    def _(self, expr: behav.Loop, context):
        context.push(IOMode.READ)
        expr.cond = self.generate(expr.cond, context)
        context.pop()
        expr.stmts = [self.generate(x, context) for x in expr.stmts]
        return expr

    @generate.register
    def _(self, expr: behav.Ternary, context):
        context.push(IOMode.READ)
        expr.cond = self.generate(expr.cond, context)
        expr.then_expr = self.generate(expr.then_expr, context)
        expr.else_expr = self.generate(expr.else_expr, context)
        context.pop()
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
        if context.custom and context.custom.record(expr, context.is_write):
            return expr
        if (
            isinstance(expr.reference, arch.BitFieldDescr)
            and expr.reference.name in getattr(context, "pair_fields", ())
            and not getattr(context, "register_index_depth", 0)
        ):
            return expr
        if context.is_read:
            context.reads.add(expr.reference.name)
        elif context.is_write:
            context.writes.add(expr.reference.name)
        return expr

    @generate.register
    def _(self, expr: behav.IndexedReference, context):
        # A memory destination writes memory, but reads its address registers.
        # Register-bank indices retain the enclosing mode to identify rd/rs.
        if isinstance(expr.reference, arch.Memory) or (
            context.custom and context.custom.record(expr, context.is_write)
        ):
            context.push(IOMode.READ)
            expr.index = self.generate(expr.index, context)
            if expr.right is not None:
                expr.right = self.generate(expr.right, context)
            context.pop()
        else:
            context.register_index_depth = getattr(context, "register_index_depth", 0) + 1
            try:
                expr.index = self.generate(expr.index, context)
            finally:
                context.register_index_depth -= 1
        return expr

    @generate.register
    def _(self, expr: behav.TypeConv, context):
        expr.expr = self.generate(expr.expr, context)
        return expr

    @generate.register
    def _(self, expr: behav.Callable, context):
        expr.args = [self.generate(stmt, context) for stmt in expr.args]
        return expr

    @generate.register
    def _(self, expr: behav.Group, context):
        expr.expr = self.generate(expr.expr, context)
        return expr

    @generate.register
    def _(self, expr: behav.ProcedureCall, context):
        from seal5.transform.detect_branches import BranchIntrinsic

        context.push(IOMode.READ)
        try:
            expr.fn_args = [self.generate(arg, context) for arg in expr.args]
            if isinstance(expr, BranchIntrinsic):
                expr.offset = self.generate(expr.offset, context)
        finally:
            context.pop()
        return expr

    @generate.register
    def _(self, expr: behav.Break, context):
        return expr
