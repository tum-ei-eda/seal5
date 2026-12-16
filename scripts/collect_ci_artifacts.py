# SPDX-License-Identifier: Apache-2.0
"""Preserve diagnostic metadata and available reports after any demo outcome."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tarfile

REPORTS = (
    ("Properties", "properties.md"),
    ("Passes", "status_compact.md"),
    ("PatternGen", "pattern_gen.md"),
    ("PatternGen summary", "pattern_gen_agg.md"),
    ("Test coverage", "test_coverage_compact.md"),
    ("Test results", "test_results_compact.md"),
    ("Source size", "loc.md"),
    ("Diff", "diff.md"),
    ("Stage/pass times", "stage_times.md"),
)


def collect(llvm_dir, reports, archive, summary, status):
    reports.mkdir(parents=True, exist_ok=True)
    meta = llvm_dir / ".seal5"
    errors = []
    # Recover reports that the normal flow never reached. Keep partial output
    # even if an individual writer cannot handle an incomplete generation stage.
    if status != "success" and (meta / "settings.yml").is_file():
        with (reports / "recovery.log").open("w") as log:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "seal5.cli.main",
                    "--dir",
                    str(llvm_dir),
                    "report",
                    "--dest",
                    str(reports),
                    "--keep-going",
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if result.returncode:
            errors.append("Some reports could not be recovered; see recovery.log.")
    if meta.is_dir():
        # Match the normal export's small diagnostic scope: omit build trees,
        # installations, dependencies, caches and bulky extraction temporaries.
        if status != "success" or not archive.is_file():
            try:
                with tarfile.open(archive, "w:gz") as output:
                    for path in sorted(meta.iterdir()):
                        if path.name not in {"build", "install", "deps", "cache", "temp"}:
                            output.add(path, arcname=path.name)
            except OSError as error:
                errors.append(f"Metadata archive incomplete: {error}")
    else:
        errors.append("Seal5 metadata was not created before the job stopped.")
    if summary:
        with summary.open("a") as output:
            output.write(f"## Seal5 demo: {status}\n\n")
            if status != "success":
                output.write("Partial diagnostics from a failed or interrupted run.\n\n")
            for error in errors:
                output.write(f"{error}\n\n")
            for title, filename in REPORTS:
                path = reports / filename
                if path.is_file():
                    output.write(f"### {title}\n\n{path.read_text()}\n\n")
            gantt = reports / "stage_times.mermaid"
            if gantt.is_file():
                output.write(f"```mermaid\n{gantt.read_text()}\n```\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm-dir", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    collect(
        args.llvm_dir,
        args.reports,
        args.archive,
        Path(summary) if summary else None,
        os.environ.get("DEMO_STATUS", "unknown"),
    )


if __name__ == "__main__":
    main()
