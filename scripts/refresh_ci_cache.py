#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refresh populated CI caches; prune only after a confirmed replacement upload."""

import argparse
import json
import os
from pathlib import Path
import subprocess


def refresh_needed(info):
    """The setup action resets this job's stats before any compilation begins."""
    return info["stats"]["cache_writes"] > 0 and (info.get("cache_size") or 0) > 0


def obsolete_caches(caches, family, replacement, ref):
    """Match exact family boundaries, ref and format; never remove a newer cache."""
    current = next((c for c in caches if c["key"] == replacement and c["ref"] == ref), None)
    if current is None:
        raise ValueError("Replacement cache not confirmed; retaining all existing snapshots")
    return [
        c["id"]
        for c in caches
        if c["id"] != current["id"]
        and c["ref"] == ref
        and c["version"] == current["version"]
        and (c["key"] == family or c["key"].startswith(family + "-snapshot-"))
        and c["created_at"] <= current["created_at"]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "prune"))
    args = parser.parse_args()
    if args.command == "check":
        info = json.loads(
            subprocess.check_output(
                ["sccache", "--show-stats", "--stats-format", "json"],
                text=True,
                timeout=15,
            )
        )
        refresh = refresh_needed(info)
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            stream.write(f"refresh={str(refresh).lower()}\n")
        message = f"Compiler cache: {info['stats']['cache_writes']} new writes; refresh={refresh}."
    else:
        family = os.environ["CACHE_FAMILY"]
        replacement = f"{family}-snapshot-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
        repo = os.environ["GITHUB_REPOSITORY"]
        pages = json.loads(
            subprocess.check_output(
                [
                    "gh",
                    "api",
                    "--method",
                    "GET",
                    "--paginate",
                    "--slurp",
                    f"repos/{repo}/actions/caches",
                    "-f",
                    f"ref={os.environ['GITHUB_REF']}",
                    "-f",
                    f"key={family}",
                    "-f",
                    "per_page=100",
                ],
                text=True,
                timeout=60,
            )
        )
        caches = [c for page in pages for c in page["actions_caches"]]
        ids = obsolete_caches(caches, family, replacement, os.environ["GITHUB_REF"])
        for cache_id in ids:
            subprocess.run(
                ["gh", "api", "--method", "DELETE", f"repos/{repo}/actions/caches/{cache_id}"], check=True, timeout=30
            )
        message = f"Compiler cache: confirmed {replacement}; removed {len(ids)} older snapshots."
    print(message)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
            stream.write(message + "\n")


if __name__ == "__main__":
    main()
