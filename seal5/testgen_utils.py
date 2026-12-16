#
# Copyright (c) 2023 TUM Department of Electrical and Computer Engineering.
#
# This file is part of Seal5.
# See https://github.com/tum-ei-eda/seal5.git for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Collect generated tests and rewrite instruction selector checks."""


def collect_generated_test_files(index_file):
    import yaml

    with open(index_file, "r", encoding="utf-8") as file:
        index = yaml.safe_load(file)

    global_artifacts = index["artifacts"]
    ext_artifacts = sum([ext["artifacts"] for ext in index["extensions"]], [])
    all_artifacts = global_artifacts + ext_artifacts
    ret = []
    for artifact in all_artifacts:
        if artifact.get("is_test", False):
            dest_path = artifact["dest_path"]
            if dest_path.startswith("llvm/test/"):
                dest_path = dest_path.replace("llvm/test/", "")
            elif dest_path.startswith("./llvm/test/"):
                dest_path = dest_path.replace("./llvm/test/", "")
            ret.append(dest_path)
    return ret


def identity_test_checks(contents, xlen):
    """Check direct scalar writebacks by value, rather than demand an opcode."""
    import re

    if xlen not in (32, 64):
        return contents

    def rewrite(match):
        header, body = match.group(1), match.group(2)
        instructions = [
            line.strip() for line in body.splitlines() if line.strip() and not line.lstrip().startswith(";")
        ]
        name = re.search(r"@([\w.]+)", header).group(1)
        if instructions == ["ret void"]:
            # Optimized side-effect-free constant cases (e.g. accumulate zero).
            checks = [
                f"  ; RV{xlen}-MIR-LABEL: name: {name}",
                f"  ; RV{xlen}-MIR: PseudoRET",
                f"  ; RV{xlen}-ASM-LABEL: {name}:",
                f"  ; RV{xlen}-ASM: ret",
            ]
            return header + "\n  ; No-op specialization.\n" + "\n".join(checks) + "\n  ret void\n}"
        if len(instructions) != 2 or instructions[-1] != "ret void":
            return match.group()
        store = re.fullmatch(
            r"store i" + str(xlen) + r" (%[\w.]+|0), ptr (%[\w.]+), align \d+(?:, ![^\n]+)?", instructions[0]
        )
        parameters = re.findall(r"\b(ptr|i\d+)\b[^%]*?(%[\w.]+)(?=[,)])", header.split("(", 1)[1])
        if store is None or not parameters or len(parameters) > 8:
            return match.group()
        if any(ty not in ("ptr", f"i{xlen}") for ty, _ in parameters):
            return match.group()
        args = [name for _, name in parameters]
        value, dest = store.groups()
        if value == "0" and dest in args:
            di = args.index(dest)
            if parameters[di][0] != "ptr":
                return match.group()
            variable = re.sub(r"\W", "_", name)
            opcode = "SW" if xlen == 32 else "SD"
            checks = [
                f"  ; RV{xlen}-MIR-LABEL: name: {name}",
                f"  ; RV{xlen}-MIR: [[{variable}_D:%[0-9]+]]:{{{{gpr[a-z0-9_]*}}}} = COPY $x{10 + di}",
                f"  ; RV{xlen}-MIR: [[{variable}_Z:%[0-9]+]]:{{{{gpr[a-z0-9_]*}}}} = COPY $x0",
                f"  ; RV{xlen}-MIR: {opcode} {{{{(killed )?}}}}[[{variable}_Z]], {{{{(killed )?}}}}[[{variable}_D]], 0",
                f"  ; RV{xlen}-MIR-NEXT: PseudoRET",
                f"  ; RV{xlen}-ASM-LABEL: {name}:",
                f"  ; RV{xlen}-ASM: {opcode.lower()} zero, 0(a{di})",
                f"  ; RV{xlen}-ASM-NEXT: ret",
            ]
            return (
                header
                + "\n  ; Constant-zero specialization.\n"
                + "\n".join(checks)
                + "\n  "
                + "\n  ".join(instructions)
                + "\n}"
            )
        if value not in args or dest not in args:
            return match.group()
        vi, di = args.index(value), args.index(dest)
        if parameters[vi][0] != f"i{xlen}" or parameters[di][0] != "ptr":
            return match.group()
        name = re.search(r"@([\w.]+)", header).group(1)
        variable = re.sub(r"\W", "_", name)
        opcode = "SW" if xlen == 32 else "SD"
        prefix = f"RV{xlen}"
        checks = [
            "  ; Identity specialization: validate the original input writeback.",
            f"  ; {prefix}-MIR-LABEL: name: {name}",
            f"  ; {prefix}-MIR-DAG: [[{variable}_D:%[0-9]+]]:{{{{gpr[a-z0-9_]*}}}} = COPY $x{10 + di}",
            f"  ; {prefix}-MIR-DAG: [[{variable}_V:%[0-9]+]]:{{{{gpr[a-z0-9_]*}}}} = COPY $x{10 + vi}",
            f"  ; {prefix}-MIR: {opcode} {{{{(killed )?}}}}[[{variable}_V]], {{{{(killed )?}}}}[[{variable}_D]], 0",
            f"  ; {prefix}-MIR-NEXT: PseudoRET",
            f"  ; {prefix}-ASM-LABEL: {name}:",
            f"  ; {prefix}-ASM: {opcode.lower()} a{vi}, 0(a{di})",
            f"  ; {prefix}-ASM-NEXT: ret",
        ]
        return header + "\n" + "\n".join(checks) + "\n  " + "\n  ".join(instructions) + "\n}"

    return re.sub(r"(?m)^(define [^\n]+\{)\n([\s\S]*?)^}", rewrite, contents)


def selector_test_contents(contents, dag_only=False):
    """Return separate lit files, retaining unsupported selectors explicitly."""
    import re

    # Join continued RUN lines before filtering whole commands.
    lines = contents.splitlines()
    commands, body = [], []
    current = ""
    for line in lines:
        match = re.match(r"\s*; RUN:\s*(.*)", line)
        if match:
            current += match.group(1).rstrip("\\").rstrip() + " "
            if not match.group(1).endswith("\\"):
                commands.append(current.strip())
                current = ""
        else:
            body.append(line)
    if current:
        raise ValueError("Unterminated RUN command")
    result = {}
    for selector, flag, stop in [
        ("sdag", "-global-isel=0", "finalize-isel"),
        ("gisel", "-global-isel=1 -global-isel-abort=1", "instruction-select"),
    ]:
        selected = []
        for command in commands:
            converted = re.sub(r"-global-isel=[01](?: -global-isel-abort=1)?", flag, command)
            converted = re.sub(r"-stop-after=(?:instruction-select|finalize-isel)", "-stop-after=" + stop, converted)
            if converted not in selected:
                selected.append(converted)
        header = [f"; SEAL5-SELECTOR: {selector}"]
        if selector == "gisel" and dag_only:
            header += ["; UNSUPPORTED: true", "; GlobalISel excluded by generation policy/expansion budget."]
        header += ["; RUN: " + command for command in selected]
        result[selector] = "\n".join(header + body) + "\n"
    return result
