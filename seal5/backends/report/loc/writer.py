# SPDX-License-Identifier: Apache-2.0
"""Original inputs, effective configuration and net LLVM source size report."""

import argparse
import csv
import difflib
from fnmatch import fnmatchcase
import io
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

import yaml

from seal5.settings import Seal5Settings, SourceMetricsSettings
from seal5.source_metrics import code_lines, source_size
from seal5.patch_provenance import attribution, commit_provenance, owners_for_file


def source_language(name):
    """File-level accounting: TableGen, C++ implementation/includes, or Other."""
    suffix = Path(name).suffix
    if suffix == ".td":
        return "TableGen"
    if suffix in (".cpp", ".cc", ".h", ".inc"):
        return "C++"
    return "Other"


def file_support_area(name):
    """Coarse fallback for old/manual patches; no ownership inferred from filenames."""
    lower = name.lower()
    if "legaliz" in lower:
        return "Legalization"
    if "builtin" in lower or "intrinsic" in lower:
        return "Builtins / intrinsics"
    if any(key in lower for key in ("isel", "lowering", "pattern")):
        return "Code generation / lowering"
    if any(key in lower for key in ("asmparser", "disassembler", "mctargetdesc")):
        return "Assembly / MC"
    return "Other / unclassified"


# Narrow tool/pass paths only. Backend support and emitted matchers stay counted.
GENERATOR_PATHS = (
    "llvm/tools/pattern-gen/*",
    "llvm/include/llvm/CodeGen/GlobalISel/PatternGen.h",
    "llvm/lib/CodeGen/GlobalISel/PatternGen.cpp",
    "llvm/lib/CodeGen/GlobalISel/PatternGenGISelTable.cpp",
    "llvm/lib/CodeGen/GlobalISel/ScalarDAGPattern.h",
    "llvm/lib/CodeGen/GlobalISel/ScalarPatternCanonicalization.h",
)


def exclusion_reason(path, owners, options):
    for pattern in options.exclude_paths:
        if fnmatchcase(path, pattern):
            return f"configured path: {pattern}"
    if options.exclude_generator_infrastructure and any(fnmatchcase(path, p) for p in GENERATOR_PATHS):
        return "generator tool/pass path"
    if owners and all(owner["patch"] in options.exclude_patches for owner in owners):
        return "configured patch ownership"
    if (
        options.exclude_generator_infrastructure
        and owners
        and all(
            owner.get("role") == "generator-infrastructure" or owner["patch"] == "pattern_gen_support"
            for owner in owners
        )
    ):
        return "generator infrastructure patch ownership"
    return ""


def compiler_changes(directory, base, provenance=None, exclusions=None):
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
    provenance = provenance or {}
    exclusions = exclusions or SourceMetricsSettings(exclude_generator_infrastructure=False)

    successors = {}
    if provenance:
        history = git("rev-list", "--first-parent", "--reverse", f"{base}..HEAD").decode().splitlines()
        if history and git("rev-parse", f"{history[0]}^").decode().strip() == base:
            successors = dict(zip([base] + history, history))

    def owners_by_line(name, revision, contents=None, removed=False):
        if not provenance:
            return []
        args = ["blame", "--line-porcelain", "--root"]
        if removed:
            if not successors:
                return []
            args += ["--first-parent", "--reverse", f"{base}..HEAD"]
        elif contents is not None:
            args += ["--contents", str(Path(directory) / name)]
        else:
            args.append(revision)
        try:
            output = git(*args, "--", name).decode(errors="replace")
        except subprocess.CalledProcessError:
            return []  # New/uncommitted files have no recorded patch owner.
        commits = []
        commit = None
        for line in output.splitlines():
            if re.match(r"^[0-9a-f]{40,64} \d+ \d+(?: \d+)?$", line):
                commit = line.split()[0]
            elif line.startswith("\t"):
                commits.append(successors.get(commit) if removed else commit)
        return commits

    rows = []
    for status, name in files:
        old = old_files.get(f"{base}:{name}", "")
        new = "" if status == "D" else (Path(directory) / name).read_text(errors="replace")
        kind = Path(name).suffix
        old_flags, new_flags = code_lines(old, kind), code_lines(new, kind)
        added = removed = added_nonblank = 0
        old_lines, new_lines = old.splitlines(), new.splitlines()
        old_owners = owners_by_line(name, base, removed=True) if old else []
        new_owners = owners_by_line(name, "HEAD", contents=new) if new else []
        buckets = defaultdict(lambda: dict(added_loc=0, removed_loc=0, added_nonblank=0))

        def count_lines(start, end, lines, flags, owners, addition):
            for i in range(start, end):
                commit = owners[i] if i < len(owners) else None
                records = owners_for_file(provenance.get(commit, []), name)
                scope, area = attribution(records)
                if area == "Other / unclassified":
                    area = file_support_area(name)
                patches = ", ".join(sorted(record["patch"] for record in records))
                reason = exclusion_reason(name, records, exclusions)
                bucket = buckets[(scope, area, patches, reason)]
                bucket["added_loc" if addition else "removed_loc"] += int(flags[i])
                if addition:
                    bucket["added_nonblank"] += int(bool(lines[i].strip()))

        for op, a, b, c, d in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
            if op != "equal":
                count_lines(a, b, old_lines, old_flags, old_owners, False)
                count_lines(c, d, new_lines, new_flags, new_owners, True)
                removed += sum(old_flags[a:b])
                added += sum(new_flags[c:d])
                added_nonblank += sum(bool(line.strip()) for line in new_lines[c:d])
        group = "tests" if any(part in ("test", "tests", "unittests") for part in Path(name).parts) else "compiler"
        rows.append(
            dict(
                path=name,
                group=group,
                language=source_language(name),
                status=status,
                added_loc=added,
                removed_loc=removed,
                added_nonblank=added_nonblank,
                attribution=[
                    dict(
                        scope=scope,
                        support_area=area,
                        patches=patches,
                        excluded=bool(reason),
                        exclusion_reason=reason,
                        **counts,
                    )
                    for (scope, area, patches, reason), counts in sorted(buckets.items())
                    if any(counts.values())
                ],
            )
        )
    return base, rows


