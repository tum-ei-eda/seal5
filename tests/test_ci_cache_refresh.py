# SPDX-License-Identifier: Apache-2.0
"""Cache replacement must never delete unrelated or unconfirmed snapshots."""

from pathlib import Path
import runpy

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
MODULE = runpy.run_path(str(ROOT / "scripts/refresh_ci_cache.py"))


def test_refresh_requires_successful_writes_and_populated_cache():
    check = MODULE["refresh_needed"]
    assert check({"stats": {"cache_writes": 2}, "cache_size": 100})
    assert not check({"stats": {"cache_writes": 0}, "cache_size": 100})
    assert not check({"stats": {"cache_writes": 2}, "cache_size": None})
    with pytest.raises(KeyError):
        check({"stats": {}, "cache_size": 100})


def test_prune_scope_and_upload_confirmation():
    prune = MODULE["obsolete_caches"]
    family = "sccache-linux-corev-22-release"
    fresh = family + "-snapshot-123-1"

    def cache(number, key, **kwargs):
        return dict(
            id=number, key=key, ref="refs/heads/main", version="v1", created_at="2026-12-01T00:00:00Z", **kwargs
        )

    old = cache(1, family)
    previous = cache(2, family + "-snapshot-122-1")
    current = cache(3, fresh)
    current["created_at"] = "2026-12-02T00:00:00Z"
    other = cache(4, family + "-other-snapshot-1")
    branch = dict(previous, id=5, ref="refs/heads/other")
    version = dict(previous, id=6, version="v2")
    newer = dict(previous, id=7, created_at="2026-12-03T00:00:00Z")
    caches = [old, previous, current, other, branch, version, newer]
    assert prune(caches, family, fresh, "refs/heads/main") == [1, 2]
    with pytest.raises(ValueError, match="not confirmed"):
        prune([old, previous], family, fresh, "refs/heads/main")


def test_workflow_refresh_safety():
    groups = []
    for name in ("demo.yml", "demo_weekly.yml"):
        workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
        job = workflow["jobs"]["demo"]
        assert job["permissions"] == {"contents": "read", "actions": "write"}
        assert job["concurrency"]["cancel-in-progress"] is False
        groups.append(job["concurrency"]["group"])
        steps = {step.get("name"): step for step in job["steps"]}
        setup = steps["Setup ccache"]["with"]
        assert setup["save"] is False
        assert "-snapshot-" in setup["key"]
        assert setup["restore-keys"].splitlines()[0].endswith("-snapshot-")
        save = steps["Save refreshed compiler cache"]
        assert "steps.cache_refresh.outputs.refresh == 'true'" in save["if"]
        assert save["with"]["path"] == "${{ github.workspace }}/.sccache"
        prune = steps["Retain one compiler cache snapshot"]
        assert "steps.cache_save.outcome == 'success'" in prune["if"]
        for name in (
            "Check compiler cache refresh",
            "Save refreshed compiler cache",
            "Retain one compiler cache snapshot",
        ):
            # Explicit status function overrides GitHub's implicit success() gate,
            # allowing useful partial compilations to survive a failed demo.
            assert "!cancelled()" in steps[name]["if"]
            assert "success()" not in steps[name]["if"]
        assert "steps.cache_setup.outcome == 'success'" in steps["Check compiler cache refresh"]["if"]
        assert steps["Setup ccache"]["id"] == "cache_setup"
        if name == "demo.yml":
            assert "!inputs.cold_build" in steps["Check compiler cache refresh"]["if"]
    assert all(group.startswith("compiler-cache-${{ github.ref }}-") for group in groups)
