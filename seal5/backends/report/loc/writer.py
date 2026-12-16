# SPDX-License-Identifier: Apache-2.0
"""Original inputs, effective configuration and net LLVM source size report."""

import argparse
import csv
import difflib
import io
import json
import subprocess
from collections import defaultdict
from pathlib import Path

import yaml

from seal5.settings import Seal5Settings
from seal5.source_metrics import code_lines, source_size


def compiler_changes(directory, base):
    """Measure tracked source changes, including staged and unstaged modifications."""
    if not base:
        raise ValueError("No recorded LLVM base commit")

    def git(*args):
        return subprocess.check_output(["git", "-C", str(directory), *args], stderr=subprocess.PIPE)

    base = git("rev-parse", "--verify", f"{base}^{{commit}}").decode().strip()
    names = git("diff", "--name-status", "-z", "--no-renames", base).decode().split("\0")
    files = [(names[i], names[i + 1]) for i in range(0, len(names) - 1, 2)]
    suffixes = {".td", ".cpp", ".h", ".c", ".cc", ".inc", ".ll", ".s", ".py", ".cmake", ".txt"}
    files = [(status, name) for status, name in files if Path(name).suffix in suffixes]
    requests = [f"{base}:{name}" for status, name in files if status != "A"]
    if any("\n" in name for name in requests):
        raise ValueError("Source filename contains a newline")
    blobs = (
        io.BytesIO(
            subprocess.check_output(
                ["git", "-C", str(directory), "cat-file", "--batch"], input=("\n".join(requests) + "\n").encode()
            )
        )
        if requests
        else io.BytesIO()
    )
    old_files = {}
    for name in requests:
        header = blobs.readline().split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"Cannot read base source {name}")
        old_files[name] = blobs.read(int(header[2])).decode("utf-8", errors="replace")
        blobs.read(1)
    rows = []
    for status, name in files:
        old = old_files.get(f"{base}:{name}", "")
        new = "" if status == "D" else (Path(directory) / name).read_text(errors="replace")
        kind = Path(name).suffix
        old_flags, new_flags = code_lines(old, kind), code_lines(new, kind)
        added = removed = added_nonblank = 0
        old_lines, new_lines = old.splitlines(), new.splitlines()
        for op, a, b, c, d in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
            if op != "equal":
                removed += sum(old_flags[a:b])
                added += sum(new_flags[c:d])
                added_nonblank += sum(bool(line.strip()) for line in new_lines[c:d])
        group = "tests" if any(part in ("test", "tests", "unittests") for part in Path(name).parts) else "compiler"
        rows.append(
            dict(
                path=name,
                group=group,
                status=status,
                added_loc=added,
                removed_loc=removed,
                added_nonblank=added_nonblank,
            )
        )
    return base, rows


def write_csv(path, rows):
    if not rows:
        path.write_text("")
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def generate(settings_file, output):
    settings_file, output = Path(settings_file), Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    settings = Seal5Settings.from_yaml_file(settings_file)
    report = dict(schema_version=1, warnings=[], sources=[], configuration=[], compiler_files=[])
    inputs = settings.inputs_dir
    manifest_path = inputs / "source_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        for entry in manifest["sources"]:
            text = (inputs / entry["snapshot"]).read_text()
            report["sources"].append(dict(entry, **source_size(text, entry["kind"])))
        (output.parent / "source_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    else:
        report["warnings"].append(
            "Original input provenance unavailable: reload inputs to capture snapshots; no manual-input total inferred."
        )
    config_dir = output.parent / "effective-config"
    config_dir.mkdir(exist_ok=True)
    text = settings.to_yaml()
    (config_dir / "all.yml").write_text(text)
    data = yaml.safe_load(text)
    report["effective_config"] = source_size(text, "yaml")
    for key, value in data.items():
        text = yaml.safe_dump({key: value}, sort_keys=True)
        (config_dir / f"{key}.yml").write_text(text)
        report["configuration"].append(dict(category=key, **source_size(text, "yaml")))
    try:
        base, rows = compiler_changes(
            settings.directory, getattr(getattr(settings.llvm, "state", None), "base_commit", None)
        )
        report.update(llvm_base=base, compiler_files=rows)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        report["warnings"].append(f"Compiler source delta unavailable: {error}")
    lines = [
        "## Source size",
        "",
        "LOC exclude blank and comment-only lines. These are size measures, not effort estimates.",
        "",
        "### Original inputs",
        "",
        "Unique source-path/content revisions; imported CoreDSL is reported separately. Reused versus "
        "newly authored sources require author attribution.",
        "",
        "| Kind / role | Files | LOC | YAML scalar values |",
        "|---|---:|---:|---:|",
    ]
    groups = defaultdict(list)
    for row in report["sources"]:
        groups[(row["kind"], row["role"])].append(row)
    for (kind, role), rows in sorted(groups.items()):
        values = str(sum(row["scalar_values"] for row in rows)) if kind == "yaml" else "—"
        lines.append(f"| {kind} / {role} | {len(rows)} | {sum(row['loc'] for row in rows)} | {values} |")
    lines += [
        "",
        "### Effective configuration",
        "",
        "Includes defaults and runtime/generated state; **not manual input**. Scalar values exclude "
        "mapping keys and count alias occurrences. Category exports include their root key.",
        "",
        "| Category | LOC | Scalar values |",
        "|---|---:|---:|",
    ]
    for row in [dict(category="Whole configuration", **report["effective_config"])] + report["configuration"]:
        lines.append(f"| {row['category']} | {row['loc']} | {row['scalar_values']} |")
    lines += [
        "",
        "### Net LLVM source changes",
        "",
        "Tracked source files against the recorded LLVM base (which may already be prepatched). Includes "
        "manual/shared/generated changes; no generated-only attribution. Untracked files are excluded. "
        "Test nonblank additions include lit/FileCheck directives.",
        "",
        f"Base: `{report.get('llvm_base', 'unavailable')}`",
        "",
        "| Group | Added files | Modified files | Deleted files | Added LOC | Removed LOC | Added nonblank lines |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    if "llvm_base" in report:
        for group in ("compiler", "tests"):
            rows = [row for row in report["compiler_files"] if row["group"] == group]
            values = [sum(row["status"] == status for row in rows) for status in ("A", "M", "D")]
            values += [sum(row[key] for row in rows) for key in ("added_loc", "removed_loc", "added_nonblank")]
            lines.append(f"| {group} | " + " | ".join(map(str, values)) + " |")
    lines += ["", *[f"**Unavailable/incomplete:** {warning}" for warning in report["warnings"]], ""]
    output.write_text("\n".join(lines))
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    for key in ("sources", "configuration", "compiler_files"):
        write_csv(output.parent / f"loc-{key}.csv", report[key])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yaml", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--log", default="info")
    args = parser.parse_args()
    generate(args.yaml, args.output)


if __name__ == "__main__":
    main()
