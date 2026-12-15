# SPDX-License-Identifier: Apache-2.0
"""Generate SelectionDAG and GlobalISel rules from shared or selector-specific settings.

Legality is a user assertion of target support, not inferred instruction support.
"""

import argparse
import re
from seal5.index import NamedPatch, write_index_yaml
from seal5.settings import Seal5Settings
from seal5.api import Seal5Backend

# Semantic names whose type-index-zero meaning agrees between the selectors.
SHARED = {
    op: (op, "G_" + op)
    for op in (
        "ADD",
        "SUB",
        "MUL",
        "AND",
        "OR",
        "XOR",
        "SMIN",
        "SMAX",
        "UMIN",
        "UMAX",
        "CTPOP",
        "BSWAP",
        "BITREVERSE",
    )
}

ACTIONS = {
    "dagisel": {"legal": "Legal", "lower": "Expand", "expand": "Expand", "custom": "Custom"},
    "gisel": {"legal": "legalFor", "lower": "lowerFor", "custom": "customFor"},
}


def items(value, what):
    result = [value] if isinstance(value, str) else value
    if not isinstance(result, list) or not result or not all(isinstance(v, str) for v in result):
        raise ValueError(f"{what} must be a nonempty string or list of strings")
    return result


def identifier(value):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", value):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value


def type_expr(ty, selector):
    # LLT supports non-MVT widths; retain legacy selector-specific GISel types.
    if selector == "gisel":
        if re.fullmatch(r"[isf][1-9][0-9]*", ty):
            return f"LLT::scalar({ty[1:]})"
        vector = re.fullmatch(r"v([1-9][0-9]*)i([1-9][0-9]*)", ty)
        if vector:
            return f"LLT::fixed_vector({vector[1]}, LLT::scalar({vector[2]}))"
    if re.fullmatch(r"[is](1|8|16|32|64|128)|f(16|32|64|128)", ty):
        if selector == "dagisel":
            return "MVT::" + ("i" + ty[1:] if ty[0] == "s" else ty)
        return f"LLT::scalar({ty[1:]})"
    m = re.fullmatch(r"v(1|2|4|8|16|32|64)[i](8|16|32|64)", ty)
    if m:
        return "MVT::" + ty if selector == "dagisel" else f"LLT::fixed_vector({m[1]}, LLT::scalar({m[2]}))"
    if selector == "gisel" and re.fullmatch(r"p[0-9]+", ty):
        return f"LLT::pointer({ty[1:]}, XLen)"
    raise ValueError(f"Unsupported {selector} type: {ty}")


def opcode(name, selector, shared=False):
    if name in SHARED:
        return SHARED[name][selector == "gisel"]
    if shared:
        raise ValueError(f"No shared legalization mapping for {name}; use selector-specific rules")
    prefix = "ISD::" if selector == "dagisel" else "TargetOpcode::"
    name = name.removeprefix(prefix)
    identifier(name)
    if selector == "gisel" and not name.startswith("G_"):
        raise ValueError(f"GlobalISel opcode must start with G_: {name}")
    return name


def normalized(rules, selector, shared=False):
    for rule in rules or []:
        if rule.action not in ACTIONS[selector] or (shared and rule.action == "expand"):
            raise ValueError(f'Unsupported {"shared" if shared else selector} action: {rule.action}')
        if rule.xlen not in (None, 32, 64):
            raise ValueError("xlen must be 32 or 64")
        guards = items(rule.onlyif, "onlyif") if rule.onlyif is not None else []
        guards = tuple(sorted(set(identifier(v) for v in guards)))
        for name in items(rule.name, "name"):
            op = opcode(name, selector, shared)
            for ty in items(rule.types, "types"):
                if shared and not re.fullmatch(r"[is](1|8|16|32|64|128)|v(1|2|4|8|16|32|64)i(8|16|32|64)", ty):
                    raise ValueError(f"Shared integer operation {name} requires an integer type")
                # Validate both representations even when generating only one selector.
                if shared:
                    type_expr(ty, "dagisel")
                    type_expr(ty, "gisel")
                expr = type_expr(ty, selector)
                yield (op, expr, guards, rule.xlen), rule.action


def generate(settings, selector, defaults=None):
    """Selector-specific entries replace shared entries for the same guarded key."""
    if selector not in ACTIONS:
        raise ValueError(selector)
    unknown = set(settings or {}) - {"common", "dagisel", "gisel"}
    if unknown:
        raise ValueError(f"Unknown legalization selectors: {sorted(unknown)}")
    merged = dict(normalized(defaults, selector, shared=True))
    for key in ["common", selector]:
        group = (settings or {}).get(key)
        seen = {}
        for rule, action in normalized(group.ops if group else [], selector, key == "common"):
            if rule in seen and seen[rule] != action:
                raise ValueError(f"Conflicting {key} rules for {rule[0]}")
            seen[rule] = action
        for rule, action in seen.items():
            merged.pop(rule, None)
            merged[rule] = action
    lines = []
    ordered = list(merged.items())
    if selector == "gisel":
        ordered.reverse()  # First-match GISel implements the same last-rule-wins policy as DAG.
    for (op, ty, guards, xlen), action in ordered:
        target = "Subtarget" if selector == "dagisel" else "ST"
        conditions = [f"{target}.{g[0].lower() + g[1:]}()" for g in guards]
        if xlen is not None:
            conditions.append(("!" if xlen == 32 else "") + target + ".is64Bit()")
        if selector == "dagisel":
            line = f"setOperationAction(ISD::{op}, {ty}, {ACTIONS[selector][action]});"
        else:
            line = f"getActionDefinitionsBuilder(TargetOpcode::{op}).{ACTIONS[selector][action]}({{{ty}}});"
        if conditions:
            line = f'if ({" && ".join(conditions)})\n  ' + line
        lines.append(line)
    return "\n".join(lines) + ("\n" if lines else "")


def get_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("top_level")
    p.add_argument("--yaml", required=True)
    p.add_argument("--output", "-o", required=True)
    p.add_argument("--index")
    p.add_argument("--log", default="warning")
    p.add_argument("--selector", choices=list(ACTIONS), required=True)
    return p


def run(a):
    settings = Seal5Settings.from_yaml_file(a.yaml)
    for name, model in (settings.models or {}).items():
        if model.riscv and model.riscv.legalization:
            raise ValueError(f"{name}: place legalization rules under top-level riscv.legalization")
    if settings.riscv and settings.riscv.operations:
        raise ValueError("Place semantic operation mappings under models.<name>.riscv.operations")
    # Global rules only: model-specific instruction mappings contribute their own guarded rules.
    from seal5.operations import legalization_defaults

    content = generate(
        settings.riscv.legalization if settings.riscv else None, a.selector, legalization_defaults(settings, a.selector)
    )
    from pathlib import Path

    out = Path(a.output)
    out.write_text(content)
    if a.index:
        index = Path(a.index)
        if content:
            dest, key = (
                ("llvm/lib/Target/RISCV/RISCVISelLowering.cpp", "legal_ops")
                if a.selector == "dagisel"
                else ("llvm/lib/Target/RISCV/GISel/RISCVLegalizerInfo.cpp", "riscv_legalizer_info")
            )
            write_index_yaml(index, [NamedPatch(dest, key=key, content=content)], {}, content=True)
        elif index.exists():
            index.unlink()  # Do not reuse stale generation output after disabling all rules.


class RiscvLegalizerBackend(Seal5Backend):
    get_parser = staticmethod(get_parser)
    run = staticmethod(run)


def main(argv=None):
    return RiscvLegalizerBackend.main(argv)


if __name__ == "__main__":
    main()
