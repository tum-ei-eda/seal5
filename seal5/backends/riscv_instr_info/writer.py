# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Generate RISC-V TableGen instruction definitions, aliases, and intrinsic patterns."""

import argparse
import logging
import pathlib
from typing import Optional

import pandas as pd

from mako.template import Template

from m2isar.metamodel import arch

from seal5.custom_registers import effective_intrinsic
from seal5.index import NamedPatch, File, write_index_yaml
from seal5.utils import is_power_of_two
from seal5.settings import IntrinsicDefn, ExtensionsSettings, Seal5Settings
from seal5.operations import mapping_for_instruction, model_operations, pattern as operation_pattern
from seal5.model_utils import load_model
from seal5.model import Seal5InstrAttribute
from seal5.tablegen_artifacts import combine_tablegen_artifacts, normalize_tablegen_artifacts
from seal5.assembly_aliases import resolve_assembly_aliases, gen_assembly_alias

# from seal5.settings import ExtensionsSettings

from .templates import template_dir

from seal5.logging import Logger

logger = Logger("backends.riscv_instr_info")


class Operand:
    def __init__(self, name, lower, upper):
        self.name = name
        # self._name = name
        self.lower = lower
        self.upper = upper

    @property
    def length(self):
        return (self.upper - self.lower + 1) if self.upper >= self.lower else (self.lower - self.upper + 1)

    # @property
    # def name(self):
    #   ty, name_ = self._name.split(":")
    #   if self.lower == 1:
    #       ty += "_lsb0"
    #   ret = f"{ty}:{name_}"
    #   return ret

    def __repr__(self):
        return f"Operand({self.name}, {self.lower}, {self.upper})"


class EncodingField:
    def __init__(self, name, start, length, value=None, extra=None):
        self.name = name
        self.start = start
        self.length = length

        self.value = value
        self.const = value is not None
        self.extra = extra if extra is not None else value

    def __repr__(self):
        return f"EncodingField({self.name}, {self.start}, {self.length}, {self.value}, {self.const})"


def process_encoding(enc, full_width_operands=()):
    # print("get_encoding", enc)
    operands = {}
    for e in reversed(enc):
        if isinstance(e, arch.BitField):
            name = e.name
            if name in operands:
                op = operands[name]
                op.lower = min(e.range.lower, op.lower)
                op.upper = max(e.range.upper, op.upper)
            else:
                op = Operand(name, e.range.lower, e.range.upper)
                operands[name] = op
    for name in full_width_operands:
        operands[name].lower = 0
    fields = []
    start = 0
    for e in reversed(enc):
        if isinstance(e, arch.BitField):
            name = e.name
            assert name in operands
            op = operands[name]
            if op.length > e.range.length:
                if e.range.length == 1:
                    name = name + "{" + str(e.range.lower - op.lower) + "}"
                else:
                    name = name + "{" + str(e.range.upper - op.lower) + "-" + str(e.range.lower - op.lower) + "}"
            new = EncodingField(name, start, e.range.length)
            start += e.range.length
        elif isinstance(e, arch.BitVal):
            # lower = 0
            new = EncodingField(None, start, e.length, e.value)
            start += e.length
        else:
            assert False
        fields.insert(0, new)
    # print("fields", fields)
    # input(">")
    return operands.values(), fields


def write_riscv_instruction_info(
    name,
    real_name,
    asm_str,
    ins_str,
    outs_str,
    enc,
    fields,
    # operands,
    size,
    details_str,
    attrs: Optional[dict] = None,
    constraints: Optional[list] = None,
    formats=False,
    compressed_pat=None,
    decoder_namespace: Optional[str] = None,
    full_width_operands=(),
    format_str=None,
):
    if attrs is None:
        attrs = {}
    if constraints is None:
        constraints = []
    if not formats:
        raise NotImplementedError("!InstrFormat")
        # instr_template = Template(filename=str(template_dir / "instr_tablegen2.mako"))
    else:
        instr_template = Template(filename=str(template_dir / "instr_tablegen.mako"))

    operands, fields = process_encoding(enc, full_width_operands=full_width_operands)

    def attr_helper(value):
        return int(value) if isinstance(value, bool) else value

    attrs = {key: attr_helper(value) for key, value in attrs.items()}
    constraints_str = ", ".join(constraints)

    if len(ins_str) == 0 and len(outs_str) == 0:
        assert len(operands) == 0, "Could not resolve in/out operands"

    out_str = instr_template.render(
        name=name,
        real_name=real_name,
        size=size,
        asm_str=asm_str,
        ins_str=ins_str,
        outs_str=outs_str,
        sched_str=str([]),
        operands=operands,
        fields=fields,
        attrs=attrs,
        constraints_str=constraints_str,
        decoder_namespace=decoder_namespace,
        format_str=format_str,
    )
    if compressed_pat:
        out_str += f"\n{compressed_pat}"

    if len(details_str) > 0:
        out_str = (
            details_str
            + " in {\n"
            + "\n".join([("  " + line) if len(line) > 0 else line for line in out_str.split("\n")])
            + "\n} // "
            + details_str
            + "\n"
        )

    logger.info("writing TableGen for instruction %s", name)

    return out_str


