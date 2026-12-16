# SPDX-License-Identifier: Apache-2.0
"""Ownership survives generation, shared-file edits, and combined publication."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import git

from seal5.backends.report.loc.writer import compiler_changes, generate
from seal5.index import File, NamedPatch
from seal5.patch_provenance import attribution, capture, commit_provenance, run_with_provenance
from seal5.settings import PatchSettings, Seal5Settings
from seal5.tablegen_artifacts import combine_tablegen_artifacts


def test_thread_local_generation_owners(tmp_path):
    settings = Seal5Settings.from_dict(
        {
            "meta_dir": str(tmp_path),
            "models": {name: {"extensions": {name: {}}} for name in ("A", "B")},
        }
    )
    barrier = Barrier(2)

    def handler(model, settings):
        barrier.wait()
        patch = PatchSettings(name=model)
        capture(settings, patch)
        return patch

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(run_with_provenance, handler, "riscv_features", name, settings=settings) for name in ("A", "B")
        ]
        results = [job.result() for job in jobs]
    for name, patch in zip(("A", "B"), results):
        assert patch.provenance["models"] == [name]
        assert patch.provenance["sets"] == [name]
        assert patch.provenance["extensions"] == [name]
    outside = PatchSettings(name="manual")
    capture(settings, outside)
    assert outside.provenance is None
    restored = PatchSettings.from_yaml(results[0].to_yaml())
    assert restored.provenance == results[0].provenance


def test_combined_artifacts_keep_instruction_owners(tmp_path):
    root = "llvm/lib/Target/RISCV"
    files = [
        File(f"{root}/seal5/X/{name}.td", content=f"def {name};").owned_by("X", name, "Ext") for name in ("A", "B")
    ]
    includes = NamedPatch(
        f"{root}/seal5/X.td", key="x_set_td_includes", content='include "seal5/X/A.td"\ninclude "seal5/X/B.td"'
    )
    artifacts = {"X": files + [includes]}
    combine_tablegen_artifacts(artifacts, tmp_path, "InstrInfo")
    combined = next(item for item in artifacts["X"] if isinstance(item, File))
    assert combined.provenance == {"sets": ["X"], "extensions": ["Ext"], "instructions": ["X/A", "X/B"]}


def test_net_delta_ownership_and_report_totals(tmp_path):
    repo = git.Repo.init(tmp_path)
    with repo.config_writer() as config:
        config.set_value("user", "name", "Test")
        config.set_value("user", "email", "test@example.com")
    source = tmp_path / "shared.cpp"
    source.write_text("int base;\n")
    repo.index.add(["shared.cpp"])
    base = repo.index.commit("base").hexsha
    records = []
    for name, text, provenance in [
        ("shared", "int base;\nint shared;\n", dict(scope="global", support_area="Legalization")),
        (
            "extension",
            "int base;\nint shared;\n// extension\nint ext;\n",
            dict(scope="set-specific", sets=["X"], support_area="Code generation / lowering"),
        ),
    ]:
        source.write_text(text)
        repo.index.add(["shared.cpp"])
        commit = repo.index.commit(name)
        records.append(PatchSettings(name=name, applied_commit=commit.hexsha, provenance=provenance))
    # Uncommitted edits must not inherit the previous patch's ownership.
    source.write_text(source.read_text() + "int local;\n")
    _, rows = compiler_changes(tmp_path, base, commit_provenance(records))
    buckets = {row["scope"]: row for row in rows[0]["attribution"]}
    assert buckets["Global / shared"]["added_loc"] == 1
    assert buckets["Sets: X"]["added_loc"] == 1
    assert buckets["Sets: X"]["added_nonblank"] == 2
    assert buckets["Unclassified"]["added_loc"] == 1
    metadata = tmp_path / ".seal5"
    metadata.mkdir()
    settings = Seal5Settings.from_dict(
        {"directory": str(tmp_path), "meta_dir": str(metadata), "llvm": {"state": {"base_commit": base}}}
    )
    settings.patches = records
    settings.save()
    output = tmp_path / "report/loc.md"
    report = generate(settings.settings_file, output)
    assert report["schema_version"] == 2
    for accounting in report["compiler_summary"]:
        language_rows = [r for r in report["compiler_languages"] if r["accounting"] == accounting["accounting"]]
        assert {r["language"] for r in language_rows} == {"TableGen", "C++", "Other"}
        for key in ("added_loc", "removed_loc", "added_nonblank"):
            assert sum(r[key] for r in language_rows) == accounting[key]
    assert all(r["language"] == "C++" for r in report["compiler_breakdown"])
    assert output.with_name("loc-compiler_languages.csv").is_file()
    for key in ("added_loc", "removed_loc", "added_nonblank"):
        assert sum(row[key] for row in report["compiler_breakdown"]) == sum(
            row[key] for row in report["compiler_files"]
        )
    assert "Added code LOC (excluding comments)" in output.read_text()
    assert "Added nonblank lines (including comments)" in output.read_text()
    assert output.with_name("loc-compiler_breakdown.csv").is_file()
    repo.close()


def test_combined_patch_is_not_double_counted():
    patches = [
        PatchSettings(
            name=name,
            applied_commit="abc",
            provenance=dict(scope="set-specific", sets=[name], support_area="Assembly / MC"),
        )
        for name in ("X", "Y")
    ]
    owners = commit_provenance(patches)["abc"]
    assert attribution(owners) == ("Sets: X, Y", "Assembly / MC")
    assert commit_provenance(None) == {}