def compiler_file_languages(rows):
    """Count paths once, with disjoint accounting buckets below the raw totals."""
    totals = defaultdict(lambda: dict(added_files=0, modified_files=0, deleted_files=0))
    statuses = {"A": "added_files", "M": "modified_files", "D": "deleted_files"}
    for row in rows:
        if row["group"] != "compiler":
            continue
        flags = {entry["excluded"] for entry in row["attribution"]}
        if flags == {False}:
            accounting = "Included only"
        elif flags == {True}:
            accounting = "Excluded only"
        elif flags:
            accounting = "Mixed"
        else:
            accounting = "No counted lines"
        for category in ("Unfiltered", accounting):
            totals[(category, row["language"])][statuses[row["status"]]] += 1
    return [
        dict(accounting=accounting, language=language, **counts)
        for (accounting, language), counts in sorted(totals.items())
    ]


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
    report = dict(schema_version=2, warnings=[], sources=[], configuration=[], compiler_files=[], compiler_breakdown=[])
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
            settings.directory,
            getattr(getattr(settings.llvm, "state", None), "base_commit", None),
            provenance=commit_provenance(settings.patches),
            exclusions=settings.source_metrics,
        )
        report.update(llvm_base=base, compiler_files=rows)
        report["patch_provenance"] = commit_provenance(settings.patches)
        report["exclusions"] = yaml.safe_load(settings.source_metrics.to_yaml())
        if settings.source_metrics.exclude_generator_infrastructure and not report["patch_provenance"]:
            report["warnings"].append(
                "No patch commit provenance: generator paths are excluded, but generator integration edits "
                "in shared files cannot be separated reliably."
            )
        for row in rows:
            if row["group"] == "compiler":
                report["compiler_breakdown"].extend(
                    dict(path=row["path"], language=row["language"], **entry) for entry in row["attribution"]
                )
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
        "### Net LLVM source changes (unfiltered)",
        "",
        "Tracked source files against the recorded LLVM base (which may already be prepatched). Includes "
        "manual/shared/generated changes; no generated-only attribution. Untracked files are excluded. "
        "Test nonblank additions include lit/FileCheck directives.",
        "",
        f"Base: `{report.get('llvm_base', 'unavailable')}`",
        "",
        "| Group | Added files | Modified files | Deleted files | Added code LOC (excluding comments) | "
        "Removed code LOC (excluding comments) | Added nonblank lines (including comments) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    if "llvm_base" in report:
        for group in ("compiler", "tests"):
            rows = [row for row in report["compiler_files"] if row["group"] == group]
            values = [sum(row["status"] == status for row in rows) for status in ("A", "M", "D")]
            values += [sum(row[key] for row in rows) for key in ("added_loc", "removed_loc", "added_nonblank")]
            lines.append(f"| {group} | " + " | ".join(map(str, values)) + " |")
    summary = []
    if "llvm_base" in report:
        for excluded in (False, True):
            entries = [r for r in report["compiler_breakdown"] if r["excluded"] == excluded]
            summary.append(
                dict(
                    accounting="Excluded" if excluded else "Included",
                    **{key: sum(r[key] for r in entries) for key in ("added_loc", "removed_loc", "added_nonblank")},
                )
            )
    report["compiler_summary"] = summary
    lines += [
        "",
        "### Compiler LOC accounting",
        "",
        "Exclusions affect measurement only; source and installed tools are unchanged. "
        "Included + excluded equals the unfiltered compiler totals. Runtime backend support remains counted. "
        "Unknown or mixed patch ownership is retained unless an explicit path rule excludes it.",
        "",
        "| Accounting | Added code LOC (excluding comments) | Removed code LOC (excluding comments) | "
        "Added nonblank lines (including comments) |",
        "|---|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(f"| {row['accounting']} | {row['added_loc']} | {row['removed_loc']} | {row['added_nonblank']} |")
    language_summary = []
    if "llvm_base" in report:
        for excluded in (False, True):
            for language in ("TableGen", "C++", "Other"):
                entries = [
                    r for r in report["compiler_breakdown"] if r["excluded"] == excluded and r["language"] == language
                ]
                language_summary.append(
                    dict(
                        accounting="Excluded" if excluded else "Included",
                        language=language,
                        **{key: sum(r[key] for r in entries) for key in ("added_loc", "removed_loc", "added_nonblank")},
                    )
                )
    report["compiler_languages"] = language_summary
    lines += [
        "",
        "### Compiler LOC by source language",
        "",
        "File-level classification: .td = TableGen; .cpp/.cc/.h/.inc = C++; other counted source files = Other. "
        "Headers and include fragments follow the LLVM C++ convention; embedded languages are not split.",
        "",
        "| Accounting | Language | Added code LOC (excluding comments) | Removed code LOC (excluding comments) | "
        "Added nonblank lines (including comments) |",
        "|---|---|---:|---:|---:|",
    ]
    for row in language_summary:
        lines.append(
            f"| {row['accounting']} | {row['language']} | {row['added_loc']} | "
            f"{row['removed_loc']} | {row['added_nonblank']} |"
        )
    file_languages = compiler_file_languages(report["compiler_files"])
    report["compiler_file_languages"] = file_languages
    lines += [
        "",
        "### Compiler files by source language",
        "",
        "Each tracked path is counted once per status. Unfiltered rows are totals; the remaining rows partition "
        "those totals. Mixed files contain both included and excluded changed lines. No counted lines covers "
        "blank-only changes. Test files are separate and are not included here.",
        "",
        "| Accounting | Language | Added files | Modified files | Deleted files |",
        "|---|---|---:|---:|---:|",
    ]
    for row in file_languages:
        lines.append(
            f"| {row['accounting']} | {row['language']} | {row['added_files']} | "
            f"{row['modified_files']} | {row['deleted_files']} |"
        )
    lines += [
        "",
        "### Included compiler changes by scope, support area and language",
        "",
        "Net changed lines attributed to their last modifying patch commit. Multi-set patches remain a single "
        "joint bucket, never duplicated across sets. Unrecorded/manual/uncommitted ownership is Unclassified. "
        "Support areas use the producing pass, with a coarse file-path fallback; they are not support-coverage scores. "
        "Instruction definitions can include intrinsic selection patterns. Combined commits with different producers "
        "are labeled mixed. Removed lines use the deleting commit on linear patch histories where available.",
        "",
        "| Scope | Support area | Language | Added code LOC (excluding comments) | "
        "Removed code LOC (excluding comments) | "
        "Added nonblank lines (including comments) |",
        "|---|---|---|---:|---:|---:|",
    ]
    totals = defaultdict(lambda: [0, 0, 0])
    for row in report["compiler_breakdown"]:
        if row["excluded"]:
            continue
        total = totals[(row["scope"], row["support_area"], row["language"])]
        for i, key in enumerate(("added_loc", "removed_loc", "added_nonblank")):
            total[i] += row[key]
    for (scope, area, language), values in sorted(totals.items()):
        lines.append(f"| {scope} | {area} | {language} | " + " | ".join(map(str, values)) + " |")
    lines += ["", *[f"**Unavailable/incomplete:** {warning}" for warning in report["warnings"]], ""]
    output.write_text("\n".join(lines))
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    for key in (
        "sources",
        "configuration",
        "compiler_files",
        "compiler_breakdown",
        "compiler_summary",
        "compiler_languages",
        "compiler_file_languages",
    ):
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
