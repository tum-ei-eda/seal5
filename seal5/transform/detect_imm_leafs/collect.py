# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Clean M2-ISA-R/Seal5 metamodel by removing unused constants."""

import argparse
import logging
import pathlib

import pandas as pd

import seal5.model

from seal5.model_utils import load_model, dump_model

from .visitor import DetectImmLeafsVisitor

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.detect_imm_leafs")


class VisitorContext:
    def __init__(self, imm_op_names):
        self.imm_op_names = imm_op_names
        self.imm_leaf_names = set()


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    add_log_argument(parser)
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--metrics", default=None, help="Output metrics to file")
    parser.add_argument("--compat", action="store_true")
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    model_obj = load_model(top_level, compat=args.compat)

    metrics = {
        "n_sets": 0,
        "n_instructions": 0,
        "n_skipped": 0,
        "n_failed": 0,
        "n_success": 0,
        "skipped_instructions": [],
        "failed_instructions": [],
        "success_instructions": [],
    }
    for _, set_def in model_obj.sets.items():
        metrics["n_sets"] += 1
        logger.debug("collecting side effects for set %s", set_def.name)
        for _, instr_def in set_def.instructions.items():
            metrics["n_instructions"] += 1
            imm_op_names = [
                op_name
                for op_name, op_def in instr_def.operands.items()
                if seal5.model.Seal5OperandAttribute.IS_IMM in op_def.attributes
            ]
            context = VisitorContext(imm_op_names)
            logger.debug("detecting imm leafs for instr %s", instr_def.name)
            try:
                DetectImmLeafsVisitor().generate(instr_def.operation, context)
                if len(context.imm_leaf_names) > 0:
                    logger.debug("Found %d imm leafs", len(context.imm_leaf_names))
                for name in context.imm_leaf_names:
                    operand = instr_def.operands.get(name)
                    assert operand is not None
                    operand.attributes[seal5.model.Seal5OperandAttribute.IS_IMM_LEAF] = []
                    instr_def.operands[name] = operand
                metrics["n_success"] += 1
                metrics["success_instructions"].append(instr_def.name)
            except Exception as ex:
                logger.exception(ex)
                metrics["n_failed"] += 1
                metrics["failed_instructions"].append(instr_def.name)

    dump_model(model_obj, out_path, compat=args.compat)
    if args.metrics:
        metrics_file = args.metrics
        metrics_df = pd.DataFrame({key: [val] for key, val in metrics.items()})
        metrics_df.to_csv(metrics_file, index=False)


class DetectImmLeafs(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return DetectImmLeafs.main(argv)


if __name__ == "__main__":
    main()
