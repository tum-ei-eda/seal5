# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Identify instructions with procedure calls."""

import argparse
import logging
import pathlib

import pandas as pd

import seal5.model
from seal5.model_utils import load_model, dump_model

from .visitor import DetectCallsVisitor
from seal5.register_pairs import legal_pair_operation, pair_operand_names

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.detect_calls")


class VisitorContext:
    def __init__(self):
        self.has_call = False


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
        logger.debug("collecting calls for set %s", set_def.name)
        for _, instr_def in set_def.instructions.items():
            metrics["n_instructions"] += 1
            context = VisitorContext()
            logger.debug("collecting calls for instr %s", instr_def.name)
            try:
                DetectCallsVisitor().generate(
                    legal_pair_operation(instr_def.operation, pair_operand_names(instr_def)), context
                )
                if context.has_call:
                    if seal5.model.Seal5InstrAttribute.HAS_CALL not in instr_def.attributes:
                        instr_def.attributes[seal5.model.Seal5InstrAttribute.HAS_CALL] = []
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


class DetectCalls(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return DetectCalls.main(argv)


if __name__ == "__main__":
    main()
