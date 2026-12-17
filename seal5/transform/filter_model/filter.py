# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Filter instruction sets and instructions according to the Seal5 configuration."""

import re
import sys
import argparse
import logging
import pathlib

from m2isar.metamodel import arch

from seal5.model_utils import load_model, dump_model
from seal5.model import Seal5InstrAttribute, Seal5InstSetAttribute
from seal5.riscv_utils import OPCODE_LOOKUP

from seal5.logging import Logger

logger = Logger("transform.filter_model")


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    parser.add_argument("--keep-sets", type=str, default=None)
    parser.add_argument("--drop-sets", type=str, default=None)
    parser.add_argument("--keep-instructions", type=str, default=None)
    parser.add_argument("--drop-instructions", type=str, default=None)
    parser.add_argument("--keep-aliases", type=str, default=None)
    parser.add_argument("--drop-aliases", type=str, default=None)
    parser.add_argument("--keep-opcodes", type=str, default=None)
    parser.add_argument("--drop-opcodes", type=str, default=None)
    parser.add_argument("--keep-encoding-sizes", type=str, default=None)
    parser.add_argument("--drop-encoding-sizes", type=str, default=None)
    # TODO: filter builtins
    parser.add_argument("--log", default="info", choices=["critical", "error", "warning", "info", "debug"])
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
    model_obj.assembly_alias_filter = (
        args.keep_aliases.split(",") if args.keep_aliases else [],
        args.drop_aliases.split(",") if args.drop_aliases else [],
    )

    # preprocess model
    # print("model", model["sets"]["XCoreVMac"].keys())
    if args.keep_sets:
        keep_sets = args.keep_sets.split(",")
    else:
        keep_sets = []
    if args.drop_sets:
        drop_sets = args.drop_sets.split(",")
    else:
        drop_sets = []
    if args.keep_instructions:
        keep_instructions = args.keep_instructions.split(",")
    else:
        keep_instructions = []
    if args.drop_instructions:
        drop_instructions = args.drop_instructions.split(",")
    else:
        drop_instructions = []

    def opcodes_helper(x):
        try:
            x = int(x, 0)
        except ValueError as exc:
            x = OPCODE_LOOKUP.get(x, None)
            if x is None:
                raise ValueError(
                    f"Opcode lookup by string failed for {x}. Options: {list(OPCODE_LOOKUP.keys())}"
                ) from exc
        assert x >= 0
        assert x < 2**5
        return x

    if args.keep_opcodes:
        keep_opcodes = args.keep_opcodes.split(",")
        keep_opcodes = list(map(opcodes_helper, keep_opcodes))
    else:
        keep_opcodes = []
    if args.drop_opcodes:
        drop_opcodes = args.drop_opcodes.split(",")
        drop_opcodes = list(map(opcodes_helper, drop_opcodes))
    else:
        drop_opcodes = []
    if args.keep_encoding_sizes:
        keep_encoding_sizes = args.keep_encoding_sizes.split(",")
        keep_encoding_sizes = list(map(int, keep_encoding_sizes))
    else:
        keep_encoding_sizes = []
    if args.drop_encoding_sizes:
        drop_encoding_sizes = args.drop_encoding_sizes.split(",")
        drop_encoding_sizes = list(map(int, drop_encoding_sizes))
    else:
        drop_encoding_sizes = []
    # print("keep", keep_instructions)
    # print("drop", drop_instructions)
    # input("456")
    # def check_filter(name, keep, drop):
    #     if drop and keep:
    #         return name not in drop and name in keep
    #     elif keep:
    #         return name in keep
    #     elif drop:
    #         return name not in drop
    #     return True

    def check_filter_regex(name, keep, drop):
        if drop and keep:
            return not any(re.compile(expr).match(name) for expr in drop) and any(
                re.compile(expr).match(name) for expr in keep
            )
        if keep:
            return any(re.compile(expr).match(name) for expr in keep)
        if drop:
            return not any(re.compile(expr).match(name) for expr in drop)
        return True

    def check_encoding_filter(name, enc, keep, drop, keep2, drop2):
        opcode = None
        size = 0
        for e in reversed(enc):
            # print("e", e, dir(e))
            if isinstance(e, arch.BitVal):
                length = e.length
                if size == 0:
                    if length == 7:
                        val = e.value
                        opcode = val >> 2
            elif isinstance(e, arch.BitField):
                length = e.range.length
            else:
                assert False
            size += length
        assert size in [16, 32, 48, 64, 128], f"Invalid size: {size} (Instruction: {name})"
        ret = True
        if drop2 and keep2:
            ret = size not in drop2 and size in keep2
        elif keep2:
            ret = size in keep2
        elif drop2:
            ret = size not in drop2
        if not ret:
            return False
        if opcode is None:  # not found (not a riscv insn?)
            return True
        if drop and keep:
            return opcode not in drop and opcode in keep
        if keep:
            return opcode in keep
        if drop:
            return opcode not in drop
        return True

    def flag_value(attrs, attr):
        for key, value in attrs.items():
            if key == attr or (isinstance(key, str) and key.upper() == attr.name):
                return True, value
        return False, None

    def selected(name, attrs, keep, drop, attr_type, has_keep):
        marked_keep, keep_value = flag_value(attrs, attr_type.KEEP)
        marked_drop, drop_value = flag_value(attrs, attr_type.DROP)
        if marked_keep and marked_drop:
            raise ValueError(f"{name} cannot have both keep and drop attributes")
        for marked, value, attr in (
            (marked_keep, keep_value, attr_type.KEEP),
            (marked_drop, drop_value, attr_type.DROP),
        ):
            if marked and value not in (None, []):
                raise ValueError(f"{name}: {attr.name.lower()} does not take a value")
        if marked_drop:
            return False
        if marked_keep:
            return True
        if has_keep and not keep:
            return False
        return check_filter_regex(name, keep, drop)

    has_keep_sets = any(
        flag_value(getattr(set_def, "attributes", {}), Seal5InstSetAttribute.KEEP)[0]
        for set_def in model_obj.sets.values()
    )
    before = len(model_obj.sets)
    model_obj.sets = {
        set_name: set_def
        for set_name, set_def in model_obj.sets.items()
        if selected(
            set_name, getattr(set_def, "attributes", {}), keep_sets, drop_sets, Seal5InstSetAttribute, has_keep_sets
        )
    }
    after = len(model_obj.sets)
    diff = before - after
    if diff > 0:
        logger.debug("Filtered %d sets", diff)
    has_keep_instructions = any(
        flag_value(instr.attributes, Seal5InstrAttribute.KEEP)[0]
        for set_def in model_obj.sets.values()
        for instr in set_def.instructions.values()
    )
    for set_name, set_def in model_obj.sets.items():
        before = len(set_def.instructions)
        set_def.instructions = {
            key: instr_def
            for key, instr_def in set_def.instructions.items()
            if selected(
                instr_def.name,
                instr_def.attributes,
                keep_instructions,
                drop_instructions,
                Seal5InstrAttribute,
                has_keep_instructions,
            )
            and check_encoding_filter(
                instr_def.name, instr_def.encoding, keep_opcodes, drop_opcodes, keep_encoding_sizes, drop_encoding_sizes
            )
        }
        after = len(set_def.instructions)
        diff = before - after
        if diff > 0:
            logger.debug("Filtered %d instructions for set %s", diff, set_name)

        # for instr_name, instr_def in set_def.instructions.items():
    # Keep nested groups when any reachable member retains instructions.
    retained = {name for name, item in model_obj.sets.items() if item.instructions}
    while True:
        parents = {name for name, item in model_obj.sets.items() if retained.intersection(item.extension)}
        if parents <= retained:
            break
        retained.update(parents)
    for set_def in model_obj.sets.values():
        set_def.extension = [name for name in set_def.extension if name in retained]
        if getattr(set_def, "combines", None):
            set_def.combines = set_def.extension
    model_obj.sets = {name: item for name, item in model_obj.sets.items() if name in retained}

    from seal5.assembly_aliases import resolve_assembly_aliases

    if getattr(model_obj, "settings", None) is not None:
        resolve_assembly_aliases(model_obj)
    dump_model(model_obj, out_path, compat=args.compat)


def main(argv):
    parser = get_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main(sys.argv[1:])
