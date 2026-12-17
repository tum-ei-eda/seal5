# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich

"""Extract instruction selection patterns and generate LLVM patches and tests."""

import os
import json
import time
import difflib
from threading import Lock
import re
import argparse
from copy import deepcopy
import logging
import pathlib
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import yaml

from seal5.tools.pattern_register_views import normalize_mixed_register_views
from seal5.tools.pattern_metrics import instruction_metrics, aggregate, report_rows

from seal5.tools import cdsl2llvm
from seal5.index import write_index_yaml, File, NamedPatch, TestFile
from seal5.model import Seal5InstrAttribute, Seal5ImmOperand, Seal5OperandAttribute
from seal5.riscv_utils import build_riscv_mattr, get_riscv_defaults
from seal5.model_utils import load_model
from seal5.tablegen_artifacts import combine_tablegen_artifacts, normalize_tablegen_artifacts
from seal5.settings import RISCVSettings

from seal5.logging import Logger

logger = Logger("backends.patterngen_tablegen_writer")


def test_generation_summary(output, status):
    path = output.with_suffix(".test-generation.json")
    info = json.loads(path.read_text()) if path.is_file() else {}
    return {
        "test_generation_status": info.get("status", "skipped"),
        "test_generation_reason": info.get("reason", "pattern generation " + status if not info else ""),
        "test_generation_variants": len(info["functions"]) if "functions" in info else None,
    }


def generated_test_artifact(test_file):
    """Deploy Python support files without registering them as lit tests."""
    path = pathlib.Path(test_file)
    artifact_type = File if path.suffix == ".py" else TestFile
    return artifact_type(
        f"llvm/test/CodeGen/RISCV/seal5/generated/{path.name}",
        src_path=test_file,
    )


def require_packed_simd_feature(contents):
    """Gate typed packed-register rules independently of the ISA extension."""
    if not re.search(r"\bGPR32V[24]\b", contents):
        return contents
    predicates = re.search(r"let Predicates = \[(.*?)\] in \{", contents)
    if predicates is None:
        return "let Predicates = [HasGPR32V] in {\n" + contents + "\n}\n"
    names = [name.strip() for name in predicates.group(1).split(",") if name.strip()]
    if "HasGPR32V" not in names:
        names.append("HasGPR32V")
    return contents[: predicates.start(1)] + ", ".join(names) + contents[predicates.end(1) :]


def require_register_pair_feature(contents):
    """Gate pair representation and each extracted arithmetic operation."""
    if not re.search(r"\bGPRPair(?:RV32)?\b", contents):
        return contents
    required = ["HasSeal5RegPair32"]
    for op in ("add", "sub", "mul"):
        if re.search(r"\(" + op + r"\s|riscv_seal5_" + op + "64", contents):
            required.append("HasSeal5RegPair32" + op.title())
    if re.search(r"riscv_seal5_(?:xor|and)64", contents):
        required.append("HasSeal5RegPair32Logic")
    if re.search(r"riscv_seal5_(?:sll|srl|sra|ror)64", contents):
        required.append("HasSeal5RegPair32Shift")
    predicates = re.search(r"let Predicates = \[(.*?)\] in \{", contents)
    if predicates is None:
        return "let Predicates = [" + ", ".join(required) + "] in {\n" + contents + "\n}\n"
    names = [name.strip() for name in predicates.group(1).split(",") if name.strip()]
    names.extend(name for name in required if name not in names)
    return contents[: predicates.start(1)] + ", ".join(names) + contents[predicates.end(1) :]


