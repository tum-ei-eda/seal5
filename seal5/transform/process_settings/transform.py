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
from copy import deepcopy

from seal5.settings import Seal5Settings, ExtensionsSettings, RISCVSettings
from seal5.model import Seal5InstSetAttribute
from seal5.assembly_aliases import resolve_assembly_aliases
from seal5.model_utils import load_model, dump_model

from seal5.api import Seal5Transform, add_log_argument
from seal5.logging import Logger

logger = Logger("transform.process_settings")


def settings_from_attributes(set_def):
    attrs = getattr(set_def, "attributes", {})
    values = {}
    for attr, field in (
        (Seal5InstSetAttribute.FEATURE, "feature"),
        (Seal5InstSetAttribute.ARCH, "arch"),
        (Seal5InstSetAttribute.VER, "version"),
        (Seal5InstSetAttribute.VERSION, "version"),
    ):
        if attr in attrs:
            value = attrs[attr]
            if not isinstance(value, str) or not value:
                raise ValueError(f"{set_def.name}: {attr.name.lower()} requires a value")
            if field in values:
                raise ValueError(f"{set_def.name}: specify only one of ver and version")
            values[field] = value
    if Seal5InstSetAttribute.EXPERIMENTAL in attrs:
        value = attrs[Seal5InstSetAttribute.EXPERIMENTAL]
        if value not in (None, "true", "false"):
            raise ValueError(f"{set_def.name}: experimental must be a flag, true, or false")
        values["experimental"] = value != "false"
    return ExtensionsSettings(**values)


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    add_log_argument(parser)
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--yaml", type=str, default=None)
    return parser


def run(args):
    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)

    out_path = (top_level.parent / top_level.stem) if args.output is None else args.output
    model_name = top_level.stem

    model_obj = load_model(top_level, compat=False)

    # load settings
    if args.yaml is None:
        raise RuntimeError("Undefined --yaml not allowed")
    settings = Seal5Settings.from_yaml_file(args.yaml)

    if model_obj.settings is None:
        model_obj.settings = settings
    else:
        model_obj.settings.merge(settings, overwrite=True, inplace=True)

    model_settings = settings.models.get(model_name)
    if model_settings is not None:
        ext_names = set((model_settings.extensions or {}).keys())
        set_names = set(model_obj.sets.keys())
        unknown_exts = ext_names - set_names
        ignore_unknown_sets = False
        if len(unknown_exts) > 0:
            exts_str = ", ".join(unknown_exts)
            known_str = ", ".join(set_names)
            msg = f"Unknown extensions found for model '{model_name}': {exts_str} (vs. {known_str})"
            if ignore_unknown_sets:
                logger.warning(msg)
            else:
                logger.error(msg)
                raise RuntimeError(msg)
    for set_name, set_def in model_obj.sets.items():
        is_group_set = False
        if len(set_def.instructions) == 0:
            assert len(set_def.extension) > 0
            is_group_set = True
        ext_settings = settings_from_attributes(set_def)
        if model_settings is not None:
            yaml_settings = (model_settings.extensions or {}).get(set_name, None)
            if yaml_settings is not None:
                ext_settings.merge(deepcopy(yaml_settings), overwrite=True, inplace=True)
        if ext_settings.feature is None:
            ext_settings.feature = ext_settings.get_feature(set_name)
        if not is_group_set:
            riscv_settings = ext_settings.riscv
            if riscv_settings is None:
                riscv_settings = RISCVSettings(xlen=set_def.xlen)
            if riscv_settings.xlen is None:
                riscv_settings.xlen = set_def.xlen
        if set_def.settings is None:
            set_def.settings = ext_settings  # TODO: decide how to do this properly
        else:
            set_def.settings.merge(ext_settings, overwrite=True, inplace=True)

    resolve_assembly_aliases(model_obj)
    dump_model(model_obj, out_path)


class ProcessSettings(Seal5Transform):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)

    def __init__(self, argv=None):
        if argv is not None:
            self.main(argv)


def main(argv=None):
    return ProcessSettings.main(argv)


if __name__ == "__main__":
    main()
