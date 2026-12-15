# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Clean M2-ISA-R/Seal5 metamodel to .core_desc file."""

import argparse
import logging
import pathlib

import yaml

from seal5.model_utils import load_model
from seal5.model import Seal5InstSetAttribute

from seal5.logging import Logger
from seal5.api import Seal5Backend, add_log_argument

logger = Logger("backends.yaml_writer")

# @dataclass
# class Seal5Settings(YAMLSettings):
#     extensions: Optional[Dict[str, ExtensionsSettings]] = None
# @dataclass
# class ExtensionsSettings(YAMLSettings):
#     feature: Optional[str] = None
#     arch: Optional[str] = None
#     version: Optional[str] = None
#     experimental: Optional[bool] = None
#     vendor: Optional[bool] = None
#     instructions: Optional[List[str]] = None
#     NEW: model
#     # patches


def get_parser():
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
    model_name = top_level.stem
    out_path = pathlib.Path(args.output)

    model_obj = load_model(top_level, compat=args.compat)

    # preprocess model
    # print("model", model)
    data = {"extensions": {}}
    parents = {}
    settings = model_obj.settings
    intrinsics = []
    if settings is not None and settings.intrinsics is not None and settings.intrinsics.intrinsics is not None:
        intrinsics = settings.intrinsics.intrinsics
    # TODO: dump intrinsics?
    for set_name, set_def in model_obj.sets.items():
        # print("set", set_def)
        is_group_set = False
        if len(set_def.instructions) == 0:
            assert len(set_def.extension) > 0
            is_group_set = True
        set_data = {"instructions": []}
        attrs = getattr(set_def, "attributes", {})
        for attr, field in (
            (Seal5InstSetAttribute.FEATURE, "feature"),
            (Seal5InstSetAttribute.ARCH, "arch"),
            (Seal5InstSetAttribute.VER, "version"),
            (Seal5InstSetAttribute.VERSION, "version"),
            (Seal5InstSetAttribute.EXPERIMENTAL, "experimental"),
        ):
            if attr in attrs and set_def.settings is not None:
                set_data[field] = getattr(set_def.settings, field)
        riscv_data = {}
        if is_group_set:
            # set_data["implies"] = set_def.extension
            set_data["requires"] = set_def.extension
            for ext_ in set_def.extension:
                parents[ext_] = set_name
        else:
            riscv_data["xlen"] = set_def.xlen
            set_data["riscv"] = riscv_data
        llvm_imm_types = set()
        for instr in set_def.instructions.values():
            set_data["instructions"].append(instr.name)
            llvm_imm_types.update(instr.llvm_imm_types)
            has_intrinsic = any(
                intrinsic.instr_name.casefold() in [instr.mnemonic.casefold(), instr.name.casefold()]
                for intrinsic in intrinsics
            )
            if has_intrinsic:
                llvm_imm_types.update(instr.llvm_intrin_imm_types)
        enc_sizes = set(instr_def.size for instr_def in set_def.instructions.values())
        set_data["enc_sizes"] = list(enc_sizes)
        set_data["required_imm_types"] = list(llvm_imm_types)
        data["extensions"][set_name] = set_data
    for set_name, set_data in data["extensions"].items():
        parent = parents.get(set_name)
        max_parent = parent
        if max_parent is not None:
            while max_parent in parents:
                max_parent = parents[max_parent]
        set_data["parent"] = parent
        set_data["max_parent"] = max_parent
    data = {"models": {model_name: data}}
    with open(out_path, "w", encoding="utf-8") as f:
        yaml.dump(data, f)


class YamlBackend(Seal5Backend):
    """Write extension metadata using the CLI parser or a parsed namespace."""

    get_parser = staticmethod(get_parser)
    run = staticmethod(run)


def main(argv=None):
    return YamlBackend.main(argv)


if __name__ == "__main__":
    main()
