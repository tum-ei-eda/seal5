# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Remove (rd != 0) checks from M2-ISA-R/Seal5 metamodel."""

import argparse
import logging
import pathlib

from seal5.model_utils import load_model, dump_model

from .visitor import EliminateRdCmpZeroVisitor

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.eliminate_rd_cmp_zero")


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    add_log_argument(parser)
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--compat", action="store_true")
    parser.add_argument("--destination-names", nargs="+", default=["rd"])
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    model_obj = load_model(top_level, compat=args.compat)

    for _, set_def in model_obj.sets.items():
        logger.debug("eliminating rd != 0 for set %s", set_def.name)
        visitor = EliminateRdCmpZeroVisitor(args.destination_names)
        for _, instr_def in set_def.instructions.items():
            logger.debug("eliminating rd != 0 for instr %s", instr_def.name)
            visitor.generate(instr_def.operation, None)

    dump_model(model_obj, out_path, compat=args.compat)


class EliminateRdCmpZero(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return EliminateRdCmpZero.main(argv)


if __name__ == "__main__":
    main()
