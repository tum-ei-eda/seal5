# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Remove (rd != 0) checks from M2-ISA-R/Seal5 metamodel."""

import sys
import argparse
import logging
import pathlib
from copy import deepcopy

from seal5.settings import Seal5Settings, ExtensionsSettings, RISCVSettings
from seal5.assembly_aliases import resolve_assembly_aliases
from seal5.settings_views import ExtensionSettingsView, settings_from_attributes as attribute_values
from seal5.model_utils import load_model, dump_model

from seal5.logging import Logger

logger = Logger("transform.process_settings")


def settings_from_attributes(set_def):
    return ExtensionsSettings(**attribute_values(set_def))


def get_parser():
    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    parser.add_argument("--log", default="info", choices=["critical", "error", "warning", "info", "debug"])
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument("--yaml", type=str, default=None)
    parser.add_argument(
        "--views",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Opt in to read-only extension settings views (remembered across settings passes)",
    )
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

    use_views = getattr(args, "views", None)
    if use_views is None:
        use_views = getattr(model_obj, "extension_settings_views", False)
    model_obj.extension_settings_views = use_views
    model_settings = (settings.models or {}).get(model_name)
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
        if use_views:
            attribute_values(set_def)  # Keep eager validation of malformed annotations.
            set_def.bind_settings_view(model_obj.settings, model_name)
            continue
        if isinstance(set_def.settings, ExtensionSettingsView):
            set_def.settings = set_def.settings.materialize()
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


def main(argv):
    parser = get_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main(sys.argv[1:])
