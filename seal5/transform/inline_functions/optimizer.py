# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Inline function calls in M2-ISA-R/Seal5 metamodel."""

import argparse
import logging
import pathlib

from m2isar.metamodel import arch

# from seal5.model import Seal5FunctionAttribute
from seal5.model_utils import load_model, dump_model

from .visitor import InlineFunctionsVisitor

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.inline_functions")


class InlineFunctionsContext:
    def __init__(self, functions: "dict[str, arch.Function]"):
        self.functions = functions


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    add_log_argument(parser)
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--compat", action="store_true")
    return parser


def run(args):
    """Main app entrypoint."""

    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)
    # abs_top_level = top_level.resolve()

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    model_obj = load_model(top_level, compat=args.compat)

    for set_name, set_def in model_obj.sets.items():
        logger.debug("inline functions for set %s", set_def.name)
        visitor = InlineFunctionsVisitor()
        context = InlineFunctionsContext(set_def.functions)
        for instr_name, instr_def in set_def.instructions.items():
            logger.debug("inline_functions for instr %s", instr_def.name)
            visitor.generate(instr_def.operation, context)
        # only drop if inline was successful and not used elsewhere -> run drop_unused after this
        # set_def.functions = {
        #     func_name: func_def
        #     for func_name, func_def in set_def.functions.items()
        #     if Seal5FunctionAttribute.INLINE not in func_def.attributes
        # }

    dump_model(model_obj, out_path, compat=args.compat)


class InlineFunctions(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return InlineFunctions.main(argv)


if __name__ == "__main__":
    main()
