# SPDX-License-Identifier: Apache-2.0
"""Install rules with the ordering required by each LLVM legalizer."""

import difflib
import re


def mask_cpp(source):
    """Hide comments and literals while preserving source offsets."""
    return re.sub(
        r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
        lambda m: "".join("\n" if c == "\n" else " " for c in m[0]),
        source,
        flags=re.S,
    )


def closing(text, start, opening="{", ending="}"):
    depth = 0
    for pos in range(start, len(text)):
        if text[pos] == opening:
            depth += 1
        elif text[pos] == ending:
            depth -= 1
            if depth == 0:
                return pos
    raise ValueError("Unbalanced LLVM source; legalization patch not generated")


def unshare_builders(source, opcodes):
    """Split chained builder groups touched by user rules; preserve other rules.

    Shared named builders require a source-specific transformation and are
    rejected rather than silently aliasing different user rules. Seal5's
    existing min/max preparation handles the older named min/max builder.
    """
    pattern = r"getActionDefinitionsBuilder\(\s*\{\s*(G_\w+(?:\s*,\s*G_\w+)*)\s*\}\s*\)"
    for match in reversed(list(re.finditer(pattern, mask_cpp(source)))):
        group = re.findall(r"G_\w+", match[1])
        if not set(group) & opcodes:
            continue
        start = source.rfind("\n", 0, match.start()) + 1
        if source[start : match.start()].strip() or source[: match.start()].rstrip().endswith("="):
            if set(group) == {"G_UMAX", "G_UMIN", "G_SMAX", "G_SMIN"}:
                from seal5.tools.cdsl2llvm import split_minmax_legalizer_actions

                return unshare_builders(split_minmax_legalizer_actions(source), opcodes)
            raise ValueError(f"Cannot safely split named GlobalISel builder for {group}; source preserved")
        masked = mask_cpp(source)
        end = match.end()
        # Skip nested calls and lambdas, including semicolons in lambda bodies.
        while end < len(source) and masked[end] != ";":
            if masked[end] in "({[":
                end = closing(masked, end, masked[end], {"(": ")", "{": "}", "[": "]"}[masked[end]])
            end += 1
        if end == len(source):
            raise ValueError("Unterminated GlobalISel rule chain")
        end += 1
        indent = source[start : match.start()]
        block = source[match.end() : end]
        replacement = indent + "for (unsigned Seal5Opcode : {" + ", ".join(group) + "}) {\n"
        replacement += indent + "  getActionDefinitionsBuilder(Seal5Opcode)" + block + "\n" + indent + "}"
        source = source[:start] + replacement + source[end:]
    return source


def install(source, content, selector):
    """DAG rules are last-wins; GISel rules are first-match-wins."""
    key = "legal_ops" if selector == "dagisel" else "riscv_legalizer_info"
    marker = re.compile(
        r"(?m)^// [^\n]* - " + key + r" - INSERTION_START\n.*?^// [^\n]* - " + key + r" - INSERTION_END[^\n]*\n?", re.S
    )
    matches = list(marker.finditer(source))
    if len(matches) != 1:
        raise ValueError(f"Expected one {key} insertion marker")
    match = matches[0]
    lines = match[0].splitlines()
    block = lines[0] + "\n" + content + lines[-1] + "\n"
    if selector == "gisel":
        source = source[: match.start()] + block + source[match.end() :]
        opcodes = set(re.findall(r"TargetOpcode::(G_\w+)", content))
        return unshare_builders(source, opcodes)
    source = source[: match.start()] + source[match.end() :]
    masked = mask_cpp(source)
    constructor = masked.index("RISCVTargetLowering::RISCVTargetLowering(")
    body = masked.index("{", constructor)
    end = closing(masked, body)
    separator = "" if source[:end].endswith("\n\n") else "\n"
    return source[:end] + separator + block + source[end:]


def materialize(index, llvm_dir, output, selector):
    """Read the generated artifact, preserving its exact configuration snapshot."""
    import yaml
    from pathlib import Path
    from . import rotates

    data = yaml.safe_load(Path(index).read_text())
    # Index serialization is shared with the normal patch injector.
    artifacts = data["artifacts"]
    if len(artifacts) not in (1, 2):
        raise ValueError("Expected one legalization artifact and an optional rotate combine")
    diffs = []
    for i, artifact in enumerate(artifacts):
        path = artifact["dest_path"]
        if i and (artifact["key"] != rotates.KEY or path != rotates.PATHS[selector]):
            raise ValueError("Unexpected legalization artifact")
        original = (llvm_dir / path).read_text()
        transform = rotates.install if i else install
        updated = transform(original, artifact["content"], selector)
        diffs.extend(
            difflib.unified_diff(
                original.splitlines(True), updated.splitlines(True), fromfile="a/" + path, tofile="b/" + path
            )
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(diffs))