def gen_riscv_instr_info_str(
    instr, set_def, semantic_mapping=None, post_increment_mapping=None, llvm_major_version=None
):
    # print("instr", instr)
    name = instr.name
    # operands = instr.operands
    size = instr.size
    # print("operands", operands)
    # reads = instr.llvm_reads
    # writes = instr.llvm_writes
    constraints = instr.llvm_constraints
    # print("reads", reads)
    # print("writes", writes)
    constraints = instr.llvm_constraints
    # print("constraints", constraints)
    # constraints_str = ", ".join(constraints)
    # attributes = instr.attributes
    # print("attributes", attributes)
    real_name = instr.mnemonic
    asm_str = instr.llvm_asm_str
    # print("asm_str", asm_str)
    ins_str = instr.llvm_ins_str
    # print("ins_str", ins_str)
    outs_str = instr.llvm_outs_str
    # print("outs_str", outs_str)
    details_str = ""
    fields = instr.fields
    # print("fields")
    encoding = instr.encoding
    # print("encoding")
    attrs = dict(instr.llvm_attributes)
    if semantic_mapping is not None:
        attrs["hasSideEffects"] = 0
    ext_settings = set_def.settings
    decoder_namespace = ext_settings.get_decoder_namespace(name=set_def.name)

    # constraints = instr.constraints
    # if len(constraints) > 0:
    #     raise NotImplementedError
    format_str = "InstFormatB" if any(instr.is_bformat_branch_offset(name) for name in instr.operands) else None
    if post_increment_mapping is not None:
        from seal5.post_increment import instruction_metadata

        ins_str, attrs, format_str = instruction_metadata(
            post_increment_mapping, instr, llvm_major_version=llvm_major_version
        )
    formats = True
    compressed_pat = instr.llvm_get_compressed_pat(set_def)
    tablegen_str = write_riscv_instruction_info(
        name,
        real_name,
        asm_str,
        ins_str,
        outs_str,
        encoding,
        fields,
        # operands,
        size,
        details_str,
        attrs=attrs,
        constraints=constraints,
        formats=formats,
        compressed_pat=compressed_pat,
        decoder_namespace=decoder_namespace,
        full_width_operands=[name for name in instr.operands if instr.is_bformat_branch_offset(name)],
        format_str=format_str,
    )
    if semantic_mapping is not None:
        tablegen_str += "\n" + operation_pattern(semantic_mapping, instr) + "\n"
    return tablegen_str


def gen_intrinsic_pattern(instr, set_name, intrinsic: IntrinsicDefn, ext_settings: Optional[ExtensionsSettings] = None):
    assert ext_settings is not None
    arch_ = ext_settings.get_arch(name=set_name)
    # RV32 scalar i64 is split by type legalization. Its pair intrinsic needs
    # a target lowering adapter, rather than an illegal i64 SelectionDAG Pat.
    if intrinsic.ret_type == "i64" and any(
        operand.split(":", 1)[0] in ("GPRPair", "GPRPairRV32") for operand in instr.llvm_writes
    ):
        return "// Scalar pair intrinsic is selected by custom RV32 type legalization.\n"
    operands = {operand.split(":$", 1)[1]: operand for operand in instr.llvm_intrin_reads}
    declared = [arg.arg_name for arg in intrinsic.args]
    assert len(declared) == len(set(declared)), f"Duplicate intrinsic arguments for {instr.name}"
    assert set(declared) == set(operands), f"Intrinsic arguments do not match operands for {instr.name}"
    intrinsic_ins = ", ".join(operands[name] for name in declared)
    pat = f"""class Pat_{instr.name}<SDPatternOperator OpNode, Instruction Inst>
: Pat<(OpNode {intrinsic_ins}), (Inst {instr.llvm_intrin_ins_str})>;
def : Pat_{instr.name}<int_riscv_{arch_}_{intrinsic.intrinsic_name}, {instr.name}>;"""
    return pat


