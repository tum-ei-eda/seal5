# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Tranform M2-ISA-R metamodel to Seal5 metamodel."""

import sys
from copy import deepcopy
import argparse
from graphlib import TopologicalSorter
import logging
import pathlib

from m2isar.metamodel import behav
from m2isar.metamodel.code_info import CodeInfoBase
from m2isar.metamodel.utils.expr_preprocessor import process_attributes, process_functions, process_instructions

import seal5.model as seal5_model
from seal5.model_utils import load_model, dump_model

from seal5.logging import Logger

logger = Logger("transform.converter")


def normalize_source_loops(model_obj):
    """Keep Seal5's canonical loop contract across M2-ISA-R versions."""
    if hasattr(behav, "WhileLoop"):
        from m2isar.transforms.desugar_loops import desugar_loops

        desugar_loops(model_obj)
    return model_obj


def convert_attrs(attrs, base):
    # print("convert_attrs", attrs)
    ret = {}
    for attr, attr_val in attrs.items():
        if isinstance(attr, str):
            attr_ = base._member_map_.get(attr.upper())
            if attr_ is not None:
                ret[attr_] = attr_val
            else:
                logger.warning("Unknown attribute: %s", attr)
                ret[attr] = attr_val
        else:
            ret[attr] = attr_val
    return ret


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    parser.add_argument("--log", default="info", choices=["critical", "error", "warning", "info", "debug"])
    parser.add_argument("--prefix", default="", type=str)
    parser.add_argument("--output", "-o", type=str, default=None)
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output

    # load model
    model_obj = normalize_source_loops(load_model(top_level, compat=True))
    sets = model_obj.sets
    assert len(sets) > 0, "No sets found in model"

    groups = {name: item.combines for name, item in sets.items() if getattr(item, "combines", None)}
    for name, members in groups.items():
        missing = set(members) - sets.keys()
        if missing:
            raise ValueError(f"{name} combines unknown instruction sets: {', '.join(sorted(missing))}")
    TopologicalSorter(groups).prepare()

    # preprocess model
    for set_name, set_def in sets.items():
        if getattr(set_def, "unencoded_instructions", {}):
            raise ValueError(
                f"Set {set_name} contains unencoded instructions; allocate encodings before Seal5 conversion"
            )
        logger.info("preprocessing set %s", set_name)
        process_functions(set_def)
        process_instructions(set_def)
        process_attributes(set_def)

    for set_name, set_def in sets.items():
        logger.info("replacing set %s", set_name)
        assembly_targets = {}
        # Constraint extraction removes traps from the compiler behavior. Keep
        # an independent source snapshot for architectural exports of XP views.
        pair_source = None
        if any("is_regpair" in bank.attributes for bank in set_def.register_banks.values()):
            keys = ("parameters", "memories", "memory_aliases", "register_banks", "register_aliases", "functions")
            pair_source = deepcopy({key: getattr(set_def, key) for key in keys})
            pair_operations = deepcopy({enc: instr.operation for enc, instr in set_def.instructions.items()})
        for enc, instr_def in set_def.instructions.items():
            source_name = instr_def.name
            if args.prefix:
                instr_def.name = f"{args.prefix.upper()}{instr_def.name}"
                prefix_ = args.prefix.lower().replace("_", ".")
                instr_def.mnemonic = f"{prefix_}{instr_def.mnemonic}"
            assembly_targets[source_name] = instr_def.name
            set_def.instructions[enc] = seal5_model.Seal5Instruction(
                instr_def.name,
                convert_attrs(instr_def.attributes, base=seal5_model.Seal5InstrAttribute),
                instr_def.encoding,
                instr_def.mnemonic,
                instr_def.assembly,
                instr_def.operation,
                instr_def.function_info,
                [],
                {},
                m2_operands=getattr(instr_def, "operands", {}),
            )
            set_def.instructions[enc].vars = instr_def.vars
            if pair_source is not None:
                set_def.instructions[enc].pair_source_operation = pair_operations[enc]
        for func_name, func_def in set_def.functions.items():
            func_def.attributes = convert_attrs(func_def.attributes, base=seal5_model.Seal5FunctionAttribute)
        sets[set_name] = seal5_model.Seal5InstructionSet(
            set_def.name,
            groups.get(set_name, set_def.extension),
            set_def.parameters,
            set_def.memories,
            set_def.memory_aliases,
            set_def.register_banks,
            set_def.register_aliases,
            set_def.functions,
            set_def.instructions,
            {},
            {},
            {},
            {},
            {},
        )
        sets[set_name].combines = groups.get(set_name, [])
        if pair_source is not None:
            sets[set_name].pair_source_state = pair_source
        sets[set_name].attributes = convert_attrs(
            getattr(set_def, "attributes", {}), base=seal5_model.Seal5InstSetAttribute
        )
        # Retain identities before filtering so aliases can distinguish a typo
        # from a deliberately filtered target and follow conversion prefixes.
        sets[set_name].assembly_targets = assembly_targets
        sets[set_name].assembly_prefix = args.prefix.lower().replace("_", ".")

    new_model_obj = seal5_model.Seal5Model(seal5_model.SEAL5_METAMODEL_VERSION, {}, sets, CodeInfoBase.database)
    dump_model(new_model_obj, out_path)


def main(argv):
    parser = get_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main(sys.argv[1:])
