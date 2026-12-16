# SPDX-License-Identifier: Apache-2.0
"""Publish instruction-local TableGen artifacts as deterministic per-set files."""

from pathlib import Path
import re

from seal5.index import File, NamedPatch


def combine_tablegen_artifacts(artifacts, output_dir, kind, ext="td"):
    """Combine only TableGen files referenced by this writer's set include patch.

    Keep extraction intermediates, tests and other artifacts untouched. Reading
    the explicit artifact list (not a directory glob) excludes stale outputs of
    skipped/failed instructions. Each input retains its predicates and ordering.
    """
    for set_name, items in artifacts.items():
        if set_name is None:
            continue
        root = Path("llvm/lib/Target/RISCV")
        includes = next(
            (
                item
                for item in items
                if isinstance(item, NamedPatch) and item.key == f"{set_name.lower()}_set_td_includes"
            ),
            None,
        )
        if includes is None:
            continue
        files = {str(item.dest_path): item for item in items if isinstance(item, File) and not item.is_test}
        groups = {}
        owners = {}
        consumed = set()
        for inc in re.findall(r'^include "([^"]+)"$', includes.content, re.M):
            dest = str(root / inc)
            item = files.get(dest)
            if item is None or Path(dest).suffix != f".{ext}":
                raise ValueError(f"Missing TableGen artifact for include {inc}")
            group = "InstrFormats" if Path(dest).name.endswith(f"InstrFormat.{ext}") else kind
            content = item.content if item.content is not None else Path(item.src_path).read_text(encoding="utf-8")
            groups.setdefault(group, []).append(f"// {Path(dest).name}\n{content.rstrip()}\n")
            owners.setdefault(group, []).append(getattr(item, "provenance", {}))
            consumed.add(dest)
        combined = []
        new_includes = []
        # Formats must precede patterns that reference them.
        for group in sorted(groups, key=lambda group: (group != "InstrFormats", group)):
            name = f"{set_name}{group}.{ext}"
            source = Path(output_dir) / name
            source.write_text("\n".join(groups[group]), encoding="utf-8")
            artifact = File(str(root / "seal5" / name), src_path=source)
            artifact.provenance = {
                key: sorted({value for owner in owners[group] for value in owner.get(key, [])})
                for key in ("sets", "extensions", "instructions")
            }
            combined.append(artifact)
            new_includes.append(f'include "seal5/{name}"')
        includes.content = "\n".join(new_includes) + "\n"
        artifacts[set_name] = [item for item in items if str(item.dest_path) not in consumed] + combined


def normalize_tablegen_artifacts(artifacts, ext="td"):
    """Limit blank runs in published TableGen files before patch generation."""
    for items in artifacts.values():
        for item in items:
            if not isinstance(item, File) or item.is_test or Path(item.dest_path).suffix != f".{ext}":
                continue
            content = item.content if item.content is not None else Path(item.src_path).read_text(encoding="utf-8")
            lines = []
            blanks = 0
            for line in content.splitlines():
                blanks = blanks + 1 if not line.strip() else 0
                if blanks <= 2:
                    lines.append("" if blanks else line)
            while lines and not lines[-1]:
                lines.pop()
            normalized = "\n".join(lines) + "\n"
            if item.content is not None:
                item.content = normalized
            else:
                Path(item.src_path).write_text(normalized, encoding="utf-8")