def allow_equivalent_encodings(directory, instructions):
    """Accept equivalent pure instructions and zero-count specializations.

    For ordinary instructions require identical optimized IR as well as the
    same extracted tree, operands and predicates. Keep nonzero specializations
    exact, as their tests must also check the selected immediate.
    """
    groups = {}
    for instruction in instructions:
        dest = pathlib.Path(directory) / f"{instruction.name}.td"
        output = pathlib.Path(str(dest) + ".out")
        tests = [dest.with_suffix(suffix) for suffix in (".test-cg.ll", ".test-cg-sdag.ll", ".test-cg-gisel.ll")]
        tests = [test for test in tests if test.is_file()]
        if not tests or not all(path.is_file() for path in (dest, output)):
            continue
        td = dest.read_text()
        if not all(
            flag in td
            for flag in ("hasSideEffects = 0", "mayLoad = 0", "mayStore = 0", "isBranch = 0", "isTerminator = 0")
        ):
            continue
        target = re.search(r"\bdef\s+(\w+)\s*:\s*RVInst_", td)
        predicates = re.search(r"let Predicates = \[(.*?)\]", td)
        constraints = re.search(r'Constraints = "([^"]*)"', td)
        outputs = re.search(r"\(outs ([^)]*)\)", td)
        if target is None or predicates is None or constraints is None or outputs is None:
            continue
        records = re.findall(r"^Pattern for (\S+) \[([^]]+)\]: (.+)$", output.read_text(), re.M)
        for function, mnemonic, pattern in records:
            if pattern.count("(") != pattern.count(")"):
                continue
            key = (predicates.group(1), constraints.group(1), outputs.group(1), " ".join(pattern.split()))
            if function == instruction.name and len(records) == 1:
                ir_file = dest.with_suffix(".ll")
                inputs = re.search(r"\(ins ([^)]*)\)", td)
                if inputs is None or not ir_file.is_file():
                    continue
                ir = ir_file.read_text()
                signature = f"@impl{function}("
                if signature not in ir:
                    continue
                key += (inputs.group(1), ir.replace(signature, "@impl("))
            elif function != instruction.name + "_0":
                continue
            for test in tests:
                groups.setdefault(key, []).append((test, function, target.group(1), mnemonic))
    for entries in groups.values():
        targets = sorted({entry[2] for entry in entries})
        mnemonics = sorted({entry[3] for entry in entries})
        if len(targets) < 2:
            continue
        mir = "{{(" + "|".join(re.escape(target) for target in targets) + ")}}"
        asm = "{{(" + "|".join(re.escape(mnemonic) for mnemonic in mnemonics) + r")([ \t]|$)}}"
        for test, function, target, mnemonic in entries:
            contents = test.read_text()
            match = re.search(r"^define [^\n]*@impl" + re.escape(function) + r"\([^\n]*\{.*?^}", contents, re.M | re.S)
            if match is None:
                continue
            body = match.group()
            updated = body.replace(" " + target + "{{[ ,]}}", " " + mir + "{{[ ,]}}")
            updated = re.sub(
                r"(?m)^(\s*; RV(?:32|64)-ASM: )" + re.escape(mnemonic) + r"$", lambda m: m.group(1) + asm, updated
            )
            if updated != body:
                updated = updated.replace("\n", "\n  ; Equivalent encodings share this selection pattern.\n", 1)
                test.write_text(contents[: match.start()] + updated + contents[match.end() :])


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
    parser.add_argument("--dag-only-memory", action="store_true", help="Exclude memory patterns from GlobalISel import")
    parser.add_argument(
        "--gisel-max-expansion-nodes",
        type=int,
        default=None,
        help="Keep rules above this expansion-node count SelectionDAG-only",
    )
    parser.add_argument("--patterns", action="store_true", help="Also generate instruction patterns")
    parser.add_argument("--gisel-table", action="store_true", help="Use the experimental direct GISel matcher backend")
    parser.add_argument(
        "--added-complexity", type=int, default=0, help="Extra selection priority for generated patterns"
    )
    parser.add_argument(
        "--instruction-priority-bonus", type=json.loads, default={},
        help="JSON map of generated instruction names to additional pattern priorities",
    )
    parser.add_argument("--generation-profiles", type=json.loads, default=None, help="JSON extraction profile list")
    parser.add_argument("--metrics", default=None, help="Output metrics to file")
    parser.add_argument("--index", default=None, help="Output index to file")
    parser.add_argument("--ext", type=str, default="td", help="Default file extension (if using --splitted)")
    parser.add_argument("--parallel", type=int, default=1, help="How many instructions should be processed in parallel")
    parser.add_argument("--compat", action="store_true")
    parser.add_argument("--coredsl-typing", action="store_true", help="Preserve CoreDSL widening arithmetic rules")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--generate-tests", action="store_true")
    # parser.add_argument("--xlen", type=int, default=32, help="RISC-V XLEN")
    args = parser.parse_args()

    if not isinstance(args.instruction_priority_bonus, dict) or not all(
        type(bonus) is int and bonus >= 0 for bonus in args.instruction_priority_bonus.values()
    ):
        parser.error("--instruction-priority-bonus requires a JSON object with nonnegative integer values")

    # initialize logging
    logger.setLevel(getattr(logging, args.log.upper()))

    # resolve model paths
    top_level = pathlib.Path(args.top_level)
    out_path = pathlib.Path(args.output)
    model_name = top_level.stem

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
    measurements = []
    measurement_lock = Lock()
    generation_started = time.perf_counter()
    mode = "formats" if not args.patterns else "gisel_table" if args.gisel_table else "tablegen"
    # preprocess model
    # print("model", model)
    artifacts = {}
    artifacts[None] = []  # used for global artifacts
    table_includes = []
    settings = model_obj.settings
    # errs = []
    # model_includes = []
    if settings:
        riscv_settings = settings.riscv or RISCVSettings()
        model_settings = settings.models.get(model_name)
        model_riscv_settings = model_settings.riscv
        if model_riscv_settings is not None:
            riscv_settings = riscv_settings.merge(model_riscv_settings)
    else:
        riscv_settings = RISCVSettings()

    assert out_path.is_dir(), "Expecting an output directory"
    for set_name, set_def in model_obj.sets.items():
        if len(set_def.instructions) == 0:
            continue
        xlen = set_def.xlen
        artifacts[set_name] = []
        metrics["n_sets"] += 1
        set_dir = out_path / set_name
        ext_settings = set_def.settings
        riscv_settings_ = riscv_settings
        ext_riscv_settings = ext_settings.riscv
        if ext_riscv_settings is not None:
            riscv_settings_ = deepcopy(riscv_settings_).merge(ext_riscv_settings)
        default_features, default_xlen = get_riscv_defaults(riscv_settings_)
        if xlen is None:  # TODO: redundant?
            xlen = default_xlen

        predicate = None
        features = [*default_features]
        if ext_settings is not None:
            predicate = ext_settings.get_predicate(name=set_name)
            arch_ = ext_settings.get_arch(name=set_name)
            if arch_ is not None:
                features.append(arch_)

        mattr = build_riscv_mattr(features, xlen)

        def process_instruction_impl(instr_def, set_name, set_dir, mattr, predicate, xlen):
            includes_ = []
            priority = args.added_complexity + args.instruction_priority_bonus.get(instr_def.name, 0)
            input_file = out_path / set_name / f"{instr_def.name}.core_desc"
            attrs = instr_def.attributes
            skip = False
            if len(attrs) > 0:
                skip = Seal5InstrAttribute.SKIP_PATTERN_GEN in attrs
            if not input_file.is_file():
                skip = True
            if skip:
                return False, includes_
            # if args.patterns:
            out_name = f"{instr_def.name}.{args.ext}"
            output_file = set_dir / out_name
            if args.formats:
                out_name_fmt = f"{instr_def.name}InstrFormat.{args.ext}"
                output_file_fmt = set_dir / out_name_fmt
            install_dir = os.getenv("CDSL2LLVM_DIR", None)

            assert install_dir is not None
            install_dir = pathlib.Path(install_dir)
            try:
                test_files = cdsl2llvm.run_pattern_gen(
                    # install_dir / "llvm" / "build",
                    install_dir,
                    input_file,
                    output_file,
                    no_extend=not args.coredsl_typing,
                    skip_patterns=not args.patterns,
                    skip_formats=not args.formats,
                    ext=predicate,
                    mattr=mattr,
                    xlen=xlen,
                    verbose=args.verbose,
                    mnemonic_override=instr_def.mnemonic,
                    immediate_operands=[
                        name for name, operand in instr_def.operands.items() if isinstance(operand, Seal5ImmOperand)
                    ],
                    immediate_types={
                        name: {"width": operand.ty.width, "signed": operand.ty.is_signed_int}
                        for name, operand in instr_def.operands.items()
                        if isinstance(operand, Seal5ImmOperand)
                    },
                    generate_codegen_tests=args.generate_tests,
                    has_register_output=any(
                        Seal5OperandAttribute.OUT in operand.attributes
                        or Seal5OperandAttribute.INOUT in operand.attributes
                        for operand in instr_def.operands.values()
                    ),
                    num_register_outputs=sum(
                        Seal5OperandAttribute.OUT in operand.attributes
                        or Seal5OperandAttribute.INOUT in operand.attributes
                        for operand in instr_def.operands.values()
                    ),
                    may_load=Seal5InstrAttribute.MAY_LOAD in attrs,
                    may_store=Seal5InstrAttribute.MAY_STORE in attrs,
                    memory_instruction=(
                        Seal5InstrAttribute.MAY_LOAD in attrs or Seal5InstrAttribute.MAY_STORE in attrs
                    ),
                    dag_only=args.dag_only_memory
                    and (Seal5InstrAttribute.MAY_LOAD in attrs or Seal5InstrAttribute.MAY_STORE in attrs),
                    gisel_table=args.gisel_table,
                    gisel_max_expansion_nodes=args.gisel_max_expansion_nodes,
                    generation_profiles=args.generation_profiles if args.patterns else None,
                )
                if output_file.is_file():
                    if args.patterns:
                        contents = require_register_pair_feature(require_packed_simd_feature(output_file.read_text()))
                        contents = normalize_mixed_register_views(contents)
                        if Seal5InstrAttribute.IS_BRANCH in attrs:
                            # Imported DAG patterns must never enter the GlobalISel tables.
                            contents = cdsl2llvm.lower_branch_patterns_to_riscv(contents)
                        if args.dag_only_memory and (
                            Seal5InstrAttribute.MAY_LOAD in attrs or Seal5InstrAttribute.MAY_STORE in attrs
                        ):
                            contents = cdsl2llvm.ignore_gisel_patterns(contents)
                        output_file.write_text(contents)
                    if args.patterns and priority:
                        contents = output_file.read_text()
                        output_file.write_text(
                            contents.replace(
                                "def : Pat<", f"let AddedComplexity = {priority} in def : Pat<"
                            )
                        )
                    if args.patterns and args.gisel_table:
                        table = output_file.with_suffix(".inc")
                        assert table.is_file() and table.read_text().strip(), f"Missing GISel matchers: {table}"
                        if priority:
                            table.write_text(
                                table.read_text().replace(
                                    "RuleMatcherScores[RM.getRuleID()] = 16;",
                                    f"RuleMatcherScores[RM.getRuleID()] = {16 + priority};",
                                )
                            )
                        table_path = f"seal5/{set_name}/{table.name}"
                        artifacts[set_name].append(File(f"llvm/utils/TableGen/{table_path}", src_path=table))
                        table_includes.append(f'#include "{table_path}"')
                    if args.formats:
                        file_artifact_fmt_dest = f"llvm/lib/Target/RISCV/seal5/{set_name}/{out_name_fmt}"
                        file_artifact_fmt = File(file_artifact_fmt_dest, src_path=output_file_fmt)
                        file_artifact_fmt.owned_by(set_name, instr_def.name)
                        artifacts[set_name].append(file_artifact_fmt)
                        include_path_fmt = f"{set_name}/{out_name_fmt}"
                        includes_.append(include_path_fmt)
                    if args.patterns:
                        file_artifact_dest = f"llvm/lib/Target/RISCV/seal5/{set_name}/{out_name}"
                        file_artifact = File(file_artifact_dest, src_path=output_file)
                        file_artifact.owned_by(set_name, instr_def.name)
                        artifacts[set_name].append(file_artifact)
                        include_path = f"{set_name}/{out_name}"
                        includes_.append(include_path)
                    if args.generate_tests:
                        # for test_file, test_content in test_files.items():
                        for test_file in test_files:
                            test_artifact = generated_test_artifact(test_file)
                            artifacts[set_name].append(test_artifact)
                else:
                    return False, includes_
            except AssertionError:
                return False, includes_
                # errs.append((insn_name, str(ex)))
            return True, includes_

        def process_instrunction(instr_def, set_name, set_dir, mattr, predicate, xlen):
            output = set_dir / f"{instr_def.name}.{args.ext}"
            skipped = (
                Seal5InstrAttribute.SKIP_PATTERN_GEN in instr_def.attributes
                or not (set_dir / f"{instr_def.name}.core_desc").is_file()
            )
            output.with_suffix(".test-generation.json").unlink(missing_ok=True)
            if not skipped:
                pathlib.Path(str(output) + ".stats").unlink(missing_ok=True)
            status = "skipped" if skipped else "failed"
            try:
                result = process_instruction_impl(instr_def, set_name, set_dir, mattr, predicate, xlen)
                if not skipped and result[0] and output.is_file():
                    status = "success"
                return result
            finally:
                stat_path = pathlib.Path(str(output) + ".stats")
                if not skipped and stat_path.is_file():
                    data = yaml.safe_load(stat_path.read_text())
                    measured = data.get("seal5", {})
                    measured["tablegen_bytes"] = output.stat().st_size if output.is_file() else 0
                    if args.formats:
                        fmt_path = set_dir / f"{instr_def.name}InstrFormat.{args.ext}"
                        measured["tablegen_bytes"] += fmt_path.stat().st_size if fmt_path.is_file() else 0
                    table = output.with_suffix(".inc")
                    if mode == "gisel_table" and status == "success" and table.is_file():
                        target = f"llvm/utils/TableGen/seal5/{set_name}/{table.name}"
                        patch = "".join(
                            difflib.unified_diff(
                                [],
                                table.read_text().splitlines(keepends=True),
                                fromfile="/dev/null",
                                tofile=f"b/{target}",
                            )
                        )
                        patch_path = table.with_suffix(".inc.patch")
                        patch_path.write_text(patch, encoding="utf-8")
                        measured["gisel_table_bytes"] = table.stat().st_size
                        measured["gisel_table_patch_bytes"] = patch_path.stat().st_size
                    data["seal5"] = measured
                    stat_path.write_text(yaml.safe_dump(data), encoding="utf-8")
                row = {
                    "model": model_name,
                    "set": set_name,
                    "instruction": instr_def.name,
                    "mode": mode,
                    "status": status,
                    **instruction_metrics(output, mode, status),
                    **test_generation_summary(output, status),
                }
                with measurement_lock:
                    measurements.append(row)

        includes = []
        with ThreadPoolExecutor(args.parallel) as executor:
            futures = []
            for instr_def in set_def.instructions.values():
                future = executor.submit(process_instrunction, instr_def, set_name, set_dir, mattr, predicate, xlen)
                futures.append(future)
            results = []
            for future in as_completed(futures):
                result_, includes_ = future.result()
                results.append(result_)
                if result_:
                    includes.extend(includes_)
        if args.patterns and args.generate_tests and not args.gisel_table:
            allow_equivalent_encodings(set_dir, set_def.instructions.values())
        if len(includes) > 0:
            set_includes_str = "\n".join([f'include "seal5/{inc}"' for inc in sorted(includes)])
            if len(set_includes_str.strip()) > 0:
                set_includes_artifact_dest = f"llvm/lib/Target/RISCV/seal5/{set_name}.td"
                set_name_lower = set_name.lower()
                key = f"{set_name_lower}_set_td_includes"
                set_includes_artifact = NamedPatch(set_includes_artifact_dest, key=key, content=set_includes_str)
                artifacts[set_name].append(set_includes_artifact)
                # model_includes.append(f"{set_name}.td")
    # if len(model_includes) > 0:
    #     model_includes_str = "\n".join([f'include "seal5/{inc}"' for inc in model_includes])
    #     model_includes_artifact_dest = "llvm/lib/Target/RISCV/seal5.td"
    #     key = "seal5_td_includes"
    #     model_includes_artifact = NamedPatch(model_includes_artifact_dest, key, content=model_includes_str)
    #     artifacts[None].append(model_includes_artifact)
    # if len(errs) > 0:
    #     # print("errs", errs)
    #     for insn_name, err_str in errs:
    #         print("Err:", insn_name, err_str)
    #         input("!")
    #         cdsl2llvm.
    #         out_path_ = out_path / set_name / f"{instr_def.name}.{args.ext}"
    #         out_path_.parent.mkdir(exist_ok=True)
    if not args.splitted:
        combine_tablegen_artifacts(artifacts, out_path, "Patterns", ext=args.ext)
    normalize_tablegen_artifacts(artifacts, ext=args.ext)
    if table_includes:
        artifacts[None].append(
            NamedPatch(
                "llvm/utils/TableGen/GlobalISelEmitter.cpp",
                key="gisel_table",
                content="\n".join(sorted(table_includes)),
            )
        )
    measurements.sort(key=lambda row: (row["set"], row["instruction"]))
    totals = aggregate(measurements)
    metrics.update(totals)
    metrics["n_processed_sets"] = len({row["set"] for row in measurements if row["n_processed_instructions"]})
    metrics["generation_wall_time_s"] = time.perf_counter() - generation_started
    for status in ("skipped", "failed", "success"):
        metrics[f"{status}_instructions"] = [row["instruction"] for row in measurements if row["status"] == status]
    manifest = out_path / "pattern_gen_manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "instructions": measurements}, indent=2) + "\n")
    report = report_rows(measurements)
    report[-1]["generation_wall_time_s"] = metrics["generation_wall_time_s"]
    (out_path / "pattern_gen_report.json").write_text(json.dumps(report, indent=2) + "\n")
    pd.DataFrame(report).to_csv(out_path / "pattern_gen_report.csv", index=False)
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
