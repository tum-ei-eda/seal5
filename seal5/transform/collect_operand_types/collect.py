# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Assign operand types inferred from instruction behavior."""

import sys
import argparse
import logging
import pathlib

from seal5.model_utils import load_model, dump_model

from .visitor import CollectOperandTypesVisitor

from seal5.logging import Logger

logger = Logger("transform.collect_operand_types")


class VisitorContext:
    def __init__(self, operands):
        self.operands = operands


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    parser.add_argument("--log", default="info", choices=["critical", "error", "warning", "info", "debug"])
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--skip-failing", action="store_true")
    parser.add_argument("--compat", action="store_true")
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    model_obj = load_model(top_level, compat=args.compat)

    for _, set_def in model_obj.sets.items():
        logger.debug("collecting operand types for set %s", set_def.name)
        visitor_instance = CollectOperandTypesVisitor()
        for _, instr_def in set_def.instructions.items():
            context = VisitorContext(instr_def.operands)
            logger.debug("collecting operand types for instr %s", instr_def.name)
            try:
                visitor_instance.generate(instr_def.operation, context)
            except Exception as ex:
                if args.skip_failing:
                    logger.warning(
                        "Transformation failed for instr %s: %s: %s",
                        instr_def.name,
                        type(ex).__name__,
                        ex,
                        exc_info=True,
                    )
                else:
                    raise
            instr_def.operands = context.operands
            # print("context.raises", context.raises)
            # input("next?")

    dump_model(model_obj, out_path, compat=args.compat)


def main(argv):
    parser = get_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main(sys.argv[1:])