def gisel_intrinsic_case(instr, intrinsic, set_name, ext_settings, xlen):
    """Admit fixed XLEN GPR signatures with a generated instruction pattern."""
    ty = f"i{xlen}"
    if intrinsic.ret_type != ty or any(a.immediate or a.arg_type != ty for a in intrinsic.args):
        return None
    if len(instr.llvm_writes) != 1 or not all(
        op.startswith("GPR:$") for op in [*instr.llvm_writes, *instr.llvm_intrin_reads]
    ):
        return None
    arch = ext_settings.get_arch(name=set_name)
    predicate = ext_settings.get_predicate(name=set_name)
    # The intrinsic has a fixed signature. Mirror the TableGen predicates
    # before allowing it to reach the imported GlobalISel matcher.
    return (
        f"  case Intrinsic::riscv_{arch}_{intrinsic.intrinsic_name}:\n"
        f"    return XLen == {xlen} && STI.has{predicate}();"
    )


def main():
    """Main app entrypoint."""

    # read command line args
    parser = argparse.ArgumentParser()
    parser.add_argument("top_level", help="A .m2isarmodel or .seal5model file.")
    parser.add_argument("--log", default="info", choices=["critical", "error", "warning", "info", "debug"])
    parser.add_argument("--output", "-o", type=str, default=None)
    parser.add_argument(
        "--splitted", action="store_true", help="Emit one TableGen file per instruction instead of per set"
    )
    parser.add_argument("--formats", action="store_true", help="Also generate instruction formats")
    parser.add_argument("--metrics", default=None, help="Output metrics to file")
    parser.add_argument("--index", default=None, help="Output index to file")
    parser.add_argument("--ext", type=str, default="td", help="Default file extension (if using --splitted)")
    parser.add_argument(
        "--no-add-intrinsics",
        dest="add_intrinsics",
        default=True,
        action="store_false",
        help="Suppress patterns for intrinsic functions",
    )
    parser.add_argument("--ignore-failing", action="store_true", help="Do not crash in case of errors.")
    parser.add_argument("--compat", action="store_true")
    args = parser.parse_args()

    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)
    out_path = pathlib.Path(args.output)

    out_path.mkdir(parents=True, exist_ok=True)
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
        "skipped_sets": [],
        "failed_sets": [],
        "success_sets": [],
    }
    # preprocess model
    # print("model", model)
    settings = model_obj.settings or Seal5Settings()
    intrinsics = (settings.intrinsics.intrinsics or []) if settings.intrinsics else []
    model_name = top_level.stem
    for mapping in model_operations(settings, model_name):
        names = {mapping.instruction}
        if mapping.accumulating_instruction:
            names.add(mapping.accumulating_instruction)
        if mapping.set_name not in model_obj.sets or not names.issubset(
            {i.name for i in model_obj.sets[mapping.set_name].instructions.values()}
        ):
            raise ValueError(f"Unknown semantic-mapping instruction in {mapping.set_name}: {sorted(names)}")
    resolve_assembly_aliases(model_obj)
    artifacts = {}
    artifacts[None] = []  # used for global artifacts
    version = settings.llvm.state.version if settings.llvm and settings.llvm.state else None
    gisel_cases = []
    content = ""
    # errs = []
    for set_name, set_def in model_obj.sets.items():
        if len(set_def.instructions) == 0:
            continue
        metrics["n_sets"] += 1
        set_name_lower = set_name.lower()
        artifacts[set_name] = []
        xlen = set_def.xlen
        assert xlen is not None
        assert is_power_of_two(xlen)
        assert xlen % 8 == 0
        includes = []
        set_dir = out_path / set_name
        set_dir.mkdir(exist_ok=True)
        ext_settings = set_def.settings
        pred = None
        if ext_settings is not None:
            pred = "Has" + ext_settings.get_predicate(name=set_name)
        # TODO: check for GPRC and require HasStdExtCOrZca?
        # TODO: check for GPR32Pair and require HasGPR32Pair
        # TODO: check for GPR32V2/GPR32V4 and require HasGPR32V
        for _, instr_def in set_def.instructions.items():
            metrics["n_instructions"] += 1
            out_name = f"{instr_def.name}InstrInfo.{args.ext}"
            output_file = set_dir / out_name
            try:
                metrics["n_success"] += 1
                metrics["success_instructions"].append(instr_def.name)
                instruction_key = (set_name, instr_def.name.casefold())
                for intrinsic in intrinsics:
                    if (intrinsic.set_name, intrinsic.instr_name.casefold()) != instruction_key:
                        continue
                    intrinsic = effective_intrinsic(intrinsic, instr_def)
                    if intrinsic.has_side_effects:
                        instr_def.attributes[Seal5InstrAttribute.HAS_SIDE_EFFECTS] = []
                    if intrinsic.state_register:
                        for attr in (Seal5InstrAttribute.USES, Seal5InstrAttribute.DEFS):
                            registers = instr_def.attributes.setdefault(attr, [])
                            if intrinsic.state_register not in registers:
                                registers.append(intrinsic.state_register)
                mapping = mapping_for_instruction(settings, model_name, set_name, instr_def)
                if mapping is not None and mapping.type != f"i{xlen}":
                    raise ValueError("Semantic mapping type must match instruction XLEN")
                from seal5.post_increment import mapping_for_instruction as post_increment_mapping

                memory_mapping = post_increment_mapping(settings, model_name, set_name, instr_def)
                if memory_mapping is not None and xlen != 32:
                    raise ValueError("Post-increment memory currently supports RV32 only")
                content = gen_riscv_instr_info_str(
                    instr_def,
                    set_def,
                    semantic_mapping=mapping,
                    post_increment_mapping=memory_mapping,
                    llvm_major_version=settings.llvm.state.version.major if memory_mapping is not None else None,
                )
                if len(content) > 0:
                    for alias in getattr(set_def, "aliases", {}).values():
                        if alias.target == instr_def.name:
                            content += gen_assembly_alias(alias, instr_def)
                    if args.add_intrinsics:
                        # TODO: intrinsics should be dict keyed by instr name
                        for intrinsic in intrinsics:
                            if intrinsic.set_name not in (None, set_name):
                                continue
                            if intrinsic.instr_name.casefold() in [
                                instr_def.mnemonic.casefold(),
                                instr_def.name.casefold(),
                            ]:
                                content += gen_intrinsic_pattern(
                                    instr_def, set_name, intrinsic, ext_settings=ext_settings
                                )
                                if getattr(version, "major", 0) in (21, 22, 23):
                                    case = gisel_intrinsic_case(instr_def, intrinsic, set_name, ext_settings, xlen)
                                    if case:
                                        gisel_cases.append(case)
                    assert pred is not None
                    predicate_str = f"Predicates = [{pred}, IsRV{xlen}]"
                    content = f"let {predicate_str} in {{\n{content}\n}}"
                    with open(output_file, "w", encoding="utf-8") as f:
                        f.write(content)
                    instr_info_patch = File(
                        f"llvm/lib/Target/RISCV/seal5/{set_name}/{output_file.name}",
                        src_path=output_file,
                    )
                    instr_info_patch.owned_by(set_name, instr_def.name, set_name if ext_settings else None)
                    artifacts[set_name].append(instr_info_patch)
                    inc = f"seal5/{set_name}/{output_file.name}"
                    includes.append(inc)
            except Exception as ex:
                logger.exception(ex)
                metrics["n_failed"] += 1
                metrics["failed_instructions"].append(instr_def.name)
        if len(includes) > 0:
            includes_str = "\n".join([f'include "{inc}"' for inc in includes])
            set_td_includes_patch = NamedPatch(
                f"llvm/lib/Target/RISCV/seal5/{set_name}.td",
                key=f"{set_name_lower}_set_td_includes",
                content=includes_str,
            )
            artifacts[set_name].append(set_td_includes_patch)
    if gisel_cases:
        artifacts[None].append(
            NamedPatch(
                "llvm/lib/Target/RISCV/GISel/RISCVLegalizerInfo.cpp",
                key="riscv_legal_intrinsics",
                content="\n".join(sorted(set(gisel_cases))),
            )
        )
    if not args.ignore_failing:
        n_failed = metrics["n_failed"]
        if n_failed > 0:
            failed = metrics["failed_instructions"]
            failing_str = ", ".join(failed)
            logger.error("%s intructions failed: %s", n_failed, failing_str)
            raise RuntimeError("Abort due to errors")
    if not args.splitted:
        combine_tablegen_artifacts(artifacts, out_path, "InstrInfo", ext=args.ext)
    normalize_tablegen_artifacts(artifacts, ext=args.ext)
    if args.metrics:
        metrics_file = args.metrics
        metrics_df = pd.DataFrame({key: [val] for key, val in metrics.items()})
        metrics_df.to_csv(metrics_file, index=False)
    if args.index:
        if sum(map(len, artifacts.values())) > 0:
            global_artifacts = artifacts.get(None, [])
            set_artifacts = {key: value for key, value in artifacts.items() if key is not None}
            index_file = args.index
            write_index_yaml(index_file, global_artifacts, set_artifacts, content=True)
        else:
            logger.warning("No patches generated. No index file will be written.")


if __name__ == "__main__":
    main()
