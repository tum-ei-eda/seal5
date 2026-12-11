# SPDX-License-Identifier: Apache-2.0
"""Bounded constant-input tests; production patterns are never specialized."""

import itertools
import math
import re
import subprocess

FUNCTION = re.compile(r"(?m)^define [^\n]+\{\n[\s\S]*?^}")


def immediate_values(width, signed):
    if not isinstance(width, int) or not 1 <= width <= 64:
        raise ValueError("Immediate width must be between 1 and 64")
    low = -(1 << (width - 1)) if signed else 0
    high = (1 << (width - int(signed))) - 1
    if width <= 6:
        return list(range(low, high + 1))
    values = {low, low + 1, high - 1, high, -1, 0, 1}
    for bit in range(width):
        for value in (1 << bit, -(1 << bit)):
            values.update((value - 1, value, value + 1))
    return sorted(v for v in values if low <= v <= high)


def immediate_combinations(operands, budget=256):
    """Exhaust small products; otherwise vary each field around zero/boundaries."""
    names = list(operands)
    values = [immediate_values(**operands[name]) for name in names]
    total = math.prod(len(v) for v in values)
    if total <= budget:
        return [dict(zip(names, row)) for row in itertools.product(*values)], True
    base = [0 if 0 in v else v[0] for v in values]
    rows = [tuple(base), tuple(v[0] for v in values), tuple(v[-1] for v in values)]
    # Round-robin fields so a wide first field cannot consume the entire budget.
    ordered = [list(dict.fromkeys([v[0], v[-1], *v])) for v in values]
    for index in range(max(map(len, ordered))):
        for field, choices in enumerate(ordered):
            if index < len(choices):
                row = base.copy()
                row[field] = choices[index]
                rows.append(tuple(row))
    rows = list(dict.fromkeys(rows))[:budget]
    return [dict(zip(names, row)) for row in rows], False


def specialize_immediate_tests(contents, operands, opt, budget=256):
    """Clone generated semantic IR with named immediate arguments made constant.

    LLVM validates/optimizes the clones, including encoded llvm.assume constraints.
    Impossible or poison-only variants are recorded and excluded, never accepted
    as successful instruction-selection tests.
    """
    functions = list(FUNCTION.finditer(contents))
    if len(functions) != 1:
        raise ValueError("Expected one symbolic semantic function")
    function = functions[0]
    header, body = function.group().split("\n", 1)
    match = re.search(r"@([\w.]+)\((.*)\)([^()]*)\{$", header)
    if match is None:
        raise ValueError("Unsupported semantic function signature")
    name, arguments, _ = match.groups()
    params = arguments.split(",")
    found = {}
    kept = []
    for parameter in params:
        arg = re.fullmatch(r"\s*i(\d+)\s+(?:[\w]+\s+)*%([\w.]+)\s*", parameter)
        if arg and arg[2] in operands:
            found[arg[2]] = int(arg[1])
        else:
            kept.append(parameter)
    if set(found) != set(operands):
        raise ValueError("Immediate metadata does not match semantic IR parameters")
    for operand, ty in operands.items():
        if ty["width"] > found[operand]:
            raise ValueError("Immediate does not fit its semantic IR argument")
    combinations, exhaustive = immediate_combinations(operands, budget)
    clones, inventory = [], {}
    for combination in combinations:
        suffix = "_".join("n" + str(-v) if v < 0 else str(v) for v in combination.values())
        variant = name + "_" + suffix
        clone_header = header[: match.start()] + "@" + variant + "(" + ",".join(kept) + ")" + match[3] + "{"
        clone_body = body
        for operand, value in combination.items():
            clone_body = re.sub(r"%" + re.escape(operand) + r"(?![\w.])", str(value), clone_body)
        clones.append(clone_header + "\n" + clone_body)
        inventory[variant] = combination
    module = contents[: function.start()] + "\n\n".join(clones) + contents[function.end() :]
    result = subprocess.run(
        [str(opt), "-S", "-passes=default<O3>", "-o", "-"],
        input=module,
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
    )
    excluded = {}

    def retain(match):
        name = re.search(r"@([\w.]+)\(", match.group())[1]
        if re.search(r"\bunreachable\b|\b(?:store|ret) [^\n]*\b(?:poison|undef)\b", match.group()):
            excluded[name] = "invalid or undefined constant specialization"
            return ""
        return match.group()

    optimized = FUNCTION.sub(retain, result.stdout)
    retained = {re.search(r"@([\w.]+)\(", f.group())[1] for f in FUNCTION.finditer(optimized)}
    if retained != set(inventory) - set(excluded):
        raise ValueError("Optimizer changed specialization inventory unexpectedly")
    if not retained:
        raise ValueError("No valid constant specializations remain")
    return optimized, {
        "status": "generated",
        "strategy": "constant-immediate-inputs",
        "exhaustive": exhaustive and all(v["width"] <= 6 for v in operands.values()),
        "functions": {n: v for n, v in inventory.items() if n in retained},
        "excluded": excluded,
        "budget": budget,
    }
