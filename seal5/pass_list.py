"""Define Seal5 passes for model transformation and patch generation."""

import os
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from typing import Optional

from seal5 import utils
from seal5.tools import cdsl2llvm
from seal5.logging import Logger
from seal5.index import File, NamedPatch, write_index_yaml
from seal5.passes import Seal5Pass, PassType, PassScope, PassManager, PassResult
from seal5.types import PatchStage
from seal5.settings import Seal5Settings, PatchSettings
from seal5.riscv_utils import build_riscv_mattr, get_riscv_defaults
from seal5.metrics import read_metrics
from seal5.testgen_utils import collect_generated_test_files

logger = Logger("pass_list")


def sanitize_args(args):
    return [str(arg) if isinstance(arg, Path) else arg for arg in args]


def convert_models(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = False,
    use_subprocess: bool = True,  # This breaks if parallel and called without process
    prefix: Optional[str] = None,
    log_level: str = "warning",
    **_kwargs,
):
    assert not inplace
    input_file = settings.models_dir / f"{input_model}.m2isarmodel"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    base = input_file.stem
    metrics = {"foo": "bar"}
    new_name = f"{base}.seal5model"
    logger.info("Converting %s -> %s", name, new_name)
    args = [
        settings.models_dir / name,
        "-o",
        settings.models_dir / new_name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if prefix:
        assert isinstance(prefix, str)
        args.extend(["--prefix", prefix])
    if not use_subprocess:
        from seal5.transform.converter import main as Converter

        args = sanitize_args(args)
        Converter(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.converter",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics=metrics)


def optimize_model(
    input_model,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Optimizing %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.optimize_instructions import OptimizeInstructions

        args = sanitize_args(args)
        OptimizeInstructions(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.optimize_instructions.optimizer",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )


def inline_functions(
    input_model,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Inlining functions for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    # Warning: only functions marked with [[inline]] will be processed
    if not use_subprocess:
        from seal5.transform.inline_functions import InlineFunctions

        args = sanitize_args(args)
        InlineFunctions(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.inline_functions.optimizer",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def infer_types(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Infering types for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.infer_types import InferTypes

        args = sanitize_args(args)
        InferTypes(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.infer_types.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def simplify_trivial_slices(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Simplifying trivial slices for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_simplify_trivial_slices_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.simplify_trivial_slices import SimplifyTrivialSlices

        args = sanitize_args(args)
        SimplifyTrivialSlices(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.simplify_trivial_slices.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def _explicit_names(input_model, settings, enabled, *, memory=False, registers=False):
    """Apply an opt-in pattern-gen access normalization pass."""
    if not enabled:
        return PassResult(metrics={"enabled": False})
    from seal5.model_utils import load_model, dump_model
    from seal5.transform.explicit_names import ExplicitNames

    path = settings.models_dir / f"{input_model}.seal5model"
    model = load_model(path)
    changed = 0
    for set_def in model.sets.values():
        visitor = ExplicitNames(set_def.xlen, memory=memory, registers=registers)
        for instr in set_def.instructions.values():
            instr.operation = visitor.generate(instr.operation)
        changed += visitor.changed
    dump_model(model, path)
    return PassResult(metrics={"enabled": True, "rewritten": changed})


def explicit_memory_names(input_model, settings=None, enabled=False, **_kwargs):
    """Use MEM8/16/32/64/X for byte-addressed native memory accesses."""
    return _explicit_names(input_model, settings, enabled, memory=True)


def explicit_register_names(input_model, settings=None, enabled=False, **_kwargs):
    """Use XW for the low word of an RV64 integer register."""
    return _explicit_names(input_model, settings, enabled, registers=True)


def normalize_subscripts(input_model, settings=None, enabled=False, **_kwargs):
    """Normalize scalar slices and direction-sensitive array accesses."""
    if not enabled:
        return PassResult(metrics={"enabled": False})
    from seal5.model_utils import load_model, dump_model
    from seal5.transform.normalize_subscripts import NormalizeSubscripts

    path = settings.models_dir / f"{input_model}.seal5model"
    model = load_model(path)
    # Honor the same global/model override precedence as the pass manager.
    memory_options = (settings.passes.overrides or {}).get("explicit_memory_names", {})
    model_settings = settings.models.get(input_model)
    if model_settings is not None and model_settings.passes is not None:
        overrides = model_settings.passes.overrides or {}
        memory_options = {**memory_options, **overrides.get("explicit_memory_names", {})}
    memory = memory_options.get("enabled", False)
    changed = 0
    for set_def in model.sets.values():
        visitor = NormalizeSubscripts(set_def.xlen, memory=memory)
        for instr in set_def.instructions.values():
            instr.operation = visitor.generate(instr.operation)
        changed += visitor.changed
    dump_model(model, path)
    return PassResult(metrics={"enabled": True, "rewritten": changed})


def detect_branches(input_model, settings=None, enabled=False, **_kwargs):
    """Lower recognized PC-relative conditional branches to a branch intrinsic."""
    if not enabled:
        return PassResult(metrics={"enabled": False})
    from seal5.model_utils import load_model, dump_model
    from seal5.model import Seal5InstrAttribute, Seal5OperandAttribute
    from seal5.transform.detect_branches import detect_branch

    path = settings.models_dir / f"{input_model}.seal5model"
    model = load_model(path)
    changed = 0
    for set_def in model.sets.values():
        for instr in set_def.instructions.values():
            operation, offset_name = detect_branch(instr.operation, instr.operands)
            if offset_name is not None:
                instr.operation = operation
                instr.operands[offset_name].attributes[Seal5OperandAttribute.IS_BRANCH_OFFS] = []
                instr.attributes[Seal5InstrAttribute.IS_BRANCH] = []
                instr.attributes[Seal5InstrAttribute.IS_TERMINATOR] = []
                changed += 1
    dump_model(model, path)
    return PassResult(metrics={"enabled": True, "rewritten": changed})


def explicit_truncations(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Adding excplicit truncations for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_explicit_truncations_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.explicit_truncations import ExplicitTruncations

        args = sanitize_args(args)
        ExplicitTruncations(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.explicit_truncations.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def process_settings(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Processing settings for %s", name)
    settings.save()
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--yaml",
        settings.settings_file,
    ]
    if not use_subprocess:
        from seal5.transform.process_settings import ProcessSettings

        args = sanitize_args(args)
        ProcessSettings(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.process_settings.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def filter_model(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Filtering %s", name)
    filter_settings = settings.filter
    filter_args = []

    def get_filter_args(settings, suffix):
        ret = []
        keep = list(map(str, settings.keep))
        drop = list(map(str, settings.drop))
        if keep:
            ret += [f"--keep-{suffix}", ",".join(keep)]
        if drop:
            ret += [f"--drop-{suffix}", ",".join(drop)]
        return ret

    filter_sets = filter_settings.sets
    filter_instructions = filter_settings.instructions
    filter_aliases = filter_settings.aliases
    filter_intrinsics = filter_settings.intrinsics
    filter_opcodes = filter_settings.opcodes
    filter_encoding_sizes = filter_settings.encoding_sizes
    # TODO: filter_functions
    filter_args.extend(get_filter_args(filter_sets, "sets"))
    filter_args.extend(get_filter_args(filter_instructions, "instructions"))
    filter_args.extend(get_filter_args(filter_aliases, "aliases"))
    filter_args.extend(get_filter_args(filter_intrinsics, "intrinsics"))
    filter_args.extend(get_filter_args(filter_opcodes, "opcodes"))
    filter_args.extend(get_filter_args(filter_encoding_sizes, "encoding-sizes"))
    args = [
        settings.models_dir / name,
        *filter_args,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.filter_model import FilterModel

        args = sanitize_args(args)
        FilterModel(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.filter_model.filter",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def drop_unused(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Dropping unused for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.drop_unused import DropUnused

        args = sanitize_args(args)
        DropUnused(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.drop_unused.optimizer",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )


def detect_registers(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting registers for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.detect_registers import DetectRegisters

        args = sanitize_args(args)
        DetectRegisters(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_registers.detect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def detect_behavior_constraints(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Collecting constraints for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_collect_raises_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.collect_raises import CollectRaises

        args = sanitize_args(args)
        CollectRaises(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.collect_raises.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def detect_side_effects(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting side effects for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_detect_side_effects_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.detect_side_effects import DetectSideEffects

        args = sanitize_args(args)
        DetectSideEffects(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_side_effects.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def detect_inouts(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    allow_unused_operands: bool = False,
    **_kwargs,
):
    assert inplace
    if not isinstance(allow_unused_operands, bool):
        raise ValueError("allow_unused_operands must be a boolean")
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting inouts for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if allow_unused_operands:
        args.append("--allow-unused-operands")
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_detect_inouts_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.detect_inouts import DetectInouts

        args = sanitize_args(args)
        DetectInouts(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_inouts.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def collect_operand_types(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Collecting operand types for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--skip-failing",
    ]
    if not use_subprocess:
        from seal5.transform.collect_operand_types import CollectOperandTypes

        args = sanitize_args(args)
        CollectOperandTypes(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.collect_operand_types.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )


def collect_register_operands(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    register_pairs: Optional[dict] = None,
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Collecting register operands for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if register_pairs:
        import json

        args.extend(["--register-pairs", json.dumps(register_pairs)])
    model = (settings.models or {}).get(input_model)
    if model:
        for set_name, extension in (model.extensions or {}).items():
            if extension.custom_registers:
                args.extend(["--custom-register-set", set_name])
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_collect_register_operands_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.collect_register_operands import CollectRegisterOperands

        args = sanitize_args(args)
        CollectRegisterOperands(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.collect_register_operands.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def collect_immediate_operands(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Collecting immediate operands for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_collect_immediate_operands_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.collect_immediate_operands import CollectImmediateOperands

        args = sanitize_args(args)
        CollectImmediateOperands(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.collect_immediate_operands.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def eliminate_rd_cmp_zero(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    destination_names=None,
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Eliminating rd == 0 for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if destination_names is not None:
        args.extend(["--destination-names", *destination_names])
    if not use_subprocess:
        from seal5.transform.eliminate_rd_cmp_zero import EliminateRdCmpZero

        args = sanitize_args(args)
        EliminateRdCmpZero(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.eliminate_rd_cmp_zero.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def eliminate_mod_rfs(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Eliminating op MOD RFS for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if not use_subprocess:
        from seal5.transform.eliminate_mod_rfs import EliminateModRFS

        args = sanitize_args(args)
        EliminateModRFS(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.eliminate_mod_rfs.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )


def write_yaml(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    del use_subprocess  # unused
    # if not use_subprocess:
    #     raise NotImplementedError("use_subprocess=False")
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", ".yml")
    logger.info("Writing YAML for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        settings.temp_dir / new_name,
    ]
    utils.python(
        "-m",
        "seal5.backends.yaml.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    new_settings: Seal5Settings = Seal5Settings.from_yaml_file(settings.temp_dir / new_name)
    settings.merge(new_settings, overwrite=False, inplace=True)
    settings.save()
    return PassResult(metrics={})


def write_cdsl(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    split: bool = False,
    compat: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    del use_subprocess  # unused
    gen_metrics_file = True
    # if not use_subprocess:
    #     raise NotImplementedError("use_subprocess=False")
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    if split:
        new_name = name.replace(".seal5model", "")
    else:
        new_name = name.replace(".seal5model", ".core_desc")
    logger.info("Writing CDSL for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        settings.temp_dir / new_name,
    ]
    if split:
        (settings.temp_dir / new_name).mkdir(exist_ok=True)
        args.append("--splitted")
        args.extend(["--parallel", str(utils.worker_count(os.environ.get("SEAL5_CDSL_THREADS", "1")))])
    if compat:
        args.append("--reduced")
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (new_name + "_coredsl2_writer_metrics.csv")
        args.extend(["--metrics", metrics_file])
    utils.python(
        "-m",
        "seal5.backends.coredsl2.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    # args_compat = [
    #     settings.models_dir / name,
    #     "--log",
    #     # "info",
    #     "debug",
    #     "--output",
    #     settings.temp_dir / f"{new_name}_compat",
    #     "--compat",
    # ]
    # if split:
    #     args.append("--splitted")
    # utils.python(
    #     "-m",
    #     "seal5.backends.coredsl2.writer",
    #     *args_compat,
    #     env=env,
    #     print_func=logger.info if verbose else logger.debug,
    #     live=verbose,
    # )
    # return PassResult(metrics={})


# def write_cdsl_splitted(inplace: bool = True):
#     assert inplace
#     # input_files = list(settings.models_dir.glob("*.seal5model"))
#     # assert len(input_files) > 0, "No Seal5 models found!"
#     # for input_file in input_files:
#     #     name = input_file.name
#     #     sub = name.replace(".seal5model", "")
#     for _ in [None]:
#         set_names = list(settings.extensions.keys())
#         # print("set_names", set_names)
#         assert len(set_names) > 0, "No sets found"
#         for set_name in set_names:
#             insn_names = settings.extensions[set_name].instructions
#             if insn_names is None:
#                 logger.warning("Skipping empty set %s", set_name)
#                 continue
#             sub = settings.extensions[set_name].model
#             # TODO: populate model in yaml backend!
#             if sub is None:  # Fallback
#                 sub = set_name
#             input_file = settings.models_dir / f"{sub}.seal5model"
#             assert input_file.is_file(), f"File not found: {input_file}"
#             assert len(insn_names) > 0, f"No instructions found in set: {set_name}"
#             # insn_names = collect_instr_names()
#             (settings.temp_dir / sub / set_name).mkdir(exist_ok=True, parents=True)
#             for insn_name in insn_names:
#                 logger.info("Writing Metamodel for %s/%s/%s", sub, set_name, insn_name)
#                 args = [
#                     input_file,
#                     "--keep-instructions",
#                     insn_name,
#                     "--log",
#                     "debug",
#                     # "info",
#                     "--output",
#                     settings.temp_dir / sub / set_name / f"{insn_name}.seal5model",
#                 ]
#                 utils.python(
#                     "-m",
#                     "seal5.transform.filter_model.filter",
#                     *args,
#                     env=env,
#                     print_func=logger.info if verbose else logger.debug,
#                     live=verbose,
#                 )
#                 logger.info("Writing CDSL for %s/%s", sub, insn_name)
#                 args = [
#                     settings.temp_dir / sub / set_name / f"{insn_name}.seal5model",
#                     "--log",
#                     "debug",
#                     # "info",
#                     "--output",
#                     settings.temp_dir / sub / set_name / f"{insn_name}.core_desc"
#                 ]
#                 utils.python(
#                     "-m",
#                     "seal5.backends.coredsl2.writer",
#                     *args,
#                     env=env,
#                     print_func=logger.info if verbose else logger.debug,
#                     live=verbose,
#                 )
#                 args_compat = [
#                     settings.temp_dir / sub / set_name / f"{insn_name}.seal5model",
#                     "--log",
#                     # "info",
#                     "debug",
#                     "--output",
#                     settings.temp_dir / sub / set_name / f"{insn_name}.core_desc_compat",
#                     "--compat",
#                 ]
#                 utils.python(
#                     "-m",
#                     "seal5.backends.coredsl2.writer",
#                     *args_compat,
#                     env=env,
#                     print_func=logger.info if verbose else logger.debug,
#                     live=verbose,
#                 )
#    return PassResult(metrics={})


def convert_behav_to_llvmir(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = True,
    log_level: str = "warning",
    no_extend: bool = True,
    **_kwargs,
):
    assert split, "TODO"
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    if split:
        new_name = name.replace(".seal5model", "")
    else:
        new_name = name.replace(".seal5model", ".ll")
    logger.info("Writing LLVM-IR for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        settings.temp_dir / new_name,
    ]
    if not no_extend:
        args.append("--coredsl-typing")
    if split:
        (settings.temp_dir / new_name).mkdir(exist_ok=True)
        args.append("--splitted")
        args.extend(["--parallel", str(utils.worker_count(os.environ.get("SEAL5_PATTERN_THREADS", "1")))])
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (new_name + "_llvmir_metrics.csv")
        args.extend(["--metrics", metrics_file])
    utils.python(
        "-m",
        "seal5.backends.llvmir.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def convert_behav_to_tablegen(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = True,
    formats: bool = True,
    patterns: bool = True,
    parallel: bool = False,
    gen_tests: bool = True,
    log_level: str = "warning",
    no_extend: bool = True,
    added_complexity: int = 0,
    instruction_priority_bonus: Optional[dict] = None,
    dag_only_memory: bool = False,
    gisel_max_expansion_nodes: Optional[int] = None,
    gisel_table: bool = False,
    generation_profiles: Optional[list] = None,
    **_kwargs,
):
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = input_file.stem
    (settings.temp_dir / new_name).mkdir(exist_ok=True)
    logger.info("Writing TableGen patterns for %s", name)
    # TODO: move to patches dir!
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        settings.temp_dir / new_name,
    ]
    if not no_extend:
        args.append("--coredsl-typing")
    if split:
        (settings.temp_dir / new_name).mkdir(exist_ok=True)
        args.append("--splitted")
    if dag_only_memory:
        args.append("--dag-only-memory")
    if gisel_max_expansion_nodes is not None:
        args.extend(["--gisel-max-expansion-nodes", str(gisel_max_expansion_nodes)])
    if formats:
        args.append("--formats")
    if patterns:
        args.append("--patterns")
    if gisel_table and patterns:
        args.append("--gisel-table")
    if generation_profiles and patterns:
        args.extend(["--generation-profiles", json.dumps(generation_profiles)])
    if instruction_priority_bonus:
        args.extend(["--instruction-priority-bonus", json.dumps(instruction_priority_bonus)])
    if added_complexity:
        args.extend(["--added-complexity", str(added_complexity)])
    if gen_metrics_file:
        metrics_file = settings.temp_dir / (new_name + "_tblgen_patterns_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = settings.temp_dir / (new_name + "_tblgen_patterns_index.yml")
        args.extend(["--index", index_file])
    if gen_tests:
        args.append("--generate-tests")
    if parallel:
        # Outer model passes remain serialized in CI: this is the instruction pool.
        requested = os.environ.get("SEAL5_PATTERN_THREADS", "auto" if parallel is True else str(parallel))
        num_threads = utils.worker_count(requested)
        args.extend(["--parallel", str(num_threads)])
    if verbose:
        args.append("--verbose")
    utils.python(
        "-m",
        "seal5.backends.patterngen.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_name = f"tblgen_patterns_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_4),
                comment=f"CDSL2LLVM Generated Tablegen Patterns for {input_file.name}",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            _ = collect_generated_test_files(index_file)
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_features_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = False,
    log_level: str = "warning",
    gen_tests: bool = True,
    **_kwargs,
):
    assert not split, "TODO"
    # formats = True
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCVFeatures.td patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)

    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_dir / "riscv_features.patch",
    ]
    if split:
        args.append("--splitted")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_features_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_features_index.yml")
        args.extend(["--index", index_file])
    if gen_tests:
        args.append("--generate-tests")
    utils.python(
        "-m",
        "seal5.backends.riscv_features.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            comment = f"Generated RISCVFeatures.td patch for {input_file.name}"
            if gen_tests:
                comment += " + generated tests"
            patch_name = f"riscv_features_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_2),
                comment=comment,
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_isa_info_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert not split, "TODO"
    if settings:
        llvm_settings = settings.llvm
        if llvm_settings:
            llvm_state = llvm_settings.state
            if llvm_state:
                llvm_version = llvm_state.version  # unused today, but needed very soon
                if llvm_version.major >= 19:
                    return PassResult(metrics={})
    # formats = True
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCVISAInfo.cpp patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)

    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_dir / "riscv_isa_info.patch",
    ]
    if split:
        args.append("--splitted")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_isa_info_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_isa_info_index.yml")
        args.extend(["--index", index_file])
    utils.python(
        "-m",
        "seal5.backends.riscv_isa_info.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_name = f"riscv_isa_info_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_1),
                comment=f"Generated RISCVISAInfo.cpp patch for {input_file.name}",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def handle_auto_unroll_operands(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    # split: bool = False,
    log_level: str = "warning",
    ignore_failing: bool = False,
    use_subprocess: bool = False,
    max_imm_width: int = 5,
    **kwargs,
):
    if type(max_imm_width) is not int or not 0 <= max_imm_width <= 6:
        raise ValueError("max_imm_width must be an integer between 0 and 6 (PatternGen limit)")
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    # new_name = name.replace(".seal5model", "")
    logger.info("Handle auto_unroll operands for %s", name)

    settings.save()
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--max-imm-width",
        str(max_imm_width),
    ]
    if ignore_failing:
        args.append("--ignore-failing")
    if not use_subprocess:
        from seal5.transform.handle_auto_unroll_operands import HandleAutoUnrollOperands

        args = sanitize_args(args)
        HandleAutoUnrollOperands(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.handle_auto_unroll_operands.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def gen_auto_intrinsics(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    # split: bool = False,
    log_level: str = "warning",
    ignore_failing: bool = False,
    use_subprocess: bool = False,
    **kwargs,
):
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    # new_name = name.replace(".seal5model", "")
    logger.info("Generating auto-intrincics for %s", name)

    settings.save()
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        # "--yaml",
        # settings.settings_file,
    ]
    if ignore_failing:
        args.append("--ignore-failing")
    if not use_subprocess:
        from seal5.transform.gen_auto_intrisics import GenAutoIntrinsics

        args = sanitize_args(args)
        GenAutoIntrinsics(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.gen_auto_intrinsics.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics={})


def gen_riscv_intrinsics(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = False,
    log_level: str = "warning",
    ignore_failing: bool = False,
    gen_tests: bool = True,
    **kwargs,
):
    assert not split, "TODO"
    # formats = True
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing intrinsics patches patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)

    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_dir / "riscv_intrinsics_info.patch",
    ]
    if gen_tests:
        args.append("--generate-tests")
    if split:
        args.append("--splitted")
    if ignore_failing:
        args.append("--ignore-failing")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_intrinsics_info_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_intrinsics_index.yml")
        args.extend(["--index", index_file])
    utils.python(
        "-m",
        "seal5.backends.riscv_intrinsics.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_base = f"riscv_intrinsics_target_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_base,
                stage=int(PatchStage.PHASE_1),
                comment=f"Generated RISCV Intrinsics patch for {input_file.name}",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_instr_info_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = True,
    log_level: str = "warning",
    **_kwargs,
):
    # formats = True
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCVInstrInfo.td patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "riscv_instr_info"
    out_path.mkdir(exist_ok=True)

    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_path,
    ]
    if split:
        args.append("--splitted")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_instr_info_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_instr_info_index.yml")
        args.extend(["--index", index_file])
    utils.python(
        "-m",
        "seal5.backends.riscv_instr_info.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_name = f"riscv_instr_info_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_2),
                comment=f"Generated RISCVInstrInfo.td patch for {input_file.name}",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def _scheduling_inputs(settings, scheduling):
    """Resolve configured intrinsics across all models using the instruction writer's matching rules."""
    from dataclasses import replace

    from seal5.custom_registers import effective_intrinsic, register_names
    from seal5.model_utils import load_model

    intrinsics = (settings.intrinsics.intrinsics or []) if scheduling and settings.intrinsics else []
    registers = set()
    if not intrinsics and not any(
        ext.custom_registers and ext.custom_registers.mode != "implicit"
        for model in (settings.models or {}).values()
        for ext in (model.extensions or {}).values()
    ):
        return [], registers

    requested = {(i.set_name, i.instr_name.casefold()) for i in intrinsics}
    matches = {}
    for model_name in settings.model_names:
        model = load_model(settings.models_dir / f"{model_name}.seal5model")
        names = register_names(model)
        if names & registers:
            raise ValueError(f"Duplicate custom register declarations across models: {sorted(names & registers)}")
        registers.update(names)
        if not requested:
            continue
        for set_name, instruction_set in model.sets.items():
            for instruction in instruction_set.instructions.values():
                key = (set_name, instruction.name.casefold())
                if key not in requested:
                    continue
                if key in matches:
                    raise ValueError(f"Ambiguous scheduling instruction {set_name}.{instruction.name}")
                if settings.scheduling.register_only:
                    attrs = instruction.llvm_attributes
                    if attrs.get("mayLoad") or attrs.get("mayStore"):
                        raise ValueError(f"register_only scheduling cannot cover memory instruction {instruction.name}")
                matches[key] = instruction

    resolved = []
    for intrinsic in intrinsics:
        instruction = matches.get((intrinsic.set_name, intrinsic.instr_name.casefold()))
        if instruction is None:
            raise ValueError(f"Unknown scheduling instruction {intrinsic.set_name}.{intrinsic.instr_name}")
        # TableGen records and C++ opcode names are case-sensitive.
        resolved.append(replace(effective_intrinsic(intrinsic, instruction), instr_name=instruction.name))
    return resolved, registers


def gen_riscv_scheduling_patch(_input_model, settings=None, **_kwargs):
    """Generate a single scheduling model and its LLVM hooks for all input models."""
    config = settings.scheduling
    scheduling = config is not None and config.enabled
    intrinsics, registers = _scheduling_inputs(settings, scheduling)
    if not scheduling and not registers:
        return PassResult(metrics={})
    from seal5.backends.riscv_scheduling.writer import generate, reservation_files, write_patch, TARGET
    from seal5.index import AppendPatch

    if scheduling:
        files = generate(settings.source_dir, config, intrinsics, registers)
    else:
        files = reservation_files(settings.source_dir, registers)
    if not files:
        return PassResult(metrics={})
    out = settings.patches_dir / "seal5"
    out.mkdir(parents=True, exist_ok=True)
    artifacts = []
    if scheduling:
        td = TARGET / f"RISCVSched{config.namespace}.td"
        if td in files and not (settings.source_dir / td).exists():
            artifacts.append(File(str(td), content=files.pop(td).rstrip("\n")))
        riscv_td = TARGET / "RISCV.td"
        if riscv_td in files:
            files.pop(riscv_td)
            artifacts.append(AppendPatch(str(riscv_td), content=f'\ninclude "{td.name}"'))
    if artifacts:
        index = out / "riscv_scheduling_index.yml"
        write_index_yaml(index, artifacts, {}, content=True)
        settings.add_patch(
            PatchSettings(
                name="riscv_scheduling",
                target="llvm",
                stage=int(PatchStage.PHASE_2),
                index=str(index),
                generated=True,
                priority=0,
                comment="Generate custom instruction scheduling on existing Rocket model",
            )
        )
    if files:
        patch = out / "riscv_scheduling_hooks.patch"
        write_patch(settings.source_dir, files, patch)
        settings.add_patch(
            PatchSettings(
                name="riscv_scheduling_hooks",
                target="llvm",
                stage=int(PatchStage.PHASE_2),
                file=str(patch),
                generated=True,
                priority=-1,
                comment="Generate opaque state reservation and register-only scheduling hooks",
            )
        )
    settings.to_yaml_file(settings.settings_file)
    return PassResult(metrics={"profiles": len(config.profiles) if scheduling else 0, "registers": len(registers)})


def gen_riscv_register_info_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = False,
    **_kwargs,
):
    assert not split, "TODO"
    gen_metrics_file = False
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCVRegisterInfo.td patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)
    if split:
        out_path = out_dir / "riscv_register_info"
        out_path.mkdir(exist_ok=True)
    else:
        out_path = out_dir / "riscv_register_info.patch"

    args = [
        settings.models_dir / name,
        "--log",
        # "info",
        "debug",
        "--output",
        out_path,
    ]
    if split:
        args.append("--splitted")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_register_info_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_register_info_index.yml")
        args.extend(["--index", index_file])
    utils.python(
        "-m",
        "seal5.backends.riscv_register_info.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_name = f"riscv_register_info_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_2),
                comment=f"Generated RISCVRegisterInfo.td patch for {input_file.name}",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_dot_patch(input_model, settings=None, env=None, verbose=False, **_kwargs):
    """Generate vendor-independent semantic dot lowering from operation contracts."""
    assert input_model is None
    out_dir = settings.patches_dir / "seal5"
    out_dir.mkdir(exist_ok=True)
    index = out_dir / "riscv_dot_index.yml"
    utils.python(
        "-m",
        "seal5.dot",
        "--yaml",
        settings.settings_file,
        "--index",
        index,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    name = "riscv_dot"
    settings.patches = [p for p in (settings.patches or []) if not (p.generated and p.name == name)]
    if index.exists():
        settings.add_patch(
            PatchSettings(
                name=name,
                stage=int(PatchStage.PHASE_1),
                priority=20,
                comment="Generated packed-dot semantic lowering",
                index=str(index),
                generated=True,
                target="llvm",
            )
        )
    settings.to_yaml_file(settings.settings_file)
    return PassResult(metrics={})


def gen_riscv_post_increment_patch(input_model, settings=None, env=None, verbose=False, **_kwargs):
    """Generate configured post-increment memory lowering."""
    assert input_model is None
    out_dir = settings.patches_dir / "seal5"
    out_dir.mkdir(exist_ok=True)
    index = out_dir / "riscv_post_increment_index.yml"
    utils.python(
        "-m",
        "seal5.post_increment",
        "--yaml",
        settings.settings_file,
        "--index",
        index,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    name = "riscv_post_increment"
    settings.patches = [p for p in (settings.patches or []) if not (p.generated and p.name == name)]
    if index.exists():
        settings.add_patch(
            PatchSettings(
                name=name,
                stage=int(PatchStage.PHASE_5),
                priority=20,
                comment="Generated post-increment memory lowering",
                index=str(index),
                generated=True,
                target="llvm",
            )
        )
    settings.to_yaml_file(settings.settings_file)
    return PassResult(metrics={})


def gen_riscv_packed_lanes_patch(input_model, settings=None, env=None, verbose=False, **_kwargs):
    """Generate configured packed-lane construction/insertion lowering."""
    assert input_model is None
    out_dir = settings.patches_dir / "seal5"
    out_dir.mkdir(exist_ok=True)
    index = out_dir / "riscv_packed_lanes_index.yml"
    utils.python(
        "-m",
        "seal5.packed_lanes",
        "--yaml",
        settings.settings_file,
        "--index",
        index,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    name = "riscv_packed_lanes"
    settings.patches = [p for p in (settings.patches or []) if not (p.generated and p.name == name)]
    if index.exists():
        settings.add_patch(
            PatchSettings(
                name=name,
                stage=int(PatchStage.PHASE_5),
                priority=20,
                comment="Generated packed-lane construction/insertion lowering",
                index=str(index),
                generated=True,
                target="llvm",
            )
        )
    settings.to_yaml_file(settings.settings_file)
    return PassResult(metrics={})


def _gen_riscv_legalizer_patch(selector, input_model, settings, env, verbose, log_level):
    assert input_model is None
    name = f"riscv_{selector}_legalizer"
    logger.info("Writing %s legalization patch", selector)
    out_dir = settings.patches_dir / "seal5"
    out_dir.mkdir(exist_ok=True)
    index_file = out_dir / f"{name}_index.yml"
    utils.python(
        "-m",
        "seal5.backends.riscv_legalizer.writer",
        "none",
        "--selector",
        selector,
        "--yaml",
        settings.settings_file,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_dir / f"{name}.patch",
        "--index",
        index_file,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    # Regeneration may disable all rules; retire its old index reference too.
    settings.patches = [p for p in (settings.patches or []) if not (p.generated and p.name == name)]
    if index_file.is_file():
        settings.add_patch(
            PatchSettings(
                name=name,
                stage=int(PatchStage.PHASE_1),
                comment=f"Generated {selector} legalization rules",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
        )
    settings.to_yaml_file(settings.settings_file)
    return PassResult(metrics={})


def gen_riscv_gisel_legalizer_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    return _gen_riscv_legalizer_patch("gisel", input_model, settings, env, verbose, log_level)


def gen_riscv_dagisel_legalizer_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    return _gen_riscv_legalizer_patch("dagisel", input_model, settings, env, verbose, log_level)


# def convert_behav_to_tablegen_splitted(inplace: bool = True):
#     assert inplace
#     # input_files = list(settings.models_dir.glob("*.seal5model"))
#     # assert len(input_files) > 0, "No Seal5 models found!"
#     errs = []
#     # for input_file in input_files:
#     #     name = input_file.name
#     #     sub = name.replace(".seal5model", "")
#     for _ in [None]:
#         set_names = list(settings.extensions.keys())
#         assert len(set_names) > 0, "No sets found"
#         for set_name in set_names:
#             insn_names = settings.extensions[set_name].instructions
#             if insn_names is None:
#                 logger.warning("Skipping empty set %s", set_name)
#                 continue
#             assert len(insn_names) > 0, f"No instructions found in set: {set_name}"
#             sub = settings.extensions[set_name].model
#             # TODO: populate model in yaml backend!
#             if sub is None:  # Fallbacke
#                 sub = set_name
#             for insn_name in insn_names:
#                 ll_file = settings.temp_dir / sub / set_name / f"{insn_name}.ll"
#                 if not ll_file.is_file():
#                     logger.warning("Skipping %s due to errors.", insn_name)
#                     continue
#                 # input_file = settings.temp_dir / sub / set_name / f"{insn_name}.core_desc_compat"
#                 input_file = settings.temp_dir / sub / set_name / f"{insn_name}.core_desc"
#                 assert input_file.is_file(), f"File not found: {input_file}"
#                 output_file = input_file.parent / (input_file.stem + ".td")
#                 name = input_file.name
#                 logger.info("Writing TableGen for %s", name)
#                 ext = settings.extensions[set_name].feature
#                 if ext is None:  # fallback to set_name
#                     ext = set_name.replace("_", "")
#                 try:
#                     cdsl2llvm.run_pattern_gen(settings.deps_dir / "cdsl2llvm" / "llvm" / "build",
# input_file, output_file,
# skip_patterns=False, skip_formats=False, ext=ext)
#                 except AssertionError:
#                     pass
#                     # errs.append((insn_name, str(ex)))
#     if len(errs) > 0:
#         # print("errs", errs)
#         for insn_name, err_str in errs:
#             print("Err:", insn_name, err_str)
#             input("!")
#     return PassResult(metrics={})


def convert_llvmir_to_gmir(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = True,
    inplace: bool = True,
    allow_errors: bool = False,
    use_subprocess: bool = False,
    **_kwargs,
):
    del env  # unused
    assert inplace
    assert split
    if use_subprocess:
        raise NotImplementedError("use_subprocess=True")
    # input_files = list(settings.models_dir.glob("*.seal5model"))
    # assert len(input_files) > 0, "No Seal5 models found!"
    errs = []
    jobs = []
    # for input_file in input_files:
    #     name = input_file.name
    #     sub = name.replace(".seal5model", "")
    xlen = None
    if settings:
        riscv_settings = settings.riscv
        model_settings = settings.models.get(input_model)
        model_riscv_settings = model_settings.riscv
        if model_riscv_settings is not None:
            riscv_settings = riscv_settings.merge(model_riscv_settings)
    else:
        riscv_settings = None
    default_features, default_xlen = get_riscv_defaults(riscv_settings)

    for _ in [None]:
        for model_name, model_settings in settings.models.items():
            if model_name != input_model:
                continue
            if len(model_settings.extensions) == 0:
                logger.warning("No sets found in model %s", model_name)
                continue
            for set_name, ext_settings in model_settings.extensions.items():
                insn_names = ext_settings.instructions
                riscv_settings = ext_settings.riscv
                xlen = default_xlen
                if riscv_settings is not None:
                    xlen_ = riscv_settings.xlen
                    if xlen_ is not None:
                        xlen = xlen_
                features = [*default_features]
                arch_ = ext_settings.get_arch(name=set_name)
                features = [*default_features]
                if arch_ is not None:
                    features.append(arch_)
                mattr = build_riscv_mattr(default_features, xlen)
                if insn_names is None:
                    logger.warning("Skipping empty set %s", set_name)
                    continue
                if len(insn_names) == 0 and len(ext_settings.requires) > 0:
                    continue
                assert len(insn_names) > 0, f"No instructions found in set: {set_name}"
                # TODO: populate model in yaml backend!
                for insn_name in insn_names:
                    ll_file = settings.temp_dir / model_name / set_name / f"{insn_name}.ll"
                    ll_err_file = settings.temp_dir / model_name / set_name / f"{insn_name}.ll.err"
                    if ll_err_file.is_file():
                        logger.warning("Skipping %s due to errors.", insn_name)
                        continue
                    elif not ll_file.is_file():
                        logger.info("Skipping %s (unsupported).", insn_name)
                        continue
                    output_file = ll_file.parent / (ll_file.stem + ".gmir")
                    name = ll_file.name
                    logger.info("Writing gmir for %s", name)
                    if settings.tools.pattern_gen.integrated:
                        build_dir = settings.get_llvm_build_dir(fallback=True, check=True)
                    else:
                        build_dir = settings.deps_dir / "cdsl2llvm" / "llvm" / "build"
                    jobs.append((insn_name, build_dir, ll_file, output_file, mattr, xlen))

    def convert(job):
        insn_name, build_dir, ll_file, output_file, mattr, xlen = job
        try:
            cdsl2llvm.convert_ll_to_gmir(
                build_dir,
                ll_file,
                output_file,
                mattr=mattr,
                xlen=xlen,
                verbose=verbose,
            )
        except AssertionError as ex:
            if not allow_errors:
                raise
            return insn_name, str(ex)
        return None

    workers = utils.worker_count(os.environ.get("SEAL5_PATTERN_THREADS", "1"))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for error in executor.map(convert, jobs):
            if error is not None:
                errs.append(error)
    if len(errs) > 0:
        # print("errs", errs)
        logger.warning("Ignored Errors:")
        for insn_name, err_str in errs:
            logger.warning("%s: %s", insn_name, err_str)
    return PassResult(metrics={})


def gen_seal5_td(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    **_kwargs,
):
    del env  # unused
    del verbose  # unused
    assert input_model is None
    patch_name = "seal5_td"
    dest = "llvm/lib/Target/RISCV/seal5.td"
    dest2 = "llvm/lib/Target/RISCV/RISCV.td"
    content = """
// Includes
// seal5.td - seal5_td_includes - INSERTION_START
// seal5.td - seal5_td_includes - INSERTION_END
"""
    content2 = """
include "seal5.td"
"""

    file_artifact = File(
        dest,
        content=content,
    )
    patch_artifact = NamedPatch(
        dest2,
        key="riscv_td_includes",
        content=content2,
    )
    artifacts = [file_artifact, patch_artifact]

    index_file = settings.temp_dir / "seal5_td_index.yml"
    write_index_yaml(index_file, artifacts, {}, content=True)
    patch_settings = PatchSettings(
        name=patch_name,
        stage=int(PatchStage.PHASE_1),
        comment="Add seal5.td to llvm/lib/Target/RISCV",
        index=str(index_file),
        generated=True,
        target="llvm",
    )
    settings.add_patch(patch_settings)
    return PassResult(metrics={})


def gen_model_td(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    **_kwargs,
):
    del env  # unused
    del verbose  # unused
    assert input_model is not None
    patch_name = f"model_td_{input_model}"
    dest = f"llvm/lib/Target/RISCV/seal5/{input_model}.td"
    dest2 = "llvm/lib/Target/RISCV/seal5.td"
    content = f"""
// Includes
// {input_model}.td - {input_model.lower()}_td_includes - INSERTION_START
// {input_model}.td - {input_model.lower()}_td_includes - INSERTION_END
"""
    content2 = f"""
include "seal5/{input_model}.td"
"""

    file_artifact = File(
        dest,
        content=content,
    )
    patch_artifact = NamedPatch(
        dest2,
        key=f"{input_model.lower()}_td_includes",
        content=content2,
    )
    artifacts = [file_artifact, patch_artifact]

    index_file = settings.temp_dir / "model_td_index.yml"
    write_index_yaml(index_file, artifacts, {}, content=True)
    patch_settings = PatchSettings(
        name=patch_name,
        stage=int(PatchStage.PHASE_1),
        comment=f"Add {input_model}.td to llvm/lib/Target/RISCV/seal5",
        index=str(index_file),
        generated=True,
        target="llvm",
    )
    settings.add_patch(patch_settings)
    return PassResult(metrics={})


def gen_set_td(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    **_kwargs,
):
    del env  # unused
    del verbose  # unused
    assert input_model is not None
    artifacts = []
    includes = []
    for set_name, set_settings in settings.models[input_model].extensions.items():
        set_name_lower = set_name.lower()
        patch_name = f"set_td_{set_name}"
        dest = f"llvm/lib/Target/RISCV/seal5/{set_name}.td"
        content = f"""
// Includes
// {set_name}.td - {set_name_lower}_set_td_includes - INSERTION_START
// {set_name}.td - {set_name_lower}_set_td_includes - INSERTION_END
"""
        includes.append(f"seal5/{set_name}.td")
        file_artifact = File(
            dest,
            content=content,
        )
        artifacts.append(file_artifact)
    content2 = f"// {input_model}\n" + "\n".join([f'include "{inc}"' for inc in includes]) + "\n"
    dest2 = "llvm/lib/Target/RISCV/seal5.td"
    patch_artifact = NamedPatch(
        dest2,
        key="seal5_td_includes",
        content=content2.strip(),
    )
    artifacts.append(patch_artifact)

    index_file = settings.temp_dir / f"{input_model}_set_td_index.yml"
    write_index_yaml(index_file, artifacts, {}, content=True)
    patch_name = f"set_td_{input_model}"
    patch_settings = PatchSettings(
        name=patch_name,
        stage=int(PatchStage.PHASE_1),
        comment=f"Add {input_model} set includes to llvm/lib/Target/RISCV/seal5",
        index=str(index_file),
        generated=True,
        target="llvm",
    )
    settings.add_patch(patch_settings)
    return PassResult(metrics={})


def pattern_gen_pass(
    model_name: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = True,
    **kwargs,
):
    assert settings is not None, "Pass needs settings."
    llvm_version = settings.llvm.state.version
    assert llvm_version is not None
    if llvm_version.major < 18:
        raise RuntimeError("PatternGen needs LLVM version 18 or higher")
    # Extraction remains per instruction; split controls the published TableGen layout.
    pattern_gen_passes = [
        ("write_cdsl_compat", write_cdsl, {"split": True, "compat": True}),
        ("behav_to_llvmir", convert_behav_to_llvmir, {"split": True}),
        ("llvmir_to_gmir", convert_llvmir_to_gmir, {"split": True}),
        # ("write_fmt", convert_behav_to_tablegen, {"split": split, "formats": True, "patterns": False}),
        ("behav_to_pat", convert_behav_to_tablegen, {"split": split, "formats": False, "patterns": True}),
    ]
    pass_list = []
    for pass_name, pass_handler, pass_options in pattern_gen_passes:
        pass_list.append(Seal5Pass(pass_name, PassType.GENERATE, PassScope.MODEL, pass_handler, options=pass_options))
    # TODO: get parent pass context automatically
    parent = kwargs.get("parent", None)
    assert parent is not None
    with PassManager("pattern_gen_passes", pass_list, skip=[], only=[], parent=parent) as pm:
        result = pm.run([model_name], settings=settings, env=env, verbose=verbose)
    return result


def detect_imm_leafs(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting imm leafs for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_detect_imm_leafs_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.detect_imm_leafs import DetectImmLeafs

        args = sanitize_args(args)
        DetectImmLeafs(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_imm_leafs.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def detect_calls(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting imm leafs for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_detect_calls_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.detect_calls import DetectCalls

        args = sanitize_args(args)
        DetectCalls(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_calls.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def detect_loops(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting loops for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_detect_loops_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.detect_loops import DetectLoops

        args = sanitize_args(args)
        DetectLoops(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.detect_loops.collect",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def unroll_loops(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    max_trip_count: int = 32,
    **_kwargs,
):
    assert inplace
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    metrics_file = settings.temp_dir / (input_file.name + "_unroll_loops_metrics.csv")
    args = [
        input_file,
        "--log",
        log_level if not verbose else "debug",
        "--max-trip-count",
        str(max_trip_count),
        "--metrics",
        metrics_file,
    ]
    if not use_subprocess:
        from seal5.transform.unroll_loops import UnrollLoops

        UnrollLoops(sanitize_args(args))
    else:
        utils.python(
            "-m",
            "seal5.transform.unroll_loops.transform",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    return PassResult(metrics=read_metrics(metrics_file))


def annotate_opcodes(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "debug",
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Annotating opcodes for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level,
    ]
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_annotate_opcodes_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.annotate_opcodes import AnnotateOpcodes

        args = sanitize_args(args)
        AnnotateOpcodes(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.annotate_opcodes.annotate",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=True,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def check_pattern_support(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    inplace: bool = True,
    use_subprocess: bool = False,
    log_level: str = "warning",
    allow_memory: bool = False,
    allow_branches: bool = False,
    allow_csr: bool = False,
    **_kwargs,
):
    assert inplace
    gen_metrics_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    logger.info("Detecting imm leafs for %s", name)
    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
    ]
    pattern_options = (settings.passes.overrides or {}).get("behav_to_pat", {})
    model_settings = settings.models.get(input_model)
    if model_settings is not None and model_settings.passes is not None:
        overrides = model_settings.passes.overrides or {}
        pattern_options = {**pattern_options, **overrides.get("behav_to_pat", {})}
    if pattern_options.get("gisel_table", False):
        args.append("--gisel-table")
    if allow_memory:
        args.append("--allow-memory")
    if allow_branches:
        args.append("--allow-branches")
    if allow_csr:
        args.append("--allow-csr")
    if gen_metrics_file:
        # TODO: move to .seal5/metrics
        metrics_file = settings.temp_dir / (name + "_check_pattern_support_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if not use_subprocess:
        from seal5.transform.check_pattern_support import CheckPatternSupport

        args = sanitize_args(args)
        CheckPatternSupport(args)
    else:
        utils.python(
            "-m",
            "seal5.transform.check_pattern_support.check",
            *args,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=verbose,
        )
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_field_types_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    log_level: str = "warning",
    **_kwargs,
):
    gen_metrics_file = False  # TODO
    gen_index_file = True
    assert input_model is None  # Needs
    # input_file = settings.models_dir / f"{input_model}.seal5model"
    # assert input_file.is_file(), f"File not found: {input_file}"
    # name = input_file.name
    # new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCV field types patches")
    out_dir = settings.patches_dir / "seal5"
    out_dir.mkdir(exist_ok=True)

    args = [
        # "none",
        "--yaml",
        settings.settings_file,
        "--log",
        log_level if not verbose else "debug",
        "--output",
        out_dir / "riscv_gisel_legalizer.patch",
    ]
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_field_types_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_field_types_index.yml")
        args.extend(["--index", index_file])
    utils.python(
        "-m",
        "seal5.backends.riscv_field_types.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            patch_name = "riscv_field_types"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_2),
                comment="Generated RISCV field types patches",
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_disass_patch(
    input_model: str,
    settings: Optional[Seal5Settings] = None,
    env: Optional[dict] = None,
    verbose: bool = False,
    split: bool = False,
    log_level: str = "warning",
    gen_tests: bool = True,
    **_kwargs,
):
    assert not split, "TODO"
    # formats = True
    gen_metrics_file = True
    gen_index_file = True
    input_file = settings.models_dir / f"{input_model}.seal5model"
    assert input_file.is_file(), f"File not found: {input_file}"
    name = input_file.name
    new_name = name.replace(".seal5model", "")
    logger.info("Writing RISCVDisassembler.cpp patch for %s", name)
    out_dir = settings.patches_dir / new_name
    out_dir.mkdir(exist_ok=True)

    args = [
        settings.models_dir / name,
        "--log",
        log_level if not verbose else "debug",
        # "--output",
        # out_dir / "riscv_disass.patch",
    ]
    if split:
        args.append("--splitted")
    if gen_metrics_file:
        metrics_file = out_dir / ("riscv_disass_metrics.csv")
        args.extend(["--metrics", metrics_file])
    if gen_index_file:
        index_file = out_dir / ("riscv_disass_index.yml")
        args.extend(["--index", index_file])
    if gen_tests:
        args.append("--generate-tests")
    utils.python(
        "-m",
        "seal5.backends.riscv_disass.writer",
        *args,
        env=env,
        print_func=logger.info if verbose else logger.debug,
        live=verbose,
    )
    if gen_index_file:
        if index_file.is_file():
            comment = f"Generated RISCVDisassembler.cpp patch for {input_file.name}"
            if gen_tests:
                comment += " + generated tests"
            patch_name = f"riscv_disass_{input_file.stem}"
            patch_settings = PatchSettings(
                name=patch_name,
                stage=int(PatchStage.PHASE_2),
                comment=comment,
                index=str(index_file),
                generated=True,
                target="llvm",
            )
            settings.add_patch(patch_settings)
            settings.to_yaml_file(settings.settings_file)
        else:
            logger.warning("No patches found!")
    metrics = {}
    if gen_metrics_file:
        metrics = read_metrics(metrics_file)
    return PassResult(metrics=metrics)


def gen_riscv_gnu_patch(_input_model, settings=None, env=None, **_kwargs):
    """Generate one GNU patch covering all transformed models when configured."""
    import json
    import os

    from seal5.backends.riscv_gnu.writer import generate_patch
    from seal5.model_utils import load_model

    options = settings.passes.overrides.get("riscv_gnu", {})
    source = options.get("source") or (env or os.environ).get("SEAL5_GNU_SOURCE")
    if not source:
        logger.debug("GNU patch generation disabled; set SEAL5_GNU_SOURCE to enable")
        return PassResult(metrics={"enabled": False})
    models = [load_model(settings.models_dir / f"{name}.seal5model") for name in sorted(settings.model_names)]
    patch, manifest = generate_patch(models, source)
    output = settings.patches_dir / "binutils-gdb" / "seal5.patch"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(patch)
    manifest_file = output.with_suffix(".json")
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n")
    logger.info("Generated GNU binutils/GDB patch: %s", output)
    return PassResult(metrics={"enabled": True, "instructions": len(manifest)}, outputs=[output, manifest_file])
