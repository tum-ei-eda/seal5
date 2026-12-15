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

from m2isar.metamodel.attribute_info import RegisterAttribute

from seal5.model_utils import load_model, dump_model

from .track_uses import TrackUsesVisitor

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.drop_unused")


class DropUnusedContext:
    def __init__(self, names: "list[str]"):
        self.names = names
        self.to_keep = set()

    @property
    def to_drop(self):
        return set(name for name in self.names if name not in self.to_keep)

    def track(self, name: str):
        if name in self.names:
            # logger.debug("Tracked use of %s", name)
            self.to_keep.add(name)


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    add_log_argument(parser)
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--compat", action="store_true")
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    model_obj = load_model(top_level, compat=args.compat)

    # preprocess model
    for _, set_def in model_obj.sets.items():
        logger.debug("tracking use of parameters for set %s", set_def.name)
        context = DropUnusedContext(list(set_def.parameters.keys()))
        visitor = TrackUsesVisitor()
        for _, instr_def in set_def.instructions.items():
            logger.debug("tracking use of parameters for instr %s", instr_def.name)
            visitor.generate(instr_def.operation, context)
        if len(context.to_drop) > 0:
            set_def.parameters = {
                const_name: const
                for const_name, const in set_def.parameters.items()
                if const_name not in context.to_drop or const_name == "XLEN"
            }
        temp = ["memories", "memory_aliases", "register_banks", "register_aliases"]
        for kind in temp:
            container = getattr(set_def, kind)
            if kind == "register_banks":
                required_names = {
                    name
                    for name, bank in container.items()
                    if name in {"X", "F", "PC"}
                    or RegisterAttribute.IS_MAIN_REG in getattr(bank, "attributes", {})
                    or RegisterAttribute.IS_FLOAT_REG in getattr(bank, "attributes", {})
                }
                keep_names = [name for name in container.keys() if name in required_names]
                context = DropUnusedContext([name for name in container.keys() if name not in required_names])
            else:
                context = DropUnusedContext(list(container.keys()))
                keep_names = []
            visitor = TrackUsesVisitor()
            for _, instr_def in set_def.instructions.items():
                logger.debug("tracking use of %s for instr %s", kind, instr_def.name)
                visitor.generate(instr_def.operation, context)
            if len(context.to_drop) > 0:
                setattr(
                    set_def,
                    kind,
                    {mem_name: mem for mem_name, mem in container.items() if mem_name not in context.to_drop},
                )
            if kind == "register_banks":
                for name in keep_names:
                    if name not in getattr(set_def, kind):
                        getattr(set_def, kind)[name] = container[name]
        context = DropUnusedContext(list(set_def.functions.keys()))
        visitor = TrackUsesVisitor()
        for _, instr_def in set_def.instructions.items():
            logger.debug("tracking use of functions for instr %s", instr_def.name)
            visitor.generate(instr_def.operation, context)
        if len(context.to_drop) > 0:
            set_def.functions = {
                func_name: func for func_name, func in set_def.functions.items() if func_name not in context.to_drop
            }

    dump_model(model_obj, out_path, compat=args.compat)


class DropUnused(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return DropUnused.main(argv)


if __name__ == "__main__":
    main()
