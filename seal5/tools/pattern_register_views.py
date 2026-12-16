# SPDX-License-Identifier: Apache-2.0
"""Keep repeated packed/scalar operands consistent in extracted DAG patterns."""

import re

from seal5.tools.pattern_profiles import RULE


def normalize_mixed_register_views(contents):
    """Represent packed views of a repeated scalar operand by explicit bitcasts.

    LLVM can combine only part of an expression into packed arithmetic. Its
    extracted pattern then names the same operand with incompatible register
    classes. Keep the scalar leaf and express the packed view as a bitcast;
    merely renaming the leaf would lose the equality constraint.
    """

    def normalize(rule):
        text = rule.group()
        start = text.index("Pat<") + len("Pat<")
        depth = 0
        end = None
        for index in range(start, len(text)):
            char = text[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 0:
                end = index
                break
        if end is None:
            return text
        source = text[start:end]
        scalar_names = set(re.findall(r"\bGPR:\$(\w+)\b", source))

        def packed(match):
            lanes, name = match.groups()
            if name not in scalar_names:
                return match.group()
            ty = "v2i16" if lanes == "2" else "v4i8"
            return f"({ty} (bitconvert (i32 GPR:${name})))"

        source = re.sub(r"\bGPR32V([24]):\$(\w+)\b", packed, source)
        return text[:start] + source + text[end:]

    return RULE.sub(normalize, contents)
